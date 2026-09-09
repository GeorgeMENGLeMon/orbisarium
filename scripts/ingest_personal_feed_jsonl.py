#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.ranking.candidate_queue import candidate_fingerprint, upsert_candidate
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now


def digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:size]


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        data = json.loads(line)
        if isinstance(data, dict):
            rows.append(data)
    return rows


def normalize_collection_id(item: dict[str, Any], default_source_id: str) -> str:
    collection_id = item.get("collection_id")
    if collection_id:
        return f"src_zhihu_collection_{collection_id}"
    collection_name = item.get("collection_name") or "unknown"
    return f"{default_source_id}_{digest(collection_name)}"


def upsert_collection_source(conn: sqlite3.Connection, source_id: str, item: dict[str, Any]) -> None:
    collection_name = item.get("collection_name") or source_id
    collection_id = item.get("collection_id")
    url = f"https://www.zhihu.com/collection/{collection_id}" if collection_id else None
    raw = {
        "platform": "zhihu",
        "type": "personal_collection",
        "collection_id": collection_id,
        "collection_name": collection_name,
        "url": url,
        "privacy_level": item.get("privacy_level", "private_personalized"),
    }
    conn.execute(
        """
        INSERT INTO sources (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
        VALUES (?, ?, 'personal_collection', 'zhihu', 'active', 1, NULL, 'zhihu_safari_ax', ?)
        ON CONFLICT(id) DO UPDATE SET
          name=excluded.name,
          raw_json=excluded.raw_json
        """,
        (source_id, collection_name, json.dumps(raw, ensure_ascii=False, sort_keys=True)),
    )


def upsert_snapshot(
    conn: sqlite3.Connection,
    *,
    source_id: str,
    feed_url: str,
    artifact_path: Path,
    item_count: int,
    captured_at: str,
) -> str:
    snapshot_id = "snap_" + digest(source_id, artifact_path, captured_at)
    raw = {
        "artifact_path": str(artifact_path),
        "ingest_method": "personal_feed_jsonl",
    }
    conn.execute(
        """
        INSERT INTO personal_feed_snapshots
          (id, source_id, platform, feed_url, snapshot_kind, privacy_level, publishable,
           captured_at, item_count, artifact_id, raw_json)
        VALUES (?, ?, 'zhihu', ?, 'collection_snapshot', 'private_personalized', 0, ?, ?, NULL, ?)
        ON CONFLICT(id) DO UPDATE SET
          item_count=excluded.item_count,
          raw_json=excluded.raw_json
        """,
        (
            snapshot_id,
            source_id,
            feed_url,
            captured_at,
            item_count,
            json.dumps(raw, ensure_ascii=False, sort_keys=True),
        ),
    )
    return snapshot_id


def upsert_author_entity(conn: sqlite3.Connection, item: dict[str, Any], captured_at: str) -> str | None:
    author_url = item.get("author_url")
    author_name = item.get("author_name")
    if not author_url and not author_name:
        return None

    entity_id = "ent_zhihu_author_" + digest(author_url or author_name)
    raw = {
        "platform": "zhihu",
        "author_name": author_name,
        "author_url": author_url,
        "source": "personal_feed_item",
    }
    conn.execute(
        """
        INSERT INTO entities
          (id, entity_type, display_name, canonical_url, status, priority, trust_score,
           raw_json, created_at, updated_at)
        VALUES (?, 'person', ?, ?, 'candidate', NULL, NULL, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          display_name=excluded.display_name,
          canonical_url=COALESCE(excluded.canonical_url, entities.canonical_url),
          raw_json=excluded.raw_json,
          updated_at=excluded.updated_at
        """,
        (
            entity_id,
            author_name or author_url or entity_id,
            author_url,
            json.dumps(raw, ensure_ascii=False, sort_keys=True),
            captured_at,
            captured_at,
        ),
    )
    if author_url:
        channel_id = "chan_zhihu_" + digest(author_url)
        conn.execute(
            """
            INSERT INTO entity_channels
              (id, entity_id, platform, channel_type, url, handle, collector, status,
               verification_status, raw_json, created_at, updated_at)
            VALUES (?, ?, 'zhihu', 'profile', ?, NULL, 'zhihu_safari_ax', 'candidate',
                    'needs_url_check', ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              entity_id=excluded.entity_id,
              raw_json=excluded.raw_json,
              updated_at=excluded.updated_at
            """,
            (
                channel_id,
                entity_id,
                author_url,
                json.dumps(raw, ensure_ascii=False, sort_keys=True),
                captured_at,
                captured_at,
            ),
        )
    return entity_id


def upsert_feed_item(
    conn: sqlite3.Connection,
    *,
    snapshot_id: str,
    source_id: str,
    item: dict[str, Any],
    captured_at: str,
) -> str:
    item_id = "pfi_" + digest(source_id, item.get("url"), item.get("title"))
    judgment = {
        "value_score": item.get("value_score", 0),
        "tags": item.get("tags", []),
        "status": item.get("status"),
        "also_in_collections": item.get("also_in_collections", []),
    }
    conn.execute(
        """
        INSERT INTO personal_feed_items
          (id, snapshot_id, source_id, item_url, title, author_name, excerpt, collected_at,
           item_status, judgment, privacy_level, publishable, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          snapshot_id=excluded.snapshot_id,
          source_id=excluded.source_id,
          title=excluded.title,
          author_name=excluded.author_name,
          excerpt=excluded.excerpt,
          item_status=excluded.item_status,
          judgment=excluded.judgment,
          raw_json=excluded.raw_json
        """,
        (
            item_id,
            snapshot_id,
            source_id,
            item.get("url"),
            item.get("title"),
            item.get("author_name"),
            item.get("answer_excerpt"),
            captured_at,
            item.get("status") or "candidate",
            json.dumps(judgment, ensure_ascii=False, sort_keys=True),
            item.get("privacy_level", "private_personalized"),
            1 if item.get("publishable") else 0,
            json.dumps(item, ensure_ascii=False, sort_keys=True),
        ),
    )
    return item_id


def ingest(db_path: Path, jsonl_path: Path, captured_at: str | None = None) -> dict[str, int]:
    init_sqlite(db_path)
    captured_at = captured_at or utc_now()
    rows = read_jsonl(jsonl_path)
    by_source: dict[str, list[dict[str, Any]]] = {}
    for item in rows:
        source_id = normalize_collection_id(item, "src_zhihu_collection")
        by_source.setdefault(source_id, []).append(item)

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        source_count = 0
        snapshot_count = 0
        item_count = 0
        author_count = 0
        candidate_count = 0

        for source_id, source_items in sorted(by_source.items()):
            first = source_items[0]
            upsert_collection_source(conn, source_id, first)
            source_count += 1
            feed_url = (
                f"https://www.zhihu.com/collection/{first.get('collection_id')}"
                if first.get("collection_id")
                else "https://www.zhihu.com/collections/mine"
            )
            snapshot_id = upsert_snapshot(
                conn,
                source_id=source_id,
                feed_url=feed_url,
                artifact_path=jsonl_path,
                item_count=len(source_items),
                captured_at=captured_at,
            )
            snapshot_count += 1
            for item in source_items:
                feed_item_id = upsert_feed_item(
                    conn,
                    snapshot_id=snapshot_id,
                    source_id=source_id,
                    item=item,
                    captured_at=captured_at,
                )
                item_count += 1
                entity_id = upsert_author_entity(conn, item, captured_at)
                if entity_id:
                    author_count += 1
                    if item.get("status") == "valuable" or item.get("value_score", 0) >= 20:
                        fingerprint = candidate_fingerprint(
                            "person",
                            item.get("author_url") or item.get("author_name"),
                            source_id,
                        )
                        upsert_candidate(
                            conn,
                            candidate_type="person",
                            ref_type="entity",
                            ref_id=entity_id,
                            fingerprint=fingerprint,
                            evidence={
                                "reason": "author appeared in valuable personal feed item",
                                "source_id": source_id,
                                "feed_item_id": feed_item_id,
                                "title": item.get("title"),
                                "url": item.get("url"),
                                "author_name": item.get("author_name"),
                                "author_url": item.get("author_url"),
                                "value_score": item.get("value_score"),
                                "tags": item.get("tags", []),
                            },
                            status="candidate",
                            priority="p2",
                        )
                        candidate_count += 1
                if item.get("status") == "valuable" or item.get("value_score", 0) >= 20:
                    fingerprint = candidate_fingerprint(
                        "personal_feed_item",
                        item.get("url"),
                        item.get("title"),
                        source_id,
                    )
                    upsert_candidate(
                        conn,
                        candidate_type="personal_feed_item",
                        ref_type="personal_feed_item",
                        ref_id=feed_item_id,
                        fingerprint=fingerprint,
                        evidence={
                            "source_id": source_id,
                            "title": item.get("title"),
                            "url": item.get("url"),
                            "author_name": item.get("author_name"),
                            "value_score": item.get("value_score"),
                            "tags": item.get("tags", []),
                        },
                        status="candidate",
                        priority="p1" if item.get("value_score", 0) >= 40 else "p2",
                    )
                    candidate_count += 1
        conn.commit()

    return {
        "sources": source_count,
        "snapshots": snapshot_count,
        "items": item_count,
        "author_mentions": author_count,
        "candidate_writes": candidate_count,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest personal feed JSONL into GetInformation SQLite.")
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--jsonl", required=True, type=Path)
    parser.add_argument("--captured-at")
    args = parser.parse_args()
    result = ingest(args.db, args.jsonl, captured_at=args.captured_at)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
