"""Explicit, public-only intake from an immutable local recovery archive."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from urllib.parse import urlsplit

from getinfo.workbench.ingest import Article, extract_article, published_date


def copy_source(source, store, source_id):
    if not source_id:
        return None
    row = source.execute(
        "SELECT id,name,type,platform,status FROM sources WHERE id=?", (source_id,)
    ).fetchone()
    if row is None:
        return None
    with store.connection() as target:
        # Copy identity, not collector config, cookies, or credentials.
        target.execute(
            "INSERT OR IGNORE INTO sources(id,name,type,platform,status,raw_json) VALUES(?,?,?,?,?,'{}')",
            tuple(row),
        )
    return {"id": row["id"], "name": row["name"]}


def copy_entities(source, store, event_id):
    entities = []
    with store.connection() as target:
        for e in source.execute(
            "SELECT e.*,ee.role FROM entities e JOIN event_entities ee ON ee.entity_id=e.id WHERE ee.event_id=?",
            (event_id,),
        ):
            if e["entity_type"] not in (
                "person",
                "organization",
                "lab",
                "research_lab",
                "university",
            ):
                continue
            target.execute(
                "INSERT OR IGNORE INTO entities(id,entity_type,display_name,canonical_url,status,raw_json,created_at,updated_at) VALUES(?,?,?,?,?,'{}',?,?)",
                (
                    e["id"],
                    e["entity_type"],
                    e["display_name"],
                    e["canonical_url"],
                    e["status"],
                    e["created_at"],
                    e["updated_at"],
                ),
            )
            entities.append(
                {
                    "id": e["id"],
                    "name": e["display_name"],
                    "kind": e["entity_type"],
                    "role": e["role"],
                }
            )
    return entities


def verified_object(root, relative, digest):
    path = (root / "data/source-objects" / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError("object path outside archive")
    if path.stat().st_size > 5_000_000:
        raise ValueError("object too large")
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != digest:
        raise ValueError("object hash mismatch")
    return payload


def import_archive(store, database: Path, archive_root: Path, *, limit=100):
    root = archive_root.resolve()
    report = {
        "imported": 0,
        "duplicates": 0,
        "missing": 0,
        "hash_conflicts": 0,
        "skipped": 0,
        "records": [],
    }
    conn = sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        # V2 captures are self-contained originals with hash-bound clean representations.
        versions = conn.execute("""SELECT v.*,r.canonical_url
          FROM source_document_versions_v2 v JOIN source_document_records_v2 r ON r.id=v.document_id
          WHERE v.privacy_scope='public' AND r.privacy_scope='public'
          AND NOT EXISTS(SELECT 1 FROM source_document_versions_v2 newer WHERE newer.document_id=v.document_id AND newer.version_number>v.version_number)
          ORDER BY v.captured_at DESC,v.id""").fetchall()
        for row in versions:
            if report["imported"] + report["duplicates"] >= limit:
                break
            try:
                payload = verified_object(root, row["object_path"], row["content_sha256"])
                rep = conn.execute(
                    "SELECT * FROM source_document_representations_v2 WHERE original_version_id=? ORDER BY created_at DESC LIMIT 1",
                    (row["id"],),
                ).fetchone()
                if rep is None:
                    body = extract_article(row["canonical_url"], payload, row["content_type"]).body
                else:
                    body = verified_object(
                        root, rep["object_path"], rep["representation_sha256"]
                    ).decode("utf-8")
                if len(body.strip()) < 200:
                    raise ValueError("body too short")
                raw = json.loads(row["raw_json"] or "{}")
                metadata = raw.get("capture_metadata") or {}
                if raw.get("capture_completeness") in (
                    "metadata_only",
                    "index_only",
                    "excerpt_only",
                ):
                    raise ValueError("not a full-text capture")
                event = conn.execute(
                    "SELECT n.id,n.normalized_json,r.source_id FROM normalized_events n LEFT JOIN raw_events r ON r.id=n.raw_event_id WHERE n.canonical_url=? ORDER BY r.fetched_at DESC LIMIT 1",
                    (row["canonical_url"],),
                ).fetchone()
                if (
                    event
                    and json.loads(event["normalized_json"] or "{}").get("privacy_level", "public")
                    != "public"
                ):
                    raise ValueError("private event")
                event_id = event[0] if event else None
                article = Article(
                    row["canonical_url"],
                    metadata.get("title") or "Untitled source",
                    body,
                    payload,
                    row["content_type"],
                    metadata.get("author"),
                    published_date(raw.get("published_at")),
                    metadata.get("publisher") or "Historical source",
                )
                entities = copy_entities(conn, store, event_id) if event_id else []
                source = copy_source(conn, store, event["source_id"]) if event else None
                result = store.save_article(
                    article,
                    source=source,
                    event_id=event_id,
                    captured_at=row["captured_at"],
                    entities=entities,
                    origin="archive",
                )
                outcome = "duplicates" if result["outcome"] == "duplicate" else "imported"
                report[outcome] += 1
                report["records"].append(
                    {
                        "document_id": row["document_id"],
                        "event_id": result["id"],
                        "outcome": outcome,
                    }
                )
            except (ValueError, OSError, UnicodeError) as exc:
                outcome = (
                    "missing"
                    if isinstance(exc, OSError)
                    else "hash_conflicts"
                    if "hash" in str(exc)
                    else "skipped"
                )
                report[outcome] += 1
                report["records"].append(
                    {"document_id": row["document_id"], "outcome": outcome, "reason": str(exc)}
                )
        rows = conn.execute("""SELECT sd.*,a.content_sha256,a.media_type,a.uri,n.normalized_json,
          r.fetched_at,r.source_id FROM source_documents sd
          LEFT JOIN artifacts a ON a.id=sd.original_artifact_id
          LEFT JOIN normalized_events n ON n.id=sd.normalized_event_id
          LEFT JOIN raw_events r ON r.id=n.raw_event_id
          WHERE sd.privacy_scope='public'
          ORDER BY COALESCE(r.fetched_at,sd.created_at) DESC,sd.id""")
        for row in rows:
            if report["imported"] + report["duplicates"] >= limit:
                break
            outcome = "skipped"
            try:
                normalized = json.loads(row["normalized_json"] or "{}")
                if normalized.get("privacy_level", "public") != "public":
                    raise ValueError("private event")
                if urlsplit(row["source_url"]).scheme not in ("http", "https"):
                    raise ValueError("not a source URL")
                path = Path(row["original_path"] or row["uri"] or "")
                if str(path).startswith("/opt/getinformation/"):
                    path = root / path.relative_to("/opt/getinformation")
                path = path.resolve()
                if not path.is_relative_to(root):
                    raise ValueError("outside archive root")
                if not path.is_file():
                    outcome = "missing"
                    raise ValueError("payload missing")
                if path.stat().st_size > 5_000_000:
                    raise ValueError("payload too large")
                payload = path.read_bytes()
                if (
                    not row["content_sha256"]
                    or hashlib.sha256(payload).hexdigest() != row["content_sha256"]
                ):
                    outcome = "hash_conflicts"
                    raise ValueError("hash mismatch or missing receipt")
                media = row["media_type"] or ""
                title = row["title"] or normalized.get("title") or "Untitled source"
                if "html" in media:
                    article = extract_article(row["source_url"], payload, media)
                elif "markdown" in media or media == "text/plain":
                    text = payload.decode("utf-8")
                    if len(text.strip()) < 200:
                        raise ValueError("body too short")
                    article = Article(
                        row["source_url"],
                        title,
                        text,
                        payload,
                        media,
                        source_label=normalized.get("source_type") or "Historical source",
                    )
                else:
                    raise ValueError("unsupported historic format")
                article.published_at = published_date(normalized.get("published_at"))
                event_id = row["normalized_event_id"] or row["id"]
                entities = copy_entities(conn, store, event_id)
                result = store.save_article(
                    article,
                    source=copy_source(conn, store, row["source_id"]),
                    event_id=event_id,
                    legacy_id=row["id"],
                    captured_at=row["fetched_at"] or row["created_at"],
                    entities=entities,
                    origin="archive",
                )
                outcome = "duplicates" if result["outcome"] == "duplicate" else "imported"
                report[outcome] += 1
                report["records"].append(
                    {"document_id": row["id"], "event_id": event_id, "outcome": outcome}
                )
            except (ValueError, OSError, UnicodeError) as exc:
                report[outcome] += 1
                report["records"].append(
                    {"document_id": row["id"], "outcome": outcome, "reason": str(exc)}
                )
    finally:
        conn.close()
    return report
