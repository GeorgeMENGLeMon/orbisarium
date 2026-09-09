from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any, Iterable

from getinfo.utils import utc_now


def _digest(*parts: object) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def candidate_id(fingerprint: str) -> str:
    return "cand_" + _digest(fingerprint)[:16]


def candidate_fingerprint(candidate_type: str, *parts: object) -> str:
    return _digest(candidate_type, *parts)


def _loads(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def upsert_candidate(
    conn: sqlite3.Connection,
    *,
    candidate_type: str,
    ref_type: str,
    ref_id: str,
    fingerprint: str,
    evidence: dict[str, Any],
    status: str = "candidate",
    priority: str | None = None,
    commit: bool = True,
) -> str:
    cid = candidate_id(fingerprint)
    now = utc_now()
    conn.execute(
        """
        INSERT INTO candidate_items
          (id, candidate_type, ref_type, ref_id, fingerprint, status, priority,
           evidence_json, evidence_count, first_seen_at, last_seen_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
        ON CONFLICT(fingerprint) DO UPDATE SET
          evidence_json=excluded.evidence_json,
          evidence_count=CASE
            WHEN candidate_items.evidence_json != excluded.evidence_json
            THEN candidate_items.evidence_count + 1
            ELSE candidate_items.evidence_count
          END,
          last_seen_at=CASE
            WHEN candidate_items.evidence_json != excluded.evidence_json
            THEN excluded.last_seen_at
            ELSE candidate_items.last_seen_at
          END,
          priority=COALESCE(excluded.priority, candidate_items.priority)
        """,
        (
            cid,
            candidate_type,
            ref_type,
            ref_id,
            fingerprint,
            status,
            priority,
            json.dumps(evidence, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    if commit:
        conn.commit()
    return cid


def _build_from_normalized_events(
    conn: sqlite3.Connection,
    *,
    source_ids: Iterable[str] | None = None,
) -> list[str]:
    scoped_sources = tuple(dict.fromkeys(str(item) for item in (source_ids or ()) if str(item)))
    source_filter = ""
    params: tuple[str, ...] = ()
    if scoped_sources:
        source_filter = f"WHERE re.source_id IN ({','.join('?' for _ in scoped_sources)})"
        params = scoped_sources
    rows = conn.execute(
        f"""
        SELECT
          ne.id AS normalized_event_id,
          ne.raw_event_id,
          ne.canonical_url,
          ne.fingerprint,
          ne.normalized_json,
          re.source_id,
          re.url,
          re.title,
          re.provenance_json
        FROM normalized_events ne
        LEFT JOIN raw_events re ON re.id = ne.raw_event_id
        {source_filter}
        """,
        params,
    ).fetchall()
    created: list[str] = []
    for row in rows:
        row_map = dict(row)
        normalized = _loads(row_map.get("normalized_json"))
        canonical = (
            row_map.get("fingerprint")
            or row_map.get("canonical_url")
            or row_map.get("url")
            or row_map.get("title")
            or row_map["normalized_event_id"]
        )
        fingerprint = candidate_fingerprint(
            "event",
            canonical,
            row_map.get("source_id"),
            normalized.get("title") or row_map.get("title"),
        )
        created.append(
            upsert_candidate(
                conn,
                candidate_type="event",
                ref_type="normalized_event",
                ref_id=row_map["normalized_event_id"],
                fingerprint=fingerprint,
                priority=normalized.get("priority"),
                commit=False,
                evidence={
                    "source_id": row_map.get("source_id"),
                    "url": row_map.get("canonical_url") or row_map.get("url"),
                    "title": normalized.get("title") or row_map.get("title"),
                    "normalized": normalized,
                    "provenance": _loads(row_map.get("provenance_json")),
                },
            )
        )
    return created


def _build_from_entity_edges(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute("SELECT * FROM entity_edges").fetchall()
    created: list[str] = []
    for row in rows:
        row_map = dict(row)
        fingerprint = candidate_fingerprint(
            "edge",
            row_map["from_entity_id"],
            row_map["to_entity_id"],
            row_map["edge_type"],
        )
        created.append(
            upsert_candidate(
                conn,
                candidate_type="edge",
                ref_type="entity_edge",
                ref_id=row_map["id"],
                fingerprint=fingerprint,
                priority=None,
                commit=False,
                evidence=row_map,
            )
        )
    return created


def _build_from_sources(
    conn: sqlite3.Connection,
    *,
    source_types: Iterable[str] | None = None,
    source_ids: Iterable[str] | None = None,
) -> list[str]:
    params: list[Any] = []
    where = "WHERE status IN ('candidate', 'probation', 'active')"
    if source_types:
        types = tuple(source_types)
        where += f" AND type IN ({','.join('?' for _ in types)})"
        params.extend(types)
    if source_ids:
        ids = tuple(dict.fromkeys(str(item) for item in source_ids if str(item)))
        if ids:
            where += f" AND id IN ({','.join('?' for _ in ids)})"
            params.extend(ids)
    rows = conn.execute(f"SELECT * FROM sources {where}", params).fetchall()
    created: list[str] = []
    for row in rows:
        row_map = dict(row)
        raw = _loads(row_map.get("raw_json"))
        fingerprint = candidate_fingerprint(
            "source",
            row_map["id"],
            row_map.get("type"),
            raw.get("url") or raw.get("handle") or row_map["name"],
        )
        created.append(
            upsert_candidate(
                conn,
                candidate_type="source",
                ref_type="source",
                ref_id=row_map["id"],
                fingerprint=fingerprint,
                priority=f"p{row_map['tier']}" if row_map.get("tier") is not None else raw.get("priority"),
                commit=False,
                evidence={**row_map, "raw": raw},
            )
        )
    return created


def _build_from_entities(
    conn: sqlite3.Connection,
    *,
    candidate_types: set[str] | None = None,
) -> list[str]:
    rows = conn.execute(
        "SELECT * FROM entities WHERE status IN ('candidate', 'probation')"
    ).fetchall()
    created: list[str] = []
    for row in rows:
        row_map = dict(row)
        if candidate_types is not None and "entity" not in candidate_types and str(row_map["entity_type"]) not in candidate_types:
            continue
        fingerprint = candidate_fingerprint(
            row_map["entity_type"],
            row_map["id"],
            row_map.get("canonical_url"),
            row_map["display_name"],
        )
        created.append(
            upsert_candidate(
                conn,
                candidate_type=row_map["entity_type"],
                ref_type="entity",
                ref_id=row_map["id"],
                fingerprint=fingerprint,
                priority=row_map.get("priority"),
                commit=False,
                evidence=row_map,
            )
        )
    return created


def build_candidate_queue(
    conn: sqlite3.Connection,
    *,
    source_types: Iterable[str] | None = None,
    source_ids: Iterable[str] | None = None,
    candidate_types: Iterable[str] | None = None,
) -> dict[str, Any]:
    conn.row_factory = sqlite3.Row
    scoped_sources = tuple(dict.fromkeys(str(item) for item in (source_ids or ()) if str(item)))
    requested_types = tuple(
        dict.fromkeys(str(item) for item in (candidate_types or ()) if str(item))
    )
    requested = set(requested_types) if requested_types else None
    created: list[str] = []
    if requested is None or "event" in requested:
        created.extend(_build_from_normalized_events(conn, source_ids=scoped_sources or None))
    if requested is None or "source" in requested:
        created.extend(
            _build_from_sources(
                conn,
                source_types=source_types,
                source_ids=scoped_sources or None,
            )
        )
    if not scoped_sources:
        if requested is None or "edge" in requested:
            created.extend(_build_from_entity_edges(conn))
        if requested is None or "entity" in requested or requested.intersection({"person", "organization", "publication", "project", "topic"}):
            created.extend(_build_from_entities(conn, candidate_types=requested))
    conn.commit()
    unique_ids = sorted(set(created))
    return {
        "status": "pass",
        "candidate_count": len(unique_ids),
        "candidate_ids": unique_ids,
        "source_ids": list(scoped_sources),
        "candidate_types": list(requested_types),
    }
