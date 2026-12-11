# SVN Commit Extractor

SVN 특정 리비전에서 변경된 파일을 Working Copy로부터 타임스탬프 폴더로 자동 추출하는 Windows GUI 도구.

`.java` 파일 수정 시 컴파일된 `.class` 파일(내부 클래스 `$` 포함)도 함께 추출하고, 소스 루트 아래 리소스(`.xml`, `.properties` 등)는 `WEB-INF/classes` 트리 구조에 맞춰 자동 복사한다.

## 주요 기능

- SVN 리비전 단위, 범위(`100:200`), 여러 개(`100,105`, 범위와 혼용 가능) 지정 추출
- 커밋 히스토리: 오늘·어제·최근 7일 또는 기간을 지정해 커밋 목록(작성자·메시지·바뀐 파일)을 보고, 체크한 리비전만 바로 추출
- 파일 필터: 특정 파일·확장자만 추출(`*.java; *.jsp`) 또는 제외(`!*.css`), `/` 포함 시 경로 기준
- 한글 경로 지원 (`svn diff --summarize --xml` 사용)
- 삭제된 파일(`D` 상태)은 복사하지 않고 변경목록 파일에 서버 쪽 대응 경로와 함께 정리
- `.java` 변경 시 대응하는 `.class` / `$InnerClass.class` 자동 탐색 및 복사 (테스트 소스 제외)
- 소스 루트 아래 리소스 변경 시 `WEB-INF/classes` 트리 구조로 패키지 경로 유지 복사 (`src/main/webapp`, `src/test` 제외)
- 확인 필요 경고: 누락 파일, 커밋 안 된 로컬 변경, 입력 리비전 이후 재수정·Working Copy 미반영, 빌드 안 된 `.class`
- 추출 폴더에 `_변경목록.txt` 저장 (추출·삭제·확인 필요 목록, 전체 로그)
- 다크 테마 화면(제목 표시줄 포함), 얇은 진행 막대, 색 구분 로그, 숫자 카드 결과 요약, 고해상도(DPI) 화면 대응
- 멀티 모듈 프로젝트에서 `WEB-INF/classes` 복수 탐색 및 Java 파일 위치 기준 자동 선택
- 실행 중 취소 기능
- 마지막 입력값(경로, 옵션) 자동 저장 및 복원

## 요구 사항

- **Windows** 전용
- Python 3.8 이상 (직접 실행 시)
- TortoiseSVN 또는 시스템 PATH에 `svn` 명령어

## 실행 방법

### Python으로 직접 실행

```bash
python svn_extractor.py
```

> 스크립트와 같은 위치에 `bin/svn.exe`가 있으면 우선 사용, 없으면 시스템 PATH의 `svn`으로 폴백.

### 폴더형으로 패키징 (PyInstaller)

```bash
pyinstaller --noconfirm svn_extractor.spec
```

`dist/svn_extractor/` 폴더(`svn_extractor.exe` + `_internal/`)가 생성된다. 배포는 이 폴더째로 한다.
스펙 파일은 폴더형(onedir)으로 빌드하고 `bin/` 중 svn 실행에 필요한 파일만 넣는다. 실행할 때 임시 폴더에 풀지 않아 창이 약 0.5초 만에 뜬다(파일 하나 방식은 2~3초).

## 사용 방법

1. **프로젝트 경로** — SVN Working Copy 루트 경로 선택
2. **리비전 번호** — 단일(`123`), 범위(`100:200`), 여러 개(`100,105`) 입력
   - 리비전 번호를 모르면 `히스토리` 버튼 → 기간 조회 → 체크 → `체크한 N건 추출`
3. **파일 필터** (선택) — 비우면 전체, 예: `*.java`, `*.jsp; !*Layout.jsp`
4. **대상 폴더** — 추출 결과를 저장할 폴더 선택
5. **실행** 버튼 클릭

추출이 완료되면 `대상 폴더/YYYYMMDDHHmmSS/` 형태의 타임스탬프 폴더에 파일이 저장된다.

## 의존성

표준 라이브러리만 사용 — `tkinter`, `subprocess`, `shutil`, `threading`, `datetime`, `xml.etree`, `fnmatch`, `ctypes`. 별도 `pip install` 불필요.
