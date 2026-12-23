<div align="center">

# SVN EXTRACTOR

**Java 웹 프로젝트 운영 배포를 위한 SVN 커밋 파일 자동 추출 도구**

*Swiss Editorial UI · Edge WebView2 · Pre-flight Safety Audit*

[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011-141413?style=flat-square&logo=windows&logoColor=white)](#요구-사항)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)](#개발자-직접-실행)
[![UI](https://img.shields.io/badge/UI-Edge%20WebView2%20%2F%20PyWebView-FF4F17?style=flat-square)](#주요-기능)
[![Version](https://img.shields.io/badge/Release-v2.0-157337?style=flat-square)](#변경-이력)
[![Tests](https://img.shields.io/badge/Tests-25%20Passing-157337?style=flat-square)](#테스트)

[주요 기능](#주요-기능) · [동작 원리](#동작-원리) · [빠른 시작](#빠른-시작) · [필터 문법](#파일-필터-치트시트) · [단축키](#키보드-단축키) · [빌드 및 배포](#빌드-및-배포) · [변경 이력](#변경-이력)

</div>

---

## 왜 만들었나요?

Java(JSP/Spring/eGovFrame 등) 웹 프로젝트를 SVN으로 운영 배포할 때, 개발자가 매번 겪는 실수와 수작업을 없애기 위해 만들었습니다.

| 기존 수작업 배포의 문제 | SVN EXTRACTOR 해결 방식 |
| :--- | :--- |
| `.java`만 복사하고 컴파일된 `.class` / `$InnerClass.class`를 빠뜨림 | `package` 선언을 파싱해 `WEB-INF/classes`의 `.class`와 내부 클래스를 자동 탐색·복사 |
| `src/main/resources` 아래 XML·properties를 서버 경로에 수동 배치 | 소스 루트 하위 리소스를 `WEB-INF/classes` 트리 구조 그대로 자동 미러링 |
| Eclipse 재빌드 전 오래된 `.class`나 Update 안 된 파일이 배포에 섞임 | **실행 전 사전 점검(Pre-flight)** + `svn status` 검사로 누락·구버전·로컬 수정을 즉시 경고 |
| 삭제된 파일을 서버에서 지우는 걸 잊어 잔존 오류 발생 | 삭제(`D`) 파일과 서버 측 `WEB-INF/classes` 대응 경로를 `_변경목록.txt`에 자동 정리 |
| 리비전 번호를 TortoiseSVN에서 따로 찾아 메모장에 복사·입력 | 메인 화면에 통합된 **커밋 타임라인**에서 날짜·달력·작성자 필터로 골라 원클릭 추출 |

---

## 주요 기능

### Swiss Editorial 통합 워크스페이스 (v2.0)
- **단일 스플릿 화면 (팝업 제거)**: 상단 3-Cell 설정 바(`01 PROJECT` · `02 FILTER & BUILD` · `03 OUTPUT`) + 좌측 **커밋 타임라인** + 우측 **배포 요약·사전 점검**으로 작업 흐름을 한 화면에 통합했습니다.
- **PAPER LIGHT ↔ INK DARK 듀얼 테마**: 원클릭 전환 시 Windows 11 네이티브 제목 표시줄(DWM)까지 실시간 동기화됩니다.
- **선명한 타이포그래피**: Edge WebView2(DirectWrite) + 오프라인 내장 `Pretendard Variable` 폰트 + Per-Monitor DPI V2 대응으로 고해상도 모니터에서도 선명합니다.

### 커밋 탐색 & 스마트 필터
- **유연한 기간 조회**: 기본 `오늘`, `어제`(`어제~오늘`), `최근 7일`, **월별 2-클릭 범위 선택 달력** 및 직접 입력(`YYYY-MM-DD`)을 지원합니다.
- **작성자 필터 & 실시간 검색**: 팀 프로젝트에서 본인 커밋만 빠르게 추려내고, 리비전·메시지·경로로 즉시 검색할 수 있습니다.
- **양방향 리비전 동기화**: 체크박스로 고른 커밋이 리비전 입력칸(`27376`, `r27376`, `27376:27387`, `27376,27387`)과 실시간 동기화됩니다.
- **원클릭 스마트 필터 (`+ 필터 ▾`)**: 자주 쓰는 확장자(`*.java`, `*.jsp`, `*.js`, `*.css`, `*.xml`, `*.properties`, `*.sql`, `*.html`)를 클릭 한 번씩으로 `포함 → 제외(!) → 해제` 순환 전환하며, 동일 패턴의 포함·제외 모순을 자동 차단합니다.

### 배포 안전장치 & 결과 검증
- **사전 점검(Pre-flight) & 안전도 게이지**: 커밋을 체크하는 즉시 로컬 파일 누락·미빌드/구버전 `.class`를 진단하고, 2×2 대형 KPI와 비례 안전도 게이지 바로 시각화합니다.
- **추출 완료 알림 모달**: 작업 완료 즉시 총 추출·확인 필요 사유별 집계·폴더 경로를 중앙 카드로 띄워 `결과 폴더 열기`, `확인 필요 보기`, `_변경목록.txt`로 바로 이동합니다.
- **3-탭 하단 서랍**: `진행 로그`, `_변경목록.txt`, `폴더 구조`(배포 폴더 디렉터리 트리)를 한곳에서 확인·복사할 수 있습니다.
- **한글 및 레거시 환경 완벽 대응**: `svn --xml` UTF-8 파싱, TortoiseSVN CP949/Latin-1 깨짐 커밋 메시지 자동 복원, XML 1.0 불법 제어문자 정화, 멀티 모듈 `WEB-INF/classes` 자동 선택, 같은 초 연속 실행 시 타임스탬프 충돌 방지(`_2`, `_3`).

---

## 동작 원리

```mermaid
flowchart LR
    A["SVN 커밋 선택<br/>(타임라인 · 달력 · 리비전 입력)"] --> B["파일 필터 적용<br/>(포함 / 제외 패턴)"]
    B --> C["사전 점검 & WC 상태 확인<br/>(svn status -v --xml)"]
    C --> D["원본 파일 복사<br/>(타임스탬프 폴더)"]
    C --> E["WEB-INF/classes 파생 추출<br/>(.class · $Inner · 리소스)"]
    D --> F["배포 패키지 완성<br/>+ _변경목록.txt · 완료 알림"]
    E --> F
```

---

## 빠른 시작

### 일반 사용자 (Windows EXE)

1. 배포 ZIP 압축을 해제하면 생성되는 `SVN 커밋 파일 자동 추출 프로그램` 폴더를 로컬 드라이브(`C:\`, `D:\` 등)에 둡니다.
2. 폴더 안의 `svn_extractor.exe`를 실행합니다. *(별도 Python·SVN 설치 불필요)*
3. **01 PROJECT**에서 SVN Working Copy 폴더, **03 OUTPUT**에서 저장 폴더를 지정합니다.
4. 좌측 **COMMIT TIMELINE**에서 커밋을 체크(또는 리비전 입력)한 뒤 우측 하단 **`추출 실행`** 을 클릭합니다.

> [!NOTE]
> `svn_extractor.exe`만 따로 꺼내 옮기면 실행되지 않습니다. 반드시 `_internal` 폴더 및 `svn_extractor.exe.config`와 함께 폴더째로 이동하세요.

### 개발자 직접 실행

```bash
git clone git@github.com:sylee-coder/svn-commit-extractor.git
cd svn-commit-extractor
pip install pywebview
python svn_extractor.py
```

> [!TIP]
> `pywebview`가 설치되지 않은 환경에서는 표준 라이브러리 `tkinter` UI로 자동 폴백됩니다. `bin/svn.exe`가 없으면 시스템 `PATH`의 `svn`을 사용합니다.

---

## 파일 필터 치트시트

| 입력 예시 | 의미 |
| :--- | :--- |
| *(비움)* | 변경된 모든 파일 추출 |
| `*.java` 또는 `java` | `.java` 파일만 추출 (파생 `.class`도 함께 추출) |
| `*.jsp; *.js` | `.jsp`와 `.js` 파일만 추출 (`;` 또는 `,` 구분) |
| `!*.css` | `.css` 파일을 제외하고 모두 추출 |
| `*.jsp; !*Layout.jsp` | `.jsp` 중 `Layout.jsp`로 끝나는 파일만 제외 |
| `pub/web/` | 경로에 `pub/web/` 폴더가 포함된 하위 파일만 추출 |

---

## 키보드 단축키

| 단축키 | 동작 |
| :--- | :--- |
| `Space` | 포커스된 커밋 체크 / 해제 |
| `F5` / `Ctrl + R` | 커밋 히스토리 새로고침 |
| `Ctrl + F` | 커밋 검색 입력칸 포커스 |
| `Ctrl + Enter` | 추출 즉시 실행 |
| `Ctrl + L` | 하단 서랍(`로그` · `_변경목록.txt` · `폴더 구조`) 토글 |
| `ESC` | 열린 달력 · 필터 팝오버 · 완료 알림 모달 닫기 |

---

## 추출 결과 구조

추출이 완료되면 저장 위치 아래 `YYYYMMDDHHmmSS/` 타임스탬프 폴더가 생성됩니다.

```text
운영 배포/
└── 20261223103000/
    ├── src/
    │   └── main/
    │       ├── java/com/example/OrderController.java
    │       ├── resources/sqlmap/Order_SQL.xml
    │       └── webapp/
    │           ├── WEB-INF/
    │           │   ├── classes/
    │           │   │   ├── com/example/OrderController.class
    │           │   │   ├── com/example/OrderController$1.class
    │           │   │   └── sqlmap/Order_SQL.xml
    │           │   └── jsp/order/orderList.jsp
    │           └── js/order.js
    └── _변경목록.txt        # 추출·삭제(서버 대응 경로 포함)·확인 필요 목록 및 전체 로그
```

---

## 요구 사항

- **운영체제**: Windows 10 / 11 (64비트, Microsoft Edge WebView2 기본 탑재)
- **Python (직접 실행 시)**: Python 3.10 이상, `pywebview`
- **SVN**: 번들 `bin/svn.exe` 또는 시스템 `PATH`의 `svn` (TortoiseSVN CLI 등)
- **`.class` 추출 시**: 대상 프로젝트가 빌드되어 Working Copy 내 `WEB-INF/classes`가 존재해야 함

---

## 빌드 및 배포

### PyInstaller 폴더형(onedir) 패키징

```bash
pyinstaller --noconfirm svn_extractor.spec
```

- `dist/svn_extractor/`에 `svn_extractor.exe`, `svn_extractor.exe.config`, `_internal/`이 생성됩니다.
- 폴더형(onedir)은 실행 시 임시 폴더 압축 해제가 없어 구동이 빠릅니다.
- `svn_extractor.exe.config`(`<loadFromRemoteSources enabled="true" />`)가 exe 옆에 함께 배치되어 `\\wsl.localhost`, 사내 공유 폴더(UNC), 인터넷 다운로드 ZIP(Mark-of-the-Web) 환경에서도 WebView2가 정상 실행됩니다.

### 테스트

```bash
python -m unittest discover -s tests -v
```

리비전 파싱, 파일 필터(포함/제외 모순 차단), BOM+정규식 Java 패키지 파싱, CP949 깨짐 복원, XML 제어문자 정화, 사전 점검, 모의 SVN E2E 추출, 배포 폴더 트리 생성, GUI 스모크 테스트 등 **25개 자동화 테스트**를 포함합니다.

---

## 프로젝트 구조

```text
svn-commit-extractor/
├── svn_extractor.py          # 핵심 SVN/추출 엔진 + PyWebView 브릿지 + Tkinter 폴백
├── svn_extractor.exe.config  # .NET loadFromRemoteSources 설정 (UNC·다운로드 ZIP 대응)
├── app_icon.ico              # Windows EXE / 작업표시줄 멀티사이즈 아이콘
├── ui/
│   ├── index.html            # Swiss Editorial Light / Ink Dark WebView2 UI
│   └── PretendardVariable.woff2
├── fonts/                    # 내장 나눔고딕(Tkinter 폴백용) + OFL.txt
└── tests/
    ├── test_history.py
    └── test_extractor_comprehensive.py
```

---

## 변경 이력

<details open>
<summary><strong>v2.0 (2026-12-22) — Swiss Editorial Edition</strong></summary>

- Edge WebView2(`pywebview`) + `Pretendard Variable` 기반 스위스 에디토리얼 UI 전면 개편
- 팝업 없는 통합 스플릿 워크스페이스(커밋 타임라인 + 실시간 배포 요약·사전 점검)
- `PAPER LIGHT` ↔ `INK DARK` 듀얼 테마 및 Windows 11 제목 표시줄(DWM) 실시간 연동
- 월별 2-클릭 범위 선택 달력 팝오버, 작성자별 필터, 쉬머 스켈레톤 로더 추가
- 원클릭 스마트 파일 필터 팝오버(`+ 필터 ▾`), 포함/제외 모순 자동 차단, 필터 활성화 표시
- 비례 안전도 게이지 바, 추출 완료 알림 모달, 3-탭 하단 서랍(`로그` · `_변경목록.txt` · `폴더 구조`)
- CP949/Latin-1 깨짐 커밋 메시지 자동 복원, XML 1.0 제어문자 정화, `svn_extractor.exe.config` UNC/MOTW 대응
- 전용 추출 심볼 `app_icon.ico`, 최근 경로 8개 기록, 단축키 안내(`?`) 추가

</details>

<details>
<summary><strong>v1.0 ~ v1.4 이전 이력</strong></summary>

- **v1.4 (2026-12-11)**: 다크 테마 개편, 숫자 카드 결과 요약, 폴더형(onedir) 경량 빌드 전환
- **v1.3 (2026-12-11)**: 날짜·기간별 커밋 히스토리 조회 및 체크 추출 추가
- **v1.2 (2026-11-19)**: 파일 필터(포함/제외 패턴) 기능 추가
- **v1.1 (2026-11-19)**: 한글 경로 XML 파싱, 다중 리비전, 리소스 `WEB-INF/classes` 복사, 확인 필요 경고, `_변경목록.txt` 추가
- **v1.0**: 최초 배포

</details>
