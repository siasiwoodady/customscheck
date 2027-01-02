# CustomsCheck 공식 DB 자동 갱신 설정 가이드

이 폴더(`CustomsCheck36_챗봇최신버전(26.12.27)`)에는 **식약처·법제처 공식 Open API**를 2주에 1회(격주) 자동으로 조회해 `index.html`의 금지 DB를 갱신하고, 기존 **GitHub → Netlify** 자동 배포 흐름으로 반영하는 스크립트가 구성되어 있습니다.

모든 스크립트는 **Python 3.12 표준 라이브러리만 사용**하므로 별도 패키지 설치가 필요 없습니다.

---

## 1. 자동 갱신 대상과 필요한 무료 API 키

현재는 **식품안전나라 `I2715` (`FOODSAFETY_API_KEY`)** 단독으로 위해제품명(`PROHIBITED_PRODUCTS`)과 검출 위해성분(`PROHIBITED_INGREDIENTS`)을 함께 자동 갱신합니다. 공공데이터포털 키(`MFDS_SERVICE_KEY`)는 선택 사항입니다(`ENABLE_DATA_GO_KR=1` 설정 시 활성화).

| 갱신 대상 | 공식 출처 | GitHub Secret 이름 | 반영 방식 |
| :--- | :--- | :--- | :--- |
| `PROHIBITED_PRODUCTS` &<br>`PROHIBITED_INGREDIENTS` | [식품안전나라 — 해외직구 위해식품 차단정보 (`I2715`)](https://www.foodsafetykorea.go.kr/api/openApiInfo.do?menu_grp=MENU_GRP31&menu_no=661&show_cnt=10&start_idx=1&svc_no=I2715) | `FOODSAFETY_API_KEY` | 완전 자동 병합<br>(신규 차단 제품명 + 검출 성분 자동 추가, 기존 수동 항목 유지) |
| `PROHIBITED_DRUGS`<br>(마약류·향정·대마·원료물질) | [법제처 국가법령정보 공동활용 Open API](https://open.law.go.kr) | `LAW_OC` | 개정 감지 + 후보 저장 (`PENDING_REVIEW`)<br>*(원하면 자동 병합 가능)* |
| *(선택)* `PROHIBITED_INGREDIENTS` 추가 보강 | [공공데이터포털 — 해외직구식품 국내 반입차단 대상 원료성분 (`15132686`)](https://www.data.go.kr/data/15132686/openapi.do) | `MFDS_SERVICE_KEY` | `ENABLE_DATA_GO_KR=1` 설정 시 활성화 |

> **팁:** 받은 키부터 먼저 등록하면 해당 항목만 먼저 자동 갱신되고 나머지는 안전하게 건너뜁니다.

### API 키 발급 시 주의사항
- **`FOODSAFETY_API_KEY` (식품안전나라)**: 개발 계정 신청 후 발급되는 인증키를 그대로 넣으면 됩니다.
- **`LAW_OC` (법제처)**: 보통 가입 **이메일 아이디 앞부분**(예: `gildong`)이며, 숫자 번호가 아닙니다. IP 제한이 걸릴 수 있으므로 GitHub Actions에서 `필수입력요소/사용자 정보 검증에 실패` 오류가 나면 `open.law.go.kr` 마이페이지에서 OC 값과 IP 제한 설정을 확인해 주세요.
- **`MFDS_SERVICE_KEY` (공공데이터포털, 선택)**: 추후 발급받아 쓸 경우 Encoding/Decoding 키 모두 이중 인코딩 없이 자동 처리됩니다.

---

## 2. GitHub 저장소 연결 및 Secret 등록

1. 이 폴더의 모든 파일(`.github/`, `scripts/`, `db/`, `index.html` 등)을 기존 Netlify와 연결된 **GitHub 저장소 루트**에 업로드(push)합니다.
2. GitHub 저장소 → **Settings** → **Secrets and variables** → **Actions**로 이동합니다.
3. **New repository secret**을 눌러 아래 항목을 추가합니다.
   - `MFDS_SERVICE_KEY`
   - `FOODSAFETY_API_KEY`
   - `LAW_OC`
4. **인증키는 절대로 `index.html`이나 코드 파일에 직접 적지 마세요.**

### 선택 사항 (GitHub Repository Variables)
필요할 때만 **Settings → Secrets and variables → Actions → Variables** 탭에 추가할 수 있습니다.
- `MFDS_INGREDIENTS_API_URL`: 공공데이터포털 상세 문서의 호출 URL이 기본값과 다를 경우 직접 지정
- `FOODSAFETY_SERVICE_ID`: 식품안전나라 서비스 코드 변경 시 지정 (기본값 `I2715`)
- `LAW_AUTO_MERGE`: `1`로 설정하면 법제처 별표 후보도 `PROHIBITED_DRUGS`에 자동 병합 (기본값 `0`, 검토 우선)

---

## 3. 첫 테스트 및 자동 실행

1. GitHub 저장소 상단 **Actions** 탭 → **CustomsCheck 공식 DB 자동 동기화** 선택
2. **Run workflow** 버튼을 누르고 먼저 `dry_run`을 체크해 검증만 실행합니다.
3. 요약 화면(Summary)에서 각 API가 **성공**으로 표시되는지 확인한 뒤, `dry_run`을 해제하고 다시 실행합니다.
4. 성공하면 `index.html`과 `db/` 파일이 자동 커밋·푸시되며, 기존에 연결된 **Netlify**가 변경사항을 감지해 자동으로 재배포합니다.
5. 이후 **2주에 1회(격주 월요일 한국시간 오전 6시 / `UTC 일요일 21:00`)**에 자동 실행됩니다. (수동 `Run workflow` 실행은 주기와 무관하게 즉시 실행됩니다.)
6. 웹앱 화면 상단 안내 배너와 `금지 DB 도감·검색` 탭에 **최근 자동 갱신 일시(KST)**가 표시됩니다.

---

## 4. 수동 항목 유지/제외 및 법제처 보고서 확인

- **`db/manual_overrides.json`**: 공식 API 목록에 없지만 꼭 유지해야 할 항목은 `alwaysInclude`, 오검출로 제외할 항목은 `alwaysExclude` 배열에 넣어 두면 다음 자동 갱신에도 계속 반영됩니다.
- **`db/law_narcotics/change_report.txt`**: 마약류 관리에 관한 법률 시행령 별표 1~8의 개정 여부와 차이점(diff)이 기록됩니다. Actions 실행 결과의 **Artifacts**(`narcotics-law-sync-result`)에서도 내려받을 수 있습니다.
- **안전장치**: API 호출이 실패하거나 빈 응답이 오면 스크립트는 기존 `index.html` DB를 절대 덮어쓰지 않습니다.
