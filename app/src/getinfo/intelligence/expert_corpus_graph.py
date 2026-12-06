from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from getinfo.collectors.common import (
    build_person_entity_lookup,
    candidate_person_entity_id,
    canonicalize_person_name,
    normalize_person_alias,
    sync_people_to_entities,
    upsert_entity,
    upsert_entity_alias,
    upsert_entity_edge,
)
from getinfo.utils import utc_now, write_json


_BRANCH_SIGNALS: dict[str, tuple[str, ...]] = {
    "reasoning_and_planning": (
        "react",
        "reasoning",
        "tree of thoughts",
        "planning",
        "deep research",
        "cognitive architecture",
    ),
    "tool_use_and_environment_interaction": (
        "react",
        "tool",
        "web interaction",
        "intercode",
        "swe-agent",
        "tau-bench",
        "computer-using",
        "operator",
        "deep research",
    ),
    "memory_reflection_and_context": (
        "reflexion",
        "memory",
        "reflection",
        "cognitive architecture",
        "context",
    ),
    "multi_agent_coordination": (
        "multi-agent",
        "multi agent",
        "agent-user interaction",
        "coordination",
        "debate",
    ),
    "computer_use_and_gui_agents": (
        "computer-using",
        "computer use",
        "operator",
        "gui",
        "browser",
    ),
    "embodied_and_world_agents": (
        "embodied",
        "robot",
        "world model",
        "spatial",
        "physical interaction",
    ),
    "evaluation_reliability_and_safety": (
        "benchmark",
        "evaluation",
        "system card",
        "swe-bench",
        "tau-bench",
        "reliability",
        "safety",
    ),
    "learning_and_self_improvement": (
        "reflexion",
        "reinforcement learning",
        "self-improvement",
        "learning",
        "second half",
        "automated software engineering",
    ),
}


def _digest(*parts: object, size: int = 20) -> str:
    payload = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:size]


def _loads(value: object) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    try:
        parsed = json.loads(str(value or "{}"))
    except (TypeError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _canonical_url(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    parsed = urlsplit(text)
    path = parsed.path.rstrip("/") or "/"
    return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), path, "", ""))


def _authors(raw: dict[str, Any]) -> list[str]:
    result = raw.get("result") if isinstance(raw.get("result"), dict) else {}
    result_raw = result.get("raw") if isinstance(result.get("raw"), dict) else {}
    values = result_raw.get("authors") if isinstance(result_raw.get("authors"), list) else []
    names: list[str] = []
    for value in values:
        if isinstance(value, dict):
            value = value.get("name") or value.get("display_name")
        name = canonicalize_person_name(str(value or ""))
        if name and name not in names:
            names.append(name)
    return names


def _source_metadata(conn: sqlite3.Connection, source_id: object) -> dict[str, Any]:
    if not source_id:
        return {}
    row = conn.execute("SELECT raw_json FROM sources WHERE id=?", (str(source_id),)).fetchone()
    return _loads(row[0]) if row is not None else {}


def _grounding_receipt(
    conn: sqlite3.Connection,
    *,
    source_url: str,
) -> dict[str, Any] | None:
    canonical = _canonical_url(source_url)
    rows = conn.execute(
        """
        SELECT id, source_url, normalized_event_id, original_artifact_id
        FROM source_documents
        ORDER BY updated_at DESC, id ASC
        """
    ).fetchall()
    for row in rows:
        if _canonical_url(row[1]) != canonical:
            continue
        chunk_ids = [
            str(item[0])
            for item in conn.execute(
                "SELECT id FROM document_chunks WHERE document_id=? ORDER BY chunk_index",
                (row[0],),
            ).fetchall()
        ]
        if chunk_ids:
            return {
                "source_document_id": str(row[0]),
                "source_url": str(row[1]),
                "normalized_event_id": str(row[2] or ""),
                "artifact_id": str(row[3] or ""),
                "chunk_ids": chunk_ids,
            }
    return None


def _ensure_person_entity(
    conn: sqlite3.Connection,
    *,
    name: str,
    lookup: dict[str, str],
    evidence_url: str,
) -> str:
    normalized = normalize_person_alias(name)
    entity_id = lookup.get(normalized)
    if entity_id:
        return entity_id
    entity_id = candidate_person_entity_id(name)
    upsert_entity(
        conn,
        entity_id=entity_id,
        entity_type="person",
        display_name=name,
        status="candidate",
        priority="p1",
        trust_score=7,
        raw={"discovered_from_verified_expert_work": evidence_url},
    )
    upsert_entity_alias(
        conn,
        alias_id=f"alias_{_digest(entity_id, name)}",
        entity_id=entity_id,
        alias=name,
        alias_type="verified_work_author_name",
        source_id=None,
    )
    lookup[normalized] = entity_id
    return entity_id


def _branch_ids(*, title: str, summary: str, chunks: list[str]) -> list[str]:
    text = " ".join([title, summary, *chunks[:4]]).casefold()
    return [
        branch_id
        for branch_id, signals in _BRANCH_SIGNALS.items()
        if any(signal in text for signal in signals)
    ]


def _latest_person_identity(conn: sqlite3.Connection, *, lens_id: str) -> dict[str, Any]:
    rows = conn.execute(
        """
        SELECT task_json
        FROM exploration_tasks
        WHERE task_type='expert_corpus_backfill'
        ORDER BY updated_at DESC, id ASC
        """
    ).fetchall()
    for row in rows:
        payload = _loads(row[0])
        if str(payload.get("lens_id") or "") != lens_id:
            continue
        identity = payload.get("person_identity")
        return dict(identity) if isinstance(identity, dict) else {}
    return {}


def project_expert_corpus_graph(
    conn: sqlite3.Connection,
    *,
    lens_id: str,
    artifact_dir: str | Path,
) -> dict[str, Any]:
    """Project verified, grounded expert works into an evidence-bound entity graph."""

    conn.row_factory = sqlite3.Row
    sync_people_to_entities(conn)
    person_lookup = build_person_entity_lookup(conn)
    rows = conn.execute(
        """
        SELECT *
        FROM expert_corpus_documents
        WHERE lens_id=?
        ORDER BY updated_at DESC, id ASC
        """,
        (lens_id,),
    ).fetchall()
    trusted: list[str] = []
    quarantined: list[dict[str, str]] = []
    skipped: list[dict[str, str]] = []
    work_ids: dict[str, str] = {}
    edge_ids: set[str] = set()
    concept_ids: set[str] = set()
    coauthor_ids: set[str] = set()

    for row in rows:
        raw = _loads(row["raw_json"])
        gate = str(raw.get("identity_gate_status") or "unverified")
        if gate in {"quarantined", "rejected", "identity_collision_quarantine"}:
            quarantined.append({"documentId": str(row["id"]), "reason": gate})
            continue
        if gate != "verified" or raw.get("method_evidence_eligible") is not True:
            skipped.append({"documentId": str(row["id"]), "reason": "identity_or_method_gate"})
            continue
        source_url = str(row["source_url"] or "")
        grounding = _grounding_receipt(conn, source_url=source_url)
        if grounding is None:
            skipped.append({"documentId": str(row["id"]), "reason": "missing_grounded_chunks"})
            continue

        document_id = str(row["id"])
        document_type = str(row["document_type"] or "")
        title = str(row["title"] or document_id)
        is_project = document_type in {"code_profile", "repository", "github_repo"}
        entity_type = "project" if is_project else "publication"
        work_entity_id = f"entity_{entity_type}_{_digest(source_url or title)}"
        work_record_id = f"{entity_type}_{_digest(source_url or title)}"
        evidence_raw = {
            "source": "expert_corpus_graph",
            "evidence_document_id": document_id,
            "source_document_id": grounding["source_document_id"],
            "evidence_chunk_ids": grounding["chunk_ids"],
            "identity_gate_status": gate,
        }
        upsert_entity(
            conn,
            entity_id=work_entity_id,
            entity_type=entity_type,
            display_name=title,
            canonical_url=source_url,
            status="verified",
            priority="p0",
            trust_score=9,
            raw=evidence_raw,
        )
        if is_project:
            conn.execute(
                """
                INSERT INTO projects
                  (id, entity_id, name, repo_url, homepage_url, license, raw_json)
                VALUES (?, ?, ?, ?, NULL, NULL, ?)
                ON CONFLICT(id) DO UPDATE SET
                  entity_id=excluded.entity_id,
                  name=excluded.name,
                  repo_url=excluded.repo_url,
                  raw_json=excluded.raw_json
                """,
                (work_record_id, work_entity_id, title, source_url, json.dumps(evidence_raw, sort_keys=True)),
            )
        else:
            conn.execute(
                """
                INSERT INTO publications
                  (id, entity_id, title, canonical_url, pdf_url, venue,
                   published_at, doi, arxiv_id, raw_json)
                VALUES (?, ?, ?, ?, NULL, NULL, NULL, NULL, NULL, ?)
                ON CONFLICT(id) DO UPDATE SET
                  entity_id=excluded.entity_id,
                  title=excluded.title,
                  canonical_url=excluded.canonical_url,
                  raw_json=excluded.raw_json
                """,
                (work_record_id, work_entity_id, title, source_url, json.dumps(evidence_raw, sort_keys=True)),
            )

        source_metadata = _source_metadata(conn, row["source_id"])
        author_names = _authors(raw)
        source_role = str(source_metadata.get("source_role") or "")
        if not author_names and source_role.startswith("authored_"):
            person_row = conn.execute(
                "SELECT display_name FROM people WHERE id=?",
                (str(row["source_person_id"]),),
            ).fetchone()
            if person_row is not None:
                author_names = [str(person_row[0])]
        author_entities: list[str] = []
        for author_name in author_names:
            author_entity_id = _ensure_person_entity(
                conn,
                name=author_name,
                lookup=person_lookup,
                evidence_url=source_url,
            )
            author_entities.append(author_entity_id)
            if author_entity_id != str(row["source_person_id"]):
                coauthor_ids.add(author_entity_id)
            edge_ids.add(
                upsert_entity_edge(
                    conn,
                    from_entity_id=author_entity_id,
                    to_entity_id=work_entity_id,
                    edge_type="authored" if not is_project else "maintains",
                    confidence=0.98,
                    evidence_url=source_url,
                    evidence_event_id=grounding["normalized_event_id"] or None,
                    raw=evidence_raw,
                )
            )
        for index, left in enumerate(author_entities):
            for right in author_entities[index + 1 :]:
                for from_id, to_id in ((left, right), (right, left)):
                    edge_ids.add(
                        upsert_entity_edge(
                            conn,
                            from_entity_id=from_id,
                            to_entity_id=to_id,
                            edge_type="coauthor",
                            confidence=0.95,
                            evidence_url=source_url,
                            evidence_event_id=grounding["normalized_event_id"] or None,
                            raw=evidence_raw,
                        )
                    )

        chunk_texts = [
            str(item[0])
            for item in conn.execute(
                "SELECT text FROM document_chunks WHERE document_id=? ORDER BY chunk_index LIMIT 4",
                (grounding["source_document_id"],),
            ).fetchall()
        ]
        for branch_id in _branch_ids(
            title=title,
            summary=str(row["abstract_or_summary"] or ""),
            chunks=chunk_texts,
        ):
            concept_id = f"entity_concept_agent_systems_{branch_id}"
            concept_name = branch_id.replace("_", " ").title()
            upsert_entity(
                conn,
                entity_id=concept_id,
                entity_type="concept",
                display_name=concept_name,
                canonical_url=None,
                status="verified",
                priority="p0",
                trust_score=9,
                raw={"ontology": "agent_systems", "branch_id": branch_id},
            )
            concept_ids.add(concept_id)
            edge_ids.add(
                upsert_entity_edge(
                    conn,
                    from_entity_id=work_entity_id,
                    to_entity_id=concept_id,
                    edge_type="addresses",
                    confidence=0.86,
                    evidence_url=source_url,
                    evidence_event_id=grounding["normalized_event_id"] or None,
                    raw={**evidence_raw, "ontology_branch_id": branch_id},
                )
            )
        work_ids[document_id] = work_entity_id
        trusted.append(document_id)

    identity = _latest_person_identity(conn, lens_id=lens_id)
    source_person_id = next(
        (str(row["source_person_id"]) for row in rows if row["source_person_id"]),
        "",
    )
    affiliations = (
        identity.get("verified_affiliations")
        if isinstance(identity.get("verified_affiliations"), list)
        else []
    )
    if trusted and source_person_id:
        for affiliation in affiliations:
            if not isinstance(affiliation, dict):
                continue
            name = str(affiliation.get("name") or "").strip()
            source_url = str(affiliation.get("source_url") or "").strip()
            if not name or not source_url:
                continue
            organization_id = str(
                affiliation.get("entity_id") or f"organization_{_digest(name)}"
            )
            upsert_entity(
                conn,
                entity_id=organization_id,
                entity_type="organization",
                display_name=name,
                canonical_url=affiliation.get("website_url"),
                status="verified",
                priority="p0",
                trust_score=9,
                raw={"verified_affiliation": affiliation},
            )
            relation = str(affiliation.get("relation") or "affiliated_with")
            edge_ids.add(
                upsert_entity_edge(
                    conn,
                    from_entity_id=source_person_id,
                    to_entity_id=organization_id,
                    edge_type=relation,
                    confidence=float(affiliation.get("confidence") or 0.9),
                    evidence_url=source_url,
                    raw={
                        "source": "verified_person_identity",
                        "evidence_url": source_url,
                        "lens_id": lens_id,
                    },
                )
            )

    conn.commit()
    artifact_path = Path(artifact_dir) / "expert-corpus-graph.json"
    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    result = {
        "schemaVersion": 1,
        "status": "pass" if trusted and work_ids else "blocked",
        "lensId": lens_id,
        "trustedDocumentCount": len(trusted),
        "quarantinedDocumentCount": len(quarantined),
        "skippedDocumentCount": len(skipped),
        "workEntityCount": len(work_ids),
        "coauthorEntityCount": len(coauthor_ids),
        "conceptEntityCount": len(concept_ids),
        "edgeCount": len(edge_ids),
        "trustedDocumentIds": trusted,
        "quarantinedDocuments": quarantined,
        "skippedDocuments": skipped,
        "workEntityIdsByDocument": work_ids,
        "artifactPath": str(artifact_path),
        "createdAt": utc_now(),
    }
    write_json(artifact_path, result)
    return result
