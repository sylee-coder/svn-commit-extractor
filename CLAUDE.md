# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 프로젝트 개요

**SVN 커밋 파일 자동 추출 프로그램** — 특정 SVN 리비전에서 변경된 파일을 Working Copy에서 타임스탬프 폴더로 자동 복사하는 Windows GUI 도구.

Java 기반 웹 프로젝트의 배포 작업을 지원하기 위해, `.java` 파일 수정 시 컴파일된 `.class` 파일(및 내부 클래스 `$`)도 함께 추출하고, 소스 루트 아래 리소스(`.xml`, `.properties` 등)는 `WEB-INF/classes` 트리 구조에 맞춰 복사한다.

## 디렉터리 구조

```
01_project_svn/
  svn_extractor.py          # 개발 중인 소스 (코어 엔진 + PyWebView 브릿지 + Tkinter 폴백)
  svn_extractor.exe.config  # .NET loadFromRemoteSources 설정 (UNC·인터넷 다운로드 WebView2 로드 필수)
  app_icon.ico              # EXE 및 작업표시줄 멀티사이즈 아이콘
  ui/                       # WebView2 Swiss Editorial UI (index.html, PretendardVariable.woff2)
  fonts/                    # 내장 폰트 (NanumGothic-Regular/Bold.ttf, OFL.txt — Tkinter 폴백용)
  tests/                    # 단위·E2E·GUI 테스트 스위트 (25개)

00_Completion/SVN 소스 추출기/
  svn_extractor.py          # 배포된 완성본 소스
  app_icon.ico              # EXE 아이콘
  ui/                       # WebView2 UI 자산 (spec datas 포함)
  fonts/                    # 내장 폰트 (spec datas 포함)
  svn_extractor.spec        # PyInstaller 스펙 파일 (폴더형 + bin 필수 svn + ui/fonts/webview)
  bin/                      # TortoiseSVN 바이너리 묶음 (svn.exe 포함)
  build/                    # PyInstaller 빌드 중간 산출물
  dist/                     # 배포 폴더(svn_extractor/), 사용설명서.txt, 배포 zip
  실행파일 만들기.txt        # 빌드 명령어 메모
```

## 실행 및 빌드

### 개발 중 직접 실행 (Python)
```bash
cd 01_project_svn
python svn_extractor.py
```
> `bin/svn.exe`가 스크립트와 같은 위치에 없으면 시스템 PATH의 `svn`으로 폴백한다.

### 폴더형 패키징 (Windows Python에서 실행)
```bash
cd "00_Completion/SVN 소스 추출기"
pyinstaller --noconfirm svn_extractor.spec
```
결과는 `dist/svn_extractor/` 폴더(`svn_extractor.exe` + `_internal/`)이고, frozen 환경의 `sys._MEIPASS`는 `_internal`을 가리킨다.
- **폴더형(onedir)을 쓰는 이유:** 파일 하나(`--onefile`)는 실행할 때마다 임시 폴더에 풀어 시작이 2~3초 걸리고, 폴더형은 약 0.5초다. `\\wsl.localhost` 위치에서 실행하면 어느 쪽이든 몇 초 더 걸린다.
- **bin 줄이기:** `bin/` 49MB 중 `svn.exe` + `libsvn_tsvn/libapr_tsvn/libaprutil_tsvn/intl3_tsvn/libsasl.dll` + `sasl*.dll` + `TortoisePlink.exe`만 spec에서 골라 넣는다(`objdump -p`로 svn.exe의 DLL 의존을 확인함).
- **배포 zip:** 최상위에 `SVN 커밋 파일 자동 추출 프로그램/` 폴더를 두고, exe·`_internal`·사용설명서를 넣는다. `svn_extractor_config.json`(개인 설정)은 넣지 않는다.

## 핵심 로직 흐름

1. **`get_svn_path()`** — PyInstaller frozen 환경(`sys._MEIPASS`)과 일반 Python 실행 환경 모두에서 `bin/svn.exe` 경로를 결정한다.
2. **`parse_revision_input()` / `get_changed_paths()`** — 리비전 입력(`27376`, `27376:27387`, `27376,27387` 혼용 가능)을 `(시작, 끝)` 목록으로 바꾸고, 항목마다 `svn diff --summarize --xml`(단일은 `-c`, 범위는 `-r 시작-1:끝`)을 실행해 결과를 합친다. 텍스트 출력은 Windows에서 CP949로 나와 한글 경로가 깨지므로 항상 UTF-8인 `--xml`을 쓴다(stderr만 `mbcs`로 디코딩). `item="deleted"`는 변경목록의 삭제 목록으로, `item="none"`(속성만 변경)·`kind="dir"`은 스킵한다.
2-1. **파일 필터** — `parse_file_filter()`가 입력(`;`/`,` 구분, `!` 제외, 확장자만 적으면 `*.ext`)을 포함·제외 패턴으로 바꾸고, `passes_filter()`가 `/` 없는 패턴은 파일 이름에, 있는 패턴은 경로에 `fnmatch`로 맞춘다(소문자 비교). 변경 목록 단계에서 걸러 `.class`·리소스 파생 추출도 원본을 따른다. 필터 값은 설정 파일(`file_filter`)에 저장된다.
3. **`get_wc_status()`** — `svn status -v --xml` 한 번(로컬만 읽음)으로 파일별 로컬 상태와 마지막 커밋 리비전을 얻어, 커밋 안 된 로컬 변경·입력 리비전 이후 재수정·Working Copy 미반영(Update 필요)을 경고한다.
4. **`.class` 추출** — `.java` 파일마다 소스 내 `package` 선언을 파싱(`utf-8-sig`) → `WEB-INF/classes/<패키지 경로>/` 에서 `ClassName.class` 및 `ClassName$*.class` 를 찾아 동일 구조로 복사. `.class`가 `.java`보다 오래되면 빌드 필요 경고.
5. **리소스 → WEB-INF/classes 복사** — `source_relative_path()`가 소스 루트(`src/main/java/`, `src/main/resources/`, `src/java/`, `src/resources/`, 레거시 `src/`) 이후 경로를 구해, `.java`가 아닌 파일(XML, properties 등)을 `WEB-INF/classes` 트리에 복사한다. `src/main/webapp/`, `src/test/`, `pom.xml` 등 소스 루트가 아닌 파일은 건너뛴다.
6. **`write_manifest()`** — 추출 폴더에 `_변경목록.txt`(추출·삭제·확인 필요 목록, 삭제 파일의 서버 WEB-INF/classes 대응 경로, 전체 로그)를 저장한다.
7. **`find_web_inf_classes_all()`** — 프로젝트 내 `.svn`, `.git` 디렉터리를 제외하고 `os.walk`로 `WEB-INF/classes` 경로를 찾는다.

## 의존성

- **UI 실행 (권장)**: `pywebview` (Windows 내장 Edge WebView2 사용, `pip install pywebview`). 미설치 환경에서는 표준 라이브러리 `tkinter` UI로 자동 폴백한다.
- **코어 엔진**: 표준 라이브러리만 사용 (`subprocess`, `shutil`, `threading`, `datetime`, `xml.etree`, `fnmatch`, `ctypes`, `re`, `json`).
- **XML 안전 파싱 및 깨짐 복원**: `parse_xml_safe()`로 불법 XML 1.0 제어문자를 정화하고, `fix_mojibake()`로 TortoiseSVN Latin-1/CP949 깨짐 커밋 메시지를 자동 복원한다.

## 주의 사항

- 이 도구는 **Windows 전용**이다. `svn.exe` 번들, `subprocess.CREATE_NO_WINDOW`, PyInstaller EXE 모두 Windows를 전제한다.
- `.class` 추출은 Working Copy 내에 실제 빌드 산출물(`WEB-INF/classes`)이 존재해야 동작한다. 빌드되지 않은 상태에서는 경고 후 스킵된다.
- `01_project_svn/svn_extractor.py`가 현재 개발 파일이며, `00_Completion/` 쪽은 배포 완성본이다. 기능 수정 시 두 파일을 동기화해야 한다.
