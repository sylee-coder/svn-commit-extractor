# SVN EXTRACTOR (SVN 커밋 파일 자동 추출 프로그램)

SVN 특정 리비전에서 변경된 파일을 Working Copy로부터 타임스탬프 배포 폴더로 자동 추출하는 **Windows 네이티브 GUI 도구 (v2.0 — Swiss Editorial Edition)**.

`.java` 파일 수정 시 컴파일된 `.class` 파일(내부 클래스 `$` 포함)도 함께 추출하고, 소스 루트 아래 리소스(`.xml`, `.properties` 등)는 `WEB-INF/classes` 트리 구조에 맞춰 자동 복사합니다.

## 주요 기능 (v2.0)

### UI / UX
- **Edge WebView2 + Pretendard Variable 네이티브 UI**: 고해상도(Per-Monitor DPI V2) DirectWrite 선명 렌더링, 점 없는 숫자 `0`, 1px 스위스 헤어라인 그리드 (`pywebview` 미설치 환경에서는 Tkinter 폴백 지원)
- **통합 스플릿 워크스페이스 (팝업 제거)**: 상단 3-Cell 컨텍스트 바(`01 PROJECT` · `02 FILTER & BUILD` · `03 OUTPUT`) + 좌측 상시 **커밋 타임라인** + 우측 **배포 요약·사전 점검**
- **PAPER LIGHT ↔ INK DARK 듀얼 테마**: 원클릭 테마 전환 시 Windows 11 네이티브 제목 표시줄(DWM)까지 실시간 동기화 및 설정 자동 저장
- **스마트 커밋 타임라인 & 스위스 달력**:
  - 기본 조회 `오늘` (`오늘~오늘`), `어제` (`어제~오늘`), `최근 7일` (`6일 전~오늘`), 월별 **2-클릭 범위 선택 달력** + 직접 입력(`YYYY-MM-DD`)
  - **작성자 필터(`작성자 전체 ▾`)** 및 실시간 검색(리비전·작성자·메시지·경로), 쉬머 스켈레톤 로더, 인라인 커밋 상세 보기
  - 커밋 체크 ↔ 리비전 입력칸(`27376`, `r27376`, `27376:27387`, `27376,27387`) **양방향 동기화**
- **원클릭 스마트 필터 팝오버 (`+ 필터 ▾`)**:
  - 자주 쓰는 확장자(`*.java`, `*.jsp`, `*.js`, `*.css`, `*.xml`, `*.properties`, `*.sql`, `*.html`) 원클릭 `포함 → 제외(!) → 해제` 순환 토글
  - `!` 문법을 외우지 않아도 직접 패턴을 `포함` / `제외(!)` 버튼으로 추가(동일 패턴 포함·제외 모순 자동 방지)
  - 프리셋(`전체` · `Java` · `웹(!CSS)` · `백엔드` · `프론트` · `CSS만 제외`) 및 필터 활성화 주황 인디케이터
- **사전 점검(Pre-flight Preview) & 안전도 게이지**: 커밋 체크 즉시 로컬 파일 누락·`.class` 미빌드·구버전 `.class`를 미리 진단하고, 2×2 대형 KPI + 비례 안전도 게이지 바로 시각화
- **추출 완료 알림 모달**: 추출 완료 즉시 결과 요약, 확인 필요 사유별 집계, 폴더 경로를 중앙 알림 카드로 띄워 **`결과 폴더 열기` · `확인 필요 보기` · `_변경목록.txt`** 로 바로 이동
- **3-탭 하단 서랍**: `진행 로그` · `_변경목록.txt` · **`폴더 구조`**(배포 폴더 ASCII 트리 미리보기)
- **최근 프로젝트 / 저장 위치 기록**: 최대 8개 경로 빠른 전환 및 경로 클릭 시 탐색기 바로 열기

### 핵심 추출 및 안정성 기능
- **한글 경로 및 CP949 깨짐 커밋 메시지 자동 복원**: `svn diff --summarize --xml` UTF-8 파싱 + TortoiseSVN Latin-1/CP949 깨짐 메시지 자동 복원 + XML 1.0 제어문자 정화(`parse_xml_safe`)
- 삭제된 파일(`D` 상태)은 복사하지 않고 `_변경목록.txt`에 서버 쪽 대응 `WEB-INF/classes` 경로와 함께 정리
- `.java` 변경 시 정규식 기반 `package` 파싱(BOM·주석·패키지명 내 `package` 단어 안전) 후 `.class` / `$InnerClass.class` 자동 탐색·복사 (테스트 소스 `src/test/` 제외)
- 소스 루트 아래 리소스 변경 시 `WEB-INF/classes` 트리 구조 유지 복사 (`src/main/webapp`, `src/test` 제외)
- 확인 필요 경고: 누락 파일, 커밋 안 된 로컬 변경, 입력 리비전 이후 재수정·Working Copy 미반영, `.java`보다 오래된 `.class`
- 멀티 모듈 프로젝트에서 `WEB-INF/classes` 복수 탐색 및 Java 파일 위치 기준 자동 선택
- 실행 중 취소 기능 및 같은 초 연속 실행 시 타임스탬프 폴더 충돌 방지(`_2`, `_3`)

## 키보드 단축키

| 단축키 | 동작 |
| :--- | :--- |
| `Space` | 선택한 커밋 체크 / 해제 |
| `F5` / `Ctrl+R` | 커밋 히스토리 새로고침 |
| `Ctrl+F` | 커밋 검색 입력칸 포커스 |
| `Ctrl+Enter` | 추출 즉시 실행 |
| `Ctrl+L` | 하단 진행 로그 / `_변경목록.txt` / 폴더 구조 서랍 토글 |
| `ESC` | 열린 팝오버·달력·완료 모달 닫기 |

## 요구 사항

- **Windows 10 / 11 (64비트)** (Edge WebView2 기본 탑재)
- Python 3.10 이상 (소스 직접 실행 시)
- `pywebview` (`pip install pywebview` — WebView2 UI 실행 및 EXE 빌드 시 필요; 미설치 시 표준 `tkinter` UI로 자동 폴백)
- 번들 `bin/svn.exe` 또는 시스템 PATH의 `svn` 명령어

## 실행 및 빌드

### Python으로 직접 실행

```bash
pip install pywebview
python svn_extractor.py
```

> 스크립트와 같은 위치에 `bin/svn.exe`가 있으면 우선 사용, 없으면 시스템 PATH의 `svn`으로 폴백합니다.

### 폴더형(onedir) EXE 패키징 (Windows PyInstaller)

```bash
pyinstaller --noconfirm svn_extractor.spec
```

`dist/svn_extractor/` 폴더(`svn_extractor.exe` + `svn_extractor.exe.config` + `_internal/`)가 생성됩니다. 스펙 파일에는 `bin/`(필수 svn 바이너리), `ui/`(`index.html` · `PretendardVariable.woff2`), `fonts/`, `pywebview` 런타임, `app_icon.ico`가 모두 포함되며, `svn_extractor.exe.config`가 함께 배치되어 UNC/네트워크 경로(`\\wsl.localhost` 등)나 인터넷에서 내려받은 ZIP(차단 해제 전)에서도 WebView2 UI가 정상 구동됩니다.

### 테스트 실행

```bash
python -m unittest discover -s tests -v
```

## 프로젝트 구조

```text
01_project_svn/
├── svn_extractor.py          # 핵심 SVN/추출 엔진 + PyWebView 브릿지 + Tkinter 폴백
├── svn_extractor.exe.config  # .NET loadFromRemoteSources 설정 (UNC·다운로드 ZIP WebView2 로드)
├── app_icon.ico              # Windows EXE / 작업표시줄 멀티사이즈 아이콘
├── ui/
│   ├── index.html            # Swiss Editorial Light / Ink Dark WebView2 UI
│   └── PretendardVariable.woff2
├── fonts/                    # 내장 나눔고딕(Tkinter 폴백용) + OFL.txt
└── tests/
    ├── test_history.py
    └── test_extractor_comprehensive.py
```
