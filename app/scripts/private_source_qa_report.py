#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path
from typing import Any


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def summarize_quality(path: Path, *, formal_urls: set[str] | None = None) -> dict[str, Any]:
    if not path.exists():
        return {"path": str(path), "status": "missing"}
    data = load_json(path)
    rows = data if isinstance(data, list) else []
    hard_failures = []
    hard_failures_high_value = []
    human_review = []
    selected_sources: dict[str, int] = {}
    low_score = []
    formal_urls = formal_urls or set()
    for row in rows:
        if formal_urls:
            url = str(row.get("url") or "")
            if url and url not in formal_urls:
                continue
        title = row.get("title") or "(untitled)"
        for failure in row.get("hard_check_failures") or []:
            entry = {"title": title, "failure": failure, "url": row.get("url"), "score": row.get("content_value_score")}
            hard_failures.append(entry)
            if int(row.get("content_value_score") or 0) >= 55:
                hard_failures_high_value.append(entry)
        # Cleaner uses needs_human_review for both structural problems and low
        # signal scores. Low-signal private captures should remain available as
        # raw/watchlist evidence, but they should not block the whole warmup.
        if row.get("needs_human_review") and (row.get("hard_check_failures") or []):
            human_review.append({"title": title, "url": row.get("url"), "score": row.get("content_value_score")})
        score = int(row.get("content_value_score") or 0)
        if score and score < 55:
            low_score.append({"title": title, "url": row.get("url"), "score": score})
        bundle = row.get("capture_bundle") or {}
        source_type = bundle.get("selected_source_type") or "unknown"
        selected_sources[source_type] = selected_sources.get(source_type, 0) + 1
    status = "pass"
    if hard_failures_high_value:
        status = "needs_repair"
    elif human_review:
        status = "review"
    return {
        "path": str(path),
        "status": status,
        "items": len(rows),
        "selected_sources": selected_sources,
        "hard_failures": hard_failures,
        "hard_failures_high_value": hard_failures_high_value,
        "human_review": human_review[:40],
        "low_priority": low_score[:40],
    }


def summarize_crawl(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"path": str(path), "status": "missing"}
    payload = load_json(path)
    platform = payload.get("platform")
    name = path.name
    if platform == "zhihu":
        collection = payload.get("collection") or {}
        home = payload.get("home_feed") or {}
        diagnostics = [collection.get("diagnostics") or {}, home.get("diagnostics") or {}]
        collection_detail_count = len(collection.get("detail_items") or [])
        home_detail_count = len(home.get("detail_items") or [])
        detail_count = collection_detail_count + home_detail_count
        item_count = len(home.get("items") or []) + len(collection.get("items") or []) + detail_count
        # Zhihu often keeps words like 登录/注册 in nav/sidebar even when a logged-in
        # page is usable. Treat it as blocked only when captcha is detected or when
        # login-like diagnostics coincide with no usable items.
        blocked = [
            d for d in diagnostics
            if d.get("captcha_likely") or (d.get("needs_login") and item_count == 0)
        ]
        return {
            "path": str(path),
            "artifact_name": name,
            "platform": "zhihu",
            "status": "blocked" if blocked else "ok",
            "following_sets": len(payload.get("following") or []),
            "following_accounts": sum(len((part or {}).get("accounts") or []) for part in payload.get("following") or []),
            "home_items": len(home.get("items") or []),
            "collection_items": len(collection.get("items") or []),
            "detail_items": detail_count,
            "home_detail_items": home_detail_count,
            "collection_detail_items": collection_detail_count,
            "blocked_diagnostics": blocked,
        }
    if platform == "x":
        following = payload.get("following") or {}
        bookmarks = payload.get("bookmarks") or {}
        diagnostics = [following.get("diagnostics") or {}, bookmarks.get("diagnostics") or {}]
        blocked = [d for d in diagnostics if d.get("needs_login") or d.get("captcha_likely")]
        return {
            "path": str(path),
            "artifact_name": name,
            "platform": "x",
            "status": "blocked" if blocked else "ok",
            "following_accounts": len(following.get("accounts") or []),
            "bookmark_items": len(bookmarks.get("items") or []),
            "detail_items": len(bookmarks.get("detail_items") or []),
            "blocked_diagnostics": blocked,
        }
    return {"path": str(path), "artifact_name": name, "status": "unknown_platform", "platform": platform}


def db_counts(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"runtime_db": str(path), "status": "missing"}
    conn = sqlite3.connect(path)
    try:
        counts = {}
        for table in ("source_documents", "document_chunks", "personal_feed_items", "people", "person_channels", "exploration_tasks"):
            try:
                counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            except sqlite3.Error as exc:
                counts[table] = f"error: {exc}"
        return {"runtime_db": str(path), "status": "ok", "counts": counts}
    finally:
        conn.close()


def manifest_urls(path: Path) -> set[str]:
    if not path.exists():
        return set()
    try:
        payload = load_json(path)
    except Exception:
        return set()
    urls = set()
    for row in payload.get("exported") or []:
        source_url = row.get("url") or row.get("source_url")
        if source_url:
            urls.add(str(source_url))
    return urls


def load_optional_json(path: Path) -> Any | None:
    if not path.exists():
        return None
    try:
        return load_json(path)
    except Exception:
        return None


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Private Source Warmup QA",
        "",
        f"- Artifact dir: `{report['artifact_dir']}`",
        f"- Overall status: `{report['overall_status']}`",
        "",
        "## Crawl Results",
        "",
    ]
    for row in report["crawl_results"]:
        lines += [
            f"### {row.get('platform', 'unknown')} · `{row.get('status')}`",
            f"- Path: `{row.get('path')}`",
        ]
        for key, value in row.items():
            if key not in {"path", "platform", "status", "blocked_diagnostics"}:
                lines.append(f"- {key}: {value}")
        if row.get("blocked_diagnostics"):
            lines.append(f"- blocked_diagnostics: `{json.dumps(row['blocked_diagnostics'], ensure_ascii=False)[:1000]}`")
        lines.append("")
    lines += ["## Cleaning Quality", ""]
    for row in report["quality_results"]:
        lines += [
            f"### `{Path(row.get('path', '')).name}` · `{row.get('status')}`",
            f"- Items: {row.get('items')}",
            f"- Selected sources: `{json.dumps(row.get('selected_sources') or {}, ensure_ascii=False)}`",
            f"- Hard failures: {len(row.get('hard_failures') or [])}",
            f"- Human review: {len(row.get('human_review') or [])}",
            "",
        ]
    lines += ["## Runtime DB", "", f"```json\n{json.dumps(report.get('db') or {}, ensure_ascii=False, indent=2)}\n```", ""]
    if report.get("next_repairs"):
        lines += ["## Next Repairs", ""]
        for repair in report["next_repairs"]:
            lines.append(f"- {repair}")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--artifact-dir", required=True)
    parser.add_argument("--runtime-db", default="data/runtime.sqlite")
    parser.add_argument("--output", default="")
    args = parser.parse_args()

    artifact_dir = Path(args.artifact_dir)
    crawl_paths = sorted(
        path
        for path in artifact_dir.glob("*warmup.json")
        if not path.name.endswith((".cleaned.json", ".quality.json", ".capture-bundles.json"))
        and not path.name.startswith(("zhihu-home-targets",))
        and ".part-" not in path.name
    )
    quality_paths = sorted(artifact_dir.glob("*warmup.quality.json"))
    failed_part_paths = sorted(artifact_dir.glob("*.failed-parts.txt"))
    x_profile_probe = load_optional_json(artifact_dir / "x-profile-probe.report.json")
    crawl_results = [summarize_crawl(path) for path in crawl_paths if path.exists()]
    today = artifact_dir.name.split("-goal-run")[0]
    zhihu_manifest = Path("/Users/mengqingliu/StudyOS/_Inbox/Dropzone/zhihu") / today / "_manifest.json"
    x_manifest = Path("/Users/mengqingliu/StudyOS/_Inbox/Dropzone/x") / today / "_manifest.json"
    formal_by_name = {
        "zhihu-private-warmup.quality.json": manifest_urls(zhihu_manifest),
        "zhihu-home-detail-warmup.quality.json": manifest_urls(zhihu_manifest),
        "x-private-warmup.quality.json": manifest_urls(x_manifest),
    }
    quality_results = [
        summarize_quality(path, formal_urls=formal_by_name.get(path.name, set()))
        for path in quality_paths
        if path.exists()
    ]
    next_repairs = []
    coverage_issue = False
    failed_parts = []
    for path in failed_part_paths:
        try:
            raw = path.read_text(encoding="utf-8").strip()
        except Exception:
            raw = ""
        if raw:
            failed_parts.append({"path": str(path), "parts": raw.splitlines()})
    for row in crawl_results:
        if row.get("status") == "blocked":
            next_repairs.append(f"{row.get('platform')} blocked by login/captcha/verification; keep artifact and require profile refresh, not blind retry.")
        if row.get("platform") == "zhihu":
            if row.get("artifact_name") == "zhihu-private-warmup.json":
                collection_items = int(row.get("collection_items") or 0)
                collection_detail_items = int(row.get("collection_detail_items") or 0)
                if collection_items and collection_detail_items < min(collection_items, 8):
                    coverage_issue = True
                    next_repairs.append("Zhihu collection detail coverage is incomplete; rerun timed-out batches or split them into smaller detail-input retries.")
            if row.get("artifact_name") == "zhihu-home-detail-warmup.json" and int(row.get("detail_items") or 0) < 3:
                coverage_issue = True
                next_repairs.append("Zhihu recommendation detail expansion is weak; resample high-value home items and rerun headless detail capture.")
        if row.get("platform") == "x":
            if row.get("artifact_name") == "x-private-warmup.json" and int(row.get("detail_items") or 0) < 8:
                coverage_issue = True
                next_repairs.append("X bookmark detail coverage is low; confirm clone profile is logged in and increase bookmark detail retries.")
            if row.get("artifact_name") == "x-home-detail-warmup.json" and int(row.get("detail_items") or 0) < 3:
                coverage_issue = True
                next_repairs.append("X home recommendation detail expansion is weak; rerun selected home targets and verify recommendation capture.")
    if x_profile_probe:
        candidates = x_profile_probe.get("candidates") or []
        if candidates and not x_profile_probe.get("selected_profile"):
            coverage_issue = True
            blocked = [
                {
                    "candidate": row.get("candidate"),
                    "verdict": row.get("verdict"),
                    "home_status": row.get("home_status"),
                    "bookmark_status": row.get("bookmark_status"),
                }
                for row in candidates
            ]
            next_repairs.append("All probed X profiles are blocked in headless mode; refresh a dedicated X profile with manual login and rerun smoke validation.")
            crawl_results.append(
                {
                    "path": str(artifact_dir / "x-profile-probe.report.json"),
                    "artifact_name": "x-profile-probe.report.json",
                    "platform": "x",
                    "status": "blocked",
                    "probe_candidates": blocked,
                    "selected_profile": "",
                    "blocked_diagnostics": [
                        {
                            "candidate": row.get("candidate"),
                            "home_diagnostics": row.get("home_diagnostics"),
                            "bookmark_diagnostics": row.get("bookmark_diagnostics"),
                        }
                        for row in candidates
                    ],
                }
            )
    for row in quality_results:
        if row.get("hard_failures_high_value"):
            next_repairs.append(f"{Path(row.get('path', '')).name} has high-value hard cleaner failures; rerun with Web Clipper oracle or stricter DOM markdown cleanup.")
    for failed in failed_parts:
        coverage_issue = True
        next_repairs.append(f"{Path(failed['path']).name} contains timed-out batches: {', '.join(failed['parts'])}")
    overall = "pass"
    if failed_parts or any(row.get("status") == "blocked" for row in crawl_results) or any(row.get("status") == "needs_repair" for row in quality_results):
        overall = "needs_repair"
    elif coverage_issue:
        overall = "review"
    elif any(row.get("status") == "review" for row in quality_results):
        overall = "review"
    report = {
        "artifact_dir": str(artifact_dir),
        "overall_status": overall,
        "crawl_results": crawl_results,
        "quality_results": quality_results,
        "failed_parts": failed_parts,
        "db": db_counts(Path(args.runtime_db)),
        "next_repairs": sorted(set(next_repairs)),
    }
    out_json = Path(args.output) if args.output else artifact_dir / "private-source-warmup-qa.json"
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    out_md = out_json.with_suffix(".md")
    out_md.write_text(render_markdown(report), encoding="utf-8")
    print(json.dumps({"status": "ok", "overall_status": overall, "json": str(out_json), "markdown": str(out_md)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
