# 법제처 마약류 시행령 별표 감지 결과 폴더

`LAW_OC` 시크릿을 GitHub 저장소에 등록하고 자동 동기화를 실행하면 이 폴더에 아래 파일이 생성됩니다.

- `state.json`: 마지막으로 확인한 시행령 메타데이터(시행일, 공포일, SHA-256 해시)와 별표 원문 스냅샷
- `law_<시행일>.xml`: 법제처 Open API에서 내려받은 시행령 원문 XML
- `annexes_<시행일>.json`: 추출된 별표 1~8 원문 텍스트
- `candidates.json`: 별표에서 추출된 검토용 성분 후보 목록 (`PENDING_REVIEW`)
- `change_report.txt`: 이전 실행 대비 변경 여부 및 차이점(diff) 보고서

기본 설정에서는 법령 개정 시 `PROHIBITED_DRUGS`를 자동으로 덮어쓰지 않고 검토 후보로 저장합니다.
관리자 검토 후 유지할 항목은 `db/manual_overrides.json`의 `drugs.alwaysInclude`에 추가하거나,
자동 병합을 원하면 GitHub 저장소 Variable에 `LAW_AUTO_MERGE=1`을 설정하세요.
