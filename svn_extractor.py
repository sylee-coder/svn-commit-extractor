import json
import os
import sys
import subprocess
import shutil
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, font as tkfont
import threading
import datetime
import fnmatch
import re
import xml.etree.ElementTree as ET

APP_TITLE = "SVN 커밋 파일 자동 추출 프로그램"
FILTER_HINT = "예) *.java  ·  *.jsp; *.js  ·  loginTotal.jsp  ·  제외는 앞에 ! (!*.css)  ·  비우면 전체"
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

# 화면 색 — 한곳에서 바꿀 수 있게 모아 둔다
C = {
    'bg': '#11161f', 'card': '#1a212d', 'field': '#131924', 'border': '#2a3342', 'field_border': '#3a4557',
    'soft': '#202836',
    'text': '#e6edf6', 'sub': '#9aa7b8', 'muted': '#6b7789',
    'accent': '#3b82f6', 'accent_hover': '#2563eb', 'accent_soft': '#1e2f4d', 'accent_soft_hover': '#26406a',
    'accent_text': '#7cb0ff',
    'ok': '#22c55e', 'warn': '#f59e0b', 'error': '#ef4444', 'error_hover': '#dc2626',
    'header': '#0b0f16', 'header_sub': '#8b98aa', 'header_accent': '#60a5fa',
    'console': '#0b0f16', 'console_text': '#cbd5e1', 'console_select': '#1e3a8a',
}

# 로그 색 태그 (어두운 로그 창 배경용)
LOG_TAG_COLORS = {'error': '#f87171', 'warn': '#fbbf24', 'extra': '#60a5fa', 'skip': '#64748b', 'done': '#4ade80'}


def set_dark_titlebar(window):
    """Windows 10/11 제목 표시줄도 어둡게 (지원하지 않는 Windows 에서는 그대로 둔다)"""
    if sys.platform != 'win32':
        return
    try:
        import ctypes
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        value = ctypes.c_int(1)
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (구 빌드는 19)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                break
    except Exception:
        pass


def make_card(parent, padding):
    """흰 카드(1px 테두리)를 만들어 (바깥 틀, 안쪽 ttk 프레임) 을 돌려준다"""
    outer = tk.Frame(parent, background=C['card'], highlightthickness=1,
                     highlightbackground=C['border'], highlightcolor=C['border'])
    inner = ttk.Frame(outer, style='Card.TFrame', padding=padding)
    inner.pack(fill=tk.BOTH, expand=True)
    return outer, inner



def get_svn_path():
    """PyInstaller 환경에서도 svn.exe 경로를 찾을 수 있도록 처리"""
    if getattr(sys, 'frozen', False):
        base_path = sys._MEIPASS
    else:
        base_path = os.path.dirname(os.path.abspath(__file__))

    svn_exe_path = os.path.join(base_path, 'bin', 'svn.exe')
    return svn_exe_path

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
    svn은 파이프로 출력할 때 메시지를 시스템 코드페이지(한국어 Windows는 CP949)로 내보낸다."""
    creationflags = 0
    if sys.platform == 'win32':
        creationflags = getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)

    process = subprocess.Popen(
        [svn_exe] + args,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=creationflags
    )
    stdout, stderr = process.communicate()
    err_encoding = 'mbcs' if sys.platform == 'win32' else 'utf-8'
    return process.returncode, stdout, stderr.decode(err_encoding, errors='replace')

def parse_revision_input(text):
    """리비전 입력을 [(시작, 끝), ...] 로 변환 (시작 리비전 포함, 시작 순 정렬). 형식이 틀리면 None.
    허용 형식: 27376 / 27376:27387 / 27376,27387 / 27376,27380:27385 (섞어 쓰기 가능)"""
    specs = []
    for part in text.replace(' ', '').split(','):
        bounds = part.split(':')
        if len(bounds) > 2 or not all(b.isascii() and b.isdigit() and int(b) > 0 for b in bounds):
            return None
        start, end = int(bounds[0]), int(bounds[-1])
        specs.append((min(start, end), max(start, end)))
    return sorted(specs)

def parse_file_filter(text):
    """필터 입력을 (포함 패턴 목록, 제외 패턴 목록) 으로 변환. 패턴은 소문자, 경로 구분자는 '/'.
    ';' 또는 ',' 로 구분하고(파일 이름에 공백이 있을 수 있어 공백으로는 나누지 않음), 앞에 '!' 를 붙이면 제외.
    'java', '.java' 처럼 확장자만 적으면 '*.java', 'pub/web/' 처럼 '/' 로 끝나면 그 폴더 아래 전체."""
    includes, excludes = [], []
    for raw in text.replace(',', ';').split(';'):
        raw = raw.strip()
        exclude = raw.startswith('!')
        pattern = raw.lstrip('!').strip().replace('\\', '/').lower()
        if not pattern:
            continue
        if not any(c in pattern for c in '*?[/') and '.' not in pattern.lstrip('.'):
            pattern = '*.' + pattern.lstrip('.')
        if pattern.endswith('/'):
            pattern += '*'
        (excludes if exclude else includes).append(pattern)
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

def parse_date(text):
    """'YYYY-MM-DD' 를 date 로 변환. 형식이나 날짜가 틀리면 None"""
    text = text.strip()
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', text):
        return None
    try:
        return datetime.date.fromisoformat(text)
    except ValueError:
        return None

def parse_svn_log(xml_bytes, start, end, tz=None):
    """svn log --xml -v 출력에서 커밋 시각(PC 시간대 기준) 날짜가 start~end 안인 커밋만 리비전 내림차순으로 반환.
    svn 은 날짜 범위 앞에 '시작 시각 직전 리비전'을 끼워 주고 시각은 UTC 로 주므로, 시간대를 바꿔 다시 거른다."""
    commits = []
    for elem in ET.fromstring(xml_bytes).iter('logentry'):
        date_text = elem.findtext('date')
        if not date_text:
            continue
        time = datetime.datetime.fromisoformat(date_text.strip().replace('Z', '+00:00')).astimezone(tz)
        if not (start <= time.date() <= end):
            continue
        commits.append({
            'revision': int(elem.get('revision')),
            'author': elem.findtext('author') or '',
            'time': time,
            'message': elem.findtext('msg') or '',
            'paths': [(p.get('action'), (p.text or '').strip()) for p in elem.iter('path')],
        })
    commits.sort(key=lambda c: c['revision'], reverse=True)
    return commits


class ExtractResult:
    """한 번의 추출 작업 결과 집계"""
    def __init__(self):
        self.copied = []          # (상태 문자 A/M/R, 상대 경로)
        self.extra_count = 0      # WEB-INF/classes 쪽으로 추가 복사한 파일 수
        self.deleted = []         # (상대 경로, 서버 WEB-INF/classes 쪽 대응 경로 또는 None)
        self.props_only = []      # 속성만 바뀐 파일
        self.filtered_out = []    # 파일 필터로 제외된 파일
        self.missing = []         # (파일, 사유)
        self.local_changed = []   # (상대 경로, svn 상태)
        self.rev_mismatch = []    # (상대 경로, 설명)
        self.stale_class = []     # .class 가 .java 보다 오래된 .java 상대 경로

    def check_count(self):
        return len(self.missing) + len(self.local_changed) + len(self.rev_mismatch) + len(self.stale_class)


class ThinProgress(tk.Canvas):
    """얇은 진행 막대. ttk.Progressbar 에서 쓰던 것(config 의 mode/maximum/value, start, stop, ['value'])만 같은 방식으로 받는다.
    ttk 막대는 clam 테마에서 두께를 줄일 수 없어 직접 그린다."""
    PROGRESS_KEYS = ('mode', 'maximum', 'value')

    def __init__(self, parent, height):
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

    def start(self, interval=12):
        self.stop()
        self._tick(interval)

    def _tick(self, interval):
        self._pos = (self._pos + 0.012) % 1.0
        self._draw()
        self._job = self.after(interval, lambda: self._tick(interval))

    def stop(self):
        """ttk.Progressbar.stop 처럼 값도 0으로 되돌린다"""
        if self._job:
            self.after_cancel(self._job)
            self._job = None
        self._opts['value'] = 0
        self._draw()

    def _draw(self):
        self.delete('bar')
        width, height = self.winfo_width(), self.winfo_height()
        if self._opts['mode'] == 'indeterminate':
            seg = width * 0.25
            x0 = self._pos * (width + seg) - seg
            x1 = x0 + seg
        else:
            x0, x1 = 0, width * min(1.0, float(self._opts['value']) / max(1, float(self._opts['maximum'])))
        if x1 > x0:
            self.create_rectangle(x0, 0, x1, height, fill=C['accent'], width=0, tags='bar')


class HistoryDialog:
    """기간을 지정해 커밋 목록을 보고, 체크한 리비전을 메인 창의 기존 추출 흐름으로 넘기는 창"""
    CHECKED, UNCHECKED = '☑', '☐'

    def __init__(self, app, project_path):
        self.app = app
        self.project_path = project_path
        self.commits = []
        self.checked = set()
        self._query_seq = 0

        px = app.px
        fam = app.font_family
        self.win = tk.Toplevel(app.root)
        self.win.title("SVN 커밋 히스토리")
        self.win.transient(app.root)
        self.win.configure(background=C['bg'])
        self.win.geometry(f"{px(880)}x{px(660)}")
        self.win.minsize(px(660), px(480))

        body = ttk.Frame(self.win, padding=(px(16), px(14), px(16), px(14)))
        body.pack(fill=tk.BOTH, expand=True)
        body.columnconfigure(0, weight=1)

        # 기간 카드
        card, top = make_card(body, (px(14), px(10), px(14), px(10)))
        card.grid(row=0, column=0, sticky=tk.EW)
        today = datetime.date.today().isoformat()
        self.var_start = tk.StringVar(value=today)
        self.var_end = tk.StringVar(value=today)
        ttk.Label(top, text="기간", style='Field.TLabel').pack(side=tk.LEFT, padx=(0, px(10)))
        for var in (self.var_start, self.var_end):
            entry = ttk.Entry(top, textvariable=var, width=11)
            entry.pack(side=tk.LEFT)
            entry.bind('<Return>', lambda e: self.query())
            if var is self.var_start:
                ttk.Label(top, text="~", style='Card.TLabel').pack(side=tk.LEFT, padx=px(6))
        for label, back in (("오늘", 0), ("어제", 1), ("최근 7일", 6)):
            ttk.Button(top, text=label, style='Chip.TButton',
                       command=lambda b=back: self._quick_range(b)).pack(side=tk.LEFT, padx=(px(6), 0))
        ttk.Button(top, text="조회", style='Primary.TButton', command=self.query).pack(side=tk.RIGHT)

        # 커밋 목록 카드
        card, list_frame = make_card(body, 0)
        card.grid(row=1, column=0, sticky=tk.NSEW, pady=(px(10), 0))
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(0, weight=1)
        body.rowconfigure(1, weight=3)
        columns = (('check', '', 40, tk.CENTER), ('rev', '리비전', 74, tk.CENTER), ('time', '시각', 100, tk.CENTER),
                   ('author', '작성자', 100, tk.W), ('msg', '메시지', 400, tk.W), ('files', '파일', 50, tk.CENTER))
        self.tree = ttk.Treeview(list_frame, columns=[c[0] for c in columns], show='headings',
                                 selectmode='browse', style='History.Treeview')
        for key, title, width, anchor in columns:
            self.tree.heading(key, text=title, anchor=tk.W if anchor == tk.W else tk.CENTER)
            self.tree.column(key, width=px(width), anchor=anchor, stretch=(key == 'msg'))
        self.tree.tag_configure('odd', background=C['soft'])
        self.tree.tag_configure('on', foreground=C['accent_text'])
        self.tree.grid(row=0, column=0, sticky=tk.NSEW)
        scroll = ttk.Scrollbar(list_frame, command=self.tree.yview)
        scroll.grid(row=0, column=1, sticky=tk.NS)
        self.tree['yscrollcommand'] = scroll.set
        self.tree.bind('<Button-1>', self._on_click)
        self.tree.bind('<Double-1>', self._on_double_click)
        self.tree.bind('<space>', lambda e: self._toggle(self.tree.focus()))
        self.tree.bind('<<TreeviewSelect>>', lambda e: self._show_detail())

        # 선택 버튼 / 상태 줄
        mid = ttk.Frame(body)
        mid.grid(row=2, column=0, sticky=tk.EW, pady=(px(8), 0))
        ttk.Button(mid, text="전체 선택", style='Small.TButton', command=lambda: self._set_all(True)).pack(side=tk.LEFT)
        ttk.Button(mid, text="전체 해제", style='Small.TButton',
                   command=lambda: self._set_all(False)).pack(side=tk.LEFT, padx=(px(6), 0))
        self.label_status = ttk.Label(mid, text="", style='Status.TLabel')
        self.label_status.pack(side=tk.RIGHT)

        # 선택한 커밋 상세 카드
        card, detail_frame = make_card(body, (px(14), px(10), px(14), px(12)))
        card.grid(row=3, column=0, sticky=tk.NSEW, pady=(px(10), 0))
        detail_frame.columnconfigure(0, weight=1)
        detail_frame.rowconfigure(1, weight=1)
        body.rowconfigure(3, weight=2)
        ttk.Label(detail_frame, text="선택한 커밋", style='CardTitle.TLabel').grid(row=0, column=0, sticky=tk.W, pady=(0, px(6)))
        self.text_detail = tk.Text(detail_frame, height=7, wrap=tk.NONE, state=tk.DISABLED,
                                   font=(fam, 9), relief=tk.FLAT, borderwidth=0, highlightthickness=0,
                                   background=C['soft'], foreground=C['text'], padx=px(10), pady=px(8))
        self.text_detail.grid(row=1, column=0, sticky=tk.NSEW)
        self.text_detail.tag_configure('head', font=(fam, 9, 'bold'), foreground=C['accent_text'])
        self.text_detail.tag_configure('path', foreground=C['sub'])
        detail_scroll = ttk.Scrollbar(detail_frame, command=self.text_detail.yview)
        detail_scroll.grid(row=1, column=1, sticky=tk.NS)
        self.text_detail['yscrollcommand'] = detail_scroll.set

        # 추출 / 닫기
        bottom = ttk.Frame(body)
        bottom.grid(row=4, column=0, sticky=tk.EW, pady=(px(12), 0))
        ttk.Button(bottom, text="닫기", command=self.win.destroy).pack(side=tk.RIGHT)
        self.btn_extract = ttk.Button(bottom, text="체크한 0건 추출", style='Run.TButton',
                                      command=self.extract_checked, state=tk.DISABLED)
        self.btn_extract.pack(side=tk.RIGHT, padx=(0, px(8)))
        ttk.Label(bottom, text="체크 칸 클릭 · 스페이스 · 더블클릭으로 체크", style='Status.TLabel').pack(side=tk.LEFT)

        self.win.bind('<Escape>', lambda e: self.win.destroy())
        set_dark_titlebar(self.win)
        self.win.grab_set()
        self.query()

    def _set_status(self, text, error=False):
        self.label_status.config(text=text, foreground=C['error'] if error else '')

    def _update_count(self):
        k = len(self.checked)
        self._set_status(f"{len(self.commits)}건 중 {k}건 체크")
        self.btn_extract.config(text=f"체크한 {k}건 추출", state=tk.NORMAL if k else tk.DISABLED)

    def _quick_range(self, days_back):
        today = datetime.date.today()
        self.set_range(today - datetime.timedelta(days=days_back), today)

    def set_range(self, start, end):
        self.var_start.set(start.isoformat())
        self.var_end.set(end.isoformat())
        self.query()

    def query(self):
        start, end = parse_date(self.var_start.get()), parse_date(self.var_end.get())
        if start is None or end is None:
            self._set_status("날짜 형식은 YYYY-MM-DD 입니다", error=True)
            return
        if start > end:
            self._set_status("시작 날짜가 끝 날짜보다 늦습니다", error=True)
            return

        self._query_seq += 1
        seq = self._query_seq
        self._set_status("조회 중...")
        self.btn_extract.config(state=tk.DISABLED)

        svn_exe = get_svn_path()
        if not os.path.exists(svn_exe):
            svn_exe = 'svn'
        # svn 이 날짜를 어느 시간대로 해석하든 빠지지 않도록 하루씩 넓혀 묻고, 기간은 parse_svn_log 에서 다시 거른다
        rev_range = f"{{{start - datetime.timedelta(days=1)}}}:{{{end + datetime.timedelta(days=2)}}}"

        def work():
            try:
                rc, stdout, stderr = run_svn(svn_exe, ['log', '--xml', '-v', '-r', rev_range], self.project_path)
                if rc != 0:
                    outcome = (None, (stderr.strip().splitlines() or ["svn log 실패"])[0])
                else:
                    outcome = (parse_svn_log(stdout, start, end), None)
            except Exception as e:
                outcome = (None, f"조회 실패: {e}")
            self.app.root.after(0, lambda: self._show_result(seq, *outcome))

        threading.Thread(target=work, daemon=True).start()

    def _show_result(self, seq, commits, error):
        if seq != self._query_seq or not self.win.winfo_exists():
            return  # 더 새 조회가 있거나 창이 닫혔다
        self.commits = commits or []
        self.checked.clear()
        self.tree.delete(*self.tree.get_children())
        self._show_detail()
        if error:
            self._set_status(error, error=True)
            self.btn_extract.config(text="체크한 0건 추출", state=tk.DISABLED)
            return
        for index, c in enumerate(self.commits):
            first_line = c['message'].strip().splitlines()[0] if c['message'].strip() else ''
            self.tree.insert('', tk.END, iid=str(c['revision']), tags=('odd',) if index % 2 else (), values=(
                self.UNCHECKED, c['revision'], c['time'].strftime('%m-%d %H:%M'),
                c['author'], first_line, len(c['paths'])))
        if self.commits:
            self._update_count()
        else:
            self._set_status("기간 안에 커밋이 없습니다")
            self.btn_extract.config(text="체크한 0건 추출", state=tk.DISABLED)

    def _toggle(self, iid):
        if not iid:
            return
        rev = int(iid)
        if rev in self.checked:
            self.checked.discard(rev)
        else:
            self.checked.add(rev)
        self._paint_row(iid)
        self._update_count()

    def _paint_row(self, iid):
        """체크 표시와 줄 색(체크된 줄은 파란 글씨)을 맞춘다"""
        on = int(iid) in self.checked
        self.tree.set(iid, 'check', self.CHECKED if on else self.UNCHECKED)
        tags = [t for t in self.tree.item(iid, 'tags') if t != 'on']
        self.tree.item(iid, tags=tags + ['on'] if on else tags)

    def _set_all(self, on):
        self.checked = {c['revision'] for c in self.commits} if on else set()
        for iid in self.tree.get_children():
            self._paint_row(iid)
        if self.commits:
            self._update_count()

    def _on_click(self, event):
        if self.tree.identify_region(event.x, event.y) == 'cell' and self.tree.identify_column(event.x) == '#1':
            self._toggle(self.tree.identify_row(event.y))

    def _on_double_click(self, event):
        # 체크 칸은 한 번 클릭으로 이미 바뀌므로 다른 칸 더블클릭만 토글
        if self.tree.identify_region(event.x, event.y) == 'cell' and self.tree.identify_column(event.x) != '#1':
            self._toggle(self.tree.identify_row(event.y))

    def _show_detail(self):
        selected = self.tree.selection()
        commit = next((c for c in self.commits if selected and str(c['revision']) == selected[0]), None)
        self.text_detail.config(state=tk.NORMAL)
        self.text_detail.delete('1.0', tk.END)
        if commit:
            self.text_detail.insert(tk.END, f"r{commit['revision']}  ·  {commit['author']}  ·  "
                                            f"{commit['time'].strftime('%Y-%m-%d %H:%M:%S')}\n", 'head')
            self.text_detail.insert(tk.END, commit['message'].strip() + "\n\n")
            for action, path in commit['paths']:
                self.text_detail.insert(tk.END, f"  {action}  {path}\n", 'path')
        self.text_detail.config(state=tk.DISABLED)

    def extract_checked(self):
        if getattr(self.app, '_running', False):
            self._set_status("추출이 진행 중입니다", error=True)
            return
        if not self.checked:
            return
        self.app.var_revision.set(','.join(str(r) for r in sorted(self.checked)))
        self.win.destroy()
        self.app.run_extraction_thread()


class SVNExtractorApp:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)

        # 고해상도 화면에서도 같은 비율로 보이도록 픽셀 값을 DPI 배율로 키운다
        self.scale = max(1.0, root.winfo_fpixels('1i') / 96.0)
        self.root.geometry(f"{self.px(860)}x{self.px(860)}")
        self.root.minsize(self.px(700), self.px(680))

        self._cancel_event = threading.Event()
        self._log_lines = []
        self._last_log_tag = None
        self._last_target_path = None

        self.setup_style()
        self.create_widgets()
        set_dark_titlebar(self.root)
        self.load_config()
        self.entry_revision.focus_set()

    def px(self, value):
        return int(round(value * self.scale))

    def setup_style(self):
        if sys.platform == 'win32':
            for name in ('TkDefaultFont', 'TkTextFont', 'TkMenuFont', 'TkHeadingFont', 'TkCaptionFont'):
                tkfont.nametofont(name).configure(family='Malgun Gothic', size=10)
        family = tkfont.nametofont('TkDefaultFont').cget('family')
        self.font_family = family
        px = self.px
        self.root.configure(background=C['bg'])

        style = ttk.Style(self.root)
        style.theme_use('clam')  # 색을 마음대로 바꿀 수 있는 테마
        style.configure('.', background=C['bg'], foreground=C['text'], font=(family, 10),
                        bordercolor=C['border'], focuscolor=C['accent'], troughcolor=C['soft'])
        style.configure('Card.TFrame', background=C['card'])
        style.configure('Header.TFrame', background=C['header'])
        style.configure('Card.TLabel', background=C['card'])
        style.configure('CardTitle.TLabel', background=C['card'], font=(family, 11, 'bold'))
        style.configure('Field.TLabel', background=C['card'], foreground=C['sub'], font=(family, 9, 'bold'))
        style.configure('Hint.TLabel', background=C['card'], foreground=C['muted'], font=(family, 9))
        style.configure('FilterOn.TLabel', background=C['card'], foreground=C['warn'], font=(family, 9, 'bold'))
        style.configure('Status.TLabel', foreground=C['sub'], font=(family, 9))
        style.configure('HeaderTitle.TLabel', background=C['header'], foreground='#ffffff', font=(family, 15, 'bold'))
        style.configure('HeaderSub.TLabel', background=C['header'], foreground=C['header_sub'], font=(family, 9))
        style.configure('HeaderBadge.TLabel', background=C['header'], foreground=C['header_accent'], font=(family, 9, 'bold'))

        # 입력칸: 포커스를 받으면 테두리가 파랗게
        style.configure('TEntry', fieldbackground=C['field'], foreground=C['text'], bordercolor=C['field_border'],
                        lightcolor=C['field'], darkcolor=C['field'], insertcolor=C['text'],
                        selectbackground=C['accent'], selectforeground='#ffffff', padding=(px(8), px(5)))
        style.map('TEntry', bordercolor=[('focus', C['accent'])], lightcolor=[('focus', C['accent_soft'])])

        def button(name, bg, fg, hover, border=None, font=None, pad=(14, 6)):
            style.configure(name, background=bg, foreground=fg, bordercolor=border or bg, lightcolor=bg, darkcolor=bg,
                            focuscolor=bg, focusthickness=0, padding=(px(pad[0]), px(pad[1])),
                            font=font or (family, 10), anchor=tk.CENTER)
            style.map(name,
                      background=[('disabled', C['border']), ('pressed', hover), ('active', hover)],
                      lightcolor=[('disabled', C['border']), ('active', hover)],
                      darkcolor=[('disabled', C['border']), ('active', hover)],
                      bordercolor=[('disabled', C['border'])],
                      foreground=[('disabled', C['muted'])])

        button('TButton', C['soft'], C['text'], C['border'], border=C['field_border'])
        button('Small.TButton', C['soft'], C['text'], C['border'], border=C['field_border'], font=(family, 9), pad=(10, 3))
        button('Primary.TButton', C['accent'], '#ffffff', C['accent_hover'], font=(family, 10, 'bold'))
        button('Run.TButton', C['accent'], '#ffffff', C['accent_hover'], font=(family, 10, 'bold'), pad=(26, 8))
        button('Cancel.TButton', C['error'], '#ffffff', C['error_hover'], font=(family, 10, 'bold'), pad=(26, 8))
        button('Chip.TButton', C['accent_soft'], C['accent_text'], C['accent_soft_hover'], font=(family, 9, 'bold'), pad=(12, 4))
        style.configure('TSeparator', background=C['border'])

        self._check_images = (self._make_check_image(False), self._make_check_image(True))
        style.element_create('Check.indicator', 'image', self._check_images[0],
                             ('selected', self._check_images[1]), sticky='w')
        style.layout('TCheckbutton', [('Checkbutton.padding', {'sticky': 'nswe', 'children': [
            ('Check.indicator', {'side': 'left', 'sticky': ''}),
            ('Checkbutton.label', {'side': 'left', 'sticky': 'nswe'})]})])
        style.configure('TCheckbutton', background=C['card'], focuscolor=C['card'])
        style.map('TCheckbutton', background=[('active', C['card'])])

        for orient in ('Vertical', 'Horizontal'):
            style.configure(f'{orient}.TScrollbar', background=C['field_border'], troughcolor=C['card'], bordercolor=C['card'],
                            lightcolor=C['field_border'], darkcolor=C['field_border'], arrowcolor=C['sub'], gripcount=0)
            style.map(f'{orient}.TScrollbar', background=[('active', C['muted'])])
        style.configure('Dark.Vertical.TScrollbar', background='#334155', troughcolor=C['console'],
                        bordercolor=C['console'], lightcolor='#334155', darkcolor='#334155', arrowcolor=C['muted'])
        style.map('Dark.Vertical.TScrollbar', background=[('active', '#475569')])

        style.configure('History.Treeview', background=C['card'], fieldbackground=C['card'], foreground=C['text'],
                        bordercolor=C['card'], lightcolor=C['card'], darkcolor=C['card'], rowheight=px(28))
        style.map('History.Treeview', background=[('selected', C['accent_soft'])], foreground=[('selected', C['text'])])
        style.configure('History.Treeview.Heading', background=C['soft'], foreground=C['sub'], font=(family, 9, 'bold'),
                        bordercolor=C['border'], lightcolor=C['soft'], darkcolor=C['soft'], relief=tk.FLAT,
                        padding=(px(6), px(6)))
        style.map('History.Treeview.Heading', background=[('active', C['border'])])

    def _make_check_image(self, checked):
        """체크박스 그림 (오른쪽에 글자와의 간격만큼 투명 여백)"""
        size, gap = self.px(16), self.px(8)
        img = tk.PhotoImage(width=size + gap, height=size)
        img.put(C['accent'] if checked else C['field_border'], to=(0, 0, size, size))
        img.put(C['accent'] if checked else C['field'], to=(1, 1, size - 1, size - 1))
        if checked:
            pen = max(2, size // 8)
            points = [(0.24, 0.52), (0.43, 0.71), (0.78, 0.31)]
            for (x1, y1), (x2, y2) in zip(points, points[1:]):
                steps = size * 2
                for i in range(steps + 1):
                    x = int((x1 + (x2 - x1) * i / steps) * size)
                    y = int((y1 + (y2 - y1) * i / steps) * size)
                    img.put('#ffffff', to=(x, y, min(size - 1, x + pen), min(size - 1, y + pen)))
        return img

    def create_widgets(self):
        px = self.px

        # 머리 띠
        header = ttk.Frame(self.root, style='Header.TFrame', padding=(px(24), px(16), px(24), px(16)))
        header.pack(fill=tk.X)
        title_row = ttk.Frame(header, style='Header.TFrame')
        title_row.pack(fill=tk.X)
        ttk.Label(title_row, text="SVN 커밋 파일 추출", style='HeaderTitle.TLabel').pack(side=tk.LEFT)
        ttk.Label(title_row, text="WORKING COPY → 배포 폴더", style='HeaderBadge.TLabel').pack(side=tk.RIGHT)
        ttk.Label(header, text="리비전에서 바뀐 파일을 Working Copy에서 찾아 배포용 폴더로 모읍니다.",
                  style='HeaderSub.TLabel').pack(anchor=tk.W, pady=(px(4), 0))

        main = ttk.Frame(self.root, padding=(px(20), px(16), px(20), px(16)))
        main.pack(fill=tk.BOTH, expand=True)
        main.columnconfigure(0, weight=1)

        # 작업 설정 카드
        card, settings = make_card(main, (px(18), px(14), px(18), px(14)))
        card.grid(row=0, column=0, sticky=tk.EW)
        settings.columnconfigure(1, weight=1)
        ttk.Label(settings, text="작업 설정", style='CardTitle.TLabel').grid(
            row=0, column=0, columnspan=3, sticky=tk.W, pady=(0, px(8)))

        self.var_project_path = tk.StringVar()
        self.var_revision = tk.StringVar()
        self.var_target_path = tk.StringVar()
        self.var_extract_class = tk.BooleanVar(value=True)
        self.var_filter = tk.StringVar()

        def field_label(row, text):
            ttk.Label(settings, text=text, style='Field.TLabel').grid(
                row=row, column=0, sticky=tk.W, padx=(0, px(16)), pady=(px(5), 0))

        def side_button(row, text, command, style='TButton'):
            ttk.Button(settings, text=text, command=command, style=style, width=8).grid(
                row=row, column=2, sticky=tk.EW, padx=(px(8), 0), pady=(px(5), 0))

        field_label(1, "프로젝트 경로")
        ttk.Entry(settings, textvariable=self.var_project_path).grid(row=1, column=1, sticky=tk.EW, pady=(px(5), 0))
        side_button(1, "찾아보기", self.browse_project_path)

        field_label(2, "리비전")
        self.entry_revision = ttk.Entry(settings, textvariable=self.var_revision)
        self.entry_revision.grid(row=2, column=1, sticky=tk.EW, pady=(px(5), 0))
        self.entry_revision.bind('<Return>', lambda e: self.on_run_key())
        side_button(2, "히스토리", self.open_history, style='Chip.TButton')
        ttk.Label(settings, text="예) 27376   ·   범위 27376:27387   ·   여러 개 27376,27387   ·   모르면 히스토리에서 고르기",
                  style='Hint.TLabel').grid(row=3, column=1, columnspan=2, sticky=tk.W, pady=(px(3), px(4)))

        field_label(4, "파일 필터")
        entry_filter = ttk.Entry(settings, textvariable=self.var_filter)
        entry_filter.grid(row=4, column=1, sticky=tk.EW, pady=(px(5), 0))
        entry_filter.bind('<Return>', lambda e: self.on_run_key())
        side_button(4, "지우기", lambda: self.var_filter.set(""))
        self.label_filter_hint = ttk.Label(settings, text=FILTER_HINT, style='Hint.TLabel')
        self.label_filter_hint.grid(row=5, column=1, columnspan=2, sticky=tk.W, pady=(px(3), px(4)))
        self.var_filter.trace_add('write', lambda *args: self._update_filter_hint())

        field_label(6, "저장 위치")
        ttk.Entry(settings, textvariable=self.var_target_path).grid(row=6, column=1, sticky=tk.EW, pady=(px(5), 0))
        side_button(6, "찾아보기", self.browse_target_path)

        ttk.Separator(settings).grid(row=7, column=0, columnspan=3, sticky=tk.EW, pady=(px(12), px(10)))
        ttk.Checkbutton(settings, text="WEB-INF/classes 결과물(.class, XML·properties 등 리소스)도 함께 추출",
                        variable=self.var_extract_class).grid(row=8, column=0, columnspan=3, sticky=tk.W)

        # 실행 / 결과 폴더 / 진행 상태
        actions = ttk.Frame(main)
        actions.grid(row=1, column=0, sticky=tk.EW, pady=(px(14), 0))
        actions.columnconfigure(2, weight=1)
        self.btn_run = ttk.Button(actions, text="실행", style='Run.TButton', command=self.run_extraction_thread)
        self.btn_run.grid(row=0, column=0)
        self.btn_open = ttk.Button(actions, text="결과 폴더 열기", command=self.open_last_folder, state=tk.DISABLED)
        self.btn_open.grid(row=0, column=1, padx=(px(8), 0), sticky=tk.NS)
        self.var_status = tk.StringVar(value="대기 중")
        ttk.Label(actions, textvariable=self.var_status, style='Status.TLabel', anchor=tk.E).grid(
            row=0, column=2, sticky=tk.EW, padx=(px(12), 0))

        self.progress = ThinProgress(main, height=px(5))
        self.progress.grid(row=2, column=0, sticky=tk.EW, pady=(px(12), 0))

        # 진행 로그 카드 (어두운 콘솔)
        card, log_card = make_card(main, (px(14), px(10), px(14), px(14)))
        card.grid(row=3, column=0, sticky=tk.NSEW, pady=(px(12), 0))
        main.rowconfigure(3, weight=1)
        log_card.columnconfigure(0, weight=1)
        log_card.rowconfigure(1, weight=1)
        ttk.Label(log_card, text="진행 로그", style='CardTitle.TLabel').grid(row=0, column=0, sticky=tk.W)
        ttk.Label(log_card, text="Ctrl+A 전체 선택 · Ctrl+C 복사", style='Hint.TLabel').grid(row=0, column=0, sticky=tk.E)

        console = tk.Frame(log_card, background=C['console'])
        console.grid(row=1, column=0, sticky=tk.NSEW, pady=(px(8), 0))
        console.columnconfigure(0, weight=1)
        console.rowconfigure(0, weight=1)
        self.text_log = tk.Text(
            console, height=10, wrap=tk.WORD, state=tk.DISABLED,
            font=(self.font_family, 9), relief=tk.FLAT, borderwidth=0, highlightthickness=0,
            background=C['console'], foreground=C['console_text'], insertbackground=C['console_text'],
            selectbackground=C['console_select'], selectforeground='#ffffff',
            padx=px(12), pady=px(10), spacing1=px(2), spacing3=px(2)
        )
        self.text_log.grid(row=0, column=0, sticky=tk.NSEW)
        scrollbar = ttk.Scrollbar(console, command=self.text_log.yview, style='Dark.Vertical.TScrollbar')
        scrollbar.grid(row=0, column=1, sticky=tk.NS)
        self.text_log['yscrollcommand'] = scrollbar.set

        for tag, color in LOG_TAG_COLORS.items():
            self.text_log.tag_configure(tag, foreground=color)
        self.text_log.tag_configure('done', font=(self.font_family, 9, 'bold'))
        # 읽기 전용 상태에서도 클릭하면 포커스를 받아 Ctrl+C / Ctrl+A 가 동작하도록
        self.text_log.bind('<1>', lambda e: self.text_log.focus_set(), add='+')
        self.text_log.bind('<Control-a>', self._select_all_log)
        self.text_log.bind('<Control-A>', self._select_all_log)

        # 결과 요약 (작업이 끝나면 숫자 카드로 채운다)
        self.summary_frame = ttk.Frame(main)
        self.summary_frame.grid(row=4, column=0, sticky=tk.EW, pady=(px(12), 0))

    def _clear_summary(self):
        for child in self.summary_frame.winfo_children():
            child.destroy()
        for col in range(8):
            self.summary_frame.columnconfigure(col, weight=0)

    def _show_summary(self, result, cancelled):
        """결과 요약을 숫자 카드로 보여 준다"""
        self._clear_summary()
        px, fam = self.px, self.font_family
        checks = result.check_count()
        items = [("총 추출", len(result.copied) + result.extra_count, C['accent']),
                 ("원본", len(result.copied), C['text']),
                 ("WEB-INF", result.extra_count, C['text']),
                 ("삭제", len(result.deleted), C['error'] if result.deleted else C['text'])]
        if result.filtered_out:
            items.append(("필터 제외", len(result.filtered_out), C['sub']))
        items.append(("확인 필요", checks, C['warn'] if checks else C['ok']))
        if cancelled:
            items.insert(0, ("상태", "취소됨", C['warn']))
        for col, (label, value, color) in enumerate(items):
            chip = tk.Frame(self.summary_frame, background=C['card'], highlightthickness=1,
                            highlightbackground=C['border'])
            chip.grid(row=0, column=col, sticky=tk.EW, padx=(0 if col == 0 else px(8), 0))
            self.summary_frame.columnconfigure(col, weight=1, uniform='summary')
            tk.Frame(chip, background=C['border'] if color == C['text'] else color, height=px(3)).pack(fill=tk.X)
            tk.Label(chip, text=str(value), background=C['card'], foreground=color,
                     font=(fam, 15, 'bold')).pack(anchor=tk.W, padx=px(12), pady=(px(4), 0))
            tk.Label(chip, text=label, background=C['card'], foreground=C['sub'],
                     font=(fam, 9)).pack(anchor=tk.W, padx=px(12), pady=(0, px(8)))

    def _update_filter_hint(self):
        """필터가 걸려 있으면 실제로 해석한 패턴을 눈에 띄게 보여 준다 (설정이 기억되므로 잊지 않도록)"""
        file_filter = parse_file_filter(self.var_filter.get())
        if file_filter[0] or file_filter[1]:
            self.label_filter_hint.config(text="필터 적용 중 — " + describe_filter(file_filter), style='FilterOn.TLabel')
        else:
            self.label_filter_hint.config(text=FILTER_HINT, style='Hint.TLabel')

    def _select_all_log(self, event=None):
        self.text_log.tag_add(tk.SEL, '1.0', tk.END)
        return 'break'

    def load_config(self):
        """저장된 설정을 불러와 UI에 적용"""
        try:
            config_path = get_config_path()
            if not os.path.exists(config_path):
                return
            with open(config_path, 'r', encoding='utf-8') as f:
                config = json.load(f)
            self.var_project_path.set(config.get('project_path', ''))
            self.var_target_path.set(config.get('target_path', ''))
            self.var_extract_class.set(config.get('extract_class', True))
            self.var_filter.set(config.get('file_filter', ''))
        except Exception:
            pass  # 설정 로드 실패는 무시하고 기본값 사용

    def save_config(self):
        """현재 UI 상태를 설정 파일에 저장"""
        try:
            config = {
                'project_path': self.var_project_path.get().strip(),
                'target_path': self.var_target_path.get().strip(),
                'extract_class': self.var_extract_class.get(),
                'file_filter': self.var_filter.get().strip(),
            }
            with open(get_config_path(), 'w', encoding='utf-8') as f:
                json.dump(config, f, ensure_ascii=False, indent=2)
        except Exception:
            pass  # 설정 저장 실패는 무시

    def _browse_dir(self, var, title):
        current = var.get().strip()
        path = filedialog.askdirectory(title=title, initialdir=current if os.path.isdir(current) else None)
        if path:
            var.set(path)

    def browse_project_path(self):
        self._browse_dir(self.var_project_path, "프로젝트 경로 (SVN Working Copy) 선택")

    def browse_target_path(self):
        self._browse_dir(self.var_target_path, "저장 위치 선택")

    def open_history(self):
        project_path = self.var_project_path.get().strip()
        if not project_path or not os.path.isdir(project_path):
            messagebox.showwarning("입력 오류", "프로젝트 경로를 먼저 지정해 주세요.")
            return
        HistoryDialog(self, project_path)

    def open_folder(self, path):
        subprocess.Popen(['explorer', os.path.normpath(path)])

    def open_last_folder(self):
        if self._last_target_path and os.path.isdir(self._last_target_path):
            self.open_folder(self._last_target_path)

    def _ui(self, func):
        """작업 스레드에서 UI를 바꿀 때는 항상 메인 스레드로 넘긴다"""
        self.root.after(0, func)

    def log(self, message):
        """스레드 안전하게 로그를 UI 스레드에서 업데이트 (변경목록 파일용으로도 모아 둔다)"""
        self._log_lines.append(message)
        if message.startswith('   ') and not message.startswith('    '):
            tag = self._last_log_tag  # 요약 목록의 들여쓴 줄은 바로 위 제목 줄과 같은 색
        else:
            tag = next((t for key, t in LOG_TAG_RULES if key in message), None)
            self._last_log_tag = tag

        def _update():
            self.text_log.config(state=tk.NORMAL)
            self.text_log.insert(tk.END, message + "\n", tag)
            self.text_log.see(tk.END)
            self.text_log.config(state=tk.DISABLED)
        self._ui(_update)

    def set_status(self, text, value=None, maximum=None, busy=None):
        """상태 문구와 진행 막대 갱신. busy=True 면 진행률을 모르는 단계(막대가 왕복)"""
        def _update():
            self.var_status.set(text)
            if busy is True:
                self.progress.config(mode='indeterminate')
                self.progress.start(12)
            elif busy is False:
                self.progress.stop()
                self.progress.config(mode='determinate')
            if maximum is not None:
                self.progress.config(maximum=max(1, maximum))
            if value is not None:
                self.progress['value'] = value
        self._ui(_update)

    def _request_cancel(self):
        """취소 요청 — 현재 파일 처리 완료 후 루프 중단"""
        self._cancel_event.set()
        self.btn_run.config(state=tk.DISABLED)
        self.log("[알림] 취소 요청됨. 현재 파일 처리 후 중단됩니다...")

    def _set_running(self, running: bool):
        """실행 상태에 따라 버튼 텍스트/커맨드 전환"""
        self._running = running
        if running:
            self.btn_run.config(text="취소", style='Cancel.TButton', command=self._request_cancel, state=tk.NORMAL)
        else:
            self.btn_run.config(text="실행", style='Run.TButton', command=self.run_extraction_thread, state=tk.NORMAL)

    def on_run_key(self):
        if not getattr(self, '_running', False):
            self.run_extraction_thread()

    def show_done_dialog(self, target_path, result):
        """완료 다이얼로그 — 닫기 / 폴더 열기 버튼 제공. 확인할 항목이 있으면 경고로 표시"""
        px, fam = self.px, self.font_family
        dlg = tk.Toplevel(self.root)
        dlg.transient(self.root)
        dlg.resizable(False, False)
        dlg.configure(background=C['card'])

        total = len(result.copied) + result.extra_count
        warn = bool(result.check_count())
        color = C['warn'] if warn else C['ok']
        tk.Frame(dlg, background=color, height=px(4)).pack(fill=tk.X)
        body = ttk.Frame(dlg, style='Card.TFrame', padding=(px(24), px(20), px(28), px(12)))
        body.pack(fill=tk.BOTH)

        size = px(40)
        icon = tk.Canvas(body, width=size, height=size, background=C['card'], highlightthickness=0)
        icon.create_oval(1, 1, size - 1, size - 1, fill=color, outline=color)
        icon.create_text(size // 2, size // 2, text="!" if warn else "✓", fill='#ffffff', font=(fam, 16, 'bold'))
        icon.grid(row=0, column=0, rowspan=2, sticky=tk.N, padx=(0, px(16)))

        if warn:
            dlg.title("확인 필요")
            self.root.bell()
            title = "추출은 끝났지만 확인이 필요한 파일이 있습니다."
            lines = [f"총 {total}개 생성"]
            for label, items in (("가져오지 못한 파일", result.missing),
                                 ("커밋되지 않은 로컬 변경", result.local_changed),
                                 ("입력한 리비전과 내용이 다를 수 있는 파일", result.rev_mismatch),
                                 ("빌드가 안 된 것 같은 .class", result.stale_class)):
                if items:
                    lines.append(f"· {label}: {len(items)}개")
        else:
            dlg.title("완료")
            title = "파일 추출이 완료되었습니다."
            lines = [f"총 {total}개 생성"]
        if result.deleted:
            lines.append(f"· 삭제된 파일 {len(result.deleted)}개 — 서버에서도 지워야 합니다.")
        if result.filtered_out:
            lines.append(f"· 파일 필터로 제외: {len(result.filtered_out)}개")
        if warn or result.deleted:
            lines.append(f"\n자세한 내용은 로그 또는 {MANIFEST_NAME} 파일을 확인해 주세요.")

        ttk.Label(body, text=title, style='Card.TLabel', font=(fam, 12, 'bold'),
                  foreground=color).grid(row=0, column=1, sticky=tk.W)
        ttk.Label(body, text="\n".join(lines), style='Card.TLabel', justify=tk.LEFT).grid(
            row=1, column=1, sticky=tk.W, pady=(px(8), 0))
        ttk.Label(body, text=f"추출 폴더  {target_path}", style='Hint.TLabel',
                  wraplength=px(460), justify=tk.LEFT).grid(row=2, column=1, sticky=tk.W, pady=(px(12), 0))

        btn_frame = ttk.Frame(dlg, style='Card.TFrame', padding=(px(24), px(6), px(24), px(18)))
        btn_frame.pack(fill=tk.X)
        ttk.Button(btn_frame, text="닫기", command=dlg.destroy).pack(side=tk.RIGHT)
        ttk.Button(btn_frame, text="폴더 열기", style='Primary.TButton',
                   command=lambda: (self.open_folder(target_path), dlg.destroy())).pack(side=tk.RIGHT, padx=(0, px(8)))

        dlg.bind('<Escape>', lambda e: dlg.destroy())
        set_dark_titlebar(dlg)
        dlg.update_idletasks()
        x = self.root.winfo_x() + (self.root.winfo_width() - dlg.winfo_width()) // 2
        y = self.root.winfo_y() + (self.root.winfo_height() - dlg.winfo_height()) // 3
        dlg.geometry(f"+{x}+{y}")
        dlg.grab_set()
        dlg.focus_set()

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
                "· 하나: 27376\n· 범위: 27376:27387\n· 여러 개: 27376,27387 (범위와 섞어 쓰기 가능)"
            )
            self.entry_revision.focus_set()
            return

        self.save_config()
        # tkinter 변수는 메인 스레드에서 읽어 작업 스레드에 값으로 넘긴다
        extract_class = self.var_extract_class.get()
        filter_text = self.var_filter.get().strip()

        self._cancel_event.clear()
        self._set_running(True)
        self._log_lines = []
        self._clear_summary()
        self.btn_open.config(state=tk.DISABLED)
        self.progress['value'] = 0

        self.text_log.config(state=tk.NORMAL)
        self.text_log.delete(1.0, tk.END)
        self.text_log.config(state=tk.DISABLED)

        thread = threading.Thread(
            target=self.extract_files,
            args=(project_path, specs, base_target_path, extract_class, filter_text)
        )
        thread.daemon = True
        thread.start()

    def find_web_inf_classes_all(self, project_path):
        """프로젝트 내 모든 WEB-INF/classes 경로를 리스트로 반환"""
        found = []
        for root_dir, dirs, files in os.walk(project_path):
            dirs[:] = [d for d in dirs if d not in ('.svn', '.git')]
            if 'WEB-INF' in dirs:
                classes_path = os.path.join(root_dir, 'WEB-INF', 'classes')
                if os.path.exists(classes_path):
                    found.append(classes_path)
        return found

    def select_best_web_inf_classes(self, java_file_path, all_web_inf_classes):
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

    def extract_class_files(self, java_file_path, project_path, target_path, web_inf_classes):
        """Java 파일에서 패키지명을 찾아 실제 WEB-INF/classes 경로와 동일한 트리에 class 파일 복사.
        (복사한 개수, .class 가 .java 보다 오래됐는지) 반환"""
        package_path = ""
        try:
            # utf-8-sig: 파일 맨 앞 BOM 이 있어도 package 줄을 읽을 수 있게
            with open(java_file_path, 'r', encoding='utf-8-sig', errors='ignore') as f:
                for line in f:
                    line = line.strip()
                    if line.startswith('package '):
                        pkg = line.replace('package', '').replace(';', '').strip()
                        package_path = pkg.replace('.', os.sep)
                        break
        except Exception as e:
            self.log(f"[경고] {java_file_path} 내부 패키지명 확인 실패: {e}")

        if not package_path:
            self.log(f"[경고] package 선언을 찾을 수 없어 클래스 추출을 건너뜁니다: {os.path.basename(java_file_path)}")
            return 0, False

        class_name = os.path.splitext(os.path.basename(java_file_path))[0]
        expected_class_dir = os.path.join(web_inf_classes, package_path)

        if not os.path.exists(expected_class_dir):
            self.log(f"[경고] 컴파일된 경로가 존재하지 않습니다: {expected_class_dir}")
            return 0, False

        rel_web_inf_classes = os.path.relpath(web_inf_classes, project_path)
        dest_class_dir = os.path.join(target_path, rel_web_inf_classes, package_path)

        copied_count = 0
        for file_in_dir in os.listdir(expected_class_dir):
            if file_in_dir == f"{class_name}.class" or (file_in_dir.startswith(f"{class_name}$") and file_in_dir.endswith(".class")):
                src_class = os.path.join(expected_class_dir, file_in_dir)
                dest_class = os.path.join(dest_class_dir, file_in_dir)
                try:
                    os.makedirs(dest_class_dir, exist_ok=True)
                    shutil.copy2(src_class, dest_class)
                    rel_dest = os.path.relpath(dest_class, target_path)
                    self.log(f"[클래스 추출(WEB-INF)] {rel_dest}")
                    copied_count += 1
                except OSError as e:
                    self.log(f"[경고] 클래스 파일 복사 실패: {file_in_dir} -> {e}")

        # .java 를 고친 뒤 다시 빌드하지 않았으면 .class 가 .java 보다 오래돼 있다
        stale = False
        main_class = os.path.join(expected_class_dir, f"{class_name}.class")
        if os.path.exists(main_class) and os.path.getmtime(main_class) < os.path.getmtime(java_file_path):
            stale = True
            self.log(f"[경고] {class_name}.class 가 .java 보다 오래되었습니다. 빌드 후 다시 실행하세요.")

        return copied_count, stale

    def extract_resource_to_classes(self, src_file_path, sub_path, project_path, target_path, web_inf_classes):
        """소스 루트 아래 리소스(XML, properties 등)를 WEB-INF/classes 트리의 같은 위치로 복사"""
        rel_web_inf_classes = os.path.relpath(web_inf_classes, project_path)
        dest_path = os.path.join(target_path, rel_web_inf_classes, sub_path.replace('/', os.sep))

        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        try:
            shutil.copy2(src_file_path, dest_path)
            rel_dest = os.path.relpath(dest_path, target_path)
            self.log(f"[리소스 추출(WEB-INF)] {rel_dest}")
            return 1
        except OSError as e:
            self.log(f"[경고] 리소스 파일 복사 실패: {os.path.basename(src_file_path)} -> {e}")
            return 0

    def get_wc_status(self, svn_exe, project_path):
        """Working Copy 전체 상태를 {정규화된 절대경로: (svn 상태, 작업 리비전, 마지막 커밋 리비전)} 로 반환.
        서버에 묻지 않고 로컬 정보만 읽는다. 실패하면 None."""
        rc, stdout, stderr = run_svn(svn_exe, ['status', '-v', '--xml'], project_path)
        if rc != 0:
            self.log(f"[경고] Working Copy 상태 확인(svn status) 실패. 로컬 변경·리비전 확인 없이 진행합니다:\n{stderr}")
            return None

        def to_int(value):
            return int(value) if value and value.isdigit() else None

        status = {}
        for entry in ET.fromstring(stdout).iter('entry'):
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
        """리비전 목록의 변경 파일을 합쳐 [(상대 경로, item, kind, (시작, 끝))] 로 반환. svn 실패 시 None.
        같은 파일이 여러 리비전에 있으면 뒤 리비전 상태가 이긴다(속성만 바뀐 'none'은 앞 상태를 덮지 않음)."""
        merged = {}
        for spec in specs:
            start, end = spec
            if start == end:
                args = ['diff', '--summarize', '--xml', '-c', str(start)]
            else:
                # 시작 리비전도 포함되도록 start-1:end 로 변환
                args = ['diff', '--summarize', '--xml', '-r', f"{start - 1}:{end}"]

            returncode, stdout, stderr = run_svn(svn_exe, args, project_path)
            if returncode != 0:
                self.log(f"[에러] SVN 명령 실행 실패 (리비전 {format_spec(spec)}):\n{stderr}")
                return None

            # --xml 출력은 OS 언어 설정과 무관하게 UTF-8이라 한글 경로가 깨지지 않는다.
            # <path item="added|modified|deleted|replaced|none" props="..." kind="file|dir">경로</path>
            for elem in ET.fromstring(stdout).iter('path'):
                rel_path = (elem.text or '').strip()
                item = elem.get('item')
                key = os.path.normcase(os.path.normpath(rel_path))
                if item == 'none' and key in merged:
                    continue
                merged.pop(key, None)  # 뒤 리비전 순서로 다시 넣는다
                merged[key] = (rel_path, item, elem.get('kind'), spec)
        return list(merged.values())

    def deleted_counterpart(self, rel_path, project_path, all_web_inf_classes):
        """삭제된 소스 파일에 대응하는 서버 WEB-INF/classes 쪽 경로 (없으면 None)"""
        sub_path = source_relative_path(rel_path)
        if not sub_path or not all_web_inf_classes:
            return None
        abs_path = os.path.normpath(os.path.join(project_path, rel_path))
        web_inf_classes = self.select_best_web_inf_classes(abs_path, all_web_inf_classes)
        if not web_inf_classes:
            return None
        base = os.path.join(os.path.relpath(web_inf_classes, project_path), sub_path.replace('/', os.sep))
        if base.endswith('.java'):
            return base[:-5] + ".class (내부 클래스 $*.class 포함)"
        return base

    def missing_reason(self, abs_file_path, project_path, wc_status, max_rev):
        """Working Copy 에 파일이 없을 때 그럴 만한 이유"""
        if wc_status:
            folder = os.path.dirname(abs_file_path)
            entry = wc_status.get(os.path.normcase(folder)) or wc_status.get(os.path.normcase(os.path.normpath(project_path)))
            if entry and entry[1] is not None and entry[1] < max_rev:
                return f"Working Copy(r{entry[1]})가 입력한 리비전보다 오래되었습니다. Update 후 다시 실행하세요."
        return "이후 리비전에서 삭제되었거나 이름이 바뀌었을 수 있습니다."

    def write_manifest(self, target_path, project_path, specs, result, cancelled, file_filter):
        """추출 폴더에 변경목록 파일(추출·삭제·확인 필요 목록과 전체 로그)을 저장"""
        lines = [
            "SVN 커밋 파일 추출 결과",
            "=" * 60,
            f"생성 시각 : {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"프로젝트  : {project_path}",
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
        lines += ["", "=" * 60, "[전체 로그]"] + list(self._log_lines)

        try:
            # BOM 을 붙여 메모장 등에서도 한글이 깨지지 않게
            with open(os.path.join(target_path, MANIFEST_NAME), 'w', encoding='utf-8-sig') as f:
                f.write("\n".join(lines) + "\n")
        except OSError as e:
            self.log(f"[경고] 변경목록 파일 저장 실패: {e}")

    def finish(self, target_path, result, cancelled):
        """작업 종료 후 요약 줄·버튼·완료 창 처리 (메인 스레드)"""
        self._last_target_path = target_path
        self.btn_open.config(state=tk.NORMAL)
        self._show_summary(result, cancelled)
        if not cancelled:
            self.show_done_dialog(target_path, result)

    def extract_files(self, project_path, specs, base_target_path, extract_class, filter_text=''):
        result = ExtractResult()
        target_path = None
        cancelled = False
        finished = False
        max_rev = max(end for _, end in specs)
        revision_label = ','.join(format_spec(s) for s in specs)
        file_filter = parse_file_filter(filter_text)
        try:
            # 경로 사전 검증
            if not os.path.isdir(project_path):
                self.log(f"[에러] 프로젝트 경로가 존재하지 않습니다: {project_path}")
                return
            if not os.path.isdir(base_target_path):
                self.log(f"[에러] 저장 위치 폴더가 존재하지 않습니다: {base_target_path}")
                return

            self.log(f"작업을 시작합니다... (리비전: {revision_label})")

            svn_exe = get_svn_path()
            if not os.path.exists(svn_exe):
                self.log(f"[알림] 번들된 svn.exe 가 없어 시스템 svn 을 사용합니다.")
                svn_exe = 'svn'

            self.set_status("SVN에서 변경 목록을 가져오는 중...", busy=True)
            changed = self.get_changed_paths(svn_exe, project_path, specs)
            if changed is None:
                return
            if not changed:
                self.log("[알림] 해당 리비전에 변경된 파일이 존재하지 않습니다.")
                return

            if file_filter[0] or file_filter[1]:
                files = [c for c in changed if c[2] != 'dir']
                changed = [c for c in files if passes_filter(c[0], file_filter)]
                result.filtered_out = [c[0] for c in files if not passes_filter(c[0], file_filter)]
                self.log(f"[알림] 파일 필터 적용: {describe_filter(file_filter)}")
                self.log(f"[알림] 변경 파일 {len(files)}개 중 {len(changed)}개가 필터에 맞고, {len(result.filtered_out)}개는 제외합니다.")
                if not changed:
                    self.log("[경고] 필터에 맞는 변경 파일이 없습니다. 필터를 확인하세요.")
                    return

            timestamp_foldername = datetime.datetime.now().strftime('%Y%m%d%H%M%S')
            target_path = os.path.join(base_target_path, timestamp_foldername)
            os.makedirs(target_path, exist_ok=True)
            self.log(f"[알림] 최종 추출 폴더 생성됨:\n -> {target_path}")

            self.set_status("Working Copy 상태 확인 중...")
            wc_status = self.get_wc_status(svn_exe, project_path)

            all_web_inf_classes = []
            if extract_class:
                self.set_status("WEB-INF/classes 폴더 찾는 중...")
                self.log("\n프로젝트 내 'WEB-INF/classes' 폴더 탐색 진행중...")
                all_web_inf_classes = self.find_web_inf_classes_all(project_path)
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
                # 취소 요청 확인
                if self._cancel_event.is_set():
                    self.log("[알림] 사용자 요청으로 작업이 중단되었습니다.")
                    cancelled = True
                    break

                self.set_status(f"{idx}/{total} 처리 중 — {os.path.basename(file_path)}", value=idx)

                if item == 'deleted':
                    self.log(f"[{idx}/{total}] [스킵(삭제됨)] {file_path}")
                    counterpart = self.deleted_counterpart(file_path, project_path, all_web_inf_classes) if extract_class else None
                    result.deleted.append((file_path, counterpart))
                    continue

                if kind == 'dir':
                    continue

                if item == 'none':
                    # 내용은 그대로이고 svn 속성만 바뀐 파일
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
                    continue

                rel_path = os.path.relpath(abs_file_path, project_path)
                dest_path = os.path.join(target_path, rel_path)

                # Working Copy 파일을 복사하므로, 커밋된 리비전 내용과 다를 수 있는 경우를 알린다
                entry = wc_status.get(os.path.normcase(abs_file_path)) if wc_status else None
                if entry:
                    wc_item, _, commit_rev = entry
                    if wc_item not in LOCAL_CLEAN_ITEMS:
                        self.log(f"[{idx}/{total}] [경고] 커밋되지 않은 로컬 변경({wc_item})이 있어 리비전 내용과 다를 수 있습니다: {rel_path}")
                        result.local_changed.append((rel_path, wc_item))
                    elif commit_rev is not None and commit_rev > max_rev:
                        desc = f"이후 리비전 r{commit_rev}에서 다시 수정됨"
                        self.log(f"[{idx}/{total}] [경고] {desc} (입력한 리비전 내용과 다를 수 있음): {rel_path}")
                        result.rev_mismatch.append((rel_path, desc))
                    elif commit_rev is not None and commit_rev < spec[0]:
                        desc = f"Working Copy에 이 변경이 아직 없음 (마지막 커밋 r{commit_rev}, Update 필요)"
                        self.log(f"[{idx}/{total}] [경고] {desc}: {rel_path}")
                        result.rev_mismatch.append((rel_path, desc))

                os.makedirs(os.path.dirname(dest_path), exist_ok=True)
                try:
                    shutil.copy2(abs_file_path, dest_path)
                    self.log(f"[{idx}/{total}] [원본 복사] {rel_path}")
                    result.copied.append((ITEM_LETTER.get(item, '?'), rel_path))
                except OSError as e:
                    self.log(f"[{idx}/{total}] [경고] 파일 복사 실패: {rel_path} -> {e}")
                    result.missing.append((rel_path, f"복사 실패: {e}"))
                    continue

                if not (extract_class and all_web_inf_classes):
                    continue

                if is_test_source(rel_path):
                    self.log(f"[{idx}/{total}] [스킵(테스트 소스)] {rel_path} — WEB-INF/classes 배포 대상이 아닙니다.")
                    continue

                web_inf_classes = self.select_best_web_inf_classes(abs_file_path, all_web_inf_classes)
                if not web_inf_classes:
                    continue

                if abs_file_path.endswith('.java'):
                    cls_count, stale = self.extract_class_files(abs_file_path, project_path, target_path, web_inf_classes)
                    result.extra_count += cls_count
                    if cls_count == 0:
                        result.missing.append((f"{rel_path} (.class)", "빌드 결과물에서 .class 를 찾지 못했습니다."))
                    if stale:
                        result.stale_class.append(rel_path)
                else:
                    sub_path = source_relative_path(rel_path)
                    if sub_path:
                        result.extra_count += self.extract_resource_to_classes(
                            abs_file_path, sub_path, project_path, target_path, web_inf_classes)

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

        except Exception as e:
            self.log(f"[예외 발생] {str(e)}")
            self._ui(lambda: messagebox.showerror("오류", f"프로그램 실행 중 치명적 오류:\n{str(e)}"))
        finally:
            if cancelled:
                status_text = "취소됨"
            elif finished:
                status_text = "완료"
            else:
                status_text = "중단됨 — 로그를 확인하세요"

            def _reset():
                self._set_running(False)
                self.progress.stop()  # stop() 은 값도 0으로 되돌리므로 완료 시 다시 채운다
                self.progress.config(mode='determinate')
                if finished and not cancelled:
                    self.progress['value'] = self.progress['maximum']
                self.var_status.set(status_text)
            self._ui(_reset)


def enable_dpi_awareness():
    """Windows 화면 배율(125%, 150% 등)에서 글자가 흐려지지 않도록 DPI 인식 켜기"""
    if sys.platform != 'win32':
        return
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
    root = tk.Tk()
    app = SVNExtractorApp(root)
    root.mainloop()
