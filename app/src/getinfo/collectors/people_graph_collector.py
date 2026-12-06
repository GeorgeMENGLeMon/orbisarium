from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.collectors.common import (
    build_person_entity_lookup,
    candidate_person_entity_id,
    canonicalize_person_name,
    insert_event_entity,
    sync_people_to_entities,
    upsert_entity,
    upsert_entity_alias,
    upsert_entity_channel,
    upsert_entity_edge,
)
from getinfo.people_graph.edges import record_edge
from getinfo.utils import append_jsonl, utc_now


def _loads(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _ensure_graph_person_entity(
    conn: sqlite3.Connection,
    *,
    author_name: str,
    publication_url: str,
    lookup: dict[str, str],
) -> str:
    canonical_name = canonicalize_person_name(author_name)
    lookup_key = canonical_name.lower()
    entity_id = lookup.get(lookup_key)
    if entity_id is None:
        entity_id = candidate_person_entity_id(canonical_name)
        upsert_entity(
            conn,
            entity_id=entity_id,
            entity_type="person",
            display_name=canonical_name,
            canonical_url=None,
            status="candidate",
            priority="p2",
            trust_score=5,
            raw={"discovered_from_publication": publication_url},
        )
    upsert_entity_alias(
        conn,
        alias_id=f"alias_{re.sub(r'[^a-zA-Z0-9]+', '_', entity_id + canonical_name).strip('_').lower()}",
        entity_id=entity_id,
        alias=canonical_name,
        alias_type="paper_author_name",
        source_id=None,
    )
    upsert_entity_channel(
        conn,
        channel_id=f"{entity_id}_scholar",
        entity_id=entity_id,
        platform="scholar",
        channel_type="author_name",
        url=None,
        handle=canonical_name,
        collector="people_graph_collector",
        status="candidate",
        raw={"label": canonical_name},
    )
    lookup[lookup_key] = entity_id
    return entity_id


def collect_people_graph(
    conn: sqlite3.Connection,
    *,
    artifact_dir: Path,
    dry_run: bool = False,
) -> dict[str, Any]:
    conn.row_factory = sqlite3.Row
    trace_path = artifact_dir / "collector-people-graph.jsonl"
    if dry_run:
        append_jsonl(trace_path, {"event": "collector.dry_run", "collector": "people_graph", "at": utc_now()})
        return {"status": "pass", "collector": "people_graph", "edge_count": 0, "candidate_people": 0}

    sync_people_to_entities(conn)
    person_lookup = build_person_entity_lookup(conn)
    handle_map = {
        str(row["handle"]).lower(): row["entity_id"]
        for row in conn.execute(
            "SELECT entity_id, handle FROM entity_channels WHERE platform = 'x' AND handle IS NOT NULL"
        ).fetchall()
    }
    known_people_ids = {str(row["id"]) for row in conn.execute("SELECT id FROM people").fetchall()}
    edges_created = 0
    candidate_people_ids: set[str] = set()

    # Enrich from X mentions in collected events.
    event_rows = conn.execute(
        """
        SELECT ne.id AS normalized_event_id, ne.normalized_json, re.source_id, re.url
        FROM normalized_events ne
        JOIN raw_events re ON re.id = ne.raw_event_id
        WHERE re.source_id IN (SELECT id FROM sources WHERE platform = 'x')
        """
    ).fetchall()
    source_people = {
        row["id"]: row["parent_person_id"]
        for row in conn.execute("SELECT id, parent_person_id FROM sources WHERE parent_person_id IS NOT NULL").fetchall()
    }
    for row in event_rows:
        normalized = _loads(row["normalized_json"])
        text = " ".join(
            str(normalized.get(key, "")) for key in ("title", "summary", "context", "what_to_track_next")
        )
        source_person = source_people.get(row["source_id"])
        if not source_person:
            continue
        for handle in {match.lower() for match in re.findall(r"@([A-Za-z0-9_]{2,32})", text)}:
            target_person = handle_map.get(handle)
            if not target_person or target_person == source_person:
                continue
            record_edge(
                conn,
                from_person_id=source_person,
                to_person_id=target_person,
                edge_type="mentions",
                confidence=0.74,
                evidence=row["url"],
            )
            insert_event_entity(
                conn,
                event_id=row["normalized_event_id"],
                entity_id=target_person,
                role="mentioned_person",
                confidence=0.74,
                evidence=row["url"],
            )
            upsert_entity_edge(
                conn,
                from_entity_id=source_person,
                to_entity_id=target_person,
                edge_type="mentions",
                confidence=0.74,
                evidence_url=row["url"],
                evidence_event_id=row["normalized_event_id"],
                raw={"platform": "x"},
            )
            edges_created += 2

    # Enrich from paper authors / coauthors.
    publications = conn.execute("SELECT id, canonical_url, raw_json FROM publications").fetchall()
    for publication in publications:
        raw = _loads(publication["raw_json"])
        authors = raw.get("authors", [])
        author_entities: list[str] = []
        for author_name in authors:
            entity_id = _ensure_graph_person_entity(
                conn,
                author_name=str(author_name),
                publication_url=publication["canonical_url"],
                lookup=person_lookup,
            )
            if entity_id not in author_entities:
                author_entities.append(entity_id)
            if entity_id not in known_people_ids:
                candidate_people_ids.add(entity_id)
            upsert_entity_edge(
                conn,
                from_entity_id=entity_id,
                to_entity_id=publication["id"],
                edge_type="authored",
                confidence=0.78 if entity_id not in known_people_ids else 0.9,
                evidence_url=publication["canonical_url"],
                raw={"source": "people_graph_collector"},
            )
        for idx, from_person in enumerate(author_entities):
            for to_person in author_entities[idx + 1 :]:
                upsert_entity_edge(
                    conn,
                    from_entity_id=from_person,
                    to_entity_id=to_person,
                    edge_type="coauthor",
                    confidence=0.81,
                    evidence_url=publication["canonical_url"],
                    raw={"source": "publication", "publication_id": publication["id"]},
                )
                upsert_entity_edge(
                    conn,
                    from_entity_id=to_person,
                    to_entity_id=from_person,
                    edge_type="coauthor",
                    confidence=0.81,
                    evidence_url=publication["canonical_url"],
                    raw={"source": "publication", "publication_id": publication["id"]},
                )
                if from_person in known_people_ids and to_person in known_people_ids:
                    record_edge(
                        conn,
                        from_person_id=from_person,
                        to_person_id=to_person,
                        edge_type="coauthor",
                        confidence=0.81,
                        evidence=publication["canonical_url"],
                    )
                    record_edge(
                        conn,
                        from_person_id=to_person,
                        to_person_id=from_person,
                        edge_type="coauthor",
                        confidence=0.81,
                        evidence=publication["canonical_url"],
                    )
                    edges_created += 2
                else:
                    edges_created += 2

    candidate_people = len(candidate_people_ids)
    append_jsonl(trace_path, {"event": "collector.completed", "collector": "people_graph", "edge_count": edges_created, "candidate_people": candidate_people, "at": utc_now()})
    conn.commit()
    return {
        "status": "pass",
        "collector": "people_graph",
        "edge_count": edges_created,
        "candidate_people": candidate_people,
    }
