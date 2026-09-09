from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.collectors.common import (
    canonicalize_person_name,
    insert_event_entity,
    record_source_markdown_artifact,
    sync_people_to_entities,
    trim_text,
    upsert_entity,
    upsert_entity_alias,
    upsert_entity_channel,
)
from getinfo.utils import append_jsonl, utc_now


def _loads(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _author_entity_id(author_url: str | None, author_name: str | None) -> str:
    base = author_url or canonicalize_person_name(author_name) or "unknown_author"
    slug = "".join(ch if ch.isalnum() else "_" for ch in base).strip("_").lower()
    return f"entity_private_author_{slug[:64] or 'unknown'}"


def _copy_artifact_if_present(
    source_conn: sqlite3.Connection,
    target_conn: sqlite3.Connection,
    artifact_id: str | None,
) -> None:
    if not artifact_id:
        return
    row = source_conn.execute("SELECT * FROM artifacts WHERE id = ?", (artifact_id,)).fetchone()
    if not row:
        return
    target_conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type,
           size_bytes, created_at, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          uri=excluded.uri,
          content_sha256=excluded.content_sha256,
          media_type=excluded.media_type,
          size_bytes=excluded.size_bytes,
          raw_json=excluded.raw_json
        """,
        tuple(row),
    )


def _first_text(*values: object, min_length: int = 20) -> str:
    for value in values:
        if value is None:
            continue
        text = str(value).strip()
        if len(text) >= min_length:
            return text
    return ""


def _private_markdown_parts(
    *,
    normalized: dict[str, Any],
    target_raw_payload: dict[str, Any],
    detail_raw: dict[str, Any],
    item_title: str | None,
    author_name: str | None,
    fetch_method: str | None,
) -> tuple[str, str]:
    summary = _first_text(
        normalized.get("summary"),
        normalized.get("excerpt"),
        normalized.get("content_excerpt"),
        target_raw_payload.get("excerpt"),
        detail_raw.get("excerpt"),
        item_title,
        min_length=1,
    )
    body_text = _first_text(
        normalized.get("content"),
        normalized.get("content_text"),
        normalized.get("answer_text"),
        normalized.get("text"),
        normalized.get("markdown"),
        target_raw_payload.get("content"),
        target_raw_payload.get("content_text"),
        target_raw_payload.get("answer_text"),
        target_raw_payload.get("text"),
        target_raw_payload.get("markdown"),
        detail_raw.get("content"),
        detail_raw.get("content_text"),
        detail_raw.get("answer_text"),
        detail_raw.get("text"),
        detail_raw.get("markdown"),
        normalized.get("content_excerpt"),
        min_length=20,
    )
    metadata_lines = [
        "Privacy scope: private_personalized",
        f"Author: {author_name}" if author_name else "",
        f"Fetch method: {fetch_method}" if fetch_method else "",
    ]
    metadata = "\n".join(line for line in metadata_lines if line)
    body = "\n\n".join(part for part in (metadata, body_text) if part)
    return trim_text(summary, 900), body


def _upsert_author_entity(
    conn: sqlite3.Connection,
    *,
    author_name: str | None,
    author_url: str | None,
    source_id: str,
) -> str | None:
    if not author_name and not author_url:
        return None
    entity_id = _author_entity_id(author_url, author_name)
    display_name = canonicalize_person_name(author_name) or author_url or entity_id
    upsert_entity(
        conn,
        entity_id=entity_id,
        entity_type="person",
        display_name=display_name,
        canonical_url=author_url,
        status="candidate",
        priority="p2",
        trust_score=5,
        raw={
            "platform": "zhihu",
            "author_name": author_name,
            "author_url": author_url,
            "source_id": source_id,
            "discovered_from": "personal_feed_import",
        },
    )
    upsert_entity_alias(
        conn,
        alias_id=f"alias_{entity_id}_name",
        entity_id=entity_id,
        alias=display_name,
        alias_type="zhihu_author_name",
        source_id=source_id,
    )
    if author_url:
        upsert_entity_alias(
            conn,
            alias_id=f"alias_{entity_id}_url",
            entity_id=entity_id,
            alias=author_url,
            alias_type="zhihu_author_url",
            source_id=source_id,
        )
        upsert_entity_channel(
            conn,
            channel_id=f"{entity_id}_zhihu",
            entity_id=entity_id,
            platform="zhihu",
            channel_type="profile",
            url=author_url,
            handle=None,
            collector="personal_feed_import",
            status="candidate",
            verification_status="needs_url_check",
            raw={"platform": "zhihu", "url": author_url, "source_id": source_id},
        )
    return entity_id


def collect_personal_feed_sources(
    conn: sqlite3.Connection,
    *,
    artifact_dir: Path,
    external_db_path: Path,
    source_ids: tuple[str, ...] | None = None,
    min_value_score: int = 25,
    min_text_length: int = 800,
    limit: int = 50,
    dry_run: bool = False,
) -> dict[str, Any]:
    conn.row_factory = sqlite3.Row
    trace_path = artifact_dir / "collector-personal-feeds.jsonl"
    if dry_run:
        append_jsonl(
            trace_path,
            {
                "event": "collector.dry_run",
                "collector": "personal_feeds",
                "db_path": str(external_db_path),
                "at": utc_now(),
            },
        )
        return {"status": "pass", "collector": "personal_feeds", "source_count": 0, "event_count": 0}

    sync_people_to_entities(conn)
    if not external_db_path.exists():
        missing_sources = list(source_ids) if source_ids else ["private_personal_store"]
        append_jsonl(
            trace_path,
            {
                "event": "collector.unavailable",
                "collector": "personal_feeds",
                "db_path": str(external_db_path),
                "reason": "external_db_missing",
                "at": utc_now(),
            },
        )
        return {
            "status": "pass",
            "collector": "personal_feeds",
            "source_count": 0,
            "event_count": 0,
            "sources": [
                {"source_id": source_id, "status": "missing_local_runtime", "db_path": str(external_db_path)}
                for source_id in missing_sources
            ],
        }

    where = [
        "d.detail_status IN ('fetched', 'api_text_snapshot')",
        "d.text_length >= ?",
        "CAST(COALESCE(json_extract(i.judgment, '$.value_score'), 0) AS INTEGER) >= ?",
    ]
    params: list[Any] = [min_text_length, min_value_score]
    if source_ids:
        where.append(f"i.source_id IN ({','.join('?' for _ in source_ids)})")
        params.extend(source_ids)
    query = f"""
        SELECT
          i.id AS feed_item_id,
          i.source_id,
          i.item_url,
          i.title,
          i.author_name,
          i.raw_json AS item_raw_json,
          i.judgment,
          d.detail_status,
          d.fetch_method,
          d.canonical_url,
          d.raw_event_id,
          d.normalized_event_id,
          d.content_artifact_id,
          d.raw_artifact_id,
          d.screenshot_artifact_id,
          d.text_length,
          d.raw_json AS detail_raw_json
        FROM personal_feed_item_details d
        JOIN personal_feed_items i ON i.id = d.feed_item_id
        WHERE {' AND '.join(where)}
        ORDER BY CAST(COALESCE(json_extract(i.judgment, '$.value_score'), 0) AS INTEGER) DESC,
                 d.text_length DESC,
                 i.title
        LIMIT ?
    """
    params.append(limit)

    source_results: dict[str, dict[str, Any]] = {
        source_id: {"source_id": source_id, "status": "no_items", "items": 0, "imported_events": 0}
        for source_id in (source_ids or ())
    }
    imported_events: set[str] = set()
    imported_count = 0

    with sqlite3.connect(external_db_path) as source_conn:
        source_conn.row_factory = sqlite3.Row
        rows = source_conn.execute(query, params).fetchall()
        for row in rows:
            row_map = dict(row)
            source_id = str(row_map["source_id"])
            source_results.setdefault(
                source_id,
                {"source_id": source_id, "status": "pass", "items": 0, "imported_events": 0},
            )
            source_results[source_id]["status"] = "pass"
            source_results[source_id]["items"] += 1

            raw_event_id = row_map["raw_event_id"]
            normalized_event_id = row_map["normalized_event_id"]
            if not raw_event_id or not normalized_event_id or normalized_event_id in imported_events:
                continue

            source_raw_row = source_conn.execute("SELECT * FROM raw_events WHERE id = ?", (raw_event_id,)).fetchone()
            normalized_row = source_conn.execute(
                "SELECT * FROM normalized_events WHERE id = ?",
                (normalized_event_id,),
            ).fetchone()
            if not source_raw_row or not normalized_row:
                source_results[source_id]["status"] = "partial"
                continue

            target_provenance = _loads(source_raw_row["provenance_json"])
            target_provenance.update(
                {
                    "collector": "personal_feed_import",
                    "external_db_path": str(external_db_path),
                    "privacy_level": "private_personalized",
                }
            )
            target_raw_payload = _loads(source_raw_row["raw_json"])
            target_raw_payload["imported_from_private_store"] = True
            target_raw_payload["detail_status"] = row_map["detail_status"]
            target_raw_payload["fetch_method"] = row_map["fetch_method"]

            conn.execute(
                """
                INSERT INTO raw_events (id, source_id, url, title, fetched_at, provenance_json, raw_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  source_id=excluded.source_id,
                  url=excluded.url,
                  title=excluded.title,
                  provenance_json=excluded.provenance_json,
                  raw_json=excluded.raw_json
                """,
                (
                    source_raw_row["id"],
                    source_id,
                    source_raw_row["url"],
                    source_raw_row["title"],
                    source_raw_row["fetched_at"],
                    json.dumps(target_provenance, ensure_ascii=False, sort_keys=True),
                    json.dumps(target_raw_payload, ensure_ascii=False, sort_keys=True),
                ),
            )

            normalized = _loads(normalized_row["normalized_json"])
            normalized["privacy_level"] = "private_personalized"
            normalized["publishable"] = False
            normalized["source_id"] = source_id
            normalized["collector"] = "personal_feed_import"
            normalized.setdefault("section", "personal_feed")
            normalized.setdefault("commentary_source", False)
            normalized.setdefault("topic_ids", ["topic_research_workflow"])
            conn.execute(
                """
                INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                  raw_event_id=excluded.raw_event_id,
                  canonical_url=excluded.canonical_url,
                  fingerprint=excluded.fingerprint,
                  normalized_json=excluded.normalized_json
                """,
                (
                    normalized_row["id"],
                    source_raw_row["id"],
                    normalized_row["canonical_url"],
                    normalized_row["fingerprint"],
                    json.dumps(normalized, ensure_ascii=False, sort_keys=True),
                ),
            )

            for artifact_id in (
                row_map["content_artifact_id"],
                row_map["raw_artifact_id"],
                row_map["screenshot_artifact_id"],
            ):
                _copy_artifact_if_present(source_conn, conn, artifact_id)

            detail_raw = _loads(row_map["detail_raw_json"])
            summary, body = _private_markdown_parts(
                normalized=normalized,
                target_raw_payload=target_raw_payload,
                detail_raw=detail_raw,
                item_title=row_map["title"],
                author_name=row_map["author_name"],
                fetch_method=row_map["fetch_method"],
            )
            record_source_markdown_artifact(
                conn,
                artifact_dir=artifact_dir,
                raw_event_id=source_raw_row["id"],
                normalized_event_id=normalized_row["id"],
                title=str(row_map["title"] or source_raw_row["title"] or "Private personal feed item"),
                source_url=str(row_map["canonical_url"] or row_map["item_url"] or source_raw_row["url"] or ""),
                summary=summary,
                body=body,
                raw={
                    "collector": "personal_feed_import",
                    "privacy_level": "private_personalized",
                    "publishable": False,
                    "fetch_method": row_map["fetch_method"],
                    "external_db_path": str(external_db_path),
                },
            )

            item_raw = _loads(row_map["item_raw_json"])
            author_entity_id = _upsert_author_entity(
                conn,
                author_name=row_map["author_name"],
                author_url=item_raw.get("author_url"),
                source_id=source_id,
            )
            if author_entity_id:
                insert_event_entity(
                    conn,
                    event_id=normalized_row["id"],
                    entity_id=author_entity_id,
                    role="author",
                    confidence=0.72,
                    evidence=row_map["canonical_url"] or row_map["item_url"],
                )

            imported_events.add(normalized_event_id)
            imported_count += 1
            source_results[source_id]["imported_events"] += 1
            append_jsonl(
                trace_path,
                {
                    "event": "personal_feed.imported",
                    "source_id": source_id,
                    "feed_item_id": row_map["feed_item_id"],
                    "normalized_event_id": normalized_event_id,
                    "text_length": row_map["text_length"],
                    "at": utc_now(),
                },
            )

    conn.commit()
    return {
        "status": "pass",
        "collector": "personal_feeds",
        "source_count": len(source_results),
        "event_count": imported_count,
        "sources": list(source_results.values()),
        "db_path": str(external_db_path),
    }
