#!/usr/bin/env python3
"""CustomsCheck 공식 DB 자동 갱신 공용 유틸리티 (Python 3 표준 라이브러리 전용)."""
from __future__ import annotations

import json
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_HTML_PATH = ROOT / "index.html"
OVERRIDES_PATH = ROOT / "db" / "manual_overrides.json"
USER_AGENT = "CustomsCheck-DB-Sync/2.0"

DEFAULT_OVERRIDES: dict[str, Any] = {
    "description": "공식 API 자동 갱신 시 수동으로 항상 유지하거나 제외할 항목 관리 파일",
    "ingredients": {"alwaysInclude": [], "alwaysExclude": []},
    "products": {"alwaysInclude": [], "alwaysExclude": []},
    "drugs": {"alwaysInclude": [], "alwaysExclude": []},
}


def now_iso() -> str:
    """UTC ISO-8601 타임스탬프를 초 단위로 반환합니다."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean_text(value: Any) -> str:
    """NFKC 정규화 및 공백·줄바꿈 정리를 수행합니다."""
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value))
    text = text.replace("\xa0", " ").replace("\r", " ").replace("\n", " ").replace("\t", " ")
    text = re.sub(r" {2,}", " ", text)
    return text.strip()


def encode_data_go_kr_key(raw_key: str) -> str:
    """공공데이터포털 Encoding/Decoding 키 모두 이중 인코딩 없이 정확히 1회 인코딩합니다."""
    cleaned = raw_key.strip()
    decoded = urllib.parse.unquote(cleaned)
    return urllib.parse.quote(decoded, safe="")


def http_get_bytes(
    url: str,
    timeout: int = 40,
    retries: int = 3,
    headers: dict[str, str] | None = None,
) -> tuple[bytes, dict[str, str]]:
    """일시적 네트워크·서버 오류(429/5xx)에 대해 지수 백오프로 재시도하는 GET 요청."""
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)

    last_error: Exception | None = None
    for attempt in range(retries):
        req = urllib.request.Request(url, headers=req_headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read()
                resp_headers = {k.lower(): v for k, v in resp.headers.items()}
                return body, resp_headers
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code in {429, 500, 502, 503, 504} and attempt < retries - 1:
                time.sleep(2 * (2 ** attempt))
                continue
            raise
        except (urllib.error.URLError, TimeoutError) as exc:
            last_error = exc
            if attempt < retries - 1:
                time.sleep(2 * (2 ** attempt))
                continue
            raise

    assert last_error is not None
    raise last_error


def load_overrides(path: Path = OVERRIDES_PATH) -> dict[str, Any]:
    """수동 추가/제외 설정 파일(db/manual_overrides.json)을 안전하게 읽습니다."""
    if not path.exists():
        return json.loads(json.dumps(DEFAULT_OVERRIDES))
    data = json.loads(path.read_text(encoding="utf-8"))
    result = json.loads(json.dumps(DEFAULT_OVERRIDES))
    if isinstance(data, dict):
        for section in ("ingredients", "products", "drugs"):
            sec = data.get(section)
            if isinstance(sec, dict):
                inc = sec.get("alwaysInclude")
                exc = sec.get("alwaysExclude")
                if isinstance(inc, list):
                    result[section]["alwaysInclude"] = [clean_text(x) for x in inc if clean_text(x)]
                if isinstance(exc, list):
                    result[section]["alwaysExclude"] = [clean_text(x) for x in exc if clean_text(x)]
    return result


def _strip_js_comments_and_extract_strings(body: str) -> list[str]:
    """JS 배열 본문에서 주석(//, /* */)을 건너뛰며 모든 문자열 리터럴을 추출합니다."""
    strings: list[str] = []
    i = 0
    n = len(body)
    while i < n:
        ch = body[i]
        # 한 줄 주석
        if ch == "/" and i + 1 < n and body[i + 1] == "/":
            i += 2
            while i < n and body[i] != "\n":
                i += 1
            continue
        # 블록 주석
        if ch == "/" and i + 1 < n and body[i + 1] == "*":
            i += 2
            while i + 1 < n and not (body[i] == "*" and body[i + 1] == "/"):
                i += 1
            i += 2
            continue
        # 문자열 리터럴 ('...' 또는 "...")
        if ch in ('"', "'"):
            quote = ch
            i += 1
            buf: list[str] = []
            while i < n:
                c = body[i]
                if c == "\\" and i + 1 < n:
                    nxt = body[i + 1]
                    if nxt == "n":
                        buf.append("\n")
                    elif nxt == "r":
                        buf.append("\r")
                    elif nxt == "t":
                        buf.append("\t")
                    elif nxt == "u" and i + 5 < n:
                        hex_part = body[i + 2 : i + 6]
                        try:
                            buf.append(chr(int(hex_part, 16)))
                            i += 6
                            continue
                        except ValueError:
                            buf.append(nxt)
                    else:
                        buf.append(nxt)
                    i += 2
                    continue
                if c == quote:
                    i += 1
                    break
                buf.append(c)
                i += 1
            val = "".join(buf).strip()
            if val:
                strings.append(val)
            continue
        i += 1
    return strings


def _find_js_array_span(html: str, const_name: str) -> tuple[int, int, str]:
    """`const <const_name> = [ ... ];`의 위치와 내부 본문을 반환합니다."""
    decl_pattern = re.compile(rf"(const\s+{re.escape(const_name)}\s*=\s*\[)")
    match = decl_pattern.search(html)
    if not match:
        raise RuntimeError(f"HTML에서 const {const_name} 배열 선언을 찾지 못했습니다.")

    start_idx = match.start()
    body_start = match.end()
    i = body_start
    n = len(html)
    depth = 1

    while i < n and depth > 0:
        ch = html[i]
        if ch == "/" and i + 1 < n and html[i + 1] == "/":
            i += 2
            while i < n and html[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and html[i + 1] == "*":
            i += 2
            while i + 1 < n and not (html[i] == "*" and html[i + 1] == "/"):
                i += 1
            i += 2
            continue
        if ch in ('"', "'"):
            quote = ch
            i += 1
            while i < n:
                if html[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if html[i] == quote:
                    i += 1
                    break
                i += 1
            continue
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                body_end = i
                # 닫는 ']' 뒤의 선택적 세미콜론까지 포함
                j = i + 1
                while j < n and html[j] in " \t":
                    j += 1
                if j < n and html[j] == ";":
                    end_idx = j + 1
                else:
                    raise RuntimeError(f"const {const_name} 배열의 닫는 세미콜론(;)을 찾지 못했습니다.")
                return start_idx, end_idx, html[body_start:body_end]
        i += 1

    raise RuntimeError(f"const {const_name} 배열의 닫는 대괄호(])를 찾지 못했습니다.")


def extract_js_string_array(html: str, const_name: str) -> list[str]:
    """HTML 안의 JS 문자열 배열 항목을 순서대로 추출합니다."""
    _, _, body = _find_js_array_span(html, const_name)
    return _strip_js_comments_and_extract_strings(body)


def merge_name_lists(
    existing: list[str],
    added: list[str],
    always_include: list[str] | None = None,
    removed: list[str] | None = None,
    always_exclude: list[str] | None = None,
    min_len: int = 2,
) -> list[str]:
    """대소문자 무시 중복 제거 및 수동 포함/제외 규칙을 적용해 명칭 목록을 병합합니다."""
    always_include = always_include or []
    removed = removed or []
    always_exclude = always_exclude or []

    include_keys = {clean_text(x).casefold() for x in always_include if clean_text(x)}
    exclude_keys = {
        clean_text(x).casefold()
        for x in (*removed, *always_exclude)
        if clean_text(x)
    } - include_keys

    merged: dict[str, str] = {}
    for source_list in (existing, added, always_include):
        for raw in source_list:
            name = clean_text(raw)
            if len(name) < min_len:
                continue
            key = name.casefold()
            if key in exclude_keys:
                continue
            if key not in merged:
                merged[key] = name

    return sorted(merged.values(), key=lambda s: s.casefold())


def replace_js_string_array(
    html: str,
    const_name: str,
    items: list[str],
    items_per_line: int = 6,
) -> str:
    """HTML 안의 `const <const_name> = [ ... ];` 배열만 안전하게 교체합니다."""
    cleaned_items = [clean_text(x) for x in items if clean_text(x)]
    if not cleaned_items:
        raise RuntimeError(f"안전장치 작동: {const_name} 교체 목록이 비어 있어 기존 HTML을 유지합니다.")

    start_idx, end_idx, _ = _find_js_array_span(html, const_name)

    lines: list[str] = [f"const {const_name} = [\n"]
    step = max(1, items_per_line)
    for idx in range(0, len(cleaned_items), step):
        chunk = cleaned_items[idx : idx + step]
        rendered = ", ".join(json.dumps(item, ensure_ascii=False) for item in chunk)
        trailing = "," if idx + step < len(cleaned_items) else ""
        lines.append(f"      {rendered}{trailing}\n")
    lines.append("    ];")

    updated = html[:start_idx] + "".join(lines) + html[end_idx:]
    if "</html>" not in updated.lower():
        raise RuntimeError("안전장치 작동: 교체 후 </html> 태그가 손실되어 작업을 중단합니다.")
    return updated


def _find_js_object_span(html: str, const_name: str) -> tuple[int, int, str]:
    """`const <const_name> = { ... };`의 위치와 JSON 객체 문자열을 반환합니다."""
    decl_pattern = re.compile(rf"(const\s+{re.escape(const_name)}\s*=\s*)(\{{)")
    match = decl_pattern.search(html)
    if not match:
        raise RuntimeError(f"HTML에서 const {const_name} 객체를 찾지 못했습니다.")

    start_idx = match.start()
    obj_start = match.start(2)
    i = obj_start + 1
    n = len(html)
    depth = 1

    while i < n and depth > 0:
        ch = html[i]
        if ch in ('"', "'"):
            quote = ch
            i += 1
            while i < n:
                if html[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if html[i] == quote:
                    i += 1
                    break
                i += 1
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                obj_end = i + 1
                j = obj_end
                while j < n and html[j] in " \t":
                    j += 1
                if j < n and html[j] == ";":
                    return start_idx, j + 1, html[obj_start:obj_end]
                raise RuntimeError(f"const {const_name} 객체의 닫는 세미콜론(;)을 찾지 못했습니다.")
        i += 1

    raise RuntimeError(f"const {const_name} 객체의 닫는 중괄호(}})를 찾지 못했습니다.")


def extract_db_sync_meta(html: str) -> dict[str, Any]:
    """기존 HTML에 저장된 DB_SYNC_META를 읽어 반환합니다."""
    default_meta: dict[str, Any] = {
        "syncedAt": None,
        "ingredientsUpdatedAt": None,
        "productsUpdatedAt": None,
        "lawCheckedAt": None,
        "lawChanged": False,
    }
    try:
        _, _, obj_text = _find_js_object_span(html, "DB_SYNC_META")
        parsed = json.loads(obj_text)
        if isinstance(parsed, dict):
            default_meta.update(parsed)
    except Exception:
        pass
    return default_meta


def replace_db_sync_meta(html: str, meta: dict[str, Any]) -> str:
    """HTML 안의 DB_SYNC_META 객체를 갱신합니다."""
    start_idx, end_idx, _ = _find_js_object_span(html, "DB_SYNC_META")
    formatted = json.dumps(meta, ensure_ascii=False, indent=2)
    indented_lines = formatted.splitlines()
    reindented = "\n".join(
        [indented_lines[0]] + [f"    {line}" for line in indented_lines[1:]]
    )
    updated = html[:start_idx] + f"const DB_SYNC_META = {reindented};" + html[end_idx:]
    if "</html>" not in updated.lower():
        raise RuntimeError("안전장치 작동: DB_SYNC_META 교체 후 </html> 태그가 손실되었습니다.")
    return updated
