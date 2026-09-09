from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
from pathlib import Path
from typing import Any

from getinfo.source_documents.page_avail import apply_notice
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import append_jsonl, utc_now


HIGH_VALUE_PATTERNS = {
    "ai_research": r"\b(LLM|agent|reasoning|benchmark|paper|arxiv|research|world model|alignment|inference|training|RL|transformer)\b|论文|研究|模型|推理|智能体|基准|世界模型",
    "agent_workflow": r"\b(Codex|Claude Code|workflow|harness|tool use|automation|cursor|kiro)\b|工作流|自动化|工具调用|脚手架",
    "papers_labs": r"\b(OpenAI|DeepMind|Anthropic|Stanford|MIT|CMU|Berkeley|lab|scholar)\b|实验室|博士|导师|引用",
    "finance_ai": r"\b(NVIDIA|NVDA|semiconductor|compute|capex|AI infra|crypto|market|rate|tax)\b|算力|半导体|金融|美股|税法|利率|裁员",
    "developer_opportunity": r"\b(grant|competition|scholarship|startup|hackathon|developer|API credit|student)\b|比赛|奖学金|开发者|活动|额度|申请",
}


def _digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:size]


def _clean(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("\u200b", " ")).strip()


def _canonical_url(url: str) -> str:
    return url.split("?")[0].rstrip("/")


def _source_config_id(source: dict[str, Any], index: int) -> str:
    return str(source.get("id") or source.get("source_id") or f"private_browser_source_{index}")


def _score_item(item: dict[str, Any]) -> dict[str, Any]:
    text = "\n".join(
        _clean(part)
        for part in (
            item.get("title"),
            item.get("author_name"),
            item.get("excerpt"),
            item.get("body_text"),
            "\n".join(_clean(comment) for comment in item.get("comments") or []),
        )
    )
    tags: list[str] = []
    score = 8
    if len(text) >= 800:
        score += 18
    elif len(text) >= 300:
        score += 10
    for tag, pattern in HIGH_VALUE_PATTERNS.items():
        if re.search(pattern, text, flags=re.IGNORECASE):
            tags.append(tag)
            score += 12
    links = item.get("links") if isinstance(item.get("links"), list) else []
    comments = item.get("comments") if isinstance(item.get("comments"), list) else []
    images = item.get("images") if isinstance(item.get("images"), list) else []
    if links:
        score += min(10, len(links) * 2)
    if comments:
        score += min(8, len(comments) * 2)
    if images:
        score += min(6, len(images))
    if item.get("author_handle") or item.get("author_url"):
        score += 4
    return {
        "value_score": min(100, score),
        "tags": sorted(set(tags)),
        "reason": "keyword_density+text_length+links+comments+author_signal",
    }


def _run_playwright(
    *,
    repo_root: Path,
    source: dict[str, Any],
    output_path: Path,
    profile_root: Path,
    default_headless: bool,
) -> dict[str, Any]:
    platform = str(source.get("platform") or "web")
    profile_name = str(source.get("profile") or platform)
    profile_dir = Path(source.get("profile_dir") or profile_root / profile_name)
    command = [
        "node",
        "scripts/private_browser_collect.mjs",
        "--platform",
        platform,
        "--source-kind",
        str(source.get("source_kind") or source.get("kind") or "private_feed"),
        "--url",
        str(source["url"]),
        "--profile-dir",
        str(profile_dir),
        "--output",
        str(output_path),
        "--limit",
        str(int(source.get("limit", 20))),
        "--detail-limit",
        str(int(source.get("detail_limit", 8))),
        "--timeout-ms",
        str(int(source.get("timeout_ms", 30000))),
        "--scrolls",
        str(int(source.get("scrolls", 5))),
        "--headless" if bool(source.get("headless", default_headless)) else "--headed",
    ]
    if source.get("browser"):
        command.extend(["--browser", str(source["browser"])])
    result = subprocess.run(
        command,
        cwd=repo_root,
        text=True,
        capture_output=True,
        timeout=max(45, int(source.get("timeout_ms", 30000)) // 1000 + 90),
        check=False,
        env=os.environ.copy(),
    )
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).strip()[:2000])
    return json.loads(output_path.read_text(encoding="utf-8"))


def _load_payload(*, repo_root: Path, artifact_dir: Path, profile_root: Path, source: dict[str, Any], index: int, default_headless: bool) -> dict[str, Any]:
    if source.get("fixture_path"):
        fixture = (repo_root / str(source["fixture_path"])).resolve()
        return json.loads(fixture.read_text(encoding="utf-8"))
    output_path = (
        artifact_dir
        / "private-sources"
        / "private-browser"
        / f"{index:02d}-{_source_config_id(source, index)}.json"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    return _run_playwright(
        repo_root=repo_root,
        source=source,
        output_path=output_path,
        profile_root=profile_root,
        default_headless=default_headless,
    )


def _write_artifact(
    conn: sqlite3.Connection,
    *,
    artifact_id: str,
    artifact_type: str,
    uri: Path,
    raw_event_id: str | None,
    created_at: str,
    raw: dict[str, Any],
) -> str:
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type,
           size_bytes, created_at, raw_json)
        VALUES (?, NULL, ?, ?, ?, ?, 'text/markdown', ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          uri=excluded.uri,
          content_sha256=excluded.content_sha256,
          size_bytes=excluded.size_bytes,
          created_at=excluded.created_at,
          raw_json=excluded.raw_json
        """,
        (
            artifact_id,
            raw_event_id,
            artifact_type,
            str(uri),
            hashlib.sha256(uri.read_bytes()).hexdigest(),
            uri.stat().st_size,
            created_at,
            json.dumps(raw, ensure_ascii=False, sort_keys=True),
        ),
    )
    return artifact_id


def _markdown_for_item(item: dict[str, Any], *, source_id: str, source_kind: str) -> str:
    comments = item.get("comments") if isinstance(item.get("comments"), list) else []
    links = item.get("links") if isinstance(item.get("links"), list) else []
    images = item.get("images") if isinstance(item.get("images"), list) else []
    comment_text = "\n".join(f"- {_clean(comment)}" for comment in comments[:20] if _clean(comment))
    link_text = "\n".join(
        f"- {_clean(link.get('text'))}: {link.get('href')}"
        for link in links[:40]
        if isinstance(link, dict) and link.get("href")
    )
    image_text = "\n".join(
        f"- {_clean(image.get('alt'))}: {image.get('src')}"
        for image in images[:30]
        if isinstance(image, dict) and image.get("src")
    )
    return "\n\n".join(
        part
        for part in (
            f"# {_clean(item.get('title')) or 'Private browser item'}",
            str(item.get("url") or ""),
            f"Privacy scope: private_personalized\nSource ID: {source_id}\nSource kind: {source_kind}\nAuthor: {_clean(item.get('author_name'))}",
            "## Extracted Text\n\n" + _clean(item.get("body_text") or item.get("excerpt")),
            "## High-value Comments\n\n" + comment_text if comment_text else "",
            "## Links\n\n" + link_text if link_text else "",
            "## Images\n\n" + image_text if image_text else "",
        )
        if part
    )


def _record_item(
    conn: sqlite3.Connection,
    *,
    artifact_dir: Path,
    snapshot_id: str,
    source_id: str,
    platform: str,
    source_kind: str,
    item: dict[str, Any],
    captured_at: str,
) -> dict[str, Any]:
    url = _canonical_url(str(item.get("url") or ""))
    title = _clean(item.get("title")) or url or "Private browser item"
    body_text = _clean(item.get("body_text") or item.get("excerpt"))
    item_id = f"pfi_{platform}_{_digest(source_id, url or title)}"
    raw_event_id = f"raw_private_{platform}_{_digest(source_id, url or title, captured_at)}"
    normalized_event_id = f"norm_private_{platform}_{_digest(source_id, url or title)}"
    judgment = _score_item(item)
    item_status = "valuable" if int(judgment["value_score"]) >= 25 else "candidate"
    item_raw = {
        **item,
        "author_url": item.get("author_url"),
        "source_kind": source_kind,
        "privacy_level": "private_personalized",
        "publishable": False,
    }
    conn.execute(
        """
        INSERT INTO personal_feed_items
          (id, snapshot_id, source_id, item_url, title, author_name, excerpt, collected_at,
           item_status, judgment, privacy_level, publishable, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'private_personalized', 0, ?)
        ON CONFLICT(id) DO UPDATE SET
          title=excluded.title,
          author_name=excluded.author_name,
          excerpt=excluded.excerpt,
          collected_at=excluded.collected_at,
          item_status=excluded.item_status,
          judgment=excluded.judgment,
          raw_json=excluded.raw_json
        """,
        (
            item_id,
            snapshot_id,
            source_id,
            url,
            title,
            _clean(item.get("author_name")),
            _clean(item.get("excerpt") or body_text[:900]),
            captured_at,
            item_status,
            json.dumps(judgment, ensure_ascii=False, sort_keys=True),
            json.dumps(item_raw, ensure_ascii=False, sort_keys=True),
        ),
    )
    raw_payload = {
        "platform": platform,
        "source_kind": source_kind,
        "privacy_level": "private_personalized",
        "publishable": False,
        "item": item_raw,
        "text_length": len(body_text),
        "comment_count": len(item.get("comments") or []),
        "image_count": len(item.get("images") or []),
    }
    conn.execute(
        """
        INSERT INTO raw_events (id, source_id, url, title, fetched_at, provenance_json, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET raw_json=excluded.raw_json, provenance_json=excluded.provenance_json
        """,
        (
            raw_event_id,
            source_id,
            url,
            title,
            captured_at,
            json.dumps(
                {
                    "collector": "private_browser_feeds",
                    "platform": platform,
                    "source_id": source_id,
                    "source_kind": source_kind,
                    "privacy_level": "private_personalized",
                    "publishable": False,
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            json.dumps(raw_payload, ensure_ascii=False, sort_keys=True),
        ),
    )
    normalized = {
        "platform": platform,
        "content_type": "private_browser_item",
        "canonical_url": url,
        "title": title,
        "summary": _clean(item.get("excerpt") or body_text[:500]),
        "content_excerpt": body_text[:2500],
        "source_id": source_id,
        "source_kind": source_kind,
        "author_name": _clean(item.get("author_name")),
        "author_handle": _clean(item.get("author_handle")),
        "author_url": item.get("author_url"),
        "post_id": item.get("post_id"),
        "comments": item.get("comments") or [],
        "outbound_links": [
            link.get("href")
            for link in item.get("links") or []
            if isinstance(link, dict) and link.get("href")
        ][:80],
        "media_assets": item.get("images") or [],
        "privacy_level": "private_personalized",
        "publishable": False,
        "commentary_source": platform == "x",
        "fact_status": "private_personalized_signal" if platform != "x" else "commentary",
        "value_score": judgment["value_score"],
        "tags": judgment["tags"],
        "fetched_at": captured_at,
    }
    conn.execute(
        """
        INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          raw_event_id=excluded.raw_event_id,
          normalized_json=excluded.normalized_json
        """,
        (
            normalized_event_id,
            raw_event_id,
            url,
            hashlib.sha256((url or title).encode("utf-8")).hexdigest(),
            json.dumps(normalized, ensure_ascii=False, sort_keys=True),
        ),
    )
    item_dir = (
        artifact_dir
        / "private-sources"
        / "private-browser-source-documents"
        / platform
        / _digest(source_id, url or title)
    )
    item_dir.mkdir(parents=True, exist_ok=True)
    markdown_path = item_dir / "original.md"
    markdown_path.write_text(_markdown_for_item(item, source_id=source_id, source_kind=source_kind) + "\n", encoding="utf-8")
    apply_notice(markdown_path)
    artifact_id = "art_private_browser_md_" + _digest(normalized_event_id)
    _write_artifact(
        conn,
        artifact_id=artifact_id,
        artifact_type="private_browser_markdown",
        uri=markdown_path,
        raw_event_id=raw_event_id,
        created_at=captured_at,
        raw={"normalized_event_id": normalized_event_id, "privacy_level": "private_personalized"},
    )
    detail_status = "fetched" if len(body_text) >= 100 else "needs_browser_text"
    diagnostics = item.get("diagnostics") if isinstance(item.get("diagnostics"), dict) else {}
    if diagnostics.get("detail", {}).get("needs_login") or diagnostics.get("detail", {}).get("captcha_likely"):
        detail_status = "blocked_verification"
    conn.execute(
        """
        INSERT INTO personal_feed_item_details
          (feed_item_id, detail_status, fetch_method, canonical_url, raw_event_id,
           normalized_event_id, content_artifact_id, raw_artifact_id, screenshot_artifact_id,
           text_length, image_count, outbound_link_count, last_fetched_at, error_message, raw_json)
        VALUES (?, ?, 'playwright_profile', ?, ?, ?, ?, NULL, NULL, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(feed_item_id) DO UPDATE SET
          detail_status=excluded.detail_status,
          fetch_method=excluded.fetch_method,
          raw_event_id=excluded.raw_event_id,
          normalized_event_id=excluded.normalized_event_id,
          content_artifact_id=excluded.content_artifact_id,
          text_length=MAX(personal_feed_item_details.text_length, excluded.text_length),
          image_count=excluded.image_count,
          outbound_link_count=excluded.outbound_link_count,
          last_fetched_at=excluded.last_fetched_at,
          error_message=excluded.error_message,
          raw_json=excluded.raw_json
        """,
        (
            item_id,
            detail_status,
            url,
            raw_event_id,
            normalized_event_id,
            artifact_id,
            len(body_text),
            len(item.get("images") or []),
            len(item.get("links") or []),
            captured_at,
            None if detail_status == "fetched" else detail_status,
            json.dumps(raw_payload, ensure_ascii=False, sort_keys=True),
        ),
    )
    for index, image in enumerate(item.get("images") or []):
        if not isinstance(image, dict) or not image.get("src"):
            continue
        conn.execute(
            """
            INSERT INTO media_assets
              (id, owner_type, owner_id, media_type, source_url, storage_path, storage_url,
               width, height, mime_type, alt_text, caption, license_status, extraction_method,
               content_sha256, created_at, raw_json)
            VALUES (?, 'normalized_event', ?, 'evidence_asset', ?, NULL, NULL, ?, ?, NULL, ?, NULL,
                    'private_review_required', 'private_browser_profile', NULL, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              source_url=excluded.source_url,
              alt_text=excluded.alt_text,
              raw_json=excluded.raw_json
            """,
            (
                f"media_private_{_digest(normalized_event_id, index, image.get('src'))}",
                normalized_event_id,
                str(image.get("src")),
                int(image.get("width") or 0),
                int(image.get("height") or 0),
                _clean(image.get("alt")),
                captured_at,
                json.dumps(image, ensure_ascii=False, sort_keys=True),
            ),
        )
    return {
        "feed_item_id": item_id,
        "normalized_event_id": normalized_event_id,
        "detail_status": detail_status,
        "value_score": judgment["value_score"],
        "url": url,
    }


def collect_private_browser_feeds(
    conn: sqlite3.Connection,
    *,
    artifact_dir: Path,
    external_db_path: Path,
    repo_root: Path,
    sources: list[dict[str, Any]],
    profile_root: Path,
    default_headless: bool = True,
    dry_run: bool = False,
) -> dict[str, Any]:
    trace_path = artifact_dir / "collector-private-browser-feeds.jsonl"
    if dry_run:
        append_jsonl(
            trace_path,
            {
                "event": "collector.dry_run",
                "collector": "private_browser_feeds",
                "source_count": len(sources),
                "external_db_path": str(external_db_path),
                "at": utc_now(),
            },
        )
        return {"status": "pass", "collector": "private_browser_feeds", "source_count": len(sources), "event_count": 0}

    init_sqlite(external_db_path)
    source_results: list[dict[str, Any]] = []
    total_items = 0
    with sqlite3.connect(external_db_path) as private_conn:
        private_conn.row_factory = sqlite3.Row
        for index, source in enumerate(sources, start=1):
            source_id = _source_config_id(source, index)
            platform = str(source.get("platform") or "web")
            source_kind = str(source.get("source_kind") or source.get("kind") or "private_feed")
            captured_at = utc_now()
            try:
                payload = _load_payload(
                    repo_root=repo_root,
                    artifact_dir=artifact_dir,
                    profile_root=profile_root,
                    source=source,
                    index=index,
                    default_headless=default_headless,
                )
                status = str(payload.get("status") or "pass")
                items = payload.get("items") if isinstance(payload.get("items"), list) else []
                snapshot_id = f"pfs_{platform}_{_digest(source_id, source.get('url'), captured_at)}"
                private_conn.execute(
                    """
                    INSERT INTO personal_feed_snapshots
                      (id, source_id, platform, feed_url, snapshot_kind, privacy_level,
                       publishable, captured_at, item_count, artifact_id, raw_json)
                    VALUES (?, ?, ?, ?, ?, 'private_personalized', 0, ?, ?, NULL, ?)
                    ON CONFLICT(id) DO UPDATE SET item_count=excluded.item_count, raw_json=excluded.raw_json
                    """,
                    (
                        snapshot_id,
                        source_id,
                        platform,
                        str(source.get("url") or payload.get("feed_url") or ""),
                        source_kind,
                        captured_at,
                        len(items),
                        json.dumps(payload, ensure_ascii=False, sort_keys=True),
                    ),
                )
                item_results = [
                    _record_item(
                        private_conn,
                        artifact_dir=artifact_dir,
                        snapshot_id=snapshot_id,
                        source_id=source_id,
                        platform=platform,
                        source_kind=source_kind,
                        item=item,
                        captured_at=captured_at,
                    )
                    for item in items
                    if isinstance(item, dict)
                ]
                private_conn.commit()
                total_items += len(item_results)
                result = {
                    "source_id": source_id,
                    "status": "blocked_verification" if status == "blocked" else "pass",
                    "platform": platform,
                    "items": len(item_results),
                    "db_path": str(external_db_path),
                    "diagnostics": payload.get("diagnostics", {}),
                }
                source_results.append(result)
                append_jsonl(trace_path, {"event": "source.completed", **result, "at": utc_now()})
            except Exception as exc:  # pragma: no cover - live browser failures are environment dependent
                result = {"source_id": source_id, "status": "failed", "platform": platform, "error": str(exc)[:1000]}
                source_results.append(result)
                append_jsonl(trace_path, {"event": "source.failed", **result, "at": utc_now()})

    return {
        "status": "pass",
        "collector": "private_browser_feeds",
        "source_count": len(sources),
        "event_count": total_items,
        "db_path": str(external_db_path),
        "sources": source_results,
    }
