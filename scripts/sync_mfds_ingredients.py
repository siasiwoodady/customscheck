#!/usr/bin/env python3
"""식약처 해외직구식품 국내 반입차단 대상 원료성분 OpenAPI 동기화 스크립트.

공공데이터포털 데이터셋 ID: 15132686
https://www.data.go.kr/data/15132686/openapi.do

필수 환경변수:
  MFDS_SERVICE_KEY: 공공데이터포털 인증키 (Encoding/Decoding 키 모두 가능)

선택 환경변수:
  MFDS_INGREDIENTS_API_URL: 엔드포인트 직접 지정 (기본값 자동 탐색)
  CUSTOMSCHECK_HTML: index.html 경로
  DRY_RUN: "1"이면 index.html / JSON 파일을 쓰지 않고 검증만 수행
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import xml.etree.ElementTree as ET
from datetime import date, datetime
from pathlib import Path
from typing import Any

# 단독 실행 및 모듈 import 모두 지원
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

DEFAULT_CANDIDATE_URLS = [
    "https://apis.data.go.kr/1471000/BlockRawIrdntInfoService/getBlockRawIrdntList",
    "https://apis.data.go.kr/1471000/BlockRawIrdntInfoService",
]
SOURCE_NAME = "식품의약품안전처 해외직구식품 국내 반입차단 대상 원료성분 서비스"
SOURCE_URL = "https://www.data.go.kr/data/15132686/openapi.do"
DB_PATH = common.ROOT / "db" / "mfds_ingredients.json"
PAGE_SIZE = 1000
MAX_PAGES = 100


def _local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _find_items_in_json(value: Any) -> list[dict[str, Any]] | None:
    """응답 JSON 구조가 일부 바뀌어도 item/row 배열을 재귀적으로 탐색합니다."""
    if isinstance(value, dict):
        for key, child in value.items():
            if str(key).lower() in {"item", "items", "row", "rows"}:
                if isinstance(child, list) and all(isinstance(x, dict) for x in child):
                    return child
                if isinstance(child, dict):
                    inner_item = child.get("item")
                    if isinstance(inner_item, list) and all(isinstance(x, dict) for x in inner_item):
                        return inner_item
                    if isinstance(inner_item, dict):
                        return [inner_item]
            found = _find_items_in_json(child)
            if found is not None:
                return found
    elif isinstance(value, list):
        for child in value:
            found = _find_items_in_json(child)
            if found is not None:
                return found
    return None


def _parse_response_payload(raw: bytes) -> tuple[list[dict[str, Any]], int | None, str]:
    """JSON 또는 XML 응답을 파싱해 (items, total_count, result_code)를 반환합니다."""
    text = raw.decode("utf-8-sig", errors="replace").strip()
    if not text:
        raise RuntimeError("식약처 원료 API가 빈 응답을 반환했습니다.")

    # JSON 응답 처리
    if text.startswith("{") or text.startswith("["):
        data = json.loads(text)
        header = data.get("header", {}) if isinstance(data, dict) else {}
        if not header and isinstance(data, dict) and isinstance(data.get("response"), dict):
            header = data["response"].get("header", {}) or {}
        result_code = str(header.get("resultCode", header.get("result_code", "00"))).strip()
        result_msg = str(header.get("resultMsg", header.get("result_msg", ""))).strip()
        if result_code and result_code not in {"00", "0", "SUCCESS"}:
            raise RuntimeError(f"식약처 원료 API 오류 [{result_code}]: {result_msg or header}")

        body = data.get("body", {}) if isinstance(data, dict) else {}
        if not body and isinstance(data, dict) and isinstance(data.get("response"), dict):
            body = data["response"].get("body", {}) or {}
        total_raw = body.get("totalCount", body.get("total_count")) if isinstance(body, dict) else None
        total_count = int(total_raw) if total_raw not in (None, "") else None
        items = _find_items_in_json(data) or []
        return items, total_count, result_code or "00"

    # XML 응답 처리 (오류 XML 및 정상 XML 모두 지원)
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise RuntimeError(f"식약처 원료 API 응답을 파싱할 수 없습니다: {text[:300]!r}") from exc

    # OpenAPI 공통 오류 포맷 확인 (<returnReasonCode>, <errMsg>, <returnAuthMsg>)
    err_code = ""
    err_msg = ""
    result_code = ""
    result_msg = ""
    total_count: int | None = None
    for elem in root.iter():
        tag = _local_tag(elem.tag).lower()
        val = (elem.text or "").strip()
        if tag == "returnreasoncode" and val:
            err_code = val
        elif tag in {"errmsg", "returnauthmsg"} and val and not err_msg:
            err_msg = val
        elif tag == "resultcode" and val and not result_code:
            result_code = val
        elif tag == "resultmsg" and val and not result_msg:
            result_msg = val
        elif tag == "totalcount" and val.isdigit():
            total_count = int(val)

    if err_code and err_code not in {"00", "0"}:
        raise RuntimeError(f"식약처 원료 API 인증/호출 오류 [{err_code}]: {err_msg}")
    if result_code and result_code not in {"00", "0", "SUCCESS"}:
        raise RuntimeError(f"식약처 원료 API 오류 [{result_code}]: {result_msg}")

    items: list[dict[str, Any]] = []
    for elem in root.iter():
        if _local_tag(elem.tag).lower() in {"item", "row"}:
            children = list(elem)
            if children:
                row = {_local_tag(c.tag): (c.text or "").strip() for c in children}
                if any(row.values()):
                    items.append(row)
    return items, total_count, result_code or "00"


def _find_value(item: dict[str, Any], *names: str) -> str:
    lowered = {str(k).lower(): v for k, v in item.items()}
    for name in names:
        value = lowered.get(name.lower())
        if value is not None and str(value).strip():
            return common.clean_text(value)
    return ""


def _parse_date(raw: str) -> date | None:
    if not raw:
        return None
    normalized = raw.replace(".", "-").replace("/", "-")[:10]
    for fmt in ("%Y-%m-%d", "%Y%m%d"):
        try:
            return datetime.strptime(normalized if "-" in normalized else raw[:8], fmt).date()
        except ValueError:
            continue
    return None


def _normalize_record(item: dict[str, Any]) -> dict[str, Any] | None:
    ko = _find_value(item, "RAW_IRDNT_NM", "rawIrdntNm", "원료성분명", "원료·성분명(한글)", "IRDNT_NM")
    en = _find_value(item, "RAW_IRDNT_ENG_NM", "rawIrdntEngNm", "원료성분영문명", "원료·성분명(영문)", "IRDNT_ENG_NM")
    aliases_raw = _find_value(item, "ETC_NM", "etcNm", "기타명칭", "OTHER_NM", "otherNm", "SYNONYM_NM")
    designated = _find_value(item, "DSGNT_DT", "dsgntDt", "지정일자", "지정·해제 일자", "REG_DT")
    released = _find_value(item, "RELEASE_DT", "releaseDt", "해제일자", "DSGNT_CNCL_DT")
    reason = _find_value(item, "DSGNT_RSN", "dsgntRsn", "지정·해제 사유", "REASON", "reason")
    category = _find_value(item, "SE_NM", "seNm", "구분", "CLSF_NM")

    if not ko and not en:
        return None

    released_date = _parse_date(released)
    status = "RELEASED" if (released_date and released_date <= date.today()) else "ACTIVE"
    aliases = [
        common.clean_text(part)
        for part in re.split(r"[,;/|]\s*", aliases_raw)
        if common.clean_text(part) and len(common.clean_text(part)) >= 2
    ]

    return {
        "nameKo": ko,
        "nameEn": en,
        "aliases": aliases,
        "category": category,
        "status": status,
        "designatedAt": designated,
        "releasedAt": released,
        "reason": reason,
    }


def _build_url(base_url: str, encoded_key: str, page: int) -> str:
    sep = "&" if "?" in base_url else "?"
    return f"{base_url}{sep}serviceKey={encoded_key}&pageNo={page}&numOfRows={PAGE_SIZE}&type=json"


def _fetch_all(service_key: str, api_url_override: str = "") -> tuple[list[dict[str, Any]], str]:
    encoded_key = common.encode_data_go_kr_key(service_key)
    candidates = [api_url_override.strip()] if api_url_override.strip() else list(DEFAULT_CANDIDATE_URLS)

    selected_url: str | None = None
    first_page_items: list[dict[str, Any]] = []
    first_total: int | None = None
    last_err: Exception | None = None

    for candidate in candidates:
        url = _build_url(candidate, encoded_key, 1)
        try:
            raw, _ = common.http_get_bytes(url, timeout=40, retries=3)
            items, total_count, _ = _parse_response_payload(raw)
            selected_url = candidate
            first_page_items = items
            first_total = total_count
            break
        except urllib.error.HTTPError as exc:
            last_err = exc
            if exc.code == 404 and not api_url_override.strip():
                continue
            raise
        except Exception as exc:
            last_err = exc
            if not api_url_override.strip() and candidate != candidates[-1]:
                continue
            raise

    if selected_url is None:
        raise RuntimeError(f"사용 가능한 식약처 원료 API URL을 찾지 못했습니다: {last_err}")

    all_items = list(first_page_items)
    if first_page_items and len(first_page_items) >= PAGE_SIZE:
        page = 2
        while page <= MAX_PAGES:
            if first_total is not None and len(all_items) >= first_total:
                break
            url = _build_url(selected_url, encoded_key, page)
            raw, _ = common.http_get_bytes(url, timeout=40, retries=3)
            items, _, _ = _parse_response_payload(raw)
            if not items:
                break
            all_items.extend(items)
            if len(items) < PAGE_SIZE:
                break
            page += 1
        else:
            raise RuntimeError(f"식약처 원료 API 페이지가 {MAX_PAGES}페이지를 초과해 중단했습니다.")

    return all_items, selected_url


def _collect_names(records: list[dict[str, Any]], target_status: str) -> list[str]:
    values: set[str] = set()
    for record in records:
        if record["status"] != target_status:
            continue
        for candidate in (record["nameKo"], record["nameEn"], *record["aliases"]):
            cleaned = common.clean_text(candidate)
            if len(cleaned) >= 2:
                values.add(cleaned)
    return sorted(values, key=lambda x: x.casefold())


def sync_ingredients(
    html_path: Path | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """식약처 원료성분 API를 조회해 db/mfds_ingredients.json 및 index.html을 갱신합니다."""
    service_key = os.getenv("MFDS_SERVICE_KEY", "").strip()
    if not service_key:
        return {"source": "ingredients", "status": "SKIPPED", "reason": "MFDS_SERVICE_KEY 미설정"}

    target_html = html_path or Path(os.getenv("CUSTOMSCHECK_HTML", str(common.DEFAULT_HTML_PATH)))
    if not target_html.exists():
        raise RuntimeError(f"HTML 파일이 없습니다: {target_html}")

    api_url_override = os.getenv("MFDS_INGREDIENTS_API_URL", "").strip()
    raw_items, used_url = _fetch_all(service_key, api_url_override)

    records: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for raw in raw_items:
        record = _normalize_record(raw)
        if not record:
            continue
        identity = (record["nameKo"].casefold(), record["nameEn"].casefold())
        if identity in seen:
            continue
        seen.add(identity)
        records.append(record)

    if not records:
        raise RuntimeError("식약처 원료 API 응답에서 유효한 원료성분 항목을 찾지 못했습니다. 기존 DB를 유지합니다.")

    active_names = _collect_names(records, "ACTIVE")
    released_names = _collect_names(records, "RELEASED")
    active_count = sum(1 for r in records if r["status"] == "ACTIVE")
    released_count = sum(1 for r in records if r["status"] == "RELEASED")

    overrides = common.load_overrides().get("ingredients", {})
    html = target_html.read_text(encoding="utf-8")
    existing_names = common.extract_js_string_array(html, "PROHIBITED_INGREDIENTS")
    merged_names = common.merge_name_lists(
        existing=existing_names,
        added=active_names,
        always_include=overrides.get("alwaysInclude", []),
        removed=released_names,
        always_exclude=overrides.get("alwaysExclude", []),
        min_len=2,
    )

    synced_at = common.now_iso()
    if not dry_run:
        updated_html = common.replace_js_string_array(html, "PROHIBITED_INGREDIENTS", merged_names, items_per_line=6)
        target_html.write_text(updated_html, encoding="utf-8")

        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        snapshot = {
            "schemaVersion": 1,
            "source": SOURCE_NAME,
            "sourceUrl": SOURCE_URL,
            "endpoint": used_url,
            "syncedAt": synced_at,
            "totalCount": len(records),
            "activeCount": active_count,
            "releasedCount": released_count,
            "records": records,
            "activeNames": active_names,
            "releasedNames": released_names,
        }
        DB_PATH.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "source": "ingredients",
        "status": "OK",
        "syncedAt": synced_at,
        "endpoint": used_url,
        "apiTotal": len(records),
        "activeCount": active_count,
        "releasedCount": released_count,
        "htmlBeforeCount": len(existing_names),
        "htmlAfterCount": len(merged_names),
        "dryRun": dry_run,
    }


def main() -> int:
    dry_run = os.getenv("DRY_RUN", "0").strip() == "1"
    result = sync_ingredients(dry_run=dry_run)
    print(json.dumps(result, ensure_ascii=False))
    if result["status"] == "SKIPPED":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
