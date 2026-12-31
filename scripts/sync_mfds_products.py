#!/usr/bin/env python3
"""식약처 해외직구 위해식품 차단정보 OpenAPI (식품안전나라 I2715) 동기화 스크립트.

I2715 응답의 PRDT_NM(제품명)과 INGR_NM_LST(검출 성분명 목록)를 모두 활용해
PROHIBITED_PRODUCTS와 PROHIBITED_INGREDIENTS를 함께 자동 갱신합니다.

필수 환경변수:
  FOODSAFETY_API_KEY: 식품안전나라 OpenAPI 인증키

선택 환경변수:
  FOODSAFETY_SERVICE_ID: 서비스 ID (기본값: I2715)
  FOODSAFETY_API_BASE: API 베이스 URL (기본값: https://openapi.foodsafetykorea.go.kr/api)
  SYNC_INGREDIENTS_FROM_I2715: "0"이면 성분(PROHIBITED_INGREDIENTS) 병합 생략 (기본값: "1")
  CUSTOMSCHECK_HTML: index.html 경로
  DRY_RUN: "1"이면 index.html / JSON 파일을 쓰지 않고 검증만 수행
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.parse
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

DEFAULT_API_BASE = "https://openapi.foodsafetykorea.go.kr/api"
DEFAULT_SERVICE_ID = "I2715"
SOURCE_NAME = "식품의약품안전처 해외직구 위해식품 차단정보 (식품안전나라 I2715)"
SOURCE_URL = "https://www.foodsafetykorea.go.kr/api/openApiInfo.do?menu_grp=MENU_GRP31&menu_no=661&show_cnt=10&start_idx=1&svc_no=I2715"
DB_PATH = common.ROOT / "db" / "mfds_products.json"
PAGE_SIZE = 1000
MAX_PAGES = 50

GENERIC_IGNORE = {
    "collagen", "extract", "powder", "oil", "root", "seed", "leaf", "bark",
    "herb", "acid", "salt", "hcl", "water", "sugar", "vitamin", "mineral",
    "protein", "amino", "peptide", "bovine", "porcine", "ovine", "animal",
    "plant", "fruit", "berry", "tea", "coffee", "honey", "gum",
    "젤리", "분말", "추출물", "콜라겐", "단백질", "비타민", "소", "돼지", "우피", "우골",
}

QUALIFIER_INSIDE_PAREN = (
    "bovine", "porcine", "ovine", "animal", "cattle", "pig", "cow",
    "우피", "우골", "소", "돼지", "유래", "추출",
)


def _find_value(item: dict[str, Any], *names: str) -> str:
    lowered = {str(k).lower(): v for k, v in item.items()}
    for name in names:
        value = lowered.get(name.lower())
        if value is not None and str(value).strip():
            return common.clean_text(value)
    return ""


def _clean_product_name(name: str) -> str:
    """제품명 앞뒤 불필요한 기호/공백을 정리합니다."""
    cleaned = common.clean_text(name)
    cleaned = re.sub(r"\s*[\(\[]\s*[\)\]]\s*", " ", cleaned)
    cleaned = re.sub(r" {2,}", " ", cleaned).strip(" ,;/-")
    return cleaned


def _extract_ingredients_from_list(raw_list: str) -> list[str]:
    """INGR_NM_LST 문자열에서 성분명을 안전하게 분리·정규화합니다.

    - 숫자 사이의 쉼표(1,3-DMAA, 2,4-DNP)는 보존하고 일반 쉼표·세미콜론으로 분리합니다.
    - Collagen(Bovine)처럼 괄호 안이 유래/수식어인 경우 통째로 유지합니다.
    - Ligandrol(LGD-4033)처럼 괄호 안이 코드/별칭인 경우 바깥·안쪽 명칭을 모두 추출합니다.
    - 단일 일반어(Collagen, Extract, Oil 등)는 오검출 방지를 위해 단독 항목으로 추가하지 않습니다.
    """
    if not raw_list:
        return []

    parts = re.split(r"(?:(?<!\d),(?!\d)|,\s+|;)", raw_list)
    extracted: list[str] = []

    for part in parts:
        token = common.clean_text(part).strip(" ,;/-")
        if not token or len(token) < 2 or token.isdigit():
            continue

        paren_match = re.match(r"^([^(]+?)\s*\(([^()]+)\)$", token)
        if paren_match:
            outer = common.clean_text(paren_match.group(1)).strip(" ,;/-")
            inner = common.clean_text(paren_match.group(2)).strip(" ,;/-")
            inner_lower = inner.casefold()

            if any(q in inner_lower for q in QUALIFIER_INSIDE_PAREN):
                if token.casefold() not in GENERIC_IGNORE:
                    extracted.append(token)
            else:
                if len(outer) >= 3 and not outer.isdigit() and outer.casefold() not in GENERIC_IGNORE:
                    extracted.append(outer)
                if len(inner) >= 3 and not inner.isdigit() and inner.casefold() not in GENERIC_IGNORE:
                    extracted.append(inner)
        else:
            if token.casefold() not in GENERIC_IGNORE:
                extracted.append(token)

    return extracted


def _normalize_record(item: dict[str, Any]) -> dict[str, Any] | None:
    product_name = _clean_product_name(
        _find_value(item, "PRDT_NM", "PRDLST_NM", "PRODUCT_NM", "제품명")
    )
    if not product_name or len(product_name) < 2:
        return None

    return {
        "productName": product_name,
        "manufacturer": _find_value(item, "MUFC_NM", "BSSH_NM", "제조사"),
        "country": _find_value(item, "MUFC_CNTRY_NM", "MNF_CNTRY_NM", "제조국"),
        "detectedIngredients": _find_value(item, "INGR_NM_LST", "DTCT_INGR", "검출성분"),
        "harmfulMaterial": _find_value(item, "HRMF_MTRL_NM", "유해물질"),
        "blockedAt": _find_value(item, "STT_YMD", "RTRVL_PD_BEGIN", "CRET_DTM", "REG_DT", "등록일"),
        "blockEndAt": _find_value(item, "END_YMD", "RTRVL_PD_END"),
        "updatedAt": _find_value(item, "LAST_UPDT_DTM", "CRET_DTM"),
        "imageUrl": _find_value(item, "IMG_URL", "IMAGE_URL", "ATT_FILE_NO_MAIN"),
    }


def _fetch_all(api_key: str, api_base: str, service_id: str) -> list[dict[str, Any]]:
    encoded_key = urllib.parse.quote(api_key.strip(), safe="")
    base = api_base.rstrip("/")
    all_rows: list[dict[str, Any]] = []
    total_count: int | None = None

    for page in range(1, MAX_PAGES + 1):
        start_idx = (page - 1) * PAGE_SIZE + 1
        end_idx = page * PAGE_SIZE
        url = f"{base}/{encoded_key}/{service_id}/json/{start_idx}/{end_idx}"
        raw, _ = common.http_get_bytes(url, timeout=45, retries=3)
        text = raw.decode("utf-8-sig", errors="replace").strip()

        if not text.startswith("{"):
            raise RuntimeError(f"식품안전나라 API({service_id})가 JSON이 아닌 응답을 반환했습니다: {text[:300]!r}")

        data = json.loads(text)
        section = data.get(service_id)
        if not isinstance(section, dict):
            root_result = data.get("RESULT", {})
            if isinstance(root_result, dict) and root_result.get("CODE"):
                raise RuntimeError(
                    f"식품안전나라 API({service_id}) 오류 [{root_result.get('CODE')}]: {root_result.get('MSG', '')}"
                )
            raise RuntimeError(f"식품안전나라 API({service_id}) 응답 형식이 예상과 다릅니다: {str(data)[:300]}")

        result = section.get("RESULT", {}) or {}
        code = str(result.get("CODE", "")).strip()
        msg = str(result.get("MSG", "")).strip()

        if code == "INFO-200":
            break
        if code and code != "INFO-000":
            raise RuntimeError(f"식품안전나라 API({service_id}) 오류 [{code}]: {msg}")

        raw_total = section.get("total_count")
        if raw_total is not None and str(raw_total).isdigit():
            total_count = int(raw_total)

        rows = section.get("row") or []
        if not isinstance(rows, list) or not rows:
            break
        all_rows.extend(r for r in rows if isinstance(r, dict))

        if total_count is not None and len(all_rows) >= total_count:
            break
        if len(rows) < PAGE_SIZE:
            break
    else:
        raise RuntimeError(f"식품안전나라 API({service_id}) 페이지가 {MAX_PAGES}페이지를 초과해 중단했습니다.")

    return all_rows


def sync_products(
    html_path: Path | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """식품안전나라 I2715 API를 조회해 제품명 및 검출 성분 DB와 index.html을 갱신합니다."""
    api_key = os.getenv("FOODSAFETY_API_KEY", "").strip()
    if not api_key:
        return {"source": "products", "status": "SKIPPED", "reason": "FOODSAFETY_API_KEY 미설정"}

    target_html = html_path or Path(os.getenv("CUSTOMSCHECK_HTML", str(common.DEFAULT_HTML_PATH)))
    if not target_html.exists():
        raise RuntimeError(f"HTML 파일이 없습니다: {target_html}")

    api_base = os.getenv("FOODSAFETY_API_BASE", DEFAULT_API_BASE).strip() or DEFAULT_API_BASE
    service_id = os.getenv("FOODSAFETY_SERVICE_ID", DEFAULT_SERVICE_ID).strip() or DEFAULT_SERVICE_ID
    sync_ingredients_flag = os.getenv("SYNC_INGREDIENTS_FROM_I2715", "1").strip() != "0"

    raw_rows = _fetch_all(api_key, api_base, service_id)
    records: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    product_names: list[str] = []
    seen_ingredients: set[str] = set()
    ingredient_names: list[str] = []

    for raw in raw_rows:
        record = _normalize_record(raw)
        if not record:
            continue
        records.append(record)

        pkey = record["productName"].casefold()
        if pkey not in seen_names:
            seen_names.add(pkey)
            product_names.append(record["productName"])

        for ing in _extract_ingredients_from_list(record["detectedIngredients"]):
            ikey = ing.casefold()
            if ikey not in seen_ingredients:
                seen_ingredients.add(ikey)
                ingredient_names.append(ing)

    if not product_names:
        raise RuntimeError(f"식품안전나라 API({service_id}) 응답에서 유효한 위해제품명을 찾지 못했습니다. 기존 DB를 유지합니다.")

    product_names.sort(key=lambda x: x.casefold())
    ingredient_names.sort(key=lambda x: x.casefold())

    overrides = common.load_overrides()
    prod_overrides = overrides.get("products", {})
    ing_overrides = overrides.get("ingredients", {})

    html = target_html.read_text(encoding="utf-8")
    existing_products = common.extract_js_string_array(html, "PROHIBITED_PRODUCTS")
    merged_products = common.merge_name_lists(
        existing=existing_products,
        added=product_names,
        always_include=prod_overrides.get("alwaysInclude", []),
        removed=[],
        always_exclude=prod_overrides.get("alwaysExclude", []),
        min_len=2,
    )

    existing_ingredients = common.extract_js_string_array(html, "PROHIBITED_INGREDIENTS")
    if sync_ingredients_flag and ingredient_names:
        merged_ingredients = common.merge_name_lists(
            existing=existing_ingredients,
            added=ingredient_names,
            always_include=ing_overrides.get("alwaysInclude", []),
            removed=[],
            always_exclude=ing_overrides.get("alwaysExclude", []),
            min_len=2,
        )
    else:
        merged_ingredients = list(existing_ingredients)

    synced_at = common.now_iso()
    if not dry_run:
        updated_html = common.replace_js_string_array(html, "PROHIBITED_PRODUCTS", merged_products, items_per_line=5)
        if sync_ingredients_flag and ingredient_names:
            updated_html = common.replace_js_string_array(
                updated_html, "PROHIBITED_INGREDIENTS", merged_ingredients, items_per_line=6
            )
        target_html.write_text(updated_html, encoding="utf-8")

        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        snapshot = {
            "schemaVersion": 2,
            "source": SOURCE_NAME,
            "sourceUrl": SOURCE_URL,
            "serviceId": service_id,
            "syncedAt": synced_at,
            "totalCount": len(records),
            "productNameCount": len(product_names),
            "ingredientNameCount": len(ingredient_names),
            "records": records,
            "productNames": product_names,
            "ingredientNames": ingredient_names,
        }
        DB_PATH.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "source": "products",
        "status": "OK",
        "syncedAt": synced_at,
        "serviceId": service_id,
        "apiTotal": len(records),
        "uniqueProductNames": len(product_names),
        "htmlBeforeCount": len(existing_products),
        "htmlAfterCount": len(merged_products),
        "ingredientsSynced": bool(sync_ingredients_flag and ingredient_names),
        "uniqueIngredientNames": len(ingredient_names),
        "ingredientsBeforeCount": len(existing_ingredients),
        "ingredientsAfterCount": len(merged_ingredients),
        "dryRun": dry_run,
    }


def main() -> int:
    dry_run = os.getenv("DRY_RUN", "0").strip() == "1"
    result = sync_products(dry_run=dry_run)
    print(json.dumps(result, ensure_ascii=False))
    if result["status"] == "SKIPPED":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
