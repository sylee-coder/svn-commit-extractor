# 커밋 히스토리에서 골라 추출하기 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 기간을 지정해 SVN 커밋 목록을 보고, 체크한 리비전을 기존 추출 흐름으로 바로 추출하는 히스토리 창을 더한다.

**Architecture:** `svn_extractor.py` 한 파일 구조를 따른다. 순수 함수 2개(날짜 파싱, svn log XML 파싱)를 모듈 수준에 두고, `HistoryDialog` 클래스(Toplevel)를 `SVNExtractorApp` 앞에 둔다. 메인 창에는 버튼 하나와 콜백 하나만 더하고, 추출은 `var_revision` 을 채운 뒤 기존 `run_extraction_thread()` 를 호출한다.

**Tech Stack:** Python 3 표준 라이브러리만 (tkinter/ttk, xml.etree, datetime, threading, unittest).

**Spec:** `docs/superpowers/specs/2026-12-11-history-select-design.md`

## Global Constraints

- 표준 라이브러리만 사용, `pip install` 없음.
- 기존 함수 본문은 바꾸지 않는다. 메인 창 변경은 리비전 입력칸 오른쪽 `히스토리` 버튼과 그 콜백뿐.
- 모든 픽셀 값은 `self.px()`(대화창은 `app.px`)로 감싼다. 글꼴은 `app.font_family`.
- svn 호출은 기존 `run_svn(svn_exe, args, cwd)` 와 `get_svn_path()` → 없으면 `'svn'` 폴백 규칙을 그대로 쓴다.
- 작업 스레드에서 UI 변경은 `root.after(0, ...)` 로 넘긴다.
- 기능 완료 후 `00_Completion/SVN 소스 추출기/svn_extractor.py` 를 개발 파일과 같게 맞춘다.
- 테스트에서 전역 키 입력(SendKeys 등)을 쓰지 않는다. 창은 메서드 직접 호출 + 창 캡처로 확인한다.

## Review Focus

- 자정~오전 9시(KST) 커밋: UTC 로는 전날이므로 PC 시간대로 바꾼 날짜로 기간에 넣어야 한다 → Task 1 `test_kst_morning_commit_kept`.
- svn 이 날짜 범위 앞에 끼워 주는 "시작 직전 리비전": 목록에서 빠져야 한다 → Task 1 `test_revision_before_range_dropped`.
- 메시지가 비었거나(`<msg/>`) 작성자가 없는 커밋: 빈 문자열로 표시하고 죽지 않는다 → Task 1 `test_empty_msg_and_author`.
- 프로젝트 경로가 Working Copy 가 아니거나 svn 이 실패: 창 상태 줄에 빨간 오류, 목록은 비움 → Task 3 수동 확인.
- 추출 실행 중 히스토리 창에서 추출: 버튼이 막혀야 한다 → Task 3 수동 확인.

---

### Task 1: 날짜 파싱·svn log 파싱 순수 함수

**Files:**
- Modify: `svn_extractor.py` (모듈 함수 영역, `source_relative_path` 뒤)
- Create: `tests/test_history.py`

**Interfaces:**
- Produces:
  - `parse_date(text: str) -> datetime.date | None` — `YYYY-MM-DD`(앞뒤 공백 허용)만 받고, 형식·날짜가 틀리면 None.
  - `parse_svn_log(xml_bytes: bytes, start: datetime.date, end: datetime.date, tz=None) -> list[dict]` — `svn log --xml -v` 출력에서 커밋 시각을 `tz`(None 이면 PC 로컬 시간대) 로 바꾼 날짜가 `start <= d <= end` 인 것만, 리비전 내림차순. 각 dict: `{'revision': int, 'author': str, 'time': datetime(aware, tz 기준), 'message': str, 'paths': [(action: str, path: str)]}`.

- [ ] **Step 1: 실패하는 테스트 작성** (`unittest`, `tz=datetime.timezone(datetime.timedelta(hours=9))` 고정)
  - `test_parse_date_valid`: `parse_date(' 2026-12-11 ') == date(2026,12,11)`
  - `test_parse_date_invalid`: `'2026-13-01'`, `'20261211'`, `''`, `'2026/12/11'` → 모두 None
  - `test_kst_morning_commit_kept`: date `2026-12-10T23:30:00.000000Z`(KST 12-11 08:30) 은 기간 12-11~12-11 에 포함
  - `test_revision_before_range_dropped`: date `2026-12-10T14:00:00.000000Z`(KST 12-10 23:00) 는 제외
  - `test_sorted_desc_and_fields`: 두 커밋 → `[r['revision'] for r in res] == [102, 101]`, `res[0]['paths'] == [('M', '/trunk/a.java'), ('A', '/trunk/b.xml')]`, `res[0]['message'] == '첫 줄\n둘째 줄'`
  - `test_empty_msg_and_author`: `<logentry revision="5"><date>…</date><msg/></logentry>`(author 없음) → `author == ''`, `message == ''`

- [ ] **Step 2: 실패 확인**
  Run: `cd /home/sylee/project_sylee/01_project_svn && python3 -m unittest tests.test_history -v`
  Expected: `ImportError`/`AttributeError` (parse_date 없음)

- [ ] **Step 3: 구현** — 날짜는 `datetime.date.fromisoformat` 전에 `re.fullmatch(r'\d{4}-\d{2}-\d{2}')` 로 형식 고정. 시각은 `<date>` 의 `Z` 를 `+00:00` 으로 바꿔 `datetime.fromisoformat` 후 `.astimezone(tz)`. `paths` 는 `<path action="M">경로</path>`.

- [ ] **Step 4: 통과 확인**
  Run: 같은 명령 → 6 tests OK

- [ ] **Step 5: 커밋**
  `git add svn_extractor.py tests/test_history.py && git commit -m "Add date and svn log parsing for history view"`

### Task 2: HistoryDialog 창

**Files:**
- Modify: `svn_extractor.py` (`class SVNExtractorApp` 바로 앞에 `class HistoryDialog`)

**Interfaces:**
- Consumes: `parse_date`, `parse_svn_log`, `run_svn`, `get_svn_path`
- Produces: `HistoryDialog(app: SVNExtractorApp, project_path: str)` — 생성 즉시 오늘 날짜로 조회. 공개 메서드 `query()`, `set_range(start: date, end: date)`(날짜 채우고 query), `extract_checked()`. 속성 `self.checked: set[int]`, `self.commits: list[dict]`.

- [ ] **Step 1: 화면 구성** (스펙의 화면 그림대로)
  - 위: 시작·끝 Entry(기본 오늘), `오늘`/`어제`/`최근 7일` 버튼(= `set_range`), `조회` 버튼. Entry 에서 Enter = 조회.
  - 가운데: `ttk.Treeview(columns=('check','rev','time','author','msg','files'), show='headings')`, 체크 표시는 `☑`/`☐` 문자. 체크 칸 클릭·스페이스·더블클릭 = 토글. 행 선택 시 아래 상세 칸(읽기 전용 Text)에 `r{rev} · {author} · {YYYY-MM-DD HH:MM:SS}`, 전체 메시지, `  {action} {path}` 줄.
  - 목록 아래: `전체 선택`/`전체 해제`, 오른쪽에 상태 줄 `"{n}건 중 {k}건 체크"` (오류 시 빨간 `#c62828` 글씨로 메시지).
  - 맨 아래: `체크한 {k}건 추출`(k=0 이면 비활성) / `닫기`. Esc = 닫기.

- [ ] **Step 2: 조회** — `query()`: 날짜 검증(틀리면 상태 줄 "날짜 형식은 YYYY-MM-DD 입니다", 시작>끝이면 "시작 날짜가 끝 날짜보다 늦습니다") → 상태 "조회 중..." → 스레드에서 `run_svn(svn_exe, ['log', '--xml', '-v', '-r', '{%s}:{%s}' % (start, end + 1일)], project_path)`. 실패 시 stderr 첫 줄을 상태 줄에 빨간 글씨로. 성공 시 `parse_svn_log` 결과로 목록 교체, 체크 초기화, 0건이면 "기간 안에 커밋이 없습니다". 결과를 UI 에 넣을 때 창이 닫혔으면(`winfo_exists()` 거짓) 무시.

- [ ] **Step 3: 추출** — `extract_checked()`: `app._running` 이 참이면 상태 줄 "추출이 진행 중입니다" 후 중단. 아니면 `app.var_revision.set(','.join(map(str, sorted(self.checked))))` → 창 닫기 → `app.run_extraction_thread()`.

- [ ] **Step 4: 스모크 확인** (Linux python3, 창 없이 import 만)
  Run: `python3 -c "import svn_extractor as s; print(s.HistoryDialog)"`  → 클래스 출력

- [ ] **Step 5: 커밋** — `git commit -m "Add commit history dialog"`

### Task 3: 메인 창 버튼 연결, Windows 실제 확인, 배포본·README 동기화

**Files:**
- Modify: `svn_extractor.py` `create_widgets()` 리비전 줄(현재 235-240행 근처) — `ttk.Button(settings, text="히스토리", command=self.open_history).grid(row=1, column=2, padx=(px(6), 0), pady=(px(4), 0))` 한 줄 추가, 새 메서드 `open_history(self)`
- Modify: `README.md` 주요 기능·사용 방법에 한 줄씩
- Modify: `../00_Completion/SVN 소스 추출기/svn_extractor.py` (개발 파일 복사)

**Interfaces:**
- Consumes: `HistoryDialog(app, project_path)`
- Produces: `SVNExtractorApp.open_history() -> None` — 프로젝트 경로가 비었거나 폴더가 아니면 `messagebox.showwarning("입력 오류", "프로젝트 경로를 먼저 지정해 주세요.")`.

- [ ] **Step 1: 버튼·`open_history` 추가** (기존 줄은 수정하지 않고 추가만)
- [ ] **Step 2: 단위 테스트 재실행** — `python3 -m unittest tests.test_history -v` → OK
- [ ] **Step 3: Windows 실제 확인** — Windows Python(`/mnt/c/Users/CEO/AppData/Local/Programs/Python/Python313/python.exe`)으로 앱을 띄우는 확인용 스크립트(scratchpad)를 만들어, 프로젝트 경로를 실제 Working Copy 로 넣고 `open_history()` → `set_range(최근 7일)` 직접 호출 → 창 캡처로 목록·시각(KST) 확인. 날짜 오류·시작>끝 표시 확인. 추출은 저장 위치를 scratchpad 폴더로 두고 1건 체크 후 `extract_checked()` → 리비전 칸 값과 `_변경목록.txt` 확인. 전역 키 입력 금지.
- [ ] **Step 4: README·배포본 동기화** — `cp svn_extractor.py "../00_Completion/SVN 소스 추출기/svn_extractor.py"` 후 `diff -q` 로 같음 확인.
- [ ] **Step 5: 커밋** — `git add svn_extractor.py README.md docs/ tests/ && git commit -m "Add history button to pick revisions by date"` (push 는 마스터 승인 후)
