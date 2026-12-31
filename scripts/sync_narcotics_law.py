#!/usr/bin/env python3
"""법제처 국가법령정보 OpenAPI 기반 마약류 관리에 관한 법률 시행령 별표 감지·파서 (표준 라이브러리 전용).

필수 환경변수:
  LAW_OC: 법제처 Open API 인증값 (open.law.go.kr 신청)

선택 환경변수:
  LAW_QUERY: 검색어 (기본: 마약류 관리에 관한 법률 시행령)
  LAW_OUTPUT_DIR: 원문/결과 저장 폴더 (기본: db/law_narcotics)
  LAW_AUTO_MERGE: "1"이면 추출된 후보를 PROHIBITED_DRUGS에도 자동 병합 (기본: "0" 검토 우선)
  CUSTOMSCHECK_HTML: index.html 경로
  DRY_RUN: "1"이면 파일 변경 없이 검증만 수행
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import urllib.parse
import xml.etree.ElementTree as ET
from difflib import unified_diff
from pathlib import Path
from typing import Any, Iterable

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

SEARCH_URL = "https://www.law.go.kr/DRF/lawSearch.do"
DETAIL_URL = "https://www.law.go.kr/DRF/lawService.do"
DEFAULT_QUERY = "마약류 관리에 관한 법률 시행령"
DEFAULT_OUTPUT_DIR = common.ROOT / "db" / "law_narcotics"
TARGET_ANNEX_NUMBERS = {"1", "2", "3", "4", "5", "6", "7", "7의2", "8"}


def _text_of(element: ET.Element) -> str:
    return common.clean_text(" ".join(element.itertext()))


def _local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _check_law_api_error(body: str) -> None:
    """법제처 API 인증/필수입력요소/IP 미등록 오류를 친절한 메시지로 변환합니다."""
    if "필수입력요소 검증에 실패" in body:
        raise RuntimeError(
            "법제처 Open API 필수입력요소(OC) 검증에 실패했습니다. "
            "open.law.go.kr의 OC 값은 보통 가입 이메일 아이디 앞부분(예: gildong)이며, "
            "숫자 번호가 아닐 수 있습니다. 마이페이지에서 OC 값과 호출 IP 제한 설정을 확인해 주세요."
        )
    if "사용자 정보 검증에 실패" in body or "미등록 IP" in body or "인증에 실패" in body:
        raise RuntimeError(
            "법제처 Open API 인증 또는 IP 검증에 실패했습니다. "
            "open.law.go.kr 마이페이지에서 LAW_OC 값과 호출 서버 IP(GitHub Actions 사용 시 IP 제한 설정 확인)를 점검해 주세요."
        )


def _first_value(obj: Any, names: Iterable[str]) -> str | None:
    wanted = {name.lower() for name in names}
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key.lower() in wanted and value not in (None, ""):
                return str(value).strip()
        for value in obj.values():
            found = _first_value(value, names)
            if found:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = _first_value(item, names)
            if found:
                return found
    return None


def _get_text(url: str, params: dict[str, str]) -> str:
    query = urllib.parse.urlencode(params)
    referer = os.getenv("LAW_REFERER", "https://kcscustomscheck.netlify.app/").strip() or "https://kcscustomscheck.netlify.app/"
    raw, _ = common.http_get_bytes(f"{url}?{query}", timeout=40, retries=3, headers={"Referer": referer})
    text = raw.decode("utf-8-sig", errors="replace")
    _check_law_api_error(text)
    return text


def find_current_law(oc: str, query: str) -> dict[str, str]:
    params = {
        "OC": oc,
        "target": "law",
        "type": "JSON",
        "search": "1",
        "query": query,
        "display": "20",
        "page": "1",
        "sort": "ddes",
    }
    body = _get_text(SEARCH_URL, params)
    stripped = body.lstrip()

    if stripped.startswith(("{", "[")):
        data = json.loads(body)
        candidates: list[dict[str, Any]] = []

        def walk(value: Any) -> None:
            if isinstance(value, dict):
                name = _first_value(value, ("법령명한글", "법령명", "법령명_한글"))
                mst = _first_value(value, ("법령일련번호", "MST", "법령ID"))
                if name and mst:
                    candidates.append(value)
                for child in value.values():
                    walk(child)
            elif isinstance(value, list):
                for child in value:
                    walk(child)

        walk(data)
        if not candidates:
            raise RuntimeError("법령 검색 결과에서 법령명/법령ID를 찾지 못했습니다.")

        exact = next(
            (item for item in candidates if (_first_value(item, ("법령명한글", "법령명")) or "") == query),
            None,
        )
        selected = exact or next(
            (item for item in candidates if "마약류" in (_first_value(item, ("법령명한글", "법령명")) or "")),
            candidates[0],
        )
        return {
            "name": _first_value(selected, ("법령명한글", "법령명")) or query,
            "mst": _first_value(selected, ("법령일련번호", "MST")) or "",
            "lawId": _first_value(selected, ("법령ID",)) or "",
            "ancYd": _first_value(selected, ("공포일자", "ancYd")) or "",
            "efYd": _first_value(selected, ("시행일자", "efYd")) or "",
            "revision": _first_value(selected, ("제개정구분명", "제개정구분")) or "",
        }

    # XML 응답 fallback
    root = ET.fromstring(body)
    records = []
    for node in root.iter():
        if _local_tag(node.tag) == "law":
            name = next((_text_of(c) for c in list(node) if _local_tag(c.tag) == "법령명한글"), "")
            if "마약류" in name:
                records.append(node)
    if not records:
        raise RuntimeError("XML 법령 검색 결과에서 마약류 시행령을 찾지 못했습니다.")
    selected_node = next(
        (n for n in records if any(_local_tag(c.tag) == "법령명한글" and _text_of(c) == query for c in list(n))),
        records[0],
    )
    values = {_local_tag(child.tag): _text_of(child) for child in list(selected_node)}
    return {
        "name": values.get("법령명한글", query),
        "mst": values.get("법령일련번호", values.get("MST", "")),
        "lawId": values.get("법령ID", ""),
        "ancYd": values.get("공포일자", ""),
        "efYd": values.get("시행일자", ""),
        "revision": values.get("제개정구분명", ""),
    }


def fetch_detail_xml(oc: str, law: dict[str, str]) -> str:
    """MST 우선으로 BD=ON 별표 포함 XML을 조회하고, 실패 시 lawId로 재시도합니다."""
    attempts: list[dict[str, str]] = []
    if law.get("mst"):
        attempts.append({"OC": oc, "target": "law", "type": "XML", "MST": law["mst"], "BD": "ON", "mobileYn": "N"})
    if law.get("lawId"):
        attempts.append({"OC": oc, "target": "law", "type": "XML", "ID": law["lawId"], "BD": "ON", "mobileYn": "N"})
    if not attempts:
        raise RuntimeError("법령 상세 조회에 필요한 MST 또는 법령ID가 없습니다.")

    last_err: Exception | None = None
    for params in attempts:
        try:
            xml_text = _get_text(DETAIL_URL, params)
            if "<" in xml_text:
                return xml_text
        except Exception as exc:
            last_err = exc
            continue
    raise RuntimeError(f"법령 상세 XML을 내려받지 못했습니다: {last_err}")


def _fetch_byl_search_fallback(oc: str, query: str) -> dict[str, str]:
    """상세 XML에 별표 노드가 없을 때 target=byl 검색으로 별표 메타/내용을 확보합니다."""
    params = {"OC": oc, "target": "byl", "type": "XML", "query": query, "display": "50", "page": "1"}
    xml_text = _get_text(SEARCH_URL, params)
    root = ET.fromstring(xml_text)
    annexes: dict[str, str] = {}
    for node in root.iter():
        if _local_tag(node.tag) in {"byl", "별표"}:
            title = ""
            content_parts: list[str] = []
            for child in list(node):
                tag = _local_tag(child.tag)
                val = _text_of(child)
                if tag in {"별표명", "bylNm", "제목"} and val:
                    title = val
                elif val:
                    content_parts.append(val)
            match = re.search(r"별표\s*([0-9]+(?:의[0-9]+)?)", title)
            if match:
                num = match.group(1)
                if num in TARGET_ANNEX_NUMBERS:
                    annexes[f"별표 {num}"] = " ".join(content_parts)
    return annexes


def extract_annexes(xml_text: str) -> dict[str, str]:
    """법령 XML에서 별표 1~8 (별표 7의2 포함) 텍스트를 우선 추출합니다."""
    root = ET.fromstring(xml_text)
    all_annexes: dict[str, str] = {}

    for node in root.iter():
        tag = _local_tag(node.tag)
        if tag in {"별표단위", "별표", "byl"} or ("별표" in tag and len(list(node)) > 0):
            label_parts = [
                _text_of(child)
                for child in list(node)
                if any(k in _local_tag(child.tag) for k in ("별표제목", "별표번호", "별표가지번호", "별표명", "제목", "title"))
            ]
            label = common.clean_text(" ".join(label_parts))
            if not label:
                continue
            num_match = re.search(r"([0-9]+(?:의[0-9]+)?)", label)
            content = _text_of(node)
            if len(content) < 20:
                continue
            if num_match:
                num = num_match.group(1)
                key = f"별표 {num}"
            else:
                key = label[:60]
            if key not in all_annexes or len(content) > len(all_annexes[key]):
                all_annexes[key] = content

    # 별표 1~8(마약·향정·대마·원료물질)만 우선 필터링하고, 없으면 전체 별표 사용
    targeted = {
        k: v
        for k, v in all_annexes.items()
        if any(k == f"별표 {num}" for num in TARGET_ANNEX_NUMBERS)
    }
    if targeted:
        return targeted
    if all_annexes:
        return all_annexes

    # 최후 fallback: 전체 텍스트에서 "별표 N" 위치 기반 슬라이싱
    all_text = _text_of(root)
    sliced: dict[str, str] = {}
    for match in re.finditer(r"별표\s*([0-9]+(?:의[0-9]+)?)", all_text):
        num = match.group(1)
        if num in TARGET_ANNEX_NUMBERS:
            key = f"별표 {num}"
            sliced.setdefault(key, all_text[max(0, match.start() - 50) : match.start() + 30000])
    return sliced


def parse_candidate_substances(annex_text: str) -> list[str]:
    """별표 텍스트에서 관리자 검토용 성분명 후보(한글·영문)를 보수적으로 추출합니다."""
    raw_segments = re.split(r"[\r\n]+|\s+(?=(?:\d+|[가-힣])\.\s+)", annex_text)
    candidates: list[str] = []
    skip_tokens = ("마약류 관리에 관한 법률", "허가", "비고", "구분", "별표", "과태료", "과징금", "시행령", "보건복지부", "식품의약품안전처")

    for seg in raw_segments:
        line = common.clean_text(seg)
        line = re.sub(r"^\s*(?:\d+|[가-힣A-Za-z])\s*[.)、]\s*", "", line)
        if len(line) < 2 or len(line) > 120:
            continue
        if any(tok in line for tok in skip_tokens):
            continue
        if re.search(r"[가-힣A-Za-z]", line):
            candidates.append(line)

    return list(dict.fromkeys(candidates))


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sync_narcotics_law(
    html_path: Path | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """법제처 API로 마약류 시행령 별표 개정을 감지하고 후보 보고서를 생성합니다."""
    oc = os.getenv("LAW_OC", "").strip()
    if not oc:
        return {"source": "law", "status": "SKIPPED", "reason": "LAW_OC 미설정"}

    query = os.getenv("LAW_QUERY", DEFAULT_QUERY).strip() or DEFAULT_QUERY
    output_dir = Path(os.getenv("LAW_OUTPUT_DIR", str(DEFAULT_OUTPUT_DIR)))
    auto_merge = os.getenv("LAW_AUTO_MERGE", "0").strip() == "1"
    target_html = html_path or Path(os.getenv("CUSTOMSCHECK_HTML", str(common.DEFAULT_HTML_PATH)))

    state_path = output_dir / "state.json"
    previous = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}

    law = find_current_law(oc, query)
    xml_text = fetch_detail_xml(oc, law)
    annexes = extract_annexes(xml_text)
    if not annexes:
        annexes = _fetch_byl_search_fallback(oc, query)
    if not annexes:
        raise RuntimeError("법제처 응답에서 마약류 시행령 별표 텍스트를 찾지 못했습니다. 원문 XML을 확인해 주세요.")

    current_hash = _sha256("\n".join(f"{k}\n{v}" for k, v in sorted(annexes.items())))
    changed = current_hash != previous.get("annexHash")
    synced_at = common.now_iso()

    report_lines = [
        f"법령: {law['name']}",
        f"시행일: {law['efYd'] or '미상'}",
        f"공포일: {law['ancYd'] or '미상'}",
        f"개정구분: {law['revision'] or '미상'}",
        f"확인시각(UTC): {synced_at}",
        f"변경 감지: {'예' if changed else '아니오'}",
        "",
    ]

    records: list[dict[str, Any]] = []
    candidate_names: list[str] = []
    for annex_name, text in sorted(annexes.items()):
        substances = parse_candidate_substances(text)
        for name in substances:
            candidate_names.append(name)
            records.append(
                {
                    "name": name,
                    "annex": annex_name,
                    "source": "law.go.kr",
                    "status": "AUTO_MERGED" if auto_merge else "PENDING_REVIEW",
                    "approved": auto_merge,
                    "sourceUrl": "https://www.law.go.kr/법령/마약류관리에관한법률시행령",
                    "detectedAt": synced_at,
                }
            )
        report_lines.append(f"{annex_name}: 후보 {len(substances)}개")

    if changed and isinstance(previous.get("annexes"), dict):
        old_annexes = previous["annexes"]
        for key in sorted(set(old_annexes) | set(annexes)):
            diff = list(
                unified_diff(
                    str(old_annexes.get(key, "")).splitlines(),
                    str(annexes.get(key, "")).splitlines(),
                    fromfile=f"old/{key}",
                    tofile=f"new/{key}",
                    lineterm="",
                )
            )
            if diff:
                report_lines.extend(["", *diff[:400]])

    merged_count: int | None = None
    if not dry_run:
        output_dir.mkdir(parents=True, exist_ok=True)
        suffix = law["efYd"] or "current"
        (output_dir / f"law_{suffix}.xml").write_text(xml_text, encoding="utf-8")
        (output_dir / f"annexes_{suffix}.json").write_text(
            json.dumps(annexes, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        (output_dir / "change_report.txt").write_text("\n".join(report_lines) + "\n", encoding="utf-8")
        (output_dir / "candidates.json").write_text(
            json.dumps(
                {
                    "syncedAt": synced_at,
                    "law": law,
                    "changed": changed,
                    "autoMerge": auto_merge,
                    "items": records,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        state_path.write_text(
            json.dumps(
                {"syncedAt": synced_at, "law": law, "annexHash": current_hash, "annexes": annexes},
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

        # 수동 alwaysInclude 항목이 있거나 LAW_AUTO_MERGE=1인 경우에만 PROHIBITED_DRUGS 반영
        overrides = common.load_overrides().get("drugs", {})
        always_include = overrides.get("alwaysInclude", [])
        always_exclude = overrides.get("alwaysExclude", [])
        if target_html.exists() and (auto_merge or always_include or always_exclude):
            html = target_html.read_text(encoding="utf-8")
            existing_drugs = common.extract_js_string_array(html, "PROHIBITED_DRUGS")
            merged_drugs = common.merge_name_lists(
                existing=existing_drugs,
                added=candidate_names if auto_merge else [],
                always_include=always_include,
                removed=[],
                always_exclude=always_exclude,
                min_len=2,
            )
            if merged_drugs != existing_drugs:
                updated_html = common.replace_js_string_array(html, "PROHIBITED_DRUGS", merged_drugs, items_per_line=5)
                target_html.write_text(updated_html, encoding="utf-8")
            merged_count = len(merged_drugs)

    return {
        "source": "law",
        "status": "OK",
        "syncedAt": synced_at,
        "lawName": law["name"],
        "effectiveDate": law["efYd"],
        "changed": changed,
        "annexCount": len(annexes),
        "candidateCount": len(records),
        "autoMerge": auto_merge,
        "htmlDrugCount": merged_count,
        "dryRun": dry_run,
    }


def main() -> int:
    dry_run = os.getenv("DRY_RUN", "0").strip() == "1"
    result = sync_narcotics_law(dry_run=dry_run)
    print(json.dumps(result, ensure_ascii=False))
    if result["status"] == "SKIPPED":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
