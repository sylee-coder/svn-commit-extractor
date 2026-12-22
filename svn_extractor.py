import datetime
import fnmatch
import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, font as tkfont, messagebox, ttk
import xml.etree.ElementTree as ET

APP_TITLE = "SVN EXTRACTOR — 커밋 파일 자동 추출"
APP_VERSION = "v2.0"
FILTER_HINT = "예) *.java · *.jsp; *.js · !*.css · 비우면 전체"
MANIFEST_NAME = "_변경목록.txt"

# 이 폴더 아래의 경로가 그대로 WEB-INF/classes 아래 경로가 된다 (앞쪽이 우선)
SOURCE_ROOTS = ('src/main/java/', 'src/main/resources/', 'src/java/', 'src/resources/', 'src/')

# svn status 상태 중 '커밋되지 않은 로컬 변경 없음'으로 보는 값
LOCAL_CLEAN_ITEMS = ('normal', 'none', 'unversioned', 'ignored', 'external')

ITEM_LETTER = {'added': 'A', 'modified': 'M', 'replaced': 'R', 'deleted': 'D'}

# 로그 줄에 이 문자열이 있으면 해당 색 태그를 쓴다 (앞쪽이 우선)
LOG_TAG_RULES = (
    ('[에러]', 'error'), ('[예외', 'error'), ('[누락]', 'error'),
    ('[경고]', 'warn'), ('[확인 필요]', 'warn'),
    ('[클래스 추출', 'extra'), ('[리소스 추출', 'extra'),
    ('[스킵', 'skip'),
    ('작업 완료', 'done'),
)

# Swiss Editorial 팔레트 (PAPER 라이트 기본 / INK 다크 전환 지원 — WCAG AA+ 고대비)
THEMES = {
    'light': {
        'name': 'light',
        'bg': '#F5F4F0',
        'surface': '#FFFFFF',
        'subtle': '#ECEAE3',
        'hover': '#E2DFD6',
        'border': '#DCDAD0',
        'border_strong': '#B8B4A8',
        'ink': '#111110',
        'ink2': '#33322E',
        'muted': '#595750',
        'accent': '#E63E00',
        'accent_hover': '#C73500',
        'accent_soft': '#FFF0EA',
        'accent_border': '#F3B49A',
        'ok': '#157337',
        'ok_soft': '#E9F9EE',
        'warn': '#A14606',
        'warn_soft': '#FFF7E0',
        'error': '#C81E1E',
        'error_soft': '#FDECEC',
        'info': '#1D4ED8',
        'info_soft': '#EBF3FF',
        'deleted': '#475569',
        'deleted_soft': '#EEF2F6',
        'console': '#141413',
        'console_text': '#E2E0D8',
        'console_select': '#3D3B35',
        'select_bg': '#EAE7DD',
        'dark_titlebar': False,
    },
    'dark': {
        'name': 'dark',
        'bg': '#141413',
        'surface': '#1D1D1A',
        'subtle': '#181816',
        'hover': '#272722',
        'border': '#2F2F29',
        'border_strong': '#4A4A42',
        'ink': '#F5F4EE',
        'ink2': '#CECCC2',
        'muted': '#9A978D',
        'accent': '#FF5A24',
        'accent_hover': '#FF7040',
        'accent_soft': '#382018',
        'accent_border': '#7D3B26',
        'ok': '#4ADE80',
        'ok_soft': '#142B1E',
        'warn': '#FBBF24',
        'warn_soft': '#2F2411',
        'error': '#F87171',
        'error_soft': '#351A1B',
        'info': '#60A5FA',
        'info_soft': '#172538',
        'deleted': '#A3B1C2',
        'deleted_soft': '#1F252E',
        'console': '#0E0E0D',
        'console_text': '#DCDAD2',
        'console_select': '#3E3C35',
        'select_bg': '#2B2A25',
        'dark_titlebar': True,
    },
}

C = dict(THEMES['light'])

# 로그 색 태그 (어두운 콘솔 배경용)
LOG_TAG_COLORS = {
    'error': '#F87171',
    'warn': '#FBBF24',
    'extra': '#60A5FA',
    'skip': '#8E8C84',
    'done': '#4ADE80',
}

PACKAGE_RE = re.compile(r'^\s*package\s+([A-Za-z_][\w.]*)\s*;')
XML_CTRL_RE = re.compile(rb'[\x00-\x08\x0b\x0c\x0e-\x1f]')


def parse_xml_safe(xml_bytes):
    """SVN XML 출력에 제어 문자(\x00~\x08 등)가 섞여 있어도 안전하게 파싱한다. 실패 시 None."""
    if not xml_bytes:
        return None
    cleaned = XML_CTRL_RE.sub(b'', xml_bytes)
    try:
        return ET.fromstring(cleaned)
    except ET.ParseError:
        return None


def set_hwnd_dark_titlebar(hwnd, dark=False):
    """임의의 Windows 창 핸들(HWND)에 DWM 다크/라이트 제목 표시줄 적용"""
    if sys.platform != 'win32' or not hwnd:
        return False
    try:
        import ctypes
        value = ctypes.c_int(1 if dark else 0)
        for attribute in (20, 19):
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)
            ) == 0:
                return True
    except Exception:
        pass
    return False


def build_bundle_tree(items, root_label='YYYYMMDDHHmmSS'):
    """추출 예정/완료 항목들을 깔끔한 배포 폴더 ASCII 트리 문자열로 변환한다."""
    tree = {}
    for it in (items or []):
        if it.get('status') in ('missing', 'deleted', 'filtered'):
            continue
        parts = [p for p in str(it.get('path', '')).replace('\\', '/').split('/') if p]
        if not parts:
            continue
        node = tree
        for p in parts[:-1]:
            node = node.setdefault(p, {})
        node[parts[-1]] = None

    if not tree:
        return ''
    tree[MANIFEST_NAME] = None

    lines = [f"{root_label}/"]

    def walk(node, prefix=''):
        entries = sorted(node.items(), key=lambda kv: (kv[1] is None, kv[0].lower()))
        for idx, (name, child) in enumerate(entries):
            last = (idx == len(entries) - 1)
            branch = '└── ' if last else '├── '
            if child is None:
                lines.append(f"{prefix}{branch}{name}")
            else:
                lines.append(f"{prefix}{branch}{name}/")
                walk(child, prefix + ('    ' if last else '│   '))

    walk(tree)
    return "\n".join(lines)


# ==============================================================================
# 핵심 순수 로직 (UI 비의존 — 단위 테스트 대상)
# ==============================================================================

def set_titlebar_theme(window, dark=False):
    """Windows 10/11 제목 표시줄 테마를 앱 테마(Light/Dark)에 맞춘다"""
    if sys.platform != 'win32':
        return
    try:
        import ctypes
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        value = ctypes.c_int(1 if dark else 0)
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)
            ) == 0:
                break
    except Exception:
        pass


def set_dark_titlebar(window):
    """기존 호환용 헬퍼"""
    set_titlebar_theme(window, dark=True)


def get_ui_index_path():
    """PyWebView용 ui/index.html 경로 반환 (PyInstaller frozen 및 일반 실행 환경 모두 대응)"""
    if getattr(sys, 'frozen', False):
        base_path = sys._MEIPASS
    else:
        base_path = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_path, 'ui', 'index.html')


def get_fonts_dir():
    """번들 폰트 폴더 경로 반환 (PyInstaller frozen 및 일반 Python 실행 환경 모두 대응)"""
    if getattr(sys, 'frozen', False):
        base_path = sys._MEIPASS
    else:
        base_path = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_path, 'fonts')


def load_bundled_fonts():
    """fonts/ 폴더의 내장 TTF(나눔고딕 등)를 현재 프로세스 전용으로 등록한다.
    별도 설치나 관리자 권한이 필요 없으며, Windows(GDI)와 Linux(fontconfig) 모두 지원."""
    fonts_dir = get_fonts_dir()
    if not os.path.isdir(fonts_dir):
        return 0
    ttf_files = [
        os.path.join(fonts_dir, fn)
        for fn in sorted(os.listdir(fonts_dir))
        if fn.lower().endswith(('.ttf', '.otf'))
    ]
    if not ttf_files:
        return 0

    loaded = 0
    if sys.platform == 'win32':
        try:
            import ctypes
            FR_PRIVATE = 0x10
            gdi32 = ctypes.windll.gdi32
            for path in ttf_files:
                if gdi32.AddFontResourceExW(path, FR_PRIVATE, 0) > 0:
                    loaded += 1
        except Exception:
            pass
    else:
        try:
            import ctypes
            fc = ctypes.CDLL('libfontconfig.so.1')
            fc.FcInit()
            if fc.FcConfigAppFontAddDir(None, fonts_dir.encode('utf-8')):
                loaded = len(ttf_files)
        except Exception:
            pass
    return loaded


def get_svn_path():
    """PyInstaller 환경에서도 svn.exe 경로를 찾을 수 있도록 처리"""
    if getattr(sys, 'frozen', False):
        base_path = sys._MEIPASS
    else:
        base_path = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_path, 'bin', 'svn.exe')


def resolve_svn_exe():
    """실행 가능한 svn 경로 반환: 번들 bin/svn.exe 우선, 없으면 시스템 PATH 의 svn"""
    bundled = get_svn_path()
    return bundled if os.path.exists(bundled) else 'svn'


def get_config_path():
    """설정 파일 경로 반환 (실행 파일 또는 스크립트 옆)"""
    if getattr(sys, 'frozen', False):
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, 'svn_extractor_config.json')


def run_svn(svn_exe, args, cwd):
    """svn 실행 후 (returncode, stdout bytes, stderr str) 반환.
    stdout은 --xml 출력(항상 UTF-8)을 그대로 넘기고, stderr는 시스템 코드페이지로 디코딩한다.
    svn 바이너리가 없으면 예외 대신 returncode=-1 과 안내 메시지를 반환한다."""
    creationflags = 0
    if sys.platform == 'win32':
        creationflags = getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)

    try:
        process = subprocess.Popen(
            [svn_exe] + list(args),
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=creationflags,
        )
        stdout, stderr = process.communicate()
    except FileNotFoundError:
        return -1, b'', (
            f"SVN 실행 파일({svn_exe})을 찾을 수 없습니다. "
            "TortoiseSVN 설치 또는 bin/svn.exe 경로를 확인해 주세요."
        )
    except OSError as exc:
        return -1, b'', f"SVN 실행 오류: {exc}"

    err_encoding = 'mbcs' if sys.platform == 'win32' else 'utf-8'
    return process.returncode, stdout, stderr.decode(err_encoding, errors='replace')


def parse_revision_input(text):
    """리비전 입력을 [(시작, 끝), ...] 로 변환 (시작 리비전 포함, 중복 제거, 시작 순 정렬).
    형식이 틀리면 None.
    허용 형식: 27376 / r27376 / 27376:27387 / r27376:r27387 / 27376,27387 (섞어 쓰기 가능)"""
    if not text or not text.strip():
        return None
    specs = []
    seen = set()
    cleaned = text.replace(' ', '')
    for part in cleaned.split(','):
        if not part:
            return None
        bounds = part.split(':')
        if len(bounds) > 2:
            return None
        nums = []
        for raw_b in bounds:
            b = raw_b[1:] if raw_b[:1] in ('r', 'R') else raw_b
            if not (b.isascii() and b.isdigit() and int(b) > 0):
                return None
            nums.append(int(b))
        spec = (min(nums[0], nums[-1]), max(nums[0], nums[-1]))
        if spec not in seen:
            seen.add(spec)
            specs.append(spec)
    return sorted(specs) if specs else None


def normalize_filter_token(raw):
    """단일 필터 토큰 정규화. 유효하지 않으면 '' 반환."""
    raw = (raw or '').strip()
    if not raw:
        return ''
    exclude = raw.startswith('!')
    pattern = raw.lstrip('!').strip().replace('\\', '/').lower()
    if not pattern:
        return ''
    if not any(c in pattern for c in '*?[/') and '.' not in pattern.lstrip('.'):
        pattern = '*.' + pattern.lstrip('.')
    if pattern.endswith('/'):
        pattern += '*'
    return ('!' if exclude else '') + pattern


def filter_tokens_from_text(text):
    """필터 문자열에서 중복·모순(포함과 제외 동시 존재) 없는 정규화 토큰 목록 반환 (뒤쪽 우선)"""
    tokens = []
    for raw in (text or '').replace(',', ';').split(';'):
        tok = normalize_filter_token(raw)
        if not tok:
            continue
        base = tok[1:] if tok.startswith('!') else tok
        opp = base if tok.startswith('!') else ('!' + base)
        if opp in tokens:
            tokens.remove(opp)
        if tok in tokens:
            tokens.remove(tok)
        tokens.append(tok)
    return tokens


def filter_text_from_tokens(tokens):
    """토큰 목록을 설정 저장용 문자열로 합친다"""
    return '; '.join(tokens)


def parse_file_filter(text):
    """필터 입력을 (포함 패턴 목록, 제외 패턴 목록) 으로 변환. 패턴은 소문자, 경로 구분자는 '/'."""
    includes, excludes = [], []
    for tok in filter_tokens_from_text(text):
        if tok.startswith('!'):
            excludes.append(tok[1:])
        else:
            includes.append(tok)
    return includes, excludes


def matches_pattern(rel_path, pattern):
    """'/' 가 없는 패턴은 파일 이름에, 있는 패턴은 경로(어느 폴더에서 시작해도 됨)에 맞춰 본다"""
    path = rel_path.replace('\\', '/').lower()
    if '/' in pattern:
        return fnmatch.fnmatchcase(path, pattern) or fnmatch.fnmatchcase(path, '*/' + pattern)
    return fnmatch.fnmatchcase(path.rsplit('/', 1)[-1], pattern)


def passes_filter(rel_path, file_filter):
    """포함 패턴이 있으면 그중 하나에 맞아야 하고, 제외 패턴에 하나라도 맞으면 뺀다"""
    includes, excludes = file_filter
    if includes and not any(matches_pattern(rel_path, p) for p in includes):
        return False
    return not any(matches_pattern(rel_path, p) for p in excludes)


def describe_filter(file_filter):
    includes, excludes = file_filter
    parts = []
    if includes:
        parts.append("포함 " + ", ".join(includes))
    if excludes:
        parts.append("제외 " + ", ".join(excludes))
    return " / ".join(parts)


def format_spec(spec):
    start, end = spec
    return str(start) if start == end else f"{start}:{end}"


def is_test_source(rel_path):
    """src/test/ 아래 파일 여부 (테스트 소스·리소스는 WEB-INF/classes 배포 대상이 아님)"""
    return '/src/test/' in '/' + rel_path.replace('\\', '/')


def source_relative_path(rel_path):
    """프로젝트 기준 상대 경로가 소스 루트 아래면 루트 이후 경로(= WEB-INF/classes 아래 경로, '/' 구분)를,
    아니면 None 을 반환. src/main/webapp, src/test 처럼 소스 루트가 아닌 src/ 하위는 None."""
    if is_test_source(rel_path):
        return None
    path = '/' + rel_path.replace('\\', '/')
    for root in SOURCE_ROOTS:
        idx = path.find('/' + root)
        if idx < 0:
            continue
        rest = path[idx + 1 + len(root):]
        if root == 'src/' and rest.startswith(('main/', 'test/')):
            return None
        return rest or None
    return None


def parse_java_package(java_file_path):
    """Java 소스 파일에서 package 선언을 정규식으로 안전하게 추출 (os.sep 경로 형태 반환).
    패키지 이름에 'package' 단어가 포함되거나 뒤에 주석이 있어도 안전하다."""
    try:
        with open(java_file_path, 'r', encoding='utf-8-sig', errors='ignore') as f:
            for line in f:
                m = PACKAGE_RE.match(line)
                if m:
                    return m.group(1).replace('.', os.sep)
    except OSError:
        return ''
    return ''


def parse_date(text):
    """'YYYY-MM-DD' 를 date 로 변환. 형식이나 날짜가 틀리면 None"""
    text = (text or '').strip()
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', text):
        return None
    try:
        return datetime.date.fromisoformat(text)
    except ValueError:
        return None


def fix_mojibake(text):
    """TortoiseSVN 등에서 CP949(EUC-KR) 바이트가 Latin-1 로 잘못 저장된 커밋 메시지를 안전하게 복원한다.
    정상 UTF-8 한글이 이미 들어 있거나 ASCII 뿐이면 그대로 반환한다."""
    if not text or all(ord(ch) < 128 for ch in text):
        return text
    if any(0xAC00 <= ord(ch) <= 0xD7A3 or 0x3131 <= ord(ch) <= 0x318E for ch in text):
        return text
    if not all(ord(ch) <= 0xFF for ch in text):
        return text
    try:
        decoded = text.encode('latin-1').decode('cp949')
        if any(0xAC00 <= ord(ch) <= 0xD7A3 for ch in decoded):
            return decoded
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    return text


def compute_quick_date_range(preset, today=None):
    """기간 프리셋을 (시작일, 종료일)로 계산.
    - 'today'     : 오늘 ~ 오늘
    - 'yesterday' : 어제 ~ 오늘
    - '7d'        : 6일 전 ~ 오늘"""
    today = today or datetime.date.today()
    days_back = {'today': 0, 'yesterday': 1, '7d': 6}.get(preset, 0)
    return today - datetime.timedelta(days=days_back), today


def parse_svn_log(xml_bytes, start, end, tz=None):
    """svn log --xml -v 출력에서 커밋 시각(PC 시간대 기준) 날짜가 start~end 안인 커밋만 리비전 내림차순으로 반환."""
    commits = []
    root = parse_xml_safe(xml_bytes)
    if root is None:
        return commits
    for elem in root.iter('logentry'):
        date_text = elem.findtext('date')
        if not date_text:
            continue
        commit_time = datetime.datetime.fromisoformat(
            date_text.strip().replace('Z', '+00:00')
        ).astimezone(tz)
        if not (start <= commit_time.date() <= end):
            continue
        paths = []
        for p in elem.iter('path'):
            text = (p.text or '').strip()
            if text:
                paths.append((p.get('action') or 'M', text))
        commits.append({
            'revision': int(elem.get('revision')),
            'author': elem.findtext('author') or '',
            'time': commit_time,
            'message': fix_mojibake(elem.findtext('msg') or ''),
            'paths': paths,
        })
    commits.sort(key=lambda c: c['revision'], reverse=True)
    return commits


def parse_svn_info_rel_url(xml_bytes):
    """svn info --xml 에서 Working Copy 의 저장소 상대 경로('/trunk/proj' 형태) 추출"""
    root = parse_xml_safe(xml_bytes)
    if root is None:
        return ''
    rel = root.findtext('.//relative-url')
    if rel:
        rel = rel.strip()
        if rel.startswith('^'):
            rel = rel[1:]
        return '/' + rel.strip('/') if rel.strip('/') else ''
    return ''


def normalize_repo_path(repo_path, wc_rel_prefix='', project_path=''):
    """svn log -v 의 저장소 기준 경로('/trunk/proj/src/...')를
    Working Copy 기준 상대 경로('src/...')로 변환한다."""
    clean = (repo_path or '').strip().replace('\\', '/')
    if not clean:
        return ''
    norm = '/' + clean.lstrip('/')
    prefix = '/' + wc_rel_prefix.strip('/') if wc_rel_prefix and wc_rel_prefix.strip('/') else ''
    if prefix:
        prefix_slash = prefix + '/'
        if norm.lower().startswith(prefix_slash.lower()):
            return norm[len(prefix_slash):]
        if norm.lower() == prefix.lower():
            return ''

    # prefix 정보가 없을 때 project_path 폴더명 또는 로컬 파일 존재 여부로 폴백 추론
    parts = [p for p in norm.split('/') if p]
    if project_path:
        proj_name = os.path.basename(os.path.normpath(project_path)).lower()
        for idx, part in enumerate(parts):
            if part.lower() == proj_name and idx + 1 < len(parts):
                return '/'.join(parts[idx + 1:])
        for idx in range(len(parts)):
            cand = '/'.join(parts[idx:])
            if os.path.exists(os.path.join(project_path, cand.replace('/', os.sep))):
                return cand
    return clean.lstrip('/')


def find_web_inf_classes_all(project_path):
    """프로젝트 내 모든 WEB-INF/classes 경로를 리스트로 반환"""
    found = []
    if not project_path or not os.path.isdir(project_path):
        return found
    for root_dir, dirs, _files in os.walk(project_path):
        dirs[:] = [d for d in dirs if d not in ('.svn', '.git', 'node_modules')]
        if 'WEB-INF' in dirs:
            classes_path = os.path.join(root_dir, 'WEB-INF', 'classes')
            if os.path.isdir(classes_path):
                found.append(classes_path)
    return found


def select_best_web_inf_classes(java_file_path, all_web_inf_classes):
    """Java 파일 경로와 가장 가까운(공통 경로가 긴) WEB-INF/classes를 선택"""
    best = None
    best_len = -1
    for wic in all_web_inf_classes:
        try:
            common = os.path.commonpath([java_file_path, wic])
            common_len = len(common)
            if common_len > best_len:
                best_len = common_len
                best = wic
        except ValueError:
            continue
    return best


def make_unique_target_dir(base_target_path, now=None):
    """타임스탬프 폴더명 생성 (같은 초에 연속 실행해도 충돌하지 않도록 _2, _3 부여)"""
    stamp = (now or datetime.datetime.now()).strftime('%Y%m%d%H%M%S')
    candidate = os.path.join(base_target_path, stamp)
    suffix = 2
    while os.path.exists(candidate):
        candidate = os.path.join(base_target_path, f"{stamp}_{suffix}")
        suffix += 1
    os.makedirs(candidate, exist_ok=True)
    return candidate


class ExtractResult:
    """한 번의 추출 작업 결과 집계"""

    def __init__(self):
        self.copied = []            # (상태 문자 A/M/R, 상대 경로)
        self.extra_count = 0        # WEB-INF/classes 쪽으로 추가 복사한 파일 수
        self.deleted = []           # (상대 경로, 서버 WEB-INF/classes 쪽 대응 경로 또는 None)
        self.props_only = []        # 속성만 바뀐 파일
        self.filtered_out = []      # 파일 필터로 제외된 파일
        self.missing = []           # (파일, 사유)
        self.local_changed = []     # (상대 경로, svn 상태)
        self.rev_mismatch = []      # (상대 경로, 설명)
        self.stale_class = []       # .class 가 .java 보다 오래된 .java 상대 경로
        self.structured_items = []  # UI 구조화 리스트용 dict 목록

    def check_count(self):
        return (
            len(self.missing)
            + len(self.local_changed)
            + len(self.rev_mismatch)
            + len(self.stale_class)
        )

    def add_item(self, status, tag, path, reason='', rev=None):
        norm = path.replace('\\', '/')
        self.structured_items.append({
            'status': status,  # missing | warn | ok | webinf | deleted | filtered
            'tag': tag,
            'name': norm.rsplit('/', 1)[-1],
            'path': norm,
            'reason': reason,
            'rev': rev,
        })


def build_preflight_preview(
    commits, checked_revs, wc_rel_prefix, project_path,
    extract_class, file_filter, all_web_inf_classes=None
):
    """히스토리에서 체크한 커밋들로 실행 전 빠른 로컬 사전 점검 결과를 계산한다.
    네트워크 호출 없이 메모리 내 커밋 목록 + 로컬 파일 존재/.class 여부만 검사한다."""
    items = []
    orig_count = 0
    webinf_count = 0
    deleted_count = 0
    filtered_count = 0
    warn_count = 0

    selected = [c for c in commits if c['revision'] in checked_revs]
    # 오래된 리비전 → 최신 리비전 순으로 병합 (뒤 커밋 상태 우선)
    selected.sort(key=lambda c: c['revision'])

    merged = {}
    for c in selected:
        for action, repo_path in c['paths']:
            rel = normalize_repo_path(repo_path, wc_rel_prefix, project_path)
            if not rel:
                continue
            key = os.path.normcase(os.path.normpath(rel))
            merged[key] = (rel, action, c['revision'])

    web_inf_list = all_web_inf_classes if all_web_inf_classes is not None else (
        find_web_inf_classes_all(project_path) if (extract_class and project_path and os.path.isdir(project_path)) else []
    )
    has_filter = bool(file_filter[0] or file_filter[1])

    for rel, action, rev in merged.values():
        abs_path = os.path.normpath(os.path.join(project_path, rel.replace('/', os.sep))) if project_path else ''
        if abs_path and os.path.isdir(abs_path):
            continue

        if has_filter and not passes_filter(rel, file_filter):
            filtered_count += 1
            items.append({
                'status': 'filtered', 'tag': '필터 제외',
                'name': rel.rsplit('/', 1)[-1], 'path': rel,
                'reason': f"파일 필터 조건으로 제외됨 (r{rev})", 'rev': rev,
            })
            continue

        if action == 'D':
            deleted_count += 1
            items.append({
                'status': 'deleted', 'tag': '삭제',
                'name': rel.rsplit('/', 1)[-1], 'path': rel,
                'reason': f"r{rev} 삭제 파일 — _변경목록.txt 에 서버 삭제 경로 기록", 'rev': rev,
            })
            continue

        if abs_path and not os.path.exists(abs_path):
            warn_count += 1
            items.append({
                'status': 'missing', 'tag': '누락 예상',
                'name': rel.rsplit('/', 1)[-1], 'path': rel,
                'reason': f"r{rev} — Working Copy에 파일이 없습니다 (Update 또는 삭제 확인 필요)", 'rev': rev,
            })
            continue

        orig_count += 1
        items.append({
            'status': 'ok', 'tag': f"원본 {action}",
            'name': rel.rsplit('/', 1)[-1], 'path': rel,
            'reason': f"r{rev} · 추출 대기", 'rev': rev,
        })

        if not (extract_class and web_inf_list and abs_path):
            continue
        if is_test_source(rel):
            continue

        best_wic = select_best_web_inf_classes(abs_path, web_inf_list)
        if not best_wic:
            continue

        if abs_path.endswith('.java'):
            pkg_path = parse_java_package(abs_path)
            cls_name = os.path.splitext(os.path.basename(abs_path))[0]
            if not pkg_path:
                warn_count += 1
                items.append({
                    'status': 'missing', 'tag': '누락 예상',
                    'name': f"{cls_name}.class", 'path': f"{rel} (.class)",
                    'reason': "package 선언을 찾을 수 없어 .class 추출 불가", 'rev': rev,
                })
            else:
                cls_dir = os.path.join(best_wic, pkg_path)
                main_cls = os.path.join(cls_dir, f"{cls_name}.class")
                if not os.path.exists(main_cls):
                    warn_count += 1
                    items.append({
                        'status': 'missing', 'tag': '미빌드',
                        'name': f"{cls_name}.class", 'path': f"{rel} (.class)",
                        'reason': "WEB-INF/classes 에서 .class 를 찾지 못했습니다 (빌드 필요)", 'rev': rev,
                    })
                else:
                    matched_cls = [
                        fn for fn in os.listdir(cls_dir)
                        if fn == f"{cls_name}.class" or (fn.startswith(f"{cls_name}$") and fn.endswith('.class'))
                    ]
                    webinf_count += len(matched_cls)
                    rel_wic = os.path.relpath(best_wic, project_path).replace('\\', '/')
                    cls_rel = f"{rel_wic}/{pkg_path.replace(os.sep, '/')}/{cls_name}.class"
                    if os.path.getmtime(main_cls) < os.path.getmtime(abs_path):
                        warn_count += 1
                        items.append({
                            'status': 'warn', 'tag': '구버전 .class',
                            'name': f"{cls_name}.class", 'path': cls_rel,
                            'reason': f".class 가 .java 보다 오래됨 — 재빌드 권장 (총 {len(matched_cls)}개)", 'rev': rev,
                        })
                    else:
                        extra_note = f" (+내부 클래스 {len(matched_cls) - 1}개)" if len(matched_cls) > 1 else ""
                        items.append({
                            'status': 'webinf', 'tag': 'WEB-INF',
                            'name': f"{cls_name}.class", 'path': cls_rel,
                            'reason': f"컴파일 클래스 자동 매핑{extra_note}", 'rev': rev,
                        })
        else:
            sub = source_relative_path(rel)
            if sub:
                webinf_count += 1
                rel_wic = os.path.relpath(best_wic, project_path).replace('\\', '/')
                items.append({
                    'status': 'webinf', 'tag': 'WEB-INF',
                    'name': rel.rsplit('/', 1)[-1], 'path': f"{rel_wic}/{sub}",
                    'reason': "소스 루트 리소스 → WEB-INF/classes 자동 복사", 'rev': rev,
                })

    order = {'missing': 0, 'warn': 1, 'deleted': 2, 'webinf': 3, 'ok': 4, 'filtered': 5}
    items.sort(key=lambda x: (order.get(x['status'], 9), x['path'].lower()))

    return {
        'mode': 'preflight',
        'items': items,
        'total_extract': orig_count + webinf_count,
        'orig_count': orig_count,
        'webinf_count': webinf_count,
        'deleted_count': deleted_count,
        'filtered_count': filtered_count,
        'warn_count': warn_count,
        'commit_count': len(selected),
    }


def build_manifest_text(target_path, project_path, specs, result, cancelled, file_filter, log_lines):
    """_변경목록.txt 에 저장할 전체 텍스트를 생성"""
    lines = [
        "SVN 커밋 파일 추출 결과",
        "=" * 60,
        f"생성 시각 : {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"프로젝트  : {project_path}",
        f"추출 폴더 : {target_path}",
        f"리비전    : {','.join(format_spec(s) for s in specs)}",
        f"파일 필터 : {describe_filter(file_filter) or '없음 (전체)'}",
        f"상태      : {'취소됨 (일부만 처리)' if cancelled else '완료'}",
        "",
        f"[추가·수정 — 추출됨] {len(result.copied)}개 (+ WEB-INF/classes 쪽 {result.extra_count}개)",
    ]
    lines += [f"  {letter}  {path}" for letter, path in result.copied]
    lines += ["", f"[삭제됨 — 서버에서도 지워야 할 파일] {len(result.deleted)}개"]
    for path, counterpart in result.deleted:
        lines.append(f"  D  {path}")
        if counterpart:
            lines.append(f"       └ 서버 쪽: {counterpart}")
    if result.filtered_out:
        lines += ["", f"[파일 필터로 제외] {len(result.filtered_out)}개"]
        lines += [f"     {path}" for path in result.filtered_out]
    if result.props_only:
        lines += ["", f"[속성만 변경 — 건너뜀] {len(result.props_only)}개"]
        lines += [f"     {path}" for path in result.props_only]
    lines += ["", f"[확인 필요] {result.check_count()}개"]
    lines += [f"  누락      {path} — {reason}" for path, reason in result.missing]
    lines += [f"  로컬 변경 {path} ({state})" for path, state in result.local_changed]
    lines += [f"  리비전    {path} — {desc}" for path, desc in result.rev_mismatch]
    lines += [f"  빌드 확인 {path} — .class 가 .java 보다 오래됨" for path in result.stale_class]
    lines += ["", "=" * 60, "[전체 로그]"] + list(log_lines)
    return "\n".join(lines) + "\n"


def open_path_in_os(path):
    """OS별 탐색기/기본 앱으로 폴더 또는 파일 열기"""
    norm = os.path.normpath(path)
    if sys.platform == 'win32':
        if os.path.isdir(norm):
            subprocess.Popen(['explorer', norm])
        else:
            os.startfile(norm)
    elif sys.platform == 'darwin':
        subprocess.Popen(['open', norm])
    else:
        subprocess.Popen(['xdg-open', norm])


# ==============================================================================
# 커스텀 Swiss Editorial UI 위젯
# ==============================================================================

def copy_text_to_clipboard(text):
    """OS 클립보드에 유니코드 텍스트를 복사한다."""
    if sys.platform == 'win32':
        try:
            import ctypes
            CF_UNICODETEXT = 13
            GMEM_MOVEABLE = 0x0002
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            data = (str(text) + '\0').encode('utf-16-le')
            if user32.OpenClipboard(None):
                try:
                    user32.EmptyClipboard()
                    hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
                    if hmem:
                        ptr = kernel32.GlobalLock(hmem)
                        ctypes.memmove(ptr, data, len(data))
                        kernel32.GlobalUnlock(hmem)
                        user32.SetClipboardData(CF_UNICODETEXT, hmem)
                finally:
                    user32.CloseClipboard()
                return True
        except Exception:
            pass
    try:
        r = tk.Tk()
        r.withdraw()
        r.clipboard_clear()
        r.clipboard_append(text)
        r.update()
        r.destroy()
        return True
    except Exception:
        return False


def make_app_icon(size=32, accent='#FF4F17'):
    """시그널 오렌지 사각 바탕에 직관적인 '추출(Extract-to-Tray)' 화살표 심볼 아이콘"""
    img = tk.PhotoImage(width=size, height=size)
    bg = _hex_to_rgb(accent)
    fg = (255, 255, 255)
    rows = []
    rad = size * 0.18
    for y in range(size):
        row = []
        for x in range(size):
            # 둥근 사각형 마스크
            nx = (x + 0.5) / size
            ny = (y + 0.5) / size
            dx = max(0.0, abs(x + 0.5 - size / 2.0) - (size / 2.0 - rad))
            dy = max(0.0, abs(y + 0.5 - size / 2.0) - (size / 2.0 - rad))
            in_box = math.hypot(dx, dy) <= rad
            if not in_box:
                row.append('#FFFFFF')
                continue
            # 추출 화살표(중앙 수직선 + 아래 V 화살촉) + 하단 트레이(U)
            stem = (0.44 <= nx <= 0.56) and (0.18 <= ny <= 0.60)
            head = (0.40 <= ny <= 0.64) and (abs(nx - 0.50) <= (0.64 - ny) * 0.95) and (abs(nx - 0.50) >= (0.64 - ny) * 0.95 - 0.13)
            tray_b = (0.20 <= nx <= 0.80) and (0.72 <= ny <= 0.82)
            tray_l = (0.20 <= nx <= 0.30) and (0.62 <= ny <= 0.82)
            tray_r = (0.70 <= nx <= 0.80) and (0.62 <= ny <= 0.82)
            col = fg if (stem or head or tray_b or tray_l or tray_r) else bg
            row.append(f"#{col[0]:02x}{col[1]:02x}{col[2]:02x}")
        rows.append("{" + " ".join(row) + "}")
    img.put(" ".join(rows))
    return img


def write_app_ico(output_path, sizes=(32, 48), accent='#FF4F17'):
    """PyInstaller EXE 및 Windows 작업표시줄용 깔끔한 멀티사이즈 .ico 파일 생성 (순수 표준 라이브러리)"""
    import struct
    bg = _hex_to_rgb(accent)
    entries = []
    images = []
    for size in sizes:
        rad = size * 0.20
        pixels = bytearray()
        # BMP in ICO is bottom-up BGRA
        for y in range(size - 1, -1, -1):
            for x in range(size):
                nx = (x + 0.5) / size
                ny = (y + 0.5) / size
                dx = max(0.0, abs(x + 0.5 - size / 2.0) - (size / 2.0 - rad))
                dy = max(0.0, abs(y + 0.5 - size / 2.0) - (size / 2.0 - rad))
                dist = math.hypot(dx, dy) - rad
                alpha = 0 if dist >= 0.6 else (255 if dist <= -0.6 else int(round((0.6 - dist) / 1.2 * 255)))
                if alpha == 0:
                    pixels.extend((0, 0, 0, 0))
                    continue
                stem = (0.44 <= nx <= 0.56) and (0.18 <= ny <= 0.60)
                head = (0.40 <= ny <= 0.64) and (abs(nx - 0.50) <= (0.64 - ny) * 0.95) and (abs(nx - 0.50) >= (0.64 - ny) * 0.95 - 0.13)
                tray_b = (0.20 <= nx <= 0.80) and (0.72 <= ny <= 0.82)
                tray_l = (0.20 <= nx <= 0.30) and (0.62 <= ny <= 0.82)
                tray_r = (0.70 <= nx <= 0.80) and (0.62 <= ny <= 0.82)
                r, g, b = (255, 255, 255) if (stem or head or tray_b or tray_l or tray_r) else bg
                pixels.extend((b, g, r, alpha))
        mask_row = ((size + 31) // 32) * 4
        and_mask = b'\x00' * (mask_row * size)
        bih = struct.pack('<IIIHHIIIIII', 40, size, size * 2, 1, 32, 0, len(pixels) + len(and_mask), 0, 0, 0, 0)
        blob = bih + bytes(pixels) + and_mask
        entries.append((size, blob))
        images.append(blob)

    header = struct.pack('<HHH', 0, 1, len(entries))
    offset = 6 + 16 * len(entries)
    dir_bytes = bytearray()
    for size, blob in entries:
        w_byte = 0 if size >= 256 else size
        dir_bytes.extend(struct.pack('<BBBBHHII', w_byte, w_byte, 0, 0, 1, 32, len(blob), offset))
        offset += len(blob)

    with open(output_path, 'wb') as f:
        f.write(header)
        f.write(dir_bytes)
        for blob in images:
            f.write(blob)


class ThinProgress(tk.Canvas):
    """얇은 스위스 정밀 진행 게이지 (3px Signal Orange)"""
    PROGRESS_KEYS = ('mode', 'maximum', 'value')

    def __init__(self, parent, height=3):
        super().__init__(parent, height=height, highlightthickness=0, borderwidth=0, background=C['border'])
        self._opts = {'mode': 'determinate', 'maximum': 100, 'value': 0}
        self._job = None
        self._pos = 0.0
        self.bind('<Configure>', lambda e: self._draw())

    def configure(self, cnf=None, **kw):
        kw = {**(cnf or {}), **kw}
        progress = {k: kw.pop(k) for k in self.PROGRESS_KEYS if k in kw}
        self._opts.update(progress)
        result = super().configure(**kw) if kw else None
        if progress:
            self._draw()
        return result
    config = configure

    def __getitem__(self, key):
        return self._opts[key] if key in self._opts else super().__getitem__(key)

    def start(self, interval=14):
        self.stop()
        self._tick(interval)

    def _tick(self, interval):
        self._pos = (self._pos + 0.015) % 1.0
        self._draw()
        self._job = self.after(interval, lambda: self._tick(interval))

    def stop(self):
        if self._job:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
            self._job = None
        self._opts['value'] = 0
        self._draw()

    def refresh_theme(self):
        super().configure(background=C['border'])
        self._draw()

    def _draw(self):
        self.delete('bar')
        width, height = self.winfo_width(), self.winfo_height()
        if width <= 1 or height <= 0:
            return
        if self._opts['mode'] == 'indeterminate':
            seg = width * 0.24
            x0 = self._pos * (width + seg) - seg
            x1 = x0 + seg
        else:
            ratio = min(1.0, max(0.0, float(self._opts['value']) / max(1.0, float(self._opts['maximum']))))
            x0, x1 = 0, width * ratio
        if x1 > x0:
            self.create_rectangle(x0, 0, x1, height, fill=C['accent'], width=0, tags='bar')


def _hex_to_rgb(hex_color):
    h = hex_color.lstrip('#')
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _blend_rgb(base, over, alpha):
    if alpha <= 0.0:
        return base
    if alpha >= 1.0:
        return over
    inv = 1.0 - alpha
    return (
        int(round(base[0] * inv + over[0] * alpha)),
        int(round(base[1] * inv + over[1] * alpha)),
        int(round(base[2] * inv + over[2] * alpha)),
    )


def render_toggle_image(w, h, on, bg_hex, track_hex, knob_hex='#FFFFFF'):
    """SDF 기반 안티앨리어싱 토글 스위치 이미지를 순수 PhotoImage로 생성한다 (픽셀 계단 현상 0%)."""
    bg = _hex_to_rgb(bg_hex)
    track = _hex_to_rgb(track_hex)
    knob = _hex_to_rgb(knob_hex)
    shadow = (20, 20, 19)

    cy = (h - 1) / 2.0
    r = (h - 2) / 2.0
    x_left = r + 1.0
    x_right = w - 1.0 - r - 1.0
    kx = x_right if on else x_left
    kr = max(3.0, r - max(2.4, h * 0.13))

    rows = []
    for y in range(h):
        dy = y - cy
        dy_sh = y - (cy + 0.7)
        row_pixels = []
        for x in range(w):
            cx = x_left if x < x_left else (x_right if x > x_right else float(x))
            d_track = math.hypot(x - cx, dy) - r
            a_track = 0.0 if d_track >= 0.6 else (1.0 if d_track <= -0.6 else (0.6 - d_track) / 1.2)

            col = _blend_rgb(bg, track, a_track)
            if a_track > 0.0:
                d_sh = math.hypot(x - kx, dy_sh) - (kr + 0.5)
                if d_sh < 1.2:
                    a_sh = max(0.0, min(1.0, (1.2 - d_sh) / 2.0)) * 0.18 * a_track
                    col = _blend_rgb(col, shadow, a_sh)

            d_knob = math.hypot(x - kx, dy) - kr
            a_knob = 0.0 if d_knob >= 0.6 else (1.0 if d_knob <= -0.6 else (0.6 - d_knob) / 1.2)
            if a_knob > 0.0:
                col = _blend_rgb(col, knob, a_knob)

            row_pixels.append(f"#{col[0]:02x}{col[1]:02x}{col[2]:02x}")
        rows.append("{" + " ".join(row_pixels) + "}")

    img = tk.PhotoImage(width=w, height=h)
    img.put(" ".join(rows))
    return img


def render_circle_image(size, bg_hex, fill_hex):
    """안티앨리어싱 원형 상태 점(Status Dot) 이미지 생성"""
    bg = _hex_to_rgb(bg_hex)
    fill = _hex_to_rgb(fill_hex)
    c = (size - 1) / 2.0
    r = (size - 2) / 2.0
    rows = []
    for y in range(size):
        dy = y - c
        row_pixels = []
        for x in range(size):
            d = math.hypot(x - c, dy) - r
            a = 0.0 if d >= 0.6 else (1.0 if d <= -0.6 else (0.6 - d) / 1.2)
            col = _blend_rgb(bg, fill, a)
            row_pixels.append(f"#{col[0]:02x}{col[1]:02x}{col[2]:02x}")
        rows.append("{" + " ".join(row_pixels) + "}")
    img = tk.PhotoImage(width=size, height=size)
    img.put(" ".join(rows))
    return img


class TactileToggle(tk.Canvas):
    """Braun / Dieter Rams 스타일 안티앨리어싱 촉감 토글 스위치 (ON 시 시그널 오렌지)"""

    def __init__(self, parent, variable, command=None, scale=1.0, font_family=None):
        self._tw = int(round(54 * scale))
        self._th = int(round(26 * scale))
        super().__init__(
            parent, width=self._tw, height=self._th,
            highlightthickness=0, borderwidth=0, background=C['bg'], cursor='hand2'
        )
        self.variable = variable
        self.command = command
        self.scale = scale
        self.font_family = font_family or 'NanumGothic'
        self._bg_color = C['bg']
        self._sprites = {}
        self._rebuild_sprites()
        self.bind('<Button-1>', self._on_click)
        self.bind('<space>', self._on_click)
        self.bind('<Return>', self._on_click)
        self.variable.trace_add('write', lambda *_: self.redraw())
        self.redraw()

    def _rebuild_sprites(self):
        self._sprites = {
            True: render_toggle_image(self._tw, self._th, True, self._bg_color, C['accent'], '#FFFFFF'),
            False: render_toggle_image(self._tw, self._th, False, self._bg_color, C['border_strong'], '#FFFFFF'),
        }

    def _on_click(self, _event=None):
        self.variable.set(not bool(self.variable.get()))
        if self.command:
            self.command()

    def refresh_theme(self, bg=None):
        self._bg_color = bg or C['bg']
        self.configure(background=self._bg_color)
        self._rebuild_sprites()
        self.redraw()

    def redraw(self):
        self.delete('all')
        w, h = self._tw, self._th
        on = bool(self.variable.get())
        self.create_image(0, 0, anchor='nw', image=self._sprites[on])
        font_sz = max(8, int(round(8 * self.scale)))
        if on:
            self.create_text(int(w * 0.31), h // 2, text='ON', fill='#FFFFFF',
                             font=(self.font_family, font_sz, 'bold'))
        else:
            self.create_text(int(w * 0.68), h // 2, text='OFF', fill=C['surface'],
                             font=(self.font_family, font_sz, 'bold'))


# ==============================================================================
# 메인 애플리케이션 (시안 B: Swiss Editorial Light / Ink Dark 통합 워크스페이스)
# ==============================================================================

class SVNExtractorApp:
    CHECKED = '☑'
    UNCHECKED = '☐'

    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self._closing = False

        # 고해상도 화면 DPI 배율 + 화면 크기 안전 클램프
        self.scale = max(1.0, root.winfo_fpixels('1i') / 96.0)
        sw = max(800, root.winfo_screenwidth())
        sh = max(600, root.winfo_screenheight())
        win_w = min(self.px(1240), sw - 60)
        win_h = min(self.px(820), sh - 80)
        min_w = min(self.px(920), sw - 80)
        min_h = min(self.px(620), sh - 100)
        self.root.geometry(f"{win_w}x{win_h}")
        self.root.minsize(min_w, min_h)

        # 커스텀 스위스 지오메트릭 아이콘 (Tkinter 기본 깃털 제거)
        try:
            self._app_icon = make_app_icon(size=32, accent=C['accent'])
            self.root.iconphoto(True, self._app_icon)
        except Exception:
            self._app_icon = None

        # 상태 변수
        self._theme_name = 'light'
        self._running = False
        self._cancel_event = threading.Event()
        self._query_seq = 0
        self._commits = []
        self._checked = set()
        self._wc_rel_prefix = ''
        self._cached_web_inf = None
        self._cached_web_inf_proj = None
        self._recent_projects = []
        self._recent_targets = []

        self._log_lines = []
        self._last_log_tag = None
        self._last_target_path = None
        self._last_result = None
        self._last_manifest_text = ''
        self._audit_items = []
        self._audit_filter = 'all'
        self._drawer_open = False
        self._drawer_tab = 'log'
        self._date_preset = '7d'
        self._syncing_rev_var = False
        self._syncing_filter_var = False
        self._toast_job = None

        # Tk 변수
        self.var_project_path = tk.StringVar()
        self.var_target_path = tk.StringVar()
        self.var_revision = tk.StringVar()
        self.var_filter = tk.StringVar()
        self.var_extract_class = tk.BooleanVar(value=True)
        self.var_start_date = tk.StringVar()
        self.var_end_date = tk.StringVar()
        self.var_search = tk.StringVar()
        self.var_checked_only = tk.BooleanVar(value=False)
        self.var_status = tk.StringVar(value="대기 중 — 프로젝트와 리비전을 선택하세요")

        self._init_fonts()
        self._load_config_into_state()
        self._set_palette(self._theme_name)
        self.setup_style()
        self.create_widgets()
        self._apply_loaded_values()
        self._bind_shortcuts()

        set_titlebar_theme(self.root, dark=C['dark_titlebar'])
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        # 시작 시 황금비 스플릿 위치 잡기 + 유효한 프로젝트 경로가 있으면 자동 조회
        self.root.after(60, self._init_sash)
        if self.var_project_path.get().strip() and os.path.isdir(self.var_project_path.get().strip()):
            self.root.after(120, self.query_history)

    def _init_sash(self):
        try:
            w = self.paned.winfo_width()
            if w > 200:
                self.paned.sash_place(0, int(w * 0.56), 0)
        except Exception:
            pass

    def px(self, value):
        return int(round(value * self.scale))

    def _init_fonts(self):
        """내장 나눔고딕(NanumGothic)을 우선 선택해 Windows/Linux 어디서나 선명하고
        숫자 0 안에 점이 없는 깔끔한 타이포그래피를 유지한다."""
        available = list(tkfont.families())
        avail_lower = {f.lower(): f for f in available}

        preferred_ui = (
            '나눔고딕', 'nanumgothic', 'pretendard', 'malgun gothic', '맑은 고딕',
            'noto sans kr', 'noto sans cjk kr', 'apple sd gothic neo',
        )
        chosen = None
        for cand in preferred_ui:
            if cand in avail_lower:
                chosen = avail_lower[cand]
                break
        if not chosen:
            chosen = tkfont.nametofont('TkDefaultFont').cget('family')

        for name in ('TkDefaultFont', 'TkTextFont', 'TkMenuFont', 'TkHeadingFont', 'TkCaptionFont'):
            try:
                tkfont.nametofont(name).configure(family=chosen, size=10)
            except Exception:
                pass

        self.font_family = chosen
        # 숫자(KPI/리비전/날짜)와 경로에도 0 안에 점이 없는 나눔고딕을 사용해 통일감·가독성 극대화
        self.mono_family = chosen

    def _set_palette(self, theme_name):
        self._theme_name = 'dark' if theme_name == 'dark' else 'light'
        C.clear()
        C.update(THEMES[self._theme_name])

    def setup_style(self):
        fam = self.font_family
        mono = self.mono_family
        px = self.px
        self.root.configure(background=C['bg'])

        style = ttk.Style(self.root)
        style.theme_use('clam')
        style.configure(
            '.', background=C['bg'], foreground=C['ink'], font=(fam, 10),
            bordercolor=C['border'], focuscolor=C['accent'], troughcolor=C['subtle']
        )
        style.configure('TFrame', background=C['bg'])
        style.configure('Surface.TFrame', background=C['surface'])
        style.configure('Subtle.TFrame', background=C['subtle'])

        style.configure(
            'TEntry',
            fieldbackground=C['surface'], foreground=C['ink'],
            bordercolor=C['border_strong'], lightcolor=C['surface'], darkcolor=C['surface'],
            insertcolor=C['ink'], selectbackground=C['accent'], selectforeground='#FFFFFF',
            padding=(px(7), px(4)),
        )
        style.map('TEntry', bordercolor=[('focus', C['accent'])])

        style.configure(
            'Mono.TEntry',
            fieldbackground=C['surface'], foreground=C['ink'], font=(mono, 10),
            bordercolor=C['border_strong'], lightcolor=C['surface'], darkcolor=C['surface'],
            insertcolor=C['ink'], selectbackground=C['accent'], selectforeground='#FFFFFF',
            padding=(px(7), px(5)),
        )
        style.map('Mono.TEntry', bordercolor=[('focus', C['accent'])])

        def make_btn(name, bg, fg, hover, border=None, font=None, pad=(12, 5)):
            style.configure(
                name, background=bg, foreground=fg, bordercolor=border or bg,
                lightcolor=bg, darkcolor=bg, focuscolor=bg, focusthickness=0,
                padding=(px(pad[0]), px(pad[1])), font=font or (fam, 9, 'bold'),
                anchor=tk.CENTER, relief=tk.FLAT,
            )
            style.map(
                name,
                background=[('disabled', C['subtle']), ('pressed', hover), ('active', hover)],
                lightcolor=[('disabled', C['subtle']), ('active', hover)],
                darkcolor=[('disabled', C['subtle']), ('active', hover)],
                bordercolor=[('disabled', C['border']), ('active', border or hover)],
                foreground=[('disabled', C['muted'])],
            )

        make_btn('TButton', C['surface'], C['ink'], C['hover'], border=C['border_strong'], font=(fam, 9, 'bold'), pad=(10, 4))
        make_btn('Small.TButton', C['surface'], C['ink'], C['hover'], border=C['border_strong'], font=(fam, 9, 'bold'), pad=(8, 3))
        make_btn('Seg.TButton', C['surface'], C['ink'], C['hover'], border=C['border_strong'], font=(fam, 9, 'bold'), pad=(8, 3))
        make_btn('SegActive.TButton', C['ink'], C['surface'], C['ink'], border=C['ink'], font=(fam, 9, 'bold'), pad=(8, 3))
        make_btn('Tab.TButton', C['bg'], C['ink2'], C['surface'], border=C['bg'], font=(fam, 9, 'bold'), pad=(7, 3))
        make_btn('TabActive.TButton', C['ink'], C['surface'], C['ink'], border=C['ink'], font=(fam, 9, 'bold'), pad=(7, 3))
        make_btn('TabWarnActive.TButton', C['accent'], '#FFFFFF', C['accent_hover'], border=C['accent'], font=(fam, 9, 'bold'), pad=(7, 3))
        make_btn('Run.TButton', C['accent'], '#FFFFFF', C['accent_hover'], border=C['accent'], font=(fam, 10, 'bold'), pad=(22, 8))
        make_btn('Cancel.TButton', C['ink'], C['surface'], C['ink2'], border=C['ink'], font=(fam, 10, 'bold'), pad=(22, 8))
        make_btn('Outline.TButton', C['surface'], C['ink'], C['hover'], border=C['border_strong'], font=(fam, 10, 'bold'), pad=(14, 8))

        for orient in ('Vertical', 'Horizontal'):
            style.configure(
                f'{orient}.TScrollbar',
                background=C['border_strong'], troughcolor=C['bg'], bordercolor=C['bg'],
                lightcolor=C['border_strong'], darkcolor=C['border_strong'],
                arrowcolor=C['ink2'], gripcount=0,
            )
            style.map(f'{orient}.TScrollbar', background=[('active', C['muted'])])

        style.configure(
            'Dark.Vertical.TScrollbar',
            background='#44433C', troughcolor=C['console'], bordercolor=C['console'],
            lightcolor='#44433C', darkcolor='#44433C', arrowcolor='#8A8880', gripcount=0,
        )

        # Commit Timeline Treeview
        style.configure(
            'Swiss.Treeview',
            background=C['bg'], fieldbackground=C['bg'], foreground=C['ink'],
            bordercolor=C['border'], lightcolor=C['bg'], darkcolor=C['bg'],
            rowheight=px(32), font=(fam, 10),
        )
        style.map(
            'Swiss.Treeview',
            background=[('selected', C['select_bg'])],
            foreground=[('selected', C['ink'])],
        )
        style.configure(
            'Swiss.Treeview.Heading',
            background=C['subtle'], foreground=C['ink2'], font=(mono, 9, 'bold'),
            bordercolor=C['border'], lightcolor=C['subtle'], darkcolor=C['subtle'],
            relief=tk.FLAT, padding=(px(6), px(6)),
        )
        style.map('Swiss.Treeview.Heading', background=[('active', C['hover'])])

        # Right Audit Treeview
        style.configure(
            'Audit.Treeview',
            background=C['surface'], fieldbackground=C['surface'], foreground=C['ink'],
            bordercolor=C['border'], lightcolor=C['surface'], darkcolor=C['surface'],
            rowheight=px(32), font=(fam, 10),
        )
        style.map(
            'Audit.Treeview',
            background=[('selected', C['select_bg'])],
            foreground=[('selected', C['ink'])],
        )
        style.configure(
            'Audit.Treeview.Heading',
            background=C['subtle'], foreground=C['ink2'], font=(mono, 9, 'bold'),
            bordercolor=C['border'], lightcolor=C['subtle'], darkcolor=C['subtle'],
            relief=tk.FLAT, padding=(px(6), px(6)),
        )

    # ------------------------------------------------------------------
    # UI 조립 (시안 B: Swiss Editorial Grid)
    # ------------------------------------------------------------------

    def create_widgets(self):
        px, fam, mono = self.px, self.font_family, self.mono_family

        # 1. 상단 아키텍처 헤더 + 비주얼 파이프라인
        self.header_frame = tk.Frame(self.root, background=C['surface'])
        self.header_frame.pack(fill=tk.X)
        hdr_inner = tk.Frame(self.header_frame, background=C['surface'])
        hdr_inner.pack(fill=tk.X, padx=px(20), pady=px(12))

        brand_left = tk.Frame(hdr_inner, background=C['surface'])
        brand_left.pack(side=tk.LEFT)

        self.brand_mark = tk.Canvas(
            brand_left, width=px(24), height=px(24),
            background=C['accent'], highlightthickness=0, borderwidth=0
        )
        self.brand_mark.pack(side=tk.LEFT, padx=(0, px(10)))
        self._draw_brand_mark()

        self.lbl_brand = tk.Label(
            brand_left, text="SVN EXTRACTOR", background=C['surface'], foreground=C['ink'],
            font=(fam, 13, 'bold')
        )
        self.lbl_brand.pack(side=tk.LEFT)

        self.lbl_ver = tk.Label(
            brand_left, text=f" {APP_VERSION} ", background=C['subtle'], foreground=C['ink2'],
            font=(mono, 9, 'bold')
        )
        self.lbl_ver.pack(side=tk.LEFT, padx=(px(8), 0))

        # 우측 테마 버튼
        hdr_right = tk.Frame(hdr_inner, background=C['surface'])
        hdr_right.pack(side=tk.RIGHT)
        self.btn_theme = ttk.Button(
            hdr_right, text="◐ INK DARK", style='Small.TButton', command=self.toggle_theme
        )
        self.btn_theme.pack(side=tk.RIGHT)

        # 중앙/우측 시각 파이프라인
        pipe_box = tk.Frame(hdr_inner, background=C['surface'])
        pipe_box.pack(side=tk.RIGHT, padx=(px(12), px(14)))
        self.lbl_pipe_wc = tk.Label(
            pipe_box, text=" WORKING COPY ", background=C['bg'], foreground=C['ink2'],
            font=(mono, 9, 'bold'), highlightthickness=1, highlightbackground=C['border_strong']
        )
        self.lbl_pipe_wc.pack(side=tk.LEFT)
        self.lbl_pipe_arr1 = tk.Label(
            pipe_box, text="  →  ", background=C['surface'], foreground=C['muted'], font=(mono, 9, 'bold')
        )
        self.lbl_pipe_arr1.pack(side=tk.LEFT)
        self.lbl_pipe_stat = tk.Label(
            pipe_box, text="0 COMMITS · 0 FILES", background=C['surface'], foreground=C['ink'],
            font=(mono, 9, 'bold')
        )
        self.lbl_pipe_stat.pack(side=tk.LEFT)
        self.lbl_pipe_arr2 = tk.Label(
            pipe_box, text="  →  ", background=C['surface'], foreground=C['muted'], font=(mono, 9, 'bold')
        )
        self.lbl_pipe_arr2.pack(side=tk.LEFT)
        self.lbl_pipe_out = tk.Label(
            pipe_box, text=" DEPLOY BUNDLE ", background=C['bg'], foreground=C['ink2'],
            font=(mono, 9, 'bold'), highlightthickness=1, highlightbackground=C['border_strong']
        )
        self.lbl_pipe_out.pack(side=tk.LEFT)

        self.sep_header = tk.Frame(self.root, background=C['border'], height=1)
        self.sep_header.pack(fill=tk.X)

        # 2. 상단 3-Cell 스위스 컨텍스트 바 (01 PROJECT / 02 FILTER & BUILD / 03 OUTPUT)
        self.ctx_container = tk.Frame(self.root, background=C['border'])
        self.ctx_container.pack(fill=tk.X)
        self.ctx_container.columnconfigure(0, weight=11, uniform='ctx')
        self.ctx_container.columnconfigure(1, weight=14, uniform='ctx')
        self.ctx_container.columnconfigure(2, weight=10, uniform='ctx')

        # Cell 01: PROJECT
        self.cell_proj = tk.Frame(self.ctx_container, background=C['bg'])
        self.cell_proj.grid(row=0, column=0, sticky=tk.NSEW, padx=(0, 1), pady=(0, 1))
        c1 = tk.Frame(self.cell_proj, background=C['bg'])
        c1.pack(fill=tk.BOTH, expand=True, padx=px(16), pady=px(10))

        c1_top = tk.Frame(c1, background=C['bg'])
        c1_top.pack(fill=tk.X)
        self.lbl_c1 = tk.Label(c1_top, text="01 PROJECT", background=C['bg'], foreground=C['ink2'], font=(mono, 9, 'bold'))
        self.lbl_c1.pack(side=tk.LEFT)
        self.btn_recent_proj = tk.Label(
            c1_top, text="최근 목록 ▾", background=C['bg'], foreground=C['ink2'],
            font=(fam, 9, 'bold'), cursor='hand2'
        )
        self.btn_recent_proj.pack(side=tk.RIGHT)
        self.btn_recent_proj.bind('<Button-1>', lambda e: self._show_recent_menu(e, 'project'))

        c1_mid = tk.Frame(c1, background=C['bg'])
        c1_mid.pack(fill=tk.X, pady=(px(5), 0))
        self.lbl_proj_title = tk.Label(
            c1_mid, text="프로젝트를 선택하세요", background=C['bg'], foreground=C['ink'],
            font=(fam, 11, 'bold'), anchor=tk.W
        )
        self.lbl_proj_title.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(c1_mid, text="변경", style='Small.TButton', command=self.browse_project_path).pack(side=tk.RIGHT, padx=(px(6), 0))

        self.entry_proj = ttk.Entry(c1, textvariable=self.var_project_path, style='Mono.TEntry')
        self.entry_proj.pack(fill=tk.X, pady=(px(4), 0))
        self.entry_proj.bind('<Return>', lambda e: self._on_project_changed())
        self.entry_proj.bind('<FocusOut>', lambda e: self._update_context_labels())

        # Cell 02: FILTER & BUILD
        self.cell_filter = tk.Frame(self.ctx_container, background=C['bg'])
        self.cell_filter.grid(row=0, column=1, sticky=tk.NSEW, padx=(0, 1), pady=(0, 1))
        c2 = tk.Frame(self.cell_filter, background=C['bg'])
        c2.pack(fill=tk.BOTH, expand=True, padx=px(16), pady=px(10))

        c2_top = tk.Frame(c2, background=C['bg'])
        c2_top.pack(fill=tk.X)
        self.lbl_c2 = tk.Label(c2_top, text="02 FILTER & BUILD", background=C['bg'], foreground=C['ink2'], font=(mono, 9, 'bold'))
        self.lbl_c2.pack(side=tk.LEFT)

        preset_bar = tk.Frame(c2_top, background=C['bg'])
        preset_bar.pack(side=tk.RIGHT)
        self._preset_labels = []
        for label, preset_val in (("전체", ""), ("Java", "*.java"), ("웹(!CSS)", "*.jsp; *.js; !*.css")):
            lbl = tk.Label(
                preset_bar, text=label, background=C['surface'], foreground=C['ink'],
                font=(fam, 9, 'bold'), cursor='hand2', padx=px(7), pady=1,
                highlightthickness=1, highlightbackground=C['border_strong']
            )
            lbl.pack(side=tk.LEFT, padx=(px(4), 0))
            lbl.bind('<Button-1>', lambda e, v=preset_val: self._apply_filter_preset(v))
            self._preset_labels.append(lbl)

        c2_mid = tk.Frame(c2, background=C['bg'])
        c2_mid.pack(fill=tk.X, pady=(px(6), 0))
        self.chips_wrap = tk.Frame(c2_mid, background=C['bg'])
        self.chips_wrap.pack(side=tk.LEFT, fill=tk.X, expand=True)

        toggle_box = tk.Frame(c2_mid, background=C['bg'])
        toggle_box.pack(side=tk.RIGHT, padx=(px(10), 0))
        self.lbl_webinf = tk.Label(
            toggle_box, text="WEB-INF", background=C['bg'], foreground=C['ink'], font=(mono, 9, 'bold')
        )
        self.lbl_webinf.pack(side=tk.LEFT, padx=(0, px(7)))
        self.toggle_webinf = TactileToggle(
            toggle_box, variable=self.var_extract_class, command=self._on_option_changed,
            scale=self.scale, font_family=self.font_family
        )
        self.toggle_webinf.pack(side=tk.LEFT)

        c2_bot = tk.Frame(c2, background=C['bg'])
        c2_bot.pack(fill=tk.X, pady=(px(5), 0))
        self.entry_filter_add = ttk.Entry(c2_bot, style='Mono.TEntry', width=14)
        self.entry_filter_add.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.entry_filter_add.bind('<Return>', self._on_filter_add_enter)
        ttk.Button(c2_bot, text="+ 추가", style='Small.TButton', command=self._on_filter_add_enter).pack(
            side=tk.LEFT, padx=(px(5), 0)
        )
        self.lbl_filter_status = tk.Label(
            c2_bot, text="칩 클릭 시 제외(!) 전환", background=C['bg'],
            foreground=C['muted'], font=(fam, 9)
        )
        self.lbl_filter_status.pack(side=tk.RIGHT, padx=(px(8), 0))

        # Cell 03: OUTPUT
        self.cell_out = tk.Frame(self.ctx_container, background=C['bg'])
        self.cell_out.grid(row=0, column=2, sticky=tk.NSEW, pady=(0, 1))
        c3 = tk.Frame(self.cell_out, background=C['bg'])
        c3.pack(fill=tk.BOTH, expand=True, padx=px(16), pady=px(10))

        c3_top = tk.Frame(c3, background=C['bg'])
        c3_top.pack(fill=tk.X)
        self.lbl_c3 = tk.Label(c3_top, text="03 OUTPUT", background=C['bg'], foreground=C['ink2'], font=(mono, 9, 'bold'))
        self.lbl_c3.pack(side=tk.LEFT)
        self.btn_recent_out = tk.Label(
            c3_top, text="최근 목록 ▾", background=C['bg'], foreground=C['ink2'],
            font=(fam, 9, 'bold'), cursor='hand2'
        )
        self.btn_recent_out.pack(side=tk.RIGHT)
        self.btn_recent_out.bind('<Button-1>', lambda e: self._show_recent_menu(e, 'target'))

        c3_mid = tk.Frame(c3, background=C['bg'])
        c3_mid.pack(fill=tk.X, pady=(px(5), 0))
        self.lbl_out_title = tk.Label(
            c3_mid, text="저장 위치 선택", background=C['bg'], foreground=C['ink'],
            font=(fam, 11, 'bold'), anchor=tk.W
        )
        self.lbl_out_title.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(c3_mid, text="변경", style='Small.TButton', command=self.browse_target_path).pack(side=tk.RIGHT, padx=(px(6), 0))

        self.entry_target = ttk.Entry(c3, textvariable=self.var_target_path, style='Mono.TEntry')
        self.entry_target.pack(fill=tk.X, pady=(px(4), 0))
        self.entry_target.bind('<FocusOut>', lambda e: self._update_context_labels())

        # 4. 하단 텔레메트리 & 실행 바 (항상 바닥에 고정되도록 메인 스플릿보다 먼저 side=BOTTOM 배치)
        self.footer = tk.Frame(self.root, background=C['surface'])
        self.footer.pack(side=tk.BOTTOM, fill=tk.X)
        ft_in = tk.Frame(self.footer, background=C['surface'])
        ft_in.pack(fill=tk.X, padx=px(20), pady=px(10))

        self.status_dot = tk.Canvas(
            ft_in, width=px(10), height=px(10), background=C['surface'], highlightthickness=0
        )
        self.status_dot.pack(side=tk.LEFT, padx=(0, px(8)))
        self._draw_status_dot(C['muted'])

        self.lbl_status = tk.Label(
            ft_in, textvariable=self.var_status, background=C['surface'], foreground=C['ink2'],
            font=(fam, 9, 'bold'), anchor=tk.W
        )
        self.lbl_status.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self.btn_run = ttk.Button(ft_in, text="추출 실행", style='Run.TButton', command=self.run_extraction_thread)
        self.btn_run.pack(side=tk.RIGHT)

        self.btn_open = ttk.Button(
            ft_in, text="결과 폴더 열기", style='Outline.TButton', command=self.open_last_folder, state=tk.DISABLED
        )
        self.btn_open.pack(side=tk.RIGHT, padx=(0, px(8)))

        self.btn_open_manifest = ttk.Button(
            ft_in, text="_변경목록", style='Outline.TButton', command=self.open_last_manifest, state=tk.DISABLED
        )
        self.btn_open_manifest.pack(side=tk.RIGHT, padx=(0, px(8)))

        self.progress = ThinProgress(self.root, height=max(3, px(3)))
        self.progress.pack(side=tk.BOTTOM, fill=tk.X)

        # 3. 메인 스플릿 워크스페이스 (좌: COMMIT TIMELINE / 우: DEPLOYMENT SUMMARY)
        self.paned = tk.PanedWindow(
            self.root, orient=tk.HORIZONTAL, sashwidth=1, sashrelief=tk.FLAT,
            background=C['border'], borderwidth=0, opaqueresize=True
        )
        self.paned.pack(fill=tk.BOTH, expand=True)

        # ---- LEFT PANE ----
        self.pane_left = tk.Frame(self.paned, background=C['bg'])
        self.paned.add(self.pane_left, minsize=px(480), stretch='always')

        # Left Toolbar (COMMIT TIMELINE + Date controls)
        lt_bar = tk.Frame(self.pane_left, background=C['bg'])
        lt_bar.pack(fill=tk.X, padx=px(14), pady=(px(10), px(8)))

        self.lbl_left_title = tk.Label(
            lt_bar, text="COMMIT TIMELINE", background=C['bg'], foreground=C['ink'], font=(mono, 9, 'bold')
        )
        self.lbl_left_title.pack(side=tk.LEFT)

        date_right = tk.Frame(lt_bar, background=C['bg'])
        date_right.pack(side=tk.RIGHT)

        self.btn_query = ttk.Button(date_right, text="조회", style='TButton', command=self.query_history)
        self.btn_query.pack(side=tk.RIGHT, padx=(px(5), 0))

        self._seg_buttons = {}
        seg_wrap = tk.Frame(date_right, background=C['bg'])
        seg_wrap.pack(side=tk.RIGHT, padx=(px(6), 0))
        for key, label, days in (('today', '오늘', 0), ('yesterday', '어제', 1), ('7d', '최근 7일', 6)):
            btn = ttk.Button(
                seg_wrap, text=label, style='Seg.TButton',
                command=lambda k=key, d=days: self._quick_date_range(k, d)
            )
            btn.pack(side=tk.LEFT)
            self._seg_buttons[key] = btn

        self.entry_end = ttk.Entry(date_right, textvariable=self.var_end_date, style='Mono.TEntry', width=10)
        self.entry_end.pack(side=tk.RIGHT)
        self.entry_end.bind('<Return>', lambda e: self.query_history())

        self.lbl_tilde = tk.Label(date_right, text="~", background=C['bg'], foreground=C['muted'], font=(mono, 9))
        self.lbl_tilde.pack(side=tk.RIGHT, padx=px(2))

        self.entry_start = ttk.Entry(date_right, textvariable=self.var_start_date, style='Mono.TEntry', width=10)
        self.entry_start.pack(side=tk.RIGHT)
        self.entry_start.bind('<Return>', lambda e: self.query_history())

        self.sep_l1 = tk.Frame(self.pane_left, background=C['border'], height=1)
        self.sep_l1.pack(fill=tk.X)

        # Left Sub-toolbar (우측 카운터/버튼을 먼저 pack해 절대 잘리지 않도록 구성)
        self.sub_bar = tk.Frame(self.pane_left, background=C['subtle'])
        self.sub_bar.pack(fill=tk.X)
        sub_in = tk.Frame(self.sub_bar, background=C['subtle'])
        sub_in.pack(fill=tk.X, padx=px(14), pady=px(7))

        self.lbl_sel_count = tk.Label(
            sub_in, text="0건 중 0건", background=C['subtle'], foreground=C['ink'], font=(mono, 9, 'bold')
        )
        self.lbl_sel_count.pack(side=tk.RIGHT, padx=(px(6), 0))
        ttk.Button(sub_in, text="해제", style='Small.TButton', command=lambda: self._set_all_checked(False)).pack(side=tk.RIGHT, padx=(px(3), 0))
        ttk.Button(sub_in, text="전체", style='Small.TButton', command=lambda: self._set_all_checked(True)).pack(side=tk.RIGHT, padx=(px(8), 0))

        self.lbl_rev_input = tk.Label(
            sub_in, text="리비전", background=C['subtle'], foreground=C['ink'], font=(fam, 9, 'bold')
        )
        self.lbl_rev_input.pack(side=tk.LEFT, padx=(0, px(5)))
        self.entry_revision = ttk.Entry(sub_in, textvariable=self.var_revision, style='Mono.TEntry', width=14)
        self.entry_revision.pack(side=tk.LEFT)
        self.entry_revision.bind('<Return>', lambda e: self.on_run_key())

        self.lbl_search_icon = tk.Label(
            sub_in, text="검색", background=C['subtle'], foreground=C['ink'], font=(fam, 9, 'bold')
        )
        self.lbl_search_icon.pack(side=tk.LEFT, padx=(px(10), px(5)))
        self.entry_search = ttk.Entry(sub_in, textvariable=self.var_search, width=10)
        self.entry_search.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self.sep_l2 = tk.Frame(self.pane_left, background=C['border'], height=1)
        self.sep_l2.pack(fill=tk.X)

        # Inline Selected Commit Detail Strip (하단 고정 먼저 배치)
        self.detail_box = tk.Frame(self.pane_left, background=C['surface'])
        self.detail_box.pack(side=tk.BOTTOM, fill=tk.X)
        d_head = tk.Frame(self.detail_box, background=C['surface'])
        d_head.pack(fill=tk.X, padx=px(14), pady=(px(7), px(3)))
        self.lbl_detail_head = tk.Label(
            d_head, text="선택한 커밋 상세", background=C['surface'], foreground=C['accent'], font=(mono, 9, 'bold')
        )
        self.lbl_detail_head.pack(side=tk.LEFT)
        self.lbl_detail_hint = tk.Label(
            d_head, text="체크 칸 클릭 · Space · 더블클릭", background=C['surface'],
            foreground=C['muted'], font=(fam, 9)
        )
        self.lbl_detail_hint.pack(side=tk.RIGHT)

        d_body = tk.Frame(self.detail_box, background=C['surface'])
        d_body.pack(fill=tk.X, padx=px(14), pady=(0, px(8)))
        d_body.columnconfigure(0, weight=1)
        self.text_detail = tk.Text(
            d_body, height=4, wrap=tk.NONE, state=tk.DISABLED,
            font=(mono, 9), relief=tk.FLAT, borderwidth=0, highlightthickness=0,
            background=C['subtle'], foreground=C['ink'], padx=px(10), pady=px(6)
        )
        self.text_detail.grid(row=0, column=0, sticky=tk.EW)
        d_scroll = ttk.Scrollbar(d_body, command=self.text_detail.yview)
        d_scroll.grid(row=0, column=1, sticky=tk.NS)
        self.text_detail['yscrollcommand'] = d_scroll.set

        self.sep_l3 = tk.Frame(self.pane_left, background=C['border_strong'], height=1)
        self.sep_l3.pack(side=tk.BOTTOM, fill=tk.X)

        # Commit Treeview
        tree_wrap = tk.Frame(self.pane_left, background=C['bg'])
        tree_wrap.pack(fill=tk.BOTH, expand=True)
        tree_wrap.columnconfigure(0, weight=1)
        tree_wrap.rowconfigure(0, weight=1)

        cols = (
            ('check', '', 34, tk.CENTER),
            ('rev', 'REV', 68, tk.W),
            ('author', 'AUTHOR', 88, tk.W),
            ('time', 'TIME', 88, tk.CENTER),
            ('msg', 'MESSAGE', 260, tk.W),
            ('files', 'FILES', 44, tk.E),
        )
        self.tree_commits = ttk.Treeview(
            tree_wrap, columns=[c[0] for c in cols], show='headings',
            selectmode='browse', style='Swiss.Treeview'
        )
        for key, heading, width, anchor in cols:
            self.tree_commits.heading(key, text=heading, anchor=anchor)
            self.tree_commits.column(key, width=px(width), anchor=anchor, stretch=(key == 'msg'))
        self.tree_commits.grid(row=0, column=0, sticky=tk.NSEW)
        c_scroll = ttk.Scrollbar(tree_wrap, command=self.tree_commits.yview)
        c_scroll.grid(row=0, column=1, sticky=tk.NS)
        self.tree_commits['yscrollcommand'] = c_scroll.set

        self.tree_commits.bind('<Button-1>', self._on_commit_click)
        self.tree_commits.bind('<Double-1>', self._on_commit_double_click)
        self.tree_commits.bind('<space>', lambda e: self._toggle_commit(self.tree_commits.focus()))
        self.tree_commits.bind('<<TreeviewSelect>>', lambda e: self._show_commit_detail())

        self.lbl_commit_empty = tk.Label(
            tree_wrap, text="프로젝트 경로를 지정하고 '조회'를 누르거나, 상단 리비전 칸에 직접 입력하세요.\n예) 27376 · 27376:27387 · 27376,27387",
            background=C['bg'], foreground=C['muted'], font=(fam, 9), justify=tk.CENTER
        )

        # ---- RIGHT PANE ----
        self.pane_right = tk.Frame(self.paned, background=C['bg'])
        self.paned.add(self.pane_right, minsize=px(400), stretch='always')

        rt_bar = tk.Frame(self.pane_right, background=C['bg'])
        rt_bar.pack(fill=tk.X, padx=px(16), pady=(px(10), px(8)))
        self.lbl_right_title = tk.Label(
            rt_bar, text="DEPLOYMENT SUMMARY", background=C['bg'], foreground=C['ink'], font=(mono, 9, 'bold')
        )
        self.lbl_right_title.pack(side=tk.LEFT)
        self.lbl_mode_badge = tk.Label(
            rt_bar, text="PRE-FLIGHT READY", background=C['subtle'], foreground=C['ink2'],
            font=(mono, 9, 'bold'), padx=px(7), pady=px(1)
        )
        self.lbl_mode_badge.pack(side=tk.RIGHT)

        self.sep_r1 = tk.Frame(self.pane_right, background=C['border'], height=1)
        self.sep_r1.pack(fill=tk.X)

        # Completion / Warning Inline Banner (숨겨져 있다가 완료 시 슬라이드 표시 — 모달 대체)
        self.banner_frame = tk.Frame(self.pane_right, background=C['ok_soft'])
        self.banner_inner = tk.Frame(self.banner_frame, background=C['ok_soft'])
        self.banner_inner.pack(fill=tk.X, padx=px(16), pady=px(8))
        self.lbl_banner = tk.Label(
            self.banner_inner, text="", background=C['ok_soft'], foreground=C['ok'],
            font=(fam, 9, 'bold'), anchor=tk.W, justify=tk.LEFT
        )
        self.lbl_banner.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.btn_banner_close = tk.Label(
            self.banner_inner, text="×", background=C['ok_soft'], foreground=C['ink2'],
            font=(fam, 11, 'bold'), cursor='hand2', padx=px(4)
        )
        self.btn_banner_close.pack(side=tk.RIGHT)
        self.btn_banner_close.bind('<Button-1>', lambda e: self.banner_frame.pack_forget())

        # Sculptural 2x2 Swiss KPI Grid
        self.kpi_container = tk.Frame(self.pane_right, background=C['border'])
        self.kpi_container.pack(fill=tk.X)
        self.kpi_container.columnconfigure(0, weight=1, uniform='kpi')
        self.kpi_container.columnconfigure(1, weight=1, uniform='kpi')

        self._kpi_tiles = {}
        kpi_defs = [
            ('all', 0, 0, "총 추출", "ALL"),
            ('ok', 0, 1, "원본 파일", "SRC"),
            ('webinf', 1, 0, "WEB-INF 결과물", ".CLASS · RES"),
            ('warn', 1, 1, "확인 필요", "CHECK"),
        ]
        for key, r, col, label, hint in kpi_defs:
            tile = tk.Frame(self.kpi_container, background=C['surface'], cursor='hand2')
            tile.grid(
                row=r, column=col, sticky=tk.NSEW,
                padx=(0, 1 if col == 0 else 0), pady=(0, 1)
            )
            inner = tk.Frame(tile, background=C['surface'])
            inner.pack(fill=tk.BOTH, expand=True, padx=px(16), pady=(px(9), px(7)))
            num_lbl = tk.Label(
                inner, text="00", background=C['surface'], foreground=C['ink'],
                font=(mono, 22, 'bold'), anchor=tk.W
            )
            num_lbl.pack(fill=tk.X)
            sub_row = tk.Frame(inner, background=C['surface'])
            sub_row.pack(fill=tk.X, pady=(px(2), 0))
            txt_lbl = tk.Label(
                sub_row, text=label, background=C['surface'], foreground=C['ink2'], font=(fam, 9, 'bold')
            )
            txt_lbl.pack(side=tk.LEFT)
            hint_lbl = tk.Label(
                sub_row, text=hint, background=C['surface'], foreground=C['muted'], font=(mono, 9, 'bold')
            )
            hint_lbl.pack(side=tk.RIGHT)
            bar = tk.Frame(tile, background=C['surface'], height=3)
            bar.pack(fill=tk.X, side=tk.BOTTOM)

            self._kpi_tiles[key] = (tile, inner, num_lbl, sub_row, txt_lbl, hint_lbl, bar)
            for w in (tile, inner, num_lbl, sub_row, txt_lbl, hint_lbl):
                w.bind('<Button-1>', lambda e, k=key: self._set_audit_filter(k))

        # Audit Filter Tabs
        self.audit_tab_bar = tk.Frame(self.pane_right, background=C['bg'])
        self.audit_tab_bar.pack(fill=tk.X, padx=px(12), pady=px(6))
        self._audit_tab_btns = {}
        for key, text in (
            ('all', '전체 0'), ('warn', '확인 0'), ('ok', '원본 0'),
            ('webinf', 'WEB-INF 0'), ('deleted', '삭제 0'), ('filtered', '제외 0'),
        ):
            btn = ttk.Button(
                self.audit_tab_bar, text=text, style='Tab.TButton',
                command=lambda k=key: self._set_audit_filter(k)
            )
            btn.pack(side=tk.LEFT, padx=(0, px(2)))
            self._audit_tab_btns[key] = btn

        self.sep_r2 = tk.Frame(self.pane_right, background=C['border'], height=1)
        self.sep_r2.pack(fill=tk.X)

        # Collapsible Log & Manifest Drawer (하단 고정 먼저 배치)
        self.drawer_body = tk.Frame(self.pane_right, background=C['console'])
        self.drawer_body.columnconfigure(0, weight=1)
        self.drawer_body.rowconfigure(0, weight=1)
        self.text_log = tk.Text(
            self.drawer_body, height=8, wrap=tk.WORD, state=tk.DISABLED,
            font=(mono, 9), relief=tk.FLAT, borderwidth=0, highlightthickness=0,
            background=C['console'], foreground=C['console_text'], insertbackground=C['console_text'],
            selectbackground=C['console_select'], selectforeground='#FFFFFF',
            padx=px(12), pady=px(8), spacing1=px(2), spacing3=px(2),
        )
        self.text_log.grid(row=0, column=0, sticky=tk.NSEW)
        l_scroll = ttk.Scrollbar(self.drawer_body, command=self.text_log.yview, style='Dark.Vertical.TScrollbar')
        l_scroll.grid(row=0, column=1, sticky=tk.NS)
        self.text_log['yscrollcommand'] = l_scroll.set
        for tag, color in LOG_TAG_COLORS.items():
            self.text_log.tag_configure(tag, foreground=color)
        self.text_log.tag_configure('done', font=(mono, 8, 'bold'))
        self.text_log.bind('<1>', lambda e: self.text_log.focus_set(), add='+')
        self.text_log.bind('<Control-a>', self._select_all_log)
        self.text_log.bind('<Control-A>', self._select_all_log)

        self.drawer_header = tk.Frame(self.pane_right, background=C['surface'], cursor='hand2')
        self.drawer_header.pack(side=tk.BOTTOM, fill=tk.X)
        dh_in = tk.Frame(self.drawer_header, background=C['surface'])
        dh_in.pack(fill=tk.X, padx=px(14), pady=px(6))
        self.lbl_drawer_title = tk.Label(
            dh_in, text="▸ 진행 로그 (0줄)", background=C['surface'], foreground=C['ink'],
            font=(fam, 9, 'bold'), cursor='hand2'
        )
        self.lbl_drawer_title.pack(side=tk.LEFT)
        self.lbl_drawer_title.bind('<Button-1>', lambda e: self._toggle_drawer())
        self.drawer_header.bind('<Button-1>', lambda e: self._toggle_drawer())

        self.btn_dtab_manifest = ttk.Button(
            dh_in, text="_변경목록.txt", style='Small.TButton', command=lambda: self._open_drawer_tab('manifest')
        )
        self.btn_dtab_manifest.pack(side=tk.RIGHT, padx=(px(4), 0))
        self.btn_dtab_log = ttk.Button(
            dh_in, text="로그", style='Small.TButton', command=lambda: self._open_drawer_tab('log')
        )
        self.btn_dtab_log.pack(side=tk.RIGHT, padx=(px(4), 0))
        self.btn_copy_log = ttk.Button(
            dh_in, text="복사", style='Small.TButton', command=self._copy_drawer_text
        )
        self.btn_copy_log.pack(side=tk.RIGHT)

        self.sep_r3 = tk.Frame(self.pane_right, background=C['border'], height=1)
        self.sep_r3.pack(side=tk.BOTTOM, fill=tk.X)

        # Selected Audit Path Bar (하단 고정)
        self.audit_inspect_bar = tk.Frame(self.pane_right, background=C['subtle'])
        self.audit_inspect_bar.pack(side=tk.BOTTOM, fill=tk.X)
        ai_in = tk.Frame(self.audit_inspect_bar, background=C['subtle'])
        ai_in.pack(fill=tk.X, padx=px(14), pady=px(5))
        self.lbl_audit_path = tk.Label(
            ai_in, text="항목 선택 시 전체 경로 표시 (더블클릭/Ctrl+C 복사)",
            background=C['subtle'], foreground=C['ink2'], font=(mono, 9), anchor=tk.W
        )
        self.lbl_audit_path.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.btn_copy_path = ttk.Button(
            ai_in, text="경로 복사", style='Small.TButton', command=self._copy_selected_audit_path
        )
        self.btn_copy_path.pack(side=tk.RIGHT, padx=(px(6), 0))

        # Structured Audit File Treeview (남은 중앙 공간 전체 차지)
        self.audit_wrap = tk.Frame(self.pane_right, background=C['surface'])
        self.audit_wrap.pack(fill=tk.BOTH, expand=True)
        self.audit_wrap.columnconfigure(0, weight=1)
        self.audit_wrap.rowconfigure(0, weight=1)

        a_cols = (
            ('status', '상태', 84, tk.CENTER),
            ('name', '파일', 155, tk.W),
            ('reason', '상세 / 사유', 210, tk.W),
        )
        self.tree_audit = ttk.Treeview(
            self.audit_wrap, columns=[c[0] for c in a_cols], show='headings',
            selectmode='browse', style='Audit.Treeview'
        )
        for key, heading, width, anchor in a_cols:
            self.tree_audit.heading(key, text=heading, anchor=anchor)
            self.tree_audit.column(key, width=px(width), anchor=anchor, stretch=(key == 'reason'))
        self.tree_audit.grid(row=0, column=0, sticky=tk.NSEW)
        a_scroll = ttk.Scrollbar(self.audit_wrap, command=self.tree_audit.yview)
        a_scroll.grid(row=0, column=1, sticky=tk.NS)
        self.tree_audit['yscrollcommand'] = a_scroll.set

        self.tree_audit.bind('<<TreeviewSelect>>', lambda e: self._on_audit_select())
        self.tree_audit.bind('<Double-1>', lambda e: self._copy_selected_audit_path())
        self.tree_audit.bind('<Control-c>', lambda e: self._copy_selected_audit_path())
        self.tree_audit.bind('<Button-3>', self._show_audit_context_menu)

        # Floating Toast Notification
        self.lbl_toast = tk.Label(
            self.root, text="", background=C['ink'], foreground=C['surface'],
            font=(fam, 9, 'bold'), padx=px(14), pady=px(7)
        )

        # 태그 색상 설정 및 추적 바인딩
        self._configure_tree_tags()
        self.var_filter.trace_add('write', lambda *_: self._on_filter_var_changed())
        self.var_revision.trace_add('write', lambda *_: self._on_revision_var_changed())
        self.var_search.trace_add('write', lambda *_: self._render_commit_tree())

    def _draw_brand_mark(self):
        s = self.px(24)
        self.brand_mark.delete('all')
        self.brand_mark.configure(background=C['accent'])
        self.brand_mark.create_rectangle(int(s * 0.24), int(s * 0.20), int(s * 0.36), int(s * 0.80), fill='#FFFFFF', outline='')
        self.brand_mark.create_rectangle(int(s * 0.34), int(s * 0.45), int(s * 0.72), int(s * 0.56), fill='#FFFFFF', outline='')
        self.brand_mark.create_rectangle(int(s * 0.64), int(s * 0.24), int(s * 0.76), int(s * 0.76), fill='#FFFFFF', outline='')
        self.brand_mark.create_rectangle(int(s * 0.34), int(s * 0.66), int(s * 0.76), int(s * 0.76), fill='#FFFFFF', outline='')

    def _draw_status_dot(self, color):
        s = self.px(11)
        self.status_dot.configure(width=s, height=s, background=C['surface'])
        self.status_dot.delete('all')
        self._status_dot_img = render_circle_image(s, C['surface'], color)
        self.status_dot.create_image(0, 0, anchor='nw', image=self._status_dot_img)

    def _configure_tree_tags(self):
        self.tree_commits.tag_configure('odd', background=C['subtle'])
        self.tree_commits.tag_configure('checked', foreground=C['accent'], background=C['surface'])
        self.tree_audit.tag_configure('missing', foreground=C['error'], background=C['error_soft'])
        self.tree_audit.tag_configure('warn', foreground=C['accent'], background=C['accent_soft'])
        self.tree_audit.tag_configure('ok', foreground=C['ink'], background=C['surface'])
        self.tree_audit.tag_configure('webinf', foreground=C['info'], background=C['info_soft'])
        self.tree_audit.tag_configure('deleted', foreground=C['deleted'], background=C['deleted_soft'])
        self.tree_audit.tag_configure('filtered', foreground=C['muted'], background=C['subtle'])
        self.text_detail.tag_configure('M', foreground=C['info'])
        self.text_detail.tag_configure('A', foreground=C['ok'])
        self.text_detail.tag_configure('D', foreground=C['error'])
        self.text_detail.tag_configure('msg', foreground=C['ink'])

    def _bind_shortcuts(self):
        self.root.bind('<F5>', lambda e: self.query_history())
        self.root.bind('<Control-r>', lambda e: self.query_history())
        self.root.bind('<Control-R>', lambda e: self.query_history())
        self.root.bind('<Control-f>', lambda e: (self.entry_search.focus_set(), self.entry_search.select_range(0, tk.END)))
        self.root.bind('<Control-F>', lambda e: (self.entry_search.focus_set(), self.entry_search.select_range(0, tk.END)))
        self.root.bind('<Control-l>', lambda e: self._toggle_drawer())
        self.root.bind('<Control-L>', lambda e: self._toggle_drawer())
        self.root.bind('<Control-Return>', lambda e: self.on_run_key())
        self.root.bind('<Escape>', self._on_escape)

    def _on_escape(self, _event=None):
        if self.var_search.get():
            self.var_search.set('')

    # ------------------------------------------------------------------
    # 테마 실시간 전환 (PAPER LIGHT ↔ INK DARK)
    # ------------------------------------------------------------------

    def toggle_theme(self):
        next_theme = 'dark' if self._theme_name == 'light' else 'light'
        self._set_palette(next_theme)
        self.setup_style()
        self._recolor_widgets()
        set_titlebar_theme(self.root, dark=C['dark_titlebar'])
        self.save_config()
        self.show_toast("잉크 다크 테마 적용" if next_theme == 'dark' else "스위스 페이퍼 라이트 테마 적용")

    def _recolor_widgets(self):
        self.btn_theme.configure(text="☀ PAPER LIGHT" if self._theme_name == 'dark' else "◐ INK DARK")
        self._draw_brand_mark()
        self.progress.refresh_theme()
        self.toggle_webinf.refresh_theme(C['bg'])

        # 배경 일괄 갱신
        surface_frames = (
            self.header_frame, self.detail_box, self.drawer_header, self.footer,
        )
        bg_frames = (
            self.cell_proj, self.cell_filter, self.cell_out,
            self.pane_left, self.pane_right, self.audit_tab_bar,
        )
        border_frames = (
            self.sep_header, self.ctx_container, self.paned,
            self.sep_l1, self.sep_l2, self.sep_l3,
            self.sep_r1, self.sep_r2, self.sep_r3, self.kpi_container,
        )
        for f in border_frames:
            f.configure(background=C['border'])
        self.sep_l3.configure(background=C['border_strong'])

        def paint_tree(widget, bg):
            if isinstance(widget, tk.Frame):
                widget.configure(background=bg)
            elif isinstance(widget, tk.Label):
                widget.configure(background=bg)
            for child in widget.winfo_children():
                if child in border_frames or child in (
                    self.drawer_body, self.audit_inspect_bar, self.banner_frame,
                    self.sub_bar, self.audit_wrap,
                ):
                    continue
                if isinstance(child, (tk.Frame, tk.Label)):
                    paint_tree(child, bg)

        for f in surface_frames:
            paint_tree(f, C['surface'])
        for f in bg_frames:
            paint_tree(f, C['bg'])
        paint_tree(self.audit_inspect_bar, C['subtle'])
        paint_tree(self.sub_bar, C['subtle'])
        self.audit_wrap.configure(background=C['surface'])

        # 텍스트/전경색 정밀 재적용
        self.lbl_brand.configure(foreground=C['ink'])
        self.lbl_ver.configure(background=C['subtle'], foreground=C['muted'])
        self.lbl_pipe_wc.configure(background=C['bg'], foreground=C['ink2'], highlightbackground=C['border'])
        self.lbl_pipe_out.configure(background=C['bg'], foreground=C['ink2'], highlightbackground=C['border'])
        self.lbl_pipe_arr1.configure(foreground=C['muted'])
        self.lbl_pipe_arr2.configure(foreground=C['muted'])
        self.lbl_pipe_stat.configure(foreground=C['ink'])
        for lbl in (self.lbl_tilde, self.lbl_filter_status, self.lbl_detail_hint):
            lbl.configure(foreground=C['muted'])
        for lbl in (self.lbl_c1, self.lbl_c2, self.lbl_c3):
            lbl.configure(foreground=C['ink2'])
        for lbl in (self.lbl_proj_title, self.lbl_out_title, self.lbl_left_title, self.lbl_right_title, self.lbl_drawer_title, self.lbl_webinf):
            lbl.configure(foreground=C['ink'])
        for lbl in (self.btn_recent_proj, self.btn_recent_out, self.lbl_status, self.lbl_audit_path):
            lbl.configure(foreground=C['ink2'])
        for lbl in self._preset_labels:
            lbl.configure(background=C['surface'], foreground=C['ink'], highlightbackground=C['border_strong'])
        self.lbl_rev_input.configure(background=C['subtle'], foreground=C['ink2'])
        self.lbl_search_icon.configure(background=C['subtle'], foreground=C['ink2'])
        self.lbl_sel_count.configure(background=C['subtle'], foreground=C['ink2'])
        self.lbl_rev_input.master.configure(background=C['subtle'])
        self.lbl_rev_input.master.master.configure(background=C['subtle'])
        self.lbl_commit_empty.configure(background=C['bg'], foreground=C['muted'])
        self.lbl_detail_head.configure(foreground=C['accent'])
        self.lbl_mode_badge.configure(background=C['subtle'], foreground=C['muted'])
        self.text_detail.configure(background=C['subtle'], foreground=C['ink2'])
        self.drawer_body.configure(background=C['console'])
        self.text_log.configure(background=C['console'], foreground=C['console_text'], selectbackground=C['console_select'])
        self.lbl_toast.configure(background=C['ink'], foreground=C['surface'])

        for key, (tile, inner, num_lbl, sub_row, txt_lbl, hint_lbl, bar) in self._kpi_tiles.items():
            for w in (tile, inner, num_lbl, sub_row, txt_lbl, hint_lbl):
                w.configure(background=C['surface'])
            txt_lbl.configure(foreground=C['ink2'])
            hint_lbl.configure(foreground=C['muted'])

        self._configure_tree_tags()
        self._render_filter_chips()
        self._refresh_right_panel()

    # ------------------------------------------------------------------
    # 설정 로드 / 저장 / 최근 경로
    # ------------------------------------------------------------------

    def _load_config_into_state(self):
        today = datetime.date.today()
        self._loaded_cfg = {}
        try:
            config_path = get_config_path()
            if os.path.exists(config_path):
                with open(config_path, 'r', encoding='utf-8') as f:
                    self._loaded_cfg = json.load(f) or {}
        except Exception:
            self._loaded_cfg = {}

        self._theme_name = self._loaded_cfg.get('theme', 'light')
        self._recent_projects = [p for p in self._loaded_cfg.get('recent_projects', []) if isinstance(p, str)][:8]
        self._recent_targets = [p for p in self._loaded_cfg.get('recent_targets', []) if isinstance(p, str)][:8]
        self._date_preset = 'today'

        start, end = compute_quick_date_range('today', today)
        self.var_start_date.set(start.isoformat())
        self.var_end_date.set(end.isoformat())

    def _apply_loaded_values(self):
        cfg = self._loaded_cfg
        self.var_project_path.set(cfg.get('project_path', ''))
        self.var_target_path.set(cfg.get('target_path', ''))
        self.var_extract_class.set(cfg.get('extract_class', True))
        self.var_filter.set(cfg.get('file_filter', ''))
        self.btn_theme.configure(text="☀ PAPER LIGHT" if self._theme_name == 'dark' else "◐ INK DARK")
        self._update_date_seg_styles()
        self._update_context_labels()
        self._render_filter_chips()
        self._render_commit_tree()
        self._refresh_right_panel()

    def load_config(self):
        """기존 호환용 메서드"""
        self._load_config_into_state()
        self._apply_loaded_values()

    def save_config(self):
        try:
            proj = self.var_project_path.get().strip()
            tgt = self.var_target_path.get().strip()
            if proj:
                self._recent_projects = [proj] + [p for p in self._recent_projects if p != proj]
                self._recent_projects = self._recent_projects[:8]
            if tgt:
                self._recent_targets = [tgt] + [p for p in self._recent_targets if p != tgt]
                self._recent_targets = self._recent_targets[:8]
            config = {
                'project_path': proj,
                'target_path': tgt,
                'extract_class': bool(self.var_extract_class.get()),
                'file_filter': self.var_filter.get().strip(),
                'theme': self._theme_name,
                'date_preset': self._date_preset,
                'recent_projects': self._recent_projects,
                'recent_targets': self._recent_targets,
            }
            with open(get_config_path(), 'w', encoding='utf-8') as f:
                json.dump(config, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _show_recent_menu(self, event, kind):
        items = self._recent_projects if kind == 'project' else self._recent_targets
        menu = tk.Menu(self.root, tearoff=0, background=C['surface'], foreground=C['ink'],
                       activebackground=C['accent'], activeforeground='#FFFFFF')
        if not items:
            menu.add_command(label="(최근 기록 없음)", state=tk.DISABLED)
        else:
            for path in items:
                menu.add_command(
                    label=f"{os.path.basename(os.path.normpath(path)) or path}   —   {path}",
                    command=lambda p=path: self._select_recent(kind, p),
                )
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _select_recent(self, kind, path):
        if kind == 'project':
            self.var_project_path.set(path)
            self._on_project_changed()
        else:
            self.var_target_path.set(path)
            self._update_context_labels()
            self.save_config()

    def _update_context_labels(self):
        proj = self.var_project_path.get().strip()
        tgt = self.var_target_path.get().strip()
        self.lbl_proj_title.configure(
            text=os.path.basename(os.path.normpath(proj)) if proj else "프로젝트를 선택하세요",
            foreground=C['ink'] if proj else C['muted'],
        )
        self.lbl_out_title.configure(
            text=os.path.basename(os.path.normpath(tgt)) if tgt else "저장 위치 선택",
            foreground=C['ink'] if tgt else C['muted'],
        )

    def _browse_dir(self, var, title):
        current = var.get().strip()
        path = filedialog.askdirectory(title=title, initialdir=current if os.path.isdir(current) else None)
        if path:
            var.set(path)
            return True
        return False

    def browse_project_path(self):
        if self._browse_dir(self.var_project_path, "프로젝트 경로 (SVN Working Copy) 선택"):
            self._on_project_changed()

    def browse_target_path(self):
        if self._browse_dir(self.var_target_path, "저장 위치 선택"):
            self._update_context_labels()
            self.save_config()

    def _on_project_changed(self):
        self._cached_web_inf = None
        self._cached_web_inf_proj = None
        self._wc_rel_prefix = ''
        self._update_context_labels()
        self.save_config()
        proj = self.var_project_path.get().strip()
        if proj and os.path.isdir(proj):
            self.query_history()

    # ------------------------------------------------------------------
    # 스마트 파일 필터 칩
    # ------------------------------------------------------------------

    def _render_filter_chips(self):
        for child in self.chips_wrap.winfo_children():
            child.destroy()

        tokens = filter_tokens_from_text(self.var_filter.get())
        if not tokens:
            lbl = tk.Label(
                self.chips_wrap, text="전체 파일 대상 (필터 없음)",
                background=C['bg'], foreground=C['muted'], font=(self.font_family, 9)
            )
            lbl.pack(side=tk.LEFT)
            self.lbl_filter_status.configure(text="Enter로 칩 추가 · 클릭 시 !제외 전환", foreground=C['muted'])
            return

        for idx, tok in enumerate(tokens[:6]):
            excl = tok.startswith('!')
            bg = C['accent_soft'] if excl else C['surface']
            fg = C['accent'] if excl else C['ink']
            bd = C['accent_border'] if excl else C['border_strong']
            chip = tk.Frame(self.chips_wrap, background=bg, highlightthickness=1, highlightbackground=bd)
            chip.pack(side=tk.LEFT, padx=(0, self.px(5)))
            lbl = tk.Label(
                chip, text=tok, background=bg, foreground=fg,
                font=(self.mono_family, 9, 'bold'), padx=self.px(6), pady=2, cursor='hand2'
            )
            lbl.pack(side=tk.LEFT)
            lbl.bind('<Button-1>', lambda e, i=idx: self._toggle_filter_chip(i))
            x_lbl = tk.Label(
                chip, text="×", background=bg, foreground=fg,
                font=(self.mono_family, 9, 'bold'), padx=self.px(4), pady=2, cursor='hand2'
            )
            x_lbl.pack(side=tk.LEFT)
            x_lbl.bind('<Button-1>', lambda e, i=idx: self._remove_filter_chip(i))

        if len(tokens) > 6:
            tk.Label(
                self.chips_wrap, text=f"+{len(tokens) - 6}", background=C['bg'],
                foreground=C['muted'], font=(self.mono_family, 8, 'bold')
            ).pack(side=tk.LEFT)

        ff = parse_file_filter(self.var_filter.get())
        self.lbl_filter_status.configure(text="적용: " + describe_filter(ff), foreground=C['accent'])

    def _on_filter_add_enter(self, _event=None):
        raw = self.entry_filter_add.get().strip()
        if not raw:
            return
        cur = filter_tokens_from_text(self.var_filter.get())
        for tok in filter_tokens_from_text(raw):
            if tok not in cur:
                cur.append(tok)
        self.entry_filter_add.delete(0, tk.END)
        self.var_filter.set(filter_text_from_tokens(cur))
        self.save_config()

    def _toggle_filter_chip(self, idx):
        tokens = filter_tokens_from_text(self.var_filter.get())
        if 0 <= idx < len(tokens):
            tok = tokens[idx]
            tokens[idx] = tok[1:] if tok.startswith('!') else '!' + tok
            self.var_filter.set(filter_text_from_tokens(tokens))
            self.save_config()

    def _remove_filter_chip(self, idx):
        tokens = filter_tokens_from_text(self.var_filter.get())
        if 0 <= idx < len(tokens):
            tokens.pop(idx)
            self.var_filter.set(filter_text_from_tokens(tokens))
            self.save_config()

    def _apply_filter_preset(self, val):
        self.var_filter.set(val)
        self.save_config()

    def _on_filter_var_changed(self):
        if self._syncing_filter_var:
            return
        self._render_filter_chips()
        self._last_result = None
        self._refresh_right_panel()

    def _on_option_changed(self):
        self._last_result = None
        self.save_config()
        self._refresh_right_panel()

    # ------------------------------------------------------------------
    # 통합 커밋 히스토리 조회 & 선택 (모달 없음)
    # ------------------------------------------------------------------

    def _quick_date_range(self, key, days_back):
        self._date_preset = key
        start, end = compute_quick_date_range(key)
        self.var_start_date.set(start.isoformat())
        self.var_end_date.set(end.isoformat())
        self._update_date_seg_styles()
        self.save_config()
        self.query_history()

    def _update_date_seg_styles(self):
        for key, btn in self._seg_buttons.items():
            btn.configure(style='SegActive.TButton' if key == self._date_preset else 'Seg.TButton')

    def query_history(self):
        project_path = self.var_project_path.get().strip()
        if not project_path or not os.path.isdir(project_path):
            self.show_toast("프로젝트 경로를 먼저 지정해 주세요.")
            return
        start = parse_date(self.var_start_date.get())
        end = parse_date(self.var_end_date.get())
        if start is None or end is None:
            self.show_toast("날짜 형식은 YYYY-MM-DD 입니다.")
            return
        if start > end:
            self.show_toast("시작 날짜가 끝 날짜보다 늦습니다.")
            return

        self._query_seq += 1
        seq = self._query_seq
        self.btn_query.configure(state=tk.DISABLED, text="조회 중")
        self.var_status.set("SVN 커밋 히스토리 조회 중...")
        self._draw_status_dot(C['accent'])

        svn_exe = resolve_svn_exe()
        rev_range = f"{{{start - datetime.timedelta(days=1)}}}:{{{end + datetime.timedelta(days=2)}}}"

        def work():
            try:
                rc_info, out_info, _ = run_svn(svn_exe, ['info', '--xml'], project_path)
                rel_prefix = parse_svn_info_rel_url(out_info) if rc_info == 0 else ''
                rc, stdout, stderr = run_svn(svn_exe, ['log', '--xml', '-v', '-r', rev_range], project_path)
                if rc != 0:
                    err_line = (stderr.strip().splitlines() or ["svn log 조회 실패"])[0]
                    outcome = (None, rel_prefix, err_line)
                else:
                    outcome = (parse_svn_log(stdout, start, end), rel_prefix, None)
            except Exception as exc:
                outcome = (None, '', f"조회 실패: {exc}")
            self._ui(lambda: self._on_history_loaded(seq, project_path, *outcome))

        threading.Thread(target=work, daemon=True).start()

    def _on_history_loaded(self, seq, project_path, commits, rel_prefix, error):
        if seq != self._query_seq:
            return
        self.btn_query.configure(state=tk.NORMAL, text="조회")
        if rel_prefix:
            self._wc_rel_prefix = rel_prefix
        if error:
            self._commits = []
            self._checked.clear()
            self._render_commit_tree(empty_msg=f"조회 실패: {error}")
            self.var_status.set(error)
            self._draw_status_dot(C['error'])
            return

        self._commits = commits or []
        valid_revs = {c['revision'] for c in self._commits}
        self._checked &= valid_revs
        if self._cached_web_inf_proj != project_path:
            self._cached_web_inf = find_web_inf_classes_all(project_path)
            self._cached_web_inf_proj = project_path

        self._render_commit_tree()
        if self._commits:
            first_iid = str(self._commits[0]['revision'])
            if self.tree_commits.exists(first_iid):
                self.tree_commits.selection_set(first_iid)
                self.tree_commits.focus(first_iid)
                self._show_commit_detail()
            self.var_status.set(f"히스토리 {len(self._commits)}건 조회 완료 — 체크할 커밋을 선택하세요")
            self._draw_status_dot(C['ok'])
        else:
            self.var_status.set("선택한 기간에 커밋이 없습니다")
            self._draw_status_dot(C['muted'])
        self._refresh_right_panel()

    def _filtered_commits(self):
        q = self.var_search.get().strip().lower()
        res = []
        for c in self._commits:
            if q:
                hay = f"r{c['revision']} {c['author']} {c['message']} " + " ".join(p for _, p in c['paths'])
                if q not in hay.lower():
                    continue
            res.append(c)
        return res

    def _render_commit_tree(self, empty_msg=None):
        self.tree_commits.delete(*self.tree_commits.get_children())
        visible = self._filtered_commits()

        if not visible:
            msg = empty_msg or (
                "검색 조건에 맞는 커밋이 없습니다." if self._commits else
                "프로젝트 경로를 지정하고 '조회'를 누르거나, 상단 리비전 칸에 직접 입력하세요.\n예) 27376 · 27376:27387 · 27376,27387"
            )
            self.lbl_commit_empty.configure(text=msg)
            self.lbl_commit_empty.place(relx=0.5, rely=0.5, anchor=tk.CENTER)
        else:
            self.lbl_commit_empty.place_forget()

        for idx, c in enumerate(visible):
            rev = c['revision']
            on = rev in self._checked
            first_line = c['message'].strip().splitlines()[0] if c['message'].strip() else '(메시지 없음)'
            tags = ('checked',) if on else (('odd',) if idx % 2 else ())
            self.tree_commits.insert(
                '', tk.END, iid=str(rev), tags=tags,
                values=(
                    self.CHECKED if on else self.UNCHECKED,
                    f"r{rev}",
                    c['author'],
                    c['time'].strftime('%m-%d %H:%M'),
                    first_line,
                    len(c['paths']),
                )
            )

        self.lbl_sel_count.configure(text=f"{len(visible)}건 중 {len(self._checked)}건")

    def _on_commit_click(self, event):
        if (
            self.tree_commits.identify_region(event.x, event.y) == 'cell'
            and self.tree_commits.identify_column(event.x) == '#1'
        ):
            self._toggle_commit(self.tree_commits.identify_row(event.y))

    def _on_commit_double_click(self, event):
        if (
            self.tree_commits.identify_region(event.x, event.y) == 'cell'
            and self.tree_commits.identify_column(event.x) != '#1'
        ):
            self._toggle_commit(self.tree_commits.identify_row(event.y))

    def _toggle_commit(self, iid):
        if not iid or not iid.isdigit():
            return
        rev = int(iid)
        if rev in self._checked:
            self._checked.discard(rev)
        else:
            self._checked.add(rev)
        self._sync_checked_to_revision_var()
        # 스크롤 위치를 유지하기 위해 해당 행만 제자리에서 갱신한다
        if self.tree_commits.exists(iid):
            on = rev in self._checked
            self.tree_commits.set(iid, 'check', self.CHECKED if on else self.UNCHECKED)
            idx = self.tree_commits.index(iid)
            tags = ('checked',) if on else (('odd',) if idx % 2 else ())
            self.tree_commits.item(iid, tags=tags)
            self.tree_commits.selection_set(iid)
            self.tree_commits.focus(iid)
        visible_cnt = len(self.tree_commits.get_children())
        self.lbl_sel_count.configure(text=f"{visible_cnt}건 중 {len(self._checked)}건")
        self._last_result = None
        self._refresh_right_panel()

    def _set_all_checked(self, on):
        visible = self._filtered_commits()
        if on:
            self._checked.update(c['revision'] for c in visible)
        else:
            self._checked.clear()
        self._sync_checked_to_revision_var()
        for idx, iid in enumerate(self.tree_commits.get_children()):
            checked = int(iid) in self._checked
            self.tree_commits.set(iid, 'check', self.CHECKED if checked else self.UNCHECKED)
            self.tree_commits.item(iid, tags=('checked',) if checked else (('odd',) if idx % 2 else ()))
        self.lbl_sel_count.configure(text=f"{len(self.tree_commits.get_children())}건 중 {len(self._checked)}건")
        self._last_result = None
        self._refresh_right_panel()

    def _sync_checked_to_revision_var(self):
        self._syncing_rev_var = True
        try:
            self.var_revision.set(','.join(str(r) for r in sorted(self._checked)))
        finally:
            self._syncing_rev_var = False

    def _on_revision_var_changed(self):
        if self._syncing_rev_var:
            return
        # 직접 리비전을 지우거나 수정하면 커밋 체크 상태도 일관되게 동기화
        raw = self.var_revision.get().strip()
        if not raw:
            self._checked.clear()
        else:
            specs = parse_revision_input(raw)
            if specs is not None and self._commits:
                avail = {c['revision'] for c in self._commits}
                matched = set()
                for s, e in specs:
                    for r in avail:
                        if s <= r <= e:
                            matched.add(r)
                self._checked = matched
        for idx, iid in enumerate(self.tree_commits.get_children()):
            checked = int(iid) in self._checked
            self.tree_commits.set(iid, 'check', self.CHECKED if checked else self.UNCHECKED)
            self.tree_commits.item(iid, tags=('checked',) if checked else (('odd',) if idx % 2 else ()))
        self.lbl_sel_count.configure(text=f"{len(self.tree_commits.get_children())}건 중 {len(self._checked)}건")
        self._last_result = None
        self._refresh_right_panel()

    def _show_commit_detail(self):
        selected = self.tree_commits.selection()
        commit = next((c for c in self._commits if selected and str(c['revision']) == selected[0]), None)
        self.text_detail.configure(state=tk.NORMAL)
        self.text_detail.delete('1.0', tk.END)
        if commit:
            self.lbl_detail_head.configure(
                text=f"r{commit['revision']}  ·  {commit['author']}  ·  {commit['time'].strftime('%Y-%m-%d %H:%M:%S')}  ({len(commit['paths'])}파일)"
            )
            msg = commit['message'].strip() or "(커밋 메시지 없음)"
            self.text_detail.insert(tk.END, msg + "\n", 'msg')
            for action, path in commit['paths']:
                tag = action if action in ('M', 'A', 'D') else ''
                self.text_detail.insert(tk.END, f"  {action}  ", tag)
                self.text_detail.insert(tk.END, f"{path}\n")
        else:
            self.lbl_detail_head.configure(text="선택한 커밋 상세")
        self.text_detail.configure(state=tk.DISABLED)

    # ------------------------------------------------------------------
    # 우측 배포 요약 KPI & 구조화 감사 리스트
    # ------------------------------------------------------------------

    def _set_audit_filter(self, key):
        self._audit_filter = key
        self._refresh_right_panel()

    def _refresh_right_panel(self):
        proj = self.var_project_path.get().strip()
        file_filter = parse_file_filter(self.var_filter.get())
        rev_text = self.var_revision.get().strip()
        specs = parse_revision_input(rev_text)

        if self._last_result is not None:
            res = self._last_result
            mode = 'result'
            items = list(res.structured_items)
            total_extract = len(res.copied) + res.extra_count
            orig_count = len(res.copied)
            webinf_count = res.extra_count
            warn_count = res.check_count()
            commit_label = f"{len(specs) if specs else 0} SPECS · {total_extract} FILES"
        elif self._checked and self._commits:
            if self._cached_web_inf_proj != proj:
                self._cached_web_inf = find_web_inf_classes_all(proj) if proj and os.path.isdir(proj) else []
                self._cached_web_inf_proj = proj
            plan = build_preflight_preview(
                self._commits, self._checked, self._wc_rel_prefix, proj,
                bool(self.var_extract_class.get()), file_filter, self._cached_web_inf
            )
            mode = 'preflight'
            items = plan['items']
            total_extract = plan['total_extract']
            orig_count = plan['orig_count']
            webinf_count = plan['webinf_count']
            warn_count = plan['warn_count']
            commit_label = f"{plan['commit_count']} COMMITS · {total_extract} FILES"
        else:
            mode = 'manual' if specs else 'idle'
            items = []
            total_extract = orig_count = webinf_count = warn_count = 0
            commit_label = (
                f"REV {','.join(format_spec(s) for s in specs)}" if specs else "0 COMMITS · 0 FILES"
            )

        self._audit_items = items

        # 파이프라인 헤더 갱신
        self.lbl_pipe_stat.configure(text=commit_label)
        if mode == 'result':
            self.lbl_pipe_wc.configure(background=C['bg'], foreground=C['ink2'], highlightbackground=C['border'])
            self.lbl_pipe_out.configure(background=C['ok_soft'], foreground=C['ok'], highlightbackground=C['ok'])
            self.lbl_mode_badge.configure(text="EXTRACTION COMPLETE", background=C['ok_soft'], foreground=C['ok'])
        elif mode == 'preflight':
            self.lbl_pipe_wc.configure(background=C['accent_soft'], foreground=C['accent'], highlightbackground=C['accent'])
            self.lbl_pipe_out.configure(background=C['bg'], foreground=C['ink2'], highlightbackground=C['border'])
            self.lbl_mode_badge.configure(text="PRE-FLIGHT PREVIEW", background=C['accent_soft'], foreground=C['accent'])
        elif mode == 'manual':
            self.lbl_pipe_wc.configure(background=C['accent_soft'], foreground=C['accent'], highlightbackground=C['accent'])
            self.lbl_pipe_out.configure(background=C['bg'], foreground=C['ink2'], highlightbackground=C['border'])
            self.lbl_mode_badge.configure(text="MANUAL REVISION", background=C['subtle'], foreground=C['ink2'])
        else:
            self.lbl_pipe_wc.configure(background=C['bg'], foreground=C['ink2'], highlightbackground=C['border'])
            self.lbl_pipe_out.configure(background=C['bg'], foreground=C['ink2'], highlightbackground=C['border'])
            self.lbl_mode_badge.configure(text="READY", background=C['subtle'], foreground=C['muted'])

        # KPI 4타일 숫자 & 하이라이트
        kpi_vals = {
            'all': (f"{total_extract:02d}", C['ink'], "총 추출" if mode == 'result' else "추출 예정", "ALL"),
            'ok': (f"{orig_count:02d}", C['ink'], "원본 파일", "SRC"),
            'webinf': (f"{webinf_count:02d}", C['info'] if webinf_count else C['ink'], "WEB-INF 결과물", ".CLASS · RES"),
            'warn': (
                f"{warn_count:02d}",
                C['accent'] if warn_count else (C['ok'] if total_extract else C['ink']),
                "확인 필요",
                "CHECK" if warn_count else ("CLEAR" if total_extract else "IDLE"),
            ),
        }
        for key, (num_txt, fg, title, hint) in kpi_vals.items():
            _tile, _inner, num_lbl, _sr, txt_lbl, hint_lbl, bar = self._kpi_tiles[key]
            num_lbl.configure(text=num_txt, foreground=fg)
            txt_lbl.configure(text=title)
            hint_lbl.configure(text=hint)
            active_bar = C['accent'] if (key == 'warn' and self._audit_filter == key) else (
                C['ink'] if self._audit_filter == key else C['surface']
            )
            bar.configure(background=active_bar)

        # 필터 탭 카운트 갱신
        counts = {
            'all': len(items),
            'warn': sum(1 for i in items if i['status'] in ('missing', 'warn')),
            'ok': sum(1 for i in items if i['status'] == 'ok'),
            'webinf': sum(1 for i in items if i['status'] == 'webinf'),
            'deleted': sum(1 for i in items if i['status'] == 'deleted'),
            'filtered': sum(1 for i in items if i['status'] == 'filtered'),
        }
        tab_names = {'all': '전체', 'warn': '확인', 'ok': '원본', 'webinf': 'WEB-INF', 'deleted': '삭제', 'filtered': '제외'}
        for key, btn in self._audit_tab_btns.items():
            btn.configure(text=f"{tab_names[key]} {counts[key]}")
            if self._audit_filter == key:
                btn.configure(style='TabWarnActive.TButton' if key == 'warn' else 'TabActive.TButton')
            else:
                btn.configure(style='Tab.TButton')

        # Audit Treeview 채우기
        self.tree_audit.delete(*self.tree_audit.get_children())
        self._audit_row_map = {}
        for idx, item in enumerate(items):
            st = item['status']
            if self._audit_filter == 'warn' and st not in ('missing', 'warn'):
                continue
            elif self._audit_filter not in ('all', 'warn') and st != self._audit_filter:
                continue
            iid = f"a{idx}"
            self._audit_row_map[iid] = item
            self.tree_audit.insert(
                '', tk.END, iid=iid, tags=(st,),
                values=(f"[{item['tag']}]", item['name'], item['reason'])
            )

        # 실행 버튼 레이블
        if not self._running:
            if self._checked and mode == 'preflight':
                self.btn_run.configure(text=f"체크한 {len(self._checked)}건 추출 실행")
            else:
                self.btn_run.configure(text="추출 실행")

    def _on_audit_select(self):
        sel = self.tree_audit.selection()
        item = self._audit_row_map.get(sel[0]) if sel else None
        if item:
            self.lbl_audit_path.configure(text=item['path'])

    def _copy_selected_audit_path(self):
        sel = self.tree_audit.selection()
        item = self._audit_row_map.get(sel[0]) if sel else None
        if not item:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(item['path'])
        self.show_toast(f"경로 복사됨: {item['name']}")

    def _show_audit_context_menu(self, event):
        iid = self.tree_audit.identify_row(event.y)
        if not iid:
            return
        self.tree_audit.selection_set(iid)
        self._on_audit_select()
        item = self._audit_row_map.get(iid)
        if not item:
            return
        menu = tk.Menu(self.root, tearoff=0, background=C['surface'], foreground=C['ink'],
                       activebackground=C['accent'], activeforeground='#FFFFFF')
        menu.add_command(label="상대 경로 복사", command=self._copy_selected_audit_path)
        menu.add_command(label="파일 위치 열기", command=lambda: self._open_audit_item_folder(item))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _open_audit_item_folder(self, item):
        rel = item['path'].replace(' (.class)', '').replace('/', os.sep)
        for base in (self._last_target_path, self.var_project_path.get().strip()):
            if not base:
                continue
            cand = os.path.normpath(os.path.join(base, rel))
            folder = cand if os.path.isdir(cand) else os.path.dirname(cand)
            if os.path.isdir(folder):
                self.open_folder(folder)
                return
        self.show_toast("로컬에서 해당 폴더를 찾을 수 없습니다.")

    # ------------------------------------------------------------------
    # 접이식 로그 / _변경목록.txt 서랍
    # ------------------------------------------------------------------

    def _toggle_drawer(self, force=None):
        want = (not self._drawer_open) if force is None else bool(force)
        if want == self._drawer_open:
            return
        self._drawer_open = want
        if self._drawer_open:
            self.drawer_body.pack(side=tk.BOTTOM, fill=tk.X, before=self.drawer_header)
        else:
            self.drawer_body.pack_forget()
        self._refresh_drawer_content()

    def _open_drawer_tab(self, tab):
        self._drawer_tab = tab
        if not self._drawer_open:
            self._toggle_drawer(force=True)
        else:
            self._refresh_drawer_content()

    def _refresh_drawer_content(self):
        arrow = "▾" if self._drawer_open else "▸"
        if self._drawer_tab == 'log':
            self.lbl_drawer_title.configure(text=f"{arrow} 진행 로그 ({len(self._log_lines)}줄)")
            self.btn_dtab_log.configure(style='TabActive.TButton')
            self.btn_dtab_manifest.configure(style='Small.TButton')
        else:
            self.lbl_drawer_title.configure(text=f"{arrow} {MANIFEST_NAME} 미리보기")
            self.btn_dtab_manifest.configure(style='TabActive.TButton')
            self.btn_dtab_log.configure(style='Small.TButton')

        if not self._drawer_open:
            return
        self.text_log.configure(state=tk.NORMAL)
        self.text_log.delete('1.0', tk.END)
        if self._drawer_tab == 'log':
            last_tag = None
            for line in self._log_lines:
                if line.startswith('   ') and not line.startswith('    '):
                    tag = last_tag
                else:
                    tag = next((t for key, t in LOG_TAG_RULES if key in line), None)
                    last_tag = tag
                self.text_log.insert(tk.END, line + "\n", tag)
            self.text_log.see(tk.END)
        else:
            text = self._last_manifest_text or "아직 생성된 _변경목록.txt 가 없습니다. 추출을 실행하면 여기에 표시됩니다."
            self.text_log.insert(tk.END, text)
        self.text_log.configure(state=tk.DISABLED)

    def _copy_drawer_text(self):
        content = "\n".join(self._log_lines) if self._drawer_tab == 'log' else self._last_manifest_text
        if not content:
            self.show_toast("복사할 내용이 없습니다.")
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(content)
        self.show_toast("클립보드에 복사되었습니다.")

    def _select_all_log(self, _event=None):
        self.text_log.tag_add(tk.SEL, '1.0', tk.END)
        return 'break'

    # ------------------------------------------------------------------
    # 토스트 & 인라인 완료 배너
    # ------------------------------------------------------------------

    def show_toast(self, message, duration_ms=2600):
        self.lbl_toast.configure(text=message, background=C['ink'], foreground=C['surface'])
        self.lbl_toast.place(relx=0.5, rely=1.0, y=-self.px(66), anchor=tk.S)
        if self._toast_job:
            try:
                self.root.after_cancel(self._toast_job)
            except Exception:
                pass
        self._toast_job = self.root.after(duration_ms, self.lbl_toast.place_forget)

    def _show_inline_banner(self, target_path, result, cancelled):
        total = len(result.copied) + result.extra_count
        warns = result.check_count()
        if cancelled:
            bg, fg = C['warn_soft'], C['warn']
            msg = f"작업이 취소되었습니다 — 그때까지 {total}개 추출됨 ({os.path.basename(target_path)}/)"
        elif warns:
            bg, fg = C['accent_soft'], C['accent']
            self.root.bell()
            msg = f"추출 완료 ({total}개) · 확인 필요 {warns}건 — 아래 '확인 필요' 탭에서 점검하세요"
        else:
            bg, fg = C['ok_soft'], C['ok']
            msg = f"추출 완료! 총 {total}개 파일이 안전하게 패키징되었습니다 ({os.path.basename(target_path)}/)"
        self.banner_frame.configure(background=bg)
        self.banner_inner.configure(background=bg)
        self.lbl_banner.configure(text=msg, background=bg, foreground=fg)
        self.btn_banner_close.configure(background=bg, foreground=C['ink2'])
        self.banner_frame.pack(fill=tk.X, before=self.kpi_container)

    # ------------------------------------------------------------------
    # 폴더/파일 열기 & 스레드 안전 UI 헬퍼
    # ------------------------------------------------------------------

    def open_folder(self, path):
        try:
            open_path_in_os(path)
        except Exception as exc:
            self.show_toast(f"열기 실패: {exc}")

    def open_last_folder(self):
        if self._last_target_path and os.path.isdir(self._last_target_path):
            self.open_folder(self._last_target_path)

    def open_last_manifest(self):
        if self._last_target_path:
            manifest_path = os.path.join(self._last_target_path, MANIFEST_NAME)
            if os.path.exists(manifest_path):
                self._open_drawer_tab('manifest')
                self.show_toast(f"{MANIFEST_NAME} 미리보기를 열었습니다.")

    def _ui(self, func):
        if self._closing:
            return
        try:
            if self.root.winfo_exists():
                self.root.after(0, func)
        except tk.TclError:
            pass

    def _on_close(self):
        self._closing = True
        self._cancel_event.set()
        self.save_config()
        try:
            self.root.destroy()
        except Exception:
            pass

    def log(self, message):
        self._log_lines.append(message)
        if message.startswith('   ') and not message.startswith('    '):
            tag = self._last_log_tag
        else:
            tag = next((t for key, t in LOG_TAG_RULES if key in message), None)
            self._last_log_tag = tag

        def _update():
            arrow = "▾" if self._drawer_open else "▸"
            if self._drawer_tab == 'log':
                self.lbl_drawer_title.configure(text=f"{arrow} 진행 로그 ({len(self._log_lines)}줄)")
                if self._drawer_open:
                    self.text_log.configure(state=tk.NORMAL)
                    self.text_log.insert(tk.END, message + "\n", tag)
                    self.text_log.see(tk.END)
                    self.text_log.configure(state=tk.DISABLED)
        self._ui(_update)

    def set_status(self, text, value=None, maximum=None, busy=None):
        def _update():
            self.var_status.set(text)
            if busy is True:
                self.progress.config(mode='indeterminate')
                self.progress.start(14)
            elif busy is False:
                self.progress.stop()
                self.progress.config(mode='determinate')
            if maximum is not None:
                self.progress.config(maximum=max(1, maximum))
            if value is not None:
                self.progress['value'] = value
        self._ui(_update)

    def _request_cancel(self):
        self._cancel_event.set()
        self.btn_run.configure(state=tk.DISABLED)
        self.log("[알림] 취소 요청됨. 현재 파일 처리 후 중단됩니다...")

    def _set_running(self, running: bool):
        self._running = running
        if running:
            self.btn_run.configure(text="작업 취소", style='Cancel.TButton', command=self._request_cancel, state=tk.NORMAL)
            self._draw_status_dot(C['accent'])
        else:
            self.btn_run.configure(text="추출 실행", style='Run.TButton', command=self.run_extraction_thread, state=tk.NORMAL)

    def on_run_key(self):
        if not self._running:
            self.run_extraction_thread()

    # ------------------------------------------------------------------
    # 추출 실행 엔진 (기존 100% 기능 유지 + 엣지 케이스 강화)
    # ------------------------------------------------------------------

    def run_extraction_thread(self):
        project_path = self.var_project_path.get().strip()
        revision_text = self.var_revision.get().strip()
        base_target_path = self.var_target_path.get().strip()

        if not project_path or not revision_text or not base_target_path:
            messagebox.showwarning("입력 오류", "프로젝트 경로, 리비전, 저장 위치를 모두 입력해 주세요.")
            return

        specs = parse_revision_input(revision_text)
        if specs is None:
            messagebox.showwarning(
                "입력 오류",
                "리비전 형식이 올바르지 않습니다.\n\n"
                "· 하나: 27376 (또는 r27376)\n"
                "· 범위: 27376:27387\n"
                "· 여러 개: 27376,27387 (범위와 섞어 쓰기 가능)"
            )
            self.entry_revision.focus_set()
            return

        self.save_config()
        extract_class = bool(self.var_extract_class.get())
        filter_text = self.var_filter.get().strip()

        self._cancel_event.clear()
        self._set_running(True)
        self._log_lines = []
        self._last_result = None
        self._last_manifest_text = ''
        self.banner_frame.pack_forget()
        self.btn_open.configure(state=tk.DISABLED)
        self.btn_open_manifest.configure(state=tk.DISABLED)
        self.progress['value'] = 0
        self._refresh_drawer_content()

        thread = threading.Thread(
            target=self.extract_files,
            args=(project_path, specs, base_target_path, extract_class, filter_text),
            daemon=True,
        )
        thread.start()

    # 기존 메서드 호환 위임
    def find_web_inf_classes_all(self, project_path):
        return find_web_inf_classes_all(project_path)

    def select_best_web_inf_classes(self, java_file_path, all_web_inf_classes):
        return select_best_web_inf_classes(java_file_path, all_web_inf_classes)

    def extract_class_files(self, java_file_path, project_path, target_path, web_inf_classes):
        """Java 파일에서 패키지명을 찾아 실제 WEB-INF/classes 경로와 동일한 트리에 class 파일 복사.
        (복사한 상대경로 목록, .class 가 .java 보다 오래됐는지) 반환"""
        package_path = parse_java_package(java_file_path)
        if not package_path:
            self.log(f"[경고] package 선언을 찾을 수 없어 클래스 추출을 건너뜁니다: {os.path.basename(java_file_path)}")
            return [], False

        class_name = os.path.splitext(os.path.basename(java_file_path))[0]
        expected_class_dir = os.path.join(web_inf_classes, package_path)
        if not os.path.isdir(expected_class_dir):
            self.log(f"[경고] 컴파일된 경로가 존재하지 않습니다: {expected_class_dir}")
            return [], False

        rel_web_inf_classes = os.path.relpath(web_inf_classes, project_path)
        dest_class_dir = os.path.join(target_path, rel_web_inf_classes, package_path)

        copied_rel_paths = []
        for file_in_dir in sorted(os.listdir(expected_class_dir)):
            if file_in_dir == f"{class_name}.class" or (
                file_in_dir.startswith(f"{class_name}$") and file_in_dir.endswith('.class')
            ):
                src_class = os.path.join(expected_class_dir, file_in_dir)
                dest_class = os.path.join(dest_class_dir, file_in_dir)
                try:
                    os.makedirs(dest_class_dir, exist_ok=True)
                    shutil.copy2(src_class, dest_class)
                    rel_dest = os.path.relpath(dest_class, target_path)
                    self.log(f"[클래스 추출(WEB-INF)] {rel_dest}")
                    copied_rel_paths.append(rel_dest)
                except OSError as exc:
                    self.log(f"[경고] 클래스 파일 복사 실패: {file_in_dir} -> {exc}")

        stale = False
        main_class = os.path.join(expected_class_dir, f"{class_name}.class")
        if os.path.exists(main_class) and os.path.getmtime(main_class) < os.path.getmtime(java_file_path):
            stale = True
            self.log(f"[경고] {class_name}.class 가 .java 보다 오래되었습니다. 빌드 후 다시 실행하세요.")

        return copied_rel_paths, stale

    def extract_resource_to_classes(self, src_file_path, sub_path, project_path, target_path, web_inf_classes):
        """소스 루트 아래 리소스(XML, properties 등)를 WEB-INF/classes 트리의 같은 위치로 복사"""
        rel_web_inf_classes = os.path.relpath(web_inf_classes, project_path)
        dest_path = os.path.join(target_path, rel_web_inf_classes, sub_path.replace('/', os.sep))

        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        try:
            shutil.copy2(src_file_path, dest_path)
            rel_dest = os.path.relpath(dest_path, target_path)
            self.log(f"[리소스 추출(WEB-INF)] {rel_dest}")
            return rel_dest
        except OSError as exc:
            self.log(f"[경고] 리소스 파일 복사 실패: {os.path.basename(src_file_path)} -> {exc}")
            return None

    def get_wc_status(self, svn_exe, project_path):
        rc, stdout, stderr = run_svn(svn_exe, ['status', '-v', '--xml'], project_path)
        if rc != 0:
            self.log(f"[경고] Working Copy 상태 확인(svn status) 실패. 로컬 변경·리비전 확인 없이 진행합니다:\n{stderr}")
            return None

        def to_int(value):
            return int(value) if value and value.isdigit() else None

        status = {}
        root_elem = parse_xml_safe(stdout)
        if root_elem is None:
            return None
        for entry in root_elem.iter('entry'):
            wc_status = entry.find('wc-status')
            if wc_status is None:
                continue
            commit = wc_status.find('commit')
            abs_path = os.path.normpath(os.path.join(project_path, entry.get('path')))
            status[os.path.normcase(abs_path)] = (
                wc_status.get('item'),
                to_int(wc_status.get('revision')),
                to_int(commit.get('revision')) if commit is not None else None,
            )
        return status

    def get_changed_paths(self, svn_exe, project_path, specs):
        merged = {}
        for spec in specs:
            start, end = spec
            if start == end:
                args = ['diff', '--summarize', '--xml', '-c', str(start)]
            else:
                args = ['diff', '--summarize', '--xml', '-r', f"{start - 1}:{end}"]

            returncode, stdout, stderr = run_svn(svn_exe, args, project_path)
            if returncode != 0:
                self.log(f"[에러] SVN 명령 실행 실패 (리비전 {format_spec(spec)}):\n{stderr}")
                return None

            root_elem = parse_xml_safe(stdout)
            if root_elem is None:
                self.log(f"[에러] SVN XML 응답을 해석할 수 없습니다 (리비전 {format_spec(spec)}).")
                return None
            for elem in root_elem.iter('path'):
                rel_path = (elem.text or '').strip()
                if not rel_path:
                    continue
                item = elem.get('item')
                key = os.path.normcase(os.path.normpath(rel_path))
                if item == 'none' and key in merged:
                    continue
                merged.pop(key, None)
                merged[key] = (rel_path, item, elem.get('kind'), spec)
        return list(merged.values())

    def deleted_counterpart(self, rel_path, project_path, all_web_inf_classes):
        sub_path = source_relative_path(rel_path)
        if not sub_path or not all_web_inf_classes:
            return None
        abs_path = os.path.normpath(os.path.join(project_path, rel_path))
        web_inf_classes = select_best_web_inf_classes(abs_path, all_web_inf_classes)
        if not web_inf_classes:
            return None
        base = os.path.join(os.path.relpath(web_inf_classes, project_path), sub_path.replace('/', os.sep))
        if base.endswith('.java'):
            return base[:-5] + ".class (내부 클래스 $*.class 포함)"
        return base

    def missing_reason(self, abs_file_path, project_path, wc_status, max_rev):
        if wc_status:
            folder = os.path.dirname(abs_file_path)
            entry = wc_status.get(os.path.normcase(folder)) or wc_status.get(
                os.path.normcase(os.path.normpath(project_path))
            )
            if entry and entry[1] is not None and entry[1] < max_rev:
                return f"Working Copy(r{entry[1]})가 입력한 리비전보다 오래되었습니다. Update 후 다시 실행하세요."
        return "이후 리비전에서 삭제되었거나 이름이 바뀌었을 수 있습니다."

    def write_manifest(self, target_path, project_path, specs, result, cancelled, file_filter):
        text = build_manifest_text(
            target_path, project_path, specs, result, cancelled, file_filter, self._log_lines
        )
        self._last_manifest_text = text
        try:
            with open(os.path.join(target_path, MANIFEST_NAME), 'w', encoding='utf-8-sig') as f:
                f.write(text)
        except OSError as exc:
            self.log(f"[경고] 변경목록 파일 저장 실패: {exc}")

    def _show_fatal_error(self, message):
        self._ui(lambda err=message: messagebox.showerror("오류", err))

    def finish(self, target_path, result, cancelled):
        self._last_target_path = target_path
        self._last_result = result
        self.btn_open.configure(state=tk.NORMAL)
        self.btn_open_manifest.configure(state=tk.NORMAL)
        # 확인 필요 항목이 있으면 자동으로 '확인 필요' 탭을 강조해 바로 보이게
        self._audit_filter = 'warn' if result.check_count() else 'all'
        self._show_inline_banner(target_path, result, cancelled)
        self._refresh_right_panel()
        self._refresh_drawer_content()

    def extract_files(self, project_path, specs, base_target_path, extract_class, filter_text=''):
        result = ExtractResult()
        target_path = None
        cancelled = False
        finished = False
        had_error = False
        max_rev = max(end for _, end in specs)
        revision_label = ','.join(format_spec(s) for s in specs)
        file_filter = parse_file_filter(filter_text)

        try:
            if not os.path.isdir(project_path):
                self.log(f"[에러] 프로젝트 경로가 존재하지 않습니다: {project_path}")
                had_error = True
                return
            if not os.path.isdir(base_target_path):
                self.log(f"[에러] 저장 위치 폴더가 존재하지 않습니다: {base_target_path}")
                had_error = True
                return

            self.log(f"작업을 시작합니다... (리비전: {revision_label})")
            svn_exe = resolve_svn_exe()
            if svn_exe == 'svn':
                self.log("[알림] 번들된 svn.exe 가 없어 시스템 svn 을 사용합니다.")

            self.set_status("SVN에서 변경 목록을 가져오는 중...", busy=True)
            changed = self.get_changed_paths(svn_exe, project_path, specs)
            if changed is None:
                had_error = True
                return
            if not changed:
                self.log("[알림] 해당 리비전에 변경된 파일이 존재하지 않습니다.")
                return

            if file_filter[0] or file_filter[1]:
                files = [c for c in changed if c[2] != 'dir']
                kept = [c for c in files if passes_filter(c[0], file_filter)]
                dropped = [c[0] for c in files if not passes_filter(c[0], file_filter)]
                changed = kept
                result.filtered_out = dropped
                for path in dropped:
                    result.add_item('filtered', '필터 제외', path, f"필터({describe_filter(file_filter)})에 의해 제외됨")
                self.log(f"[알림] 파일 필터 적용: {describe_filter(file_filter)}")
                self.log(f"[알림] 변경 파일 {len(files)}개 중 {len(changed)}개가 필터에 맞고, {len(dropped)}개는 제외합니다.")
                if not changed:
                    self.log("[경고] 필터에 맞는 변경 파일이 없습니다. 필터를 확인하세요.")
                    had_error = True
                    return

            target_path = make_unique_target_dir(base_target_path)
            self.log(f"[알림] 최종 추출 폴더 생성됨:\n -> {target_path}")

            self.set_status("Working Copy 상태 확인 중...")
            wc_status = self.get_wc_status(svn_exe, project_path)

            all_web_inf_classes = []
            if extract_class:
                self.set_status("WEB-INF/classes 폴더 찾는 중...")
                self.log("\n프로젝트 내 'WEB-INF/classes' 폴더 탐색 진행중...")
                all_web_inf_classes = find_web_inf_classes_all(project_path)
                if all_web_inf_classes:
                    for wic in all_web_inf_classes:
                        rel_wic = os.path.relpath(wic, project_path)
                        self.log(f"[탐색 완료] 발견된 경로: {rel_wic}")
                    if len(all_web_inf_classes) > 1:
                        self.log(f"[알림] WEB-INF/classes가 {len(all_web_inf_classes)}개 발견됨. 파일별로 가장 가까운 경로를 자동 선택합니다.")
                else:
                    self.log("[경고] WEB-INF/classes 폴더를 찾지 못하여 추가 패키징이 스킵됩니다.")
                self.log("-" * 40)

            total = len(changed)
            self.set_status(f"0/{total} 처리 중", value=0, maximum=total, busy=False)

            for idx, (file_path, item, kind, spec) in enumerate(changed, start=1):
                if self._cancel_event.is_set():
                    self.log("[알림] 사용자 요청으로 작업이 중단되었습니다.")
                    cancelled = True
                    break

                self.set_status(f"{idx}/{total} 처리 중 — {os.path.basename(file_path)}", value=idx)

                if item == 'deleted':
                    self.log(f"[{idx}/{total}] [스킵(삭제됨)] {file_path}")
                    counterpart = self.deleted_counterpart(file_path, project_path, all_web_inf_classes) if extract_class else None
                    result.deleted.append((file_path, counterpart))
                    reason = f"서버 삭제 필요 ({counterpart})" if counterpart else "삭제된 파일 — 서버에서도 삭제 필요"
                    result.add_item('deleted', '삭제', file_path, reason)
                    continue

                if kind == 'dir':
                    continue

                if item == 'none':
                    self.log(f"[{idx}/{total}] [스킵(속성만 변경)] {file_path}")
                    result.props_only.append(file_path)
                    continue

                abs_file_path = os.path.normpath(os.path.join(project_path, file_path))
                if os.path.isdir(abs_file_path):
                    continue

                if not os.path.exists(abs_file_path):
                    reason = self.missing_reason(abs_file_path, project_path, wc_status, max_rev)
                    self.log(f"[{idx}/{total}] [경고] 워킹 디렉터리 내 파일 없음: {file_path}\n      → {reason}")
                    result.missing.append((file_path, reason))
                    result.add_item('missing', '누락', file_path, reason)
                    continue

                rel_path = os.path.relpath(abs_file_path, project_path)
                dest_path = os.path.join(target_path, rel_path)
                warn_desc = None

                entry = wc_status.get(os.path.normcase(abs_file_path)) if wc_status else None
                if entry:
                    wc_item, _, commit_rev = entry
                    if wc_item not in LOCAL_CLEAN_ITEMS:
                        warn_desc = f"커밋되지 않은 로컬 변경 ({wc_item})"
                        self.log(f"[{idx}/{total}] [경고] {warn_desc}이 있어 리비전 내용과 다를 수 있습니다: {rel_path}")
                        result.local_changed.append((rel_path, wc_item))
                    elif commit_rev is not None and commit_rev > max_rev:
                        warn_desc = f"이후 리비전 r{commit_rev}에서 다시 수정됨"
                        self.log(f"[{idx}/{total}] [경고] {warn_desc} (입력한 리비전 내용과 다를 수 있음): {rel_path}")
                        result.rev_mismatch.append((rel_path, warn_desc))
                    elif commit_rev is not None and commit_rev < spec[0]:
                        warn_desc = f"Working Copy에 이 변경이 아직 없음 (마지막 커밋 r{commit_rev}, Update 필요)"
                        self.log(f"[{idx}/{total}] [경고] {warn_desc}: {rel_path}")
                        result.rev_mismatch.append((rel_path, warn_desc))

                os.makedirs(os.path.dirname(dest_path), exist_ok=True)
                try:
                    shutil.copy2(abs_file_path, dest_path)
                    self.log(f"[{idx}/{total}] [원본 복사] {rel_path}")
                    letter = ITEM_LETTER.get(item, '?')
                    result.copied.append((letter, rel_path))
                    if warn_desc:
                        result.add_item('warn', '확인 필요', rel_path, warn_desc)
                    else:
                        result.add_item('ok', f"원본 {letter}", rel_path, "원본 복사 완료")
                except OSError as exc:
                    self.log(f"[{idx}/{total}] [경고] 파일 복사 실패: {rel_path} -> {exc}")
                    result.missing.append((rel_path, f"복사 실패: {exc}"))
                    result.add_item('missing', '복사 실패', rel_path, str(exc))
                    continue

                if not (extract_class and all_web_inf_classes):
                    continue
                if is_test_source(rel_path):
                    self.log(f"[{idx}/{total}] [스킵(테스트 소스)] {rel_path} — WEB-INF/classes 배포 대상이 아닙니다.")
                    continue

                web_inf_classes = select_best_web_inf_classes(abs_file_path, all_web_inf_classes)
                if not web_inf_classes:
                    continue

                if abs_file_path.endswith('.java'):
                    cls_paths, stale = self.extract_class_files(
                        abs_file_path, project_path, target_path, web_inf_classes
                    )
                    result.extra_count += len(cls_paths)
                    if not cls_paths:
                        reason = "빌드 결과물에서 .class 를 찾지 못했습니다."
                        result.missing.append((f"{rel_path} (.class)", reason))
                        result.add_item('missing', '누락', f"{rel_path} (.class)", reason)
                    else:
                        for cp in cls_paths:
                            if stale:
                                result.add_item('warn', '구버전 .class', cp, ".class 가 .java 보다 오래됨 — 빌드 필요")
                            else:
                                result.add_item('webinf', 'WEB-INF', cp, "컴파일 클래스 추출 완료")
                    if stale:
                        result.stale_class.append(rel_path)
                else:
                    sub_path = source_relative_path(rel_path)
                    if sub_path:
                        rel_dest = self.extract_resource_to_classes(
                            abs_file_path, sub_path, project_path, target_path, web_inf_classes
                        )
                        if rel_dest:
                            result.extra_count += 1
                            result.add_item('webinf', 'WEB-INF', rel_dest, "리소스 → WEB-INF/classes 추출 완료")

            order = {'missing': 0, 'warn': 1, 'deleted': 2, 'webinf': 3, 'ok': 4, 'filtered': 5}
            result.structured_items.sort(key=lambda x: (order.get(x['status'], 9), x['path'].lower()))

            total_count = len(result.copied) + result.extra_count
            if cancelled:
                self.log(f"\n작업이 취소되었습니다. 그때까지 {total_count}개의 파일이 추출되었습니다.")
            else:
                self.log(f"\n작업 완료! 대상 폴더에 총 {total_count}개의 파일이 추출되었습니다.")
            self.log(f" - 원본 {len(result.copied)}개, WEB-INF 클래스/리소스 {result.extra_count}개")
            if result.filtered_out:
                self.log(f" - 파일 필터로 제외 {len(result.filtered_out)}개 ({describe_filter(file_filter)})")
            if result.deleted or result.props_only:
                self.log(f" - 스킵: 삭제됨 {len(result.deleted)}개, 속성만 변경 {len(result.props_only)}개")
            if result.missing:
                self.log(f"[누락] 가져오지 못한 파일 {len(result.missing)}개:")
                for path, reason in result.missing:
                    self.log(f"   {path} — {reason}")
            if result.local_changed:
                self.log(f"[확인 필요] 커밋되지 않은 로컬 변경이 있는 파일 {len(result.local_changed)}개:")
                for path, state in result.local_changed:
                    self.log(f"   {path} ({state})")
            if result.rev_mismatch:
                self.log(f"[확인 필요] 입력한 리비전과 내용이 다를 수 있는 파일 {len(result.rev_mismatch)}개:")
                for path, desc in result.rev_mismatch:
                    self.log(f"   {path} — {desc}")
            if result.stale_class:
                self.log(f"[확인 필요] .class 가 .java 보다 오래된 파일 {len(result.stale_class)}개 (빌드 필요):")
                for path in result.stale_class:
                    self.log(f"   {path}")

            self.write_manifest(target_path, project_path, specs, result, cancelled, file_filter)
            self.log(f"[알림] 변경목록 저장: {os.path.join(target_path, MANIFEST_NAME)}")
            finished = True
            tp = target_path
            self._ui(lambda: self.finish(tp, result, cancelled))

        except Exception as exc:
            had_error = True
            self.log(f"[예외 발생] {exc}")
            self._show_fatal_error(f"프로그램 실행 중 치명적 오류:\n{exc}")
        finally:
            if cancelled:
                status_text = "취소됨"
                dot_color = C['warn']
            elif finished:
                total_c = len(result.copied) + result.extra_count
                warns_c = result.check_count()
                status_text = (
                    f"완료 · {os.path.basename(target_path)}/ ({total_c}개 추출"
                    + (f" · 확인 필요 {warns_c}건)" if warns_c else ")")
                )
                dot_color = C['accent'] if warns_c else C['ok']
            else:
                status_text = "중단됨 — 진행 로그를 확인하세요"
                dot_color = C['error']

            def _reset():
                self._set_running(False)
                self.progress.stop()
                self.progress.config(mode='determinate')
                if finished and not cancelled:
                    self.progress['value'] = self.progress['maximum']
                self.var_status.set(status_text)
                self._draw_status_dot(dot_color)
                if had_error:
                    self._open_drawer_tab('log')
            self._ui(_reset)


# ==============================================================================
# PyWebView (Edge WebView2) 네이티브 브릿지 — 시안 B 픽셀 퍼펙트 UI 호스트
# ==============================================================================

class WebViewBridge:
    """ui/index.html 과 Python SVN 추출 엔진을 연결하는 JS-API 브릿지"""

    def __init__(self):
        self._window = None
        self._commits = []
        self._wc_rel_prefix = ''
        self._cached_web_inf = None
        self._cached_web_inf_proj = None
        self._cancel_event = threading.Event()
        self._running = False
        self._log_lines = []
        self._last_log_tag = None
        self._config = self._read_config()

    def attach(self, window):
        self._window = window

    def apply_native_titlebar(self, theme=None):
        """Windows 11 네이티브 제목 표시줄을 PAPER LIGHT / INK DARK 테마에 실시간 동기화"""
        if sys.platform != 'win32':
            return False
        t = theme or self._config.get('theme', 'light')
        dark = (t == 'dark')
        try:
            import ctypes
            hwnd = ctypes.windll.user32.FindWindowW(None, APP_TITLE)
            if hwnd:
                return set_hwnd_dark_titlebar(hwnd, dark=dark)
        except Exception:
            pass
        return False

    def _read_config(self):
        try:
            path = get_config_path()
            if os.path.exists(path):
                with open(path, 'r', encoding='utf-8') as f:
                    return json.load(f) or {}
        except Exception:
            pass
        return {}

    def _write_config(self):
        try:
            with open(get_config_path(), 'w', encoding='utf-8') as f:
                json.dump(self._config, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _eval_js(self, code):
        win = self._window
        if win is None:
            return
        try:
            win.evaluate_js(code)
        except Exception:
            pass

    def get_initial_state(self):
        cfg = self._config
        return {
            'project_path': cfg.get('project_path', ''),
            'target_path': cfg.get('target_path', ''),
            'extract_class': cfg.get('extract_class', True),
            'filter_tokens': filter_tokens_from_text(cfg.get('file_filter', '')),
            'theme': cfg.get('theme', 'light'),
            'recent_projects': [p for p in cfg.get('recent_projects', []) if isinstance(p, str)][:8],
            'recent_targets': [p for p in cfg.get('recent_targets', []) if isinstance(p, str)][:8],
        }

    def save_settings(self, patch):
        if not isinstance(patch, dict):
            return {}
        for key in ('project_path', 'target_path', 'extract_class', 'file_filter', 'theme'):
            if key in patch:
                self._config[key] = patch[key]
        proj = (self._config.get('project_path') or '').strip()
        tgt = (self._config.get('target_path') or '').strip()
        rp = [p for p in self._config.get('recent_projects', []) if isinstance(p, str) and p != proj]
        rt = [p for p in self._config.get('recent_targets', []) if isinstance(p, str) and p != tgt]
        if proj:
            rp.insert(0, proj)
        if tgt:
            rt.insert(0, tgt)
        self._config['recent_projects'] = rp[:8]
        self._config['recent_targets'] = rt[:8]
        self._write_config()
        if 'theme' in patch:
            self.apply_native_titlebar(patch['theme'])
        return {
            'recent_projects': self._config['recent_projects'],
            'recent_targets': self._config['recent_targets'],
        }

    def browse_folder(self, kind):
        if self._window is None:
            return ''
        import webview
        cur = (self._config.get('project_path' if kind == 'project' else 'target_path') or '').strip()
        initial = cur if cur and os.path.isdir(cur) else ''
        dialog_type = getattr(getattr(webview, 'FileDialog', None), 'FOLDER', getattr(webview, 'FOLDER_DIALOG', 20))
        try:
            res = self._window.create_file_dialog(dialog_type, directory=initial)
        except TypeError:
            res = self._window.create_file_dialog(dialog_type)
        if isinstance(res, (list, tuple)) and res:
            return res[0]
        return res if isinstance(res, str) else ''

    def query_history(self, project_path, start_str, end_str):
        project_path = (project_path or '').strip()
        if not project_path or not os.path.isdir(project_path):
            return {'error': '유효한 프로젝트 경로를 먼저 지정해 주세요.'}
        start = parse_date(start_str)
        end = parse_date(end_str)
        if start is None or end is None:
            return {'error': '날짜 형식은 YYYY-MM-DD 입니다.'}
        if start > end:
            return {'error': '시작 날짜가 끝 날짜보다 늦습니다.'}

        svn_exe = resolve_svn_exe()
        rev_range = f"{{{start - datetime.timedelta(days=1)}}}:{{{end + datetime.timedelta(days=2)}}}"
        rc_info, out_info, _ = run_svn(svn_exe, ['info', '--xml'], project_path)
        if rc_info == 0:
            rel_prefix = parse_svn_info_rel_url(out_info)
            if rel_prefix:
                self._wc_rel_prefix = rel_prefix

        rc, stdout, stderr = run_svn(svn_exe, ['log', '--xml', '-v', '-r', rev_range], project_path)
        if rc != 0:
            err_line = (stderr.strip().splitlines() or ['svn log 조회 실패'])[0]
            return {'error': err_line}

        commits = parse_svn_log(stdout, start, end)
        self._commits = commits
        if self._cached_web_inf_proj != project_path:
            self._cached_web_inf = find_web_inf_classes_all(project_path)
            self._cached_web_inf_proj = project_path

        serialized = []
        for c in commits:
            serialized.append({
                'revision': c['revision'],
                'author': c['author'],
                'time_short': c['time'].strftime('%m-%d %H:%M'),
                'time_full': c['time'].strftime('%Y-%m-%d %H:%M:%S'),
                'message': c['message'],
                'file_count': len(c['paths']),
                'paths': [[a, p] for a, p in c['paths']],
            })
        return {'commits': serialized}

    def compute_preflight(self, checked_revs, project_path, extract_class, filter_text):
        revs = {int(r) for r in (checked_revs or [])}
        project_path = (project_path or '').strip()
        if self._cached_web_inf_proj != project_path:
            self._cached_web_inf = find_web_inf_classes_all(project_path) if (project_path and os.path.isdir(project_path)) else []
            self._cached_web_inf_proj = project_path
        plan = build_preflight_preview(
            self._commits, revs, self._wc_rel_prefix, project_path,
            bool(extract_class), parse_file_filter(filter_text or ''), self._cached_web_inf
        )
        plan['bundle_tree'] = build_bundle_tree(plan['items'], 'YYYYMMDDHHmmSS (예정)')
        return plan

    def cancel_extraction(self):
        self._cancel_event.set()
        self._emit_log('[알림] 취소 요청됨. 현재 파일 처리 후 중단됩니다...')
        return True

    def copy_to_clipboard(self, text):
        return copy_text_to_clipboard(text)

    def open_path(self, path):
        if path and os.path.exists(path):
            open_path_in_os(path)
            return True
        return False

    def open_item_folder(self, rel_path, project_path, last_target_path):
        rel = (rel_path or '').replace(' (.class)', '').replace('/', os.sep)
        for base in (last_target_path, project_path):
            if not base:
                continue
            cand = os.path.normpath(os.path.join(base, rel))
            folder = cand if os.path.isdir(cand) else os.path.dirname(cand)
            if os.path.isdir(folder):
                open_path_in_os(folder)
                return True
        return False

    def _emit_log(self, message):
        self._log_lines.append(message)
        if message.startswith('   ') and not message.startswith('    '):
            tag = self._last_log_tag
        else:
            tag = next((t for key, t in LOG_TAG_RULES if key in message), None)
            self._last_log_tag = tag
        self._eval_js(f"window.__onLog && window.__onLog({json.dumps(message)}, {json.dumps(tag or '')})")

    def _emit_status(self, text, pct=0, indeterminate=False):
        self._eval_js(
            f"window.__onStatus && window.__onStatus({json.dumps(text)}, {float(pct)}, {'true' if indeterminate else 'false'})"
        )

    def start_extraction(self, project_path, revision_text, base_target_path, extract_class, filter_text=''):
        if self._running:
            return {'error': '이미 추출 작업이 진행 중입니다.'}
        project_path = (project_path or '').strip()
        revision_text = (revision_text or '').strip()
        base_target_path = (base_target_path or '').strip()
        if not project_path or not revision_text or not base_target_path:
            return {'error': '프로젝트 경로, 리비전, 저장 위치를 모두 입력해 주세요.'}
        specs = parse_revision_input(revision_text)
        if specs is None:
            return {'error': '리비전 형식이 올바르지 않습니다. (예: 27376 / 27376:27387 / 27376,27387)'}

        self.save_settings({
            'project_path': project_path,
            'target_path': base_target_path,
            'extract_class': bool(extract_class),
            'file_filter': (filter_text or '').strip(),
        })
        self._cancel_event.clear()
        self._running = True
        self._log_lines = []
        self._last_log_tag = None

        threading.Thread(
            target=self._run_worker,
            args=(project_path, specs, base_target_path, bool(extract_class), (filter_text or '').strip()),
            daemon=True,
        ).start()
        return {'ok': True}

    def _run_worker(self, project_path, specs, base_target_path, extract_class, filter_text):
        # SVNExtractorApp 의 검증된 추출 메서드를 경량 어댑터로 재사용
        adapter = object.__new__(SVNExtractorApp)
        adapter._closing = False
        adapter._cancel_event = self._cancel_event
        adapter._log_lines = self._log_lines
        adapter._last_log_tag = None
        adapter._last_manifest_text = ''
        captured = {'finished': False, 'cancelled': False, 'target_path': '', 'result': None}

        adapter.log = self._emit_log
        adapter._ui = lambda fn: fn()
        adapter._show_fatal_error = lambda msg: self._emit_log(f"[에러] {msg}")
        adapter._set_running = lambda running: None
        adapter._draw_status_dot = lambda col: None
        adapter._open_drawer_tab = lambda tab: None
        adapter.var_status = type('_V', (), {'set': lambda _s, _t: None})()
        adapter.progress = type('_P', (), {'stop': lambda _s: None, 'config': lambda _s, **kw: None, '__setitem__': lambda _s, k, v: None, '__getitem__': lambda _s, k: 100})()

        def set_st(text, value=None, maximum=None, busy=None):
            pct = (float(value) / max(1.0, float(maximum or 100)) * 100.0) if (value is not None and maximum) else (
                (float(value) / max(1.0, float(getattr(set_st, '_max', 100))) * 100.0) if value is not None else 0.0
            )
            if maximum is not None:
                set_st._max = maximum
            self._emit_status(text, pct, bool(busy))

        adapter.set_status = set_st

        def on_finish(tp, res, cancelled):
            captured['finished'] = True
            captured['cancelled'] = cancelled
            captured['target_path'] = tp
            captured['result'] = res

        adapter.finish = on_finish

        try:
            adapter.extract_files(project_path, specs, base_target_path, extract_class, filter_text)
        finally:
            self._running = False
            res = captured['result']
            tp = captured['target_path']
            cancelled = captured['cancelled']
            finished = captured['finished']
            if finished and res is not None:
                total = len(res.copied) + res.extra_count
                warns = res.check_count()
                if cancelled:
                    banner_text = f"작업이 취소되었습니다 — 그때까지 {total}개 추출됨 ({os.path.basename(tp)}/)"
                    status_text = f"취소됨 · {os.path.basename(tp)}/"
                elif warns:
                    banner_text = f"추출 완료 ({total}개) · 확인 필요 {warns}건 — 아래 '확인 필요' 탭에서 점검하세요"
                    status_text = f"완료 · {os.path.basename(tp)}/ ({total}개 추출 · 확인 필요 {warns}건)"
                else:
                    banner_text = f"추출 완료! 총 {total}개 파일이 안전하게 패키징되었습니다 ({os.path.basename(tp)}/)"
                    status_text = f"완료 · {os.path.basename(tp)}/ ({total}개 추출)"
                payload = {
                    'finished': True,
                    'cancelled': cancelled,
                    'had_error': False,
                    'target_path': tp,
                    'manifest_text': adapter._last_manifest_text,
                    'status_text': status_text,
                    'banner_text': banner_text,
                    'result': {
                        'items': res.structured_items,
                        'total_extract': total,
                        'orig_count': len(res.copied),
                        'webinf_count': res.extra_count,
                        'deleted_count': len(res.deleted),
                        'filtered_count': len(res.filtered_out),
                        'warn_count': warns,
                        'missing_count': len(res.missing),
                        'local_changed_count': len(res.local_changed),
                        'rev_mismatch_count': len(res.rev_mismatch),
                        'stale_class_count': len(res.stale_class),
                        'bundle_tree': build_bundle_tree(res.structured_items, os.path.basename(tp) or 'DEPLOY'),
                    },
                }
            else:
                payload = {
                    'finished': False,
                    'cancelled': cancelled,
                    'had_error': True,
                    'status_text': '중단됨 — 진행 로그를 확인하세요',
                }
            self._eval_js(f"window.__onComplete && window.__onComplete({json.dumps(payload, ensure_ascii=False)})")


def run_webview_app():
    """PyWebView(Edge WebView2)로 시안 B Swiss Editorial UI를 네이티브 창으로 실행"""
    import webview
    ui_path = get_ui_index_path()
    if not os.path.exists(ui_path):
        return False

    bridge = WebViewBridge()
    win = webview.create_window(
        APP_TITLE,
        url=os.path.abspath(ui_path),
        js_api=bridge,
        width=1120,
        height=740,
        min_size=(940, 620),
        background_color='#F6F5F0',
    )
    bridge.attach(win)

    def _on_shown():
        bridge.apply_native_titlebar()

    try:
        win.events.shown += _on_shown
    except Exception:
        pass
    webview.start(gui='edgechromium' if sys.platform == 'win32' else None, http_server=True)
    return True


def enable_dpi_awareness():
    """Windows 고해상도(Per-Monitor V2) DPI 인식을 켜서 텍스트와 테두리를 또렷하게 유지"""
    if sys.platform != 'win32':
        return
    try:
        import ctypes
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 (-4)
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            import ctypes
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


if __name__ == "__main__":
    enable_dpi_awareness()
    launched = False
    if os.path.exists(get_ui_index_path()):
        try:
            launched = run_webview_app()
        except Exception:
            launched = False
    if not launched:
        load_bundled_fonts()
        root = tk.Tk()
        app = SVNExtractorApp(root)
        root.mainloop()
