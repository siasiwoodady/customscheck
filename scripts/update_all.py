#!/usr/bin/env python3
"""CustomsCheck 공식 DB 통합 자동 동기화 실행기 (GitHub Actions / 로컬 공용)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Callable

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402
import sync_mfds_ingredients  # noqa: E402
import sync_mfds_products  # noqa: E402
import sync_narcotics_law  # noqa: E402


def _write_step_summary(markdown: str) -> None:
    summary_path = os.getenv("GITHUB_STEP_SUMMARY", "").strip()
    if not summary_path:
        return
    try:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(markdown + "\n")
    except OSError:
        pass


def _format_detail(res: dict[str, Any]) -> str:
    if res["status"] == "SKIPPED":
        return res.get("reason", "건너뜀")
    if res["status"] == "ERROR":
        return res.get("error", "알 수 없는 오류")

    src = res["source"]
    if src == "ingredients":
        return f"API {res['apiTotal']}건 (활성 {res['activeCount']} / 해제 {res['releasedCount']}), HTML {res['htmlBeforeCount']} → {res['htmlAfterCount']}개"
    if src == "products":
        return (
            f"API {res['apiTotal']}건 · 제품 {res['htmlBeforeCount']} → {res['htmlAfterCount']}개 "
            f"/ 원료성분 {res['ingredientsBeforeCount']} → {res['ingredientsAfterCount']}개"
        )
    if src == "law":
        chg = "개정 감지됨" if res.get("changed") else "변동 없음"
        mode = "자동 병합" if res.get("autoMerge") else "검토 후보 저장"
        return f"시행일 {res.get('effectiveDate') or '-'} · {chg} · 별표 {res['annexCount']}개 / 후보 {res['candidateCount']}개 ({mode})"
    return "완료"


def _run_data_go_kr_if_enabled(html_path: Path, dry_run: bool) -> dict[str, Any]:
    if os.getenv("ENABLE_DATA_GO_KR", "0").strip() != "1":
        return {
            "source": "ingredients",
            "status": "SKIPPED",
            "reason": "식품안전나라 I2715 통합 사용 (공공데이터포털 미사용)",
        }
    return sync_mfds_ingredients.sync_ingredients(html_path=html_path, dry_run=dry_run)


def main() -> int:
    require_any_key = "--require-any-key" in sys.argv
    dry_run = os.getenv("DRY_RUN", "0").strip() == "1"
    html_path = Path(os.getenv("CUSTOMSCHECK_HTML", str(common.DEFAULT_HTML_PATH)))

    tasks: list[tuple[str, str, Callable[..., dict[str, Any]]]] = [
        ("ingredients", "공공데이터포털 반입차단 원료성분", _run_data_go_kr_if_enabled),
        ("products", "식품안전나라 I2715 (제품·성분)", sync_mfds_products.sync_products),
        ("law", "법제처 마약류 시행령 별표", sync_narcotics_law.sync_narcotics_law),
    ]

    results: list[dict[str, Any]] = []
    labels = {key: label for key, label, _ in tasks}

    for key, label, fn in tasks:
        try:
            res = fn(html_path=html_path, dry_run=dry_run)
        except Exception as exc:
            res = {"source": key, "status": "ERROR", "error": str(exc)}
        results.append(res)
        print(f"[{label}] {res['status']} - {_format_detail(res)}")

    configured = [r for r in results if r["status"] != "SKIPPED"]
    succeeded = [r for r in results if r["status"] == "OK"]
    failed = [r for r in results if r["status"] == "ERROR"]

    # 성공한 소스가 하나라도 있으면 DB_SYNC_META 갱신
    if succeeded and not dry_run and html_path.exists():
        html = html_path.read_text(encoding="utf-8")
        meta = common.extract_db_sync_meta(html)
        sync_ts = common.now_iso()
        meta["syncedAt"] = sync_ts
        for r in succeeded:
            if r["source"] == "ingredients":
                meta["ingredientsUpdatedAt"] = r.get("syncedAt", sync_ts)
            elif r["source"] == "products":
                meta["productsUpdatedAt"] = r.get("syncedAt", sync_ts)
                if r.get("ingredientsSynced"):
                    meta["ingredientsUpdatedAt"] = r.get("syncedAt", sync_ts)
            elif r["source"] == "law":
                meta["lawCheckedAt"] = r.get("syncedAt", sync_ts)
                meta["lawChanged"] = bool(r.get("changed"))
        updated_html = common.replace_db_sync_meta(html, meta)
        html_path.write_text(updated_html, encoding="utf-8")

    # GitHub Actions Job Summary 작성
    lines = [
        "### CustomsCheck 공식 DB 자동 동기화 결과",
        "",
        f"- 실행 모드: {'DRY_RUN (검증 전용)' if dry_run else '실제 반영'}",
        "",
        "| 출처 | 상태 | 상세 |",
        "| :--- | :---: | :--- |",
    ]
    icon_map = {"OK": "성공", "SKIPPED": "미설정(건너뜀)", "ERROR": "오류"}
    for r in results:
        label = labels.get(r["source"], r["source"])
        lines.append(f"| {label} | {icon_map.get(r['status'], r['status'])} | {_format_detail(r)} |")

    if not configured:
        lines.extend(
            [
                "",
                "> 아직 API 시크릿(`FOODSAFETY_API_KEY`, `LAW_OC`)이 등록되지 않아 모든 동기화를 건너뛰었습니다. "
                "`README_DB_AUTO.md` 안내에 따라 GitHub Secrets를 등록해 주세요.",
            ]
        )
    _write_step_summary("\n".join(lines))

    print(json.dumps({"dryRun": dry_run, "results": results}, ensure_ascii=False))

    if not configured:
        if require_any_key:
            print("오류: 설정된 API 키가 하나도 없습니다.", file=sys.stderr)
            return 2
        print("안내: 등록된 API 시크릿이 아직 없어 작업을 정상 종료합니다.")
        return 0

    if failed and not succeeded:
        print("오류: 설정된 모든 API 동기화가 실패했습니다.", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
