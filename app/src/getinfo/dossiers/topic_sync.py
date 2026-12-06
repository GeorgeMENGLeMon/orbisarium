from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from dataclasses import replace
from typing import Any

from getinfo.dossiers.models import (
    DossierForecast,
    DossierHypothesis,
    DossierQuestion,
)
from getinfo.dossiers.service import DossierService
from getinfo.dossiers.repository import DossierSnapshotConflict
from getinfo.dossiers.sqlite_repository import SQLiteDossierRepository
from getinfo.utils import utc_now


def _loads(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if not isinstance(value, str) or not value.strip():
        return {}
    try:
        payload = json.loads(value)
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _slug(title: str, topic_id: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    suffix = hashlib.sha256(topic_id.encode("utf-8")).hexdigest()[:8]
    return f"{normalized or 'research-topic'}-{suffix}"


def _topic_publications(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT DISTINCT p.*
        FROM publications p
        LEFT JOIN topic_evidence te
          ON te.topic_id=?
         AND (
              te.ref_id=p.id
              OR te.evidence_url=p.canonical_url
              OR te.evidence_url=p.pdf_url
         )
        WHERE te.id IS NOT NULL OR p.raw_json LIKE ?
        ORDER BY p.published_at DESC, p.id ASC
        """,
        (topic_id, f'%"{topic_id}"%'),
    ).fetchall()
    return [dict(row) for row in rows]


def _publication_chunks(
    conn: sqlite3.Connection,
    publication: dict[str, Any],
) -> list[dict[str, Any]]:
    publication_id = str(publication.get("id") or "")
    urls = [
        str(value)
        for value in (publication.get("canonical_url"), publication.get("pdf_url"))
        if value
    ]
    clauses = ["sd.raw_json LIKE ?"]
    params: list[Any] = [f'%"publication_id": "{publication_id}"%']
    if urls:
        clauses.append("sd.source_url IN (" + ",".join("?" for _ in urls) + ")")
        params.extend(urls)
    rows = conn.execute(
        f"""
        SELECT sd.id AS document_id, sd.source_url, sd.privacy_scope,
               dc.id AS chunk_id, dc.chunk_index
        FROM source_documents sd
        JOIN document_chunks dc ON dc.document_id=sd.id
        WHERE {' OR '.join(clauses)}
        ORDER BY sd.id ASC, dc.chunk_index ASC
        """,
        tuple(params),
    ).fetchall()
    return [dict(row) for row in rows]


def _topic_document_chunks(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    paper_ref_ids: set[str],
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT te.id AS topic_evidence_id, te.ref_id, te.evidence_type,
               te.strength, te.layer, te.privacy_level,
               sd.id AS document_id, dc.id AS chunk_id
        FROM topic_evidence te
        JOIN source_documents sd
          ON sd.normalized_event_id=te.ref_id OR sd.source_url=te.evidence_url
        JOIN document_chunks dc ON dc.document_id=sd.id
        WHERE te.topic_id=?
        ORDER BY te.id ASC, sd.id ASC, dc.chunk_index ASC
        """,
        (topic_id,),
    ).fetchall()
    return [
        dict(row)
        for row in rows
        if str(row["ref_id"] or "") not in paper_ref_ids
        and str(row["evidence_type"] or "") != "paper"
    ]


def _topic_branch_coverage(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    dossier_id: str,
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT id, raw_json
        FROM topic_evidence
        WHERE topic_id=? AND evidence_type='agent_systems_branch_document'
        ORDER BY id
        """,
        (topic_id,),
    ).fetchall()
    coverage: dict[str, dict[str, set[str]]] = {}
    for row in rows:
        raw = _loads(row["raw_json"])
        document_id = _text(raw.get("document_id"))
        branch_ids = _text_list(raw.get("branch_ids"))
        chunk_ids = _text_list(raw.get("selected_chunk_ids"))
        if not document_id or not branch_ids or not chunk_ids:
            raise ValueError(
                f"Agent Systems topic evidence is incomplete: {str(row['id'])}"
            )
        for chunk_id in chunk_ids:
            chunk = conn.execute(
                "SELECT document_id FROM document_chunks WHERE id=?",
                (chunk_id,),
            ).fetchone()
            if chunk is None or str(chunk["document_id"]) != document_id:
                raise ValueError(
                    f"Agent Systems branch chunk is not bound to its document: {chunk_id}"
                )
            evidence_ids = [
                str(item["evidence_id"])
                for item in conn.execute(
                    """
                    SELECT evidence_id
                    FROM dossier_evidence
                    WHERE dossier_id=? AND source_document_id=? AND document_chunk_id=?
                    ORDER BY evidence_id
                    """,
                    (dossier_id, document_id, chunk_id),
                ).fetchall()
            ]
            if not evidence_ids:
                raise ValueError(
                    f"Agent Systems branch chunk has no frozen dossier evidence: {chunk_id}"
                )
            for branch_id in branch_ids:
                record = coverage.setdefault(
                    branch_id,
                    {"document_ids": set(), "chunk_ids": set(), "evidence_ids": set()},
                )
                record["document_ids"].add(document_id)
                record["chunk_ids"].add(chunk_id)
                record["evidence_ids"].update(evidence_ids)
    return [
        {
            "branch_id": branch_id,
            "status": "covered",
            "document_ids": sorted(record["document_ids"]),
            "chunk_ids": sorted(record["chunk_ids"]),
            "evidence_ids": sorted(record["evidence_ids"]),
        }
        for branch_id, record in sorted(coverage.items())
    ]


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _stable_id(prefix: str, *parts: str) -> str:
    digest = hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()[:32]
    return f"{prefix}_{digest}"


def _text(value: Any) -> str:
    return str(value or "").strip()


def _text_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [_text(item) for item in value if _text(item)]
    if isinstance(value, tuple):
        return [_text(item) for item in value if _text(item)]
    text = _text(value)
    return [text] if text else []


def _confidence(value: Any, *, default: float = 0.5) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        parsed = default
    return max(0.0, min(1.0, parsed))


def _analysis_evidence_ids(
    item: dict[str, Any],
    dossier_evidence: list[Any],
) -> tuple[str, ...]:
    known_ids = {str(item.evidence_id) for item in dossier_evidence}
    requested = {
        value
        for key in ("evidence_ids", "source_evidence_ids")
        for value in _text_list(item.get(key))
        if value in known_ids
    }
    by_document_chunk = {
        (
            str(item.source_document_id or ""),
            str(item.document_chunk_id or ""),
        ): str(item.evidence_id)
        for item in dossier_evidence
    }
    source_context = item.get("source_document_context")
    chunks = source_context.get("chunks") if isinstance(source_context, dict) else []
    for chunk in chunks if isinstance(chunks, list) else []:
        if not isinstance(chunk, dict):
            continue
        key = (
            _text(chunk.get("document_id")),
            _text(chunk.get("chunk_id")),
        )
        evidence_id = by_document_chunk.get(key)
        if evidence_id:
            requested.add(evidence_id)
    return tuple(sorted(requested))


def _question_parent_key(item: dict[str, Any], *, index: int, known_keys: set[str]) -> str:
    explicit = _text(item.get("parent_id") or item.get("parent_question_id"))
    if explicit in known_keys:
        return explicit
    if index == 0:
        return ""
    key = _text(item.get("id")).lower()
    if key in {"mechanism", "implementation_path"} and "background_primer" in known_keys:
        return "background_primer"
    if key == "experiment_results" and "implementation_path" in known_keys:
        return "implementation_path"
    return sorted(known_keys)[0] if known_keys else ""


def _project_analysis_to_dossier(
    conn: sqlite3.Connection,
    *,
    repository: SQLiteDossierRepository,
    dossier_id: str,
    topic_id: str,
    run_id: str,
) -> dict[str, int]:
    rows = conn.execute(
        """
        SELECT id, artifact_json, quality_json
        FROM analysis_artifacts
        WHERE run_id=? AND topic_id=?
          AND status IN ('accepted', 'completed', 'completed_validated', 'pass')
        ORDER BY updated_at ASC, id ASC
        """,
        (run_id, topic_id),
    ).fetchall()
    existing_questions = {item.id: item for item in repository.list_questions(dossier_id)}
    existing_hypotheses = {item.id: item for item in repository.list_hypotheses(dossier_id)}
    existing_forecasts = {item.id: item for item in repository.list_forecasts(dossier_id)}
    dossier_evidence = repository.list_evidence(dossier_id)
    projected_questions = 0
    projected_hypotheses = 0
    projected_forecasts = 0

    for row in rows:
        quality = _loads(row["quality_json"])
        if _text(quality.get("status")).lower() not in {
            "pass",
            "passed",
            "accepted",
            "completed",
            "completed_validated",
        }:
            continue
        if _text_list(quality.get("blockers")):
            continue
        artifact_id = str(row["id"])
        artifact = _loads(row["artifact_json"])
        now = utc_now()

        question_items = [
            item
            for item in artifact.get("question_tree", [])
            if isinstance(item, dict) and _text(item.get("question"))
        ]
        question_ids = {
            _text(item.get("id")) or f"question_{index}": _stable_id(
                "dossier_question",
                dossier_id,
                artifact_id,
                _text(item.get("id")) or str(index),
                _text(item.get("question")),
            )
            for index, item in enumerate(question_items)
        }
        inserted_by_key: dict[str, DossierQuestion] = {
            key: existing_questions[value]
            for key, value in question_ids.items()
            if value in existing_questions
        }
        pending = list(enumerate(question_items))
        while pending:
            progressed = False
            next_pending: list[tuple[int, dict[str, Any]]] = []
            known_keys = set(question_ids)
            for index, item in pending:
                key = _text(item.get("id")) or f"question_{index}"
                question_id = question_ids[key]
                if key in inserted_by_key:
                    continue
                evidence_ids = _analysis_evidence_ids(item, dossier_evidence)
                if not evidence_ids:
                    continue
                parent_key = _question_parent_key(
                    item,
                    index=index,
                    known_keys=set(inserted_by_key),
                )
                explicit_parent = _text(
                    item.get("parent_id") or item.get("parent_question_id")
                )
                if explicit_parent and explicit_parent in known_keys and explicit_parent not in inserted_by_key:
                    next_pending.append((index, item))
                    continue
                parent = inserted_by_key.get(parent_key)
                question = DossierQuestion(
                    id=question_id,
                    dossier_id=dossier_id,
                    parent_question_id=parent.id if parent else None,
                    question_text=_text(item.get("question")),
                    status="answered" if _text(item.get("answer_seed")) else "open",
                    priority=_text(item.get("priority")) or "p0",
                    depth=(parent.depth + 1) if parent else 0,
                    answer_summary=_text(item.get("answer_seed")) or None,
                    evidence_ids=evidence_ids,
                    version=1,
                    created_at=now,
                    updated_at=now,
                    raw={
                        "source_analysis_artifact_id": artifact_id,
                        "source_question_key": key,
                        "projection": "quality_passed_analysis",
                    },
                )
                stored = repository.add_question(question)
                existing_questions[stored.id] = stored
                inserted_by_key[key] = stored
                projected_questions += 1
                progressed = True
            if not next_pending or not progressed:
                pending = next_pending
                break
            pending = next_pending

        deepest_question = max(
            inserted_by_key.values(),
            key=lambda item: (item.depth, item.id),
            default=None,
        )
        hypothesis_items: list[dict[str, Any]] = []
        for key in ("invention_hypotheses", "hypotheses"):
            for item in artifact.get(key, []):
                if isinstance(item, dict) and item not in hypothesis_items:
                    hypothesis_items.append(item)
        projected_hypothesis_ids: list[str] = []
        for index, item in enumerate(hypothesis_items):
            evidence_ids = _analysis_evidence_ids(item, dossier_evidence)
            if not evidence_ids:
                continue
            statement = _text(
                item.get("statement")
                or item.get("hypothesis")
                or item.get("claim")
                or item.get("title")
            )
            falsification = _text(
                item.get("falsification_criteria") or item.get("falsification")
            )
            if not statement or not falsification:
                continue
            hypothesis_id = _stable_id(
                "dossier_hypothesis",
                dossier_id,
                artifact_id,
                str(index),
                statement,
            )
            if hypothesis_id not in existing_hypotheses:
                confidence = _confidence(item.get("confidence"))
                stored = repository.add_hypothesis(
                    DossierHypothesis(
                        id=hypothesis_id,
                        dossier_id=dossier_id,
                        question_id=deepest_question.id if deepest_question else None,
                        title=_text(item.get("title")) or statement[:160],
                        statement=statement,
                        status="active",
                        confidence=confidence,
                        falsification_criteria=falsification,
                        evidence_ids=evidence_ids,
                        version=1,
                        created_at=now,
                        updated_at=now,
                        raw={
                            "source_analysis_artifact_id": artifact_id,
                            "projection": "quality_passed_analysis",
                        },
                    )
                )
                existing_hypotheses[stored.id] = stored
                projected_hypotheses += 1
            projected_hypothesis_ids.append(hypothesis_id)

        forecast_items = [
            item
            for key in ("forecasts", "forecast_watchpoints")
            for item in artifact.get(key, [])
            if isinstance(item, dict)
        ]
        for index, item in enumerate(forecast_items):
            evidence_ids = _analysis_evidence_ids(item, dossier_evidence)
            if not evidence_ids:
                continue
            forecast_text = _text(
                item.get("forecast_text")
                or item.get("forecast")
                or item.get("text")
                or item.get("claim")
            )
            horizon = _text(item.get("horizon"))
            triggers = _text_list(
                item.get("trigger_conditions") or item.get("triggers")
            )
            disconfirming = _text_list(
                item.get("disconfirming_conditions")
                or item.get("falsifier")
                or item.get("falsification")
            )
            if not forecast_text or not horizon or not triggers or not disconfirming:
                continue
            forecast_id = _stable_id(
                "dossier_forecast",
                dossier_id,
                artifact_id,
                str(index),
                forecast_text,
            )
            if forecast_id in existing_forecasts:
                continue
            linked_hypothesis_id = (
                projected_hypothesis_ids[min(index, len(projected_hypothesis_ids) - 1)]
                if projected_hypothesis_ids
                else None
            )
            confidence = _confidence(item.get("confidence"))
            stored = repository.add_forecast(
                DossierForecast(
                    id=forecast_id,
                    dossier_id=dossier_id,
                    hypothesis_id=linked_hypothesis_id,
                    title=_text(item.get("title")) or forecast_text[:160],
                    forecast_text=forecast_text,
                    horizon=horizon,
                    status="active",
                    confidence=confidence,
                    trigger_conditions=tuple(triggers),
                    disconfirming_conditions=tuple(disconfirming),
                    evidence_ids=evidence_ids,
                    version=1,
                    created_at=now,
                    updated_at=now,
                    raw={
                        "source_analysis_artifact_id": artifact_id,
                        "projection": "quality_passed_analysis",
                    },
                )
            )
            existing_forecasts[stored.id] = stored
            projected_forecasts += 1

    if projected_questions or projected_hypotheses or projected_forecasts:
        repository.append_event(
            dossier_id,
            event_type="dossier.analysis_projected",
            actor_type="pipeline",
            actor_id="topic_dossier_sync_v2",
            payload={
                "run_id": run_id,
                "topic_id": topic_id,
                "question_count": projected_questions,
                "hypothesis_count": projected_hypotheses,
                "forecast_count": projected_forecasts,
            },
        )
    return {
        "question_count": projected_questions,
        "hypothesis_count": projected_hypotheses,
        "forecast_count": projected_forecasts,
    }


def _derive_lineage_evidence(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    topic_id: str,
    dossier_id: str,
    snapshot_id: str,
    snapshot_sha256: str,
    publication_evidence: dict[str, list[str]],
) -> int:
    rows = conn.execute(
        """
        SELECT id, artifact_json FROM analysis_artifacts
        WHERE run_id=? AND topic_id=?
          AND status IN ('accepted', 'completed', 'completed_validated', 'pass')
        ORDER BY created_at ASC, id ASC
        """,
        (run_id, topic_id),
    ).fetchall()
    changed_nodes = 0
    for row in rows:
        source_artifact_json = str(row["artifact_json"] or "{}")
        artifact = _loads(source_artifact_json)
        lineage = artifact.get("paper_lineage")
        if not isinstance(lineage, dict):
            continue
        changed = False
        all_ids: set[str] = set(
            str(item)
            for item in artifact.get("source_evidence_ids") or []
            if str(item).strip()
        )
        for node in lineage.get("nodes") or []:
            if not isinstance(node, dict):
                continue
            publication_id = str(node.get("publication_id") or "")
            evidence_ids = publication_evidence.get(publication_id, [])
            if not evidence_ids or node.get("evidence_ids") == evidence_ids:
                all_ids.update(evidence_ids)
                continue
            node["evidence_ids"] = list(evidence_ids)
            all_ids.update(evidence_ids)
            changed_nodes += 1
            changed = True
        if changed:
            artifact["source_evidence_ids"] = sorted(all_ids)
            base_artifact_sha256 = hashlib.sha256(
                source_artifact_json.encode("utf-8")
            ).hexdigest()
            derived_artifact_json = _canonical_json(artifact)
            derived_artifact_sha256 = hashlib.sha256(
                derived_artifact_json.encode("utf-8")
            ).hexdigest()
            derivation_id = "analysis_derivation_" + hashlib.sha256(
                (
                    f"{row['id']}\0{dossier_id}\0{snapshot_sha256}\0"
                    f"dossier_evidence_reconciliation\0{derived_artifact_sha256}"
                ).encode("utf-8")
            ).hexdigest()[:32]
            receipt = {
                "schemaVersion": 1,
                "producer": "getinfo.topic_dossier_sync.v2",
                "derivation_type": "dossier_evidence_reconciliation",
                "source_artifact_id": str(row["id"]),
                "run_id": run_id,
                "topic_id": topic_id,
                "dossier_id": dossier_id,
                "snapshot_id": snapshot_id,
                "snapshot_sha256": snapshot_sha256,
                "base_artifact_sha256": base_artifact_sha256,
                "derived_artifact_sha256": derived_artifact_sha256,
                "reconciled_evidence_ids": sorted(all_ids),
            }
            conn.execute(
                """
                INSERT INTO analysis_artifact_derivations
                  (id, source_artifact_id, run_id, topic_id, dossier_id,
                   dossier_snapshot_id, dossier_snapshot_sha256, derivation_type,
                   base_artifact_sha256, derived_artifact_sha256, artifact_json,
                   receipt_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'dossier_evidence_reconciliation',
                        ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO NOTHING
                """,
                (
                    derivation_id,
                    str(row["id"]),
                    run_id,
                    topic_id,
                    dossier_id,
                    snapshot_id,
                    snapshot_sha256,
                    base_artifact_sha256,
                    derived_artifact_sha256,
                    derived_artifact_json,
                    _canonical_json(receipt),
                    utc_now(),
                ),
            )
    return changed_nodes


def sync_topic_to_dossier(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    run_id: str,
    golden_case_id: str | None = None,
) -> dict[str, Any]:
    """Materialize one live topic as a frozen, evidence-addressable dossier."""

    conn.row_factory = sqlite3.Row
    topic_row = conn.execute(
        "SELECT * FROM research_topics WHERE id=?",
        (topic_id,),
    ).fetchone()
    if topic_row is None:
        raise KeyError(f"research topic not found: {topic_id}")
    topic = dict(topic_row)
    requested_case_id = str(golden_case_id or "").strip()
    publications = _topic_publications(conn, topic_id=topic_id)
    publication_chunks = {
        str(publication["id"]): _publication_chunks(conn, publication)
        for publication in publications
    }
    topic_chunks = _topic_document_chunks(
        conn,
        topic_id=topic_id,
        paper_ref_ids={str(item["id"]) for item in publications},
    )
    evidence_chunk_count = sum(len(chunks) for chunks in publication_chunks.values()) + len(
        topic_chunks
    )
    if requested_case_id and evidence_chunk_count == 0:
        raise ValueError(
            f"golden dossier {requested_case_id} requires source document chunks "
            f"for topic {topic_id}"
        )
    repository = SQLiteDossierRepository(conn)
    service = DossierService(
        repository,
        actor_type="pipeline",
        actor_id="topic_dossier_sync_v1",
    )
    existing_row = conn.execute(
        """
        SELECT id FROM research_dossiers
        WHERE primary_topic_id=?
        ORDER BY updated_at DESC, id ASC
        LIMIT 1
        """,
        (topic_id,),
    ).fetchone()
    if existing_row is None:
        raw = _loads(topic.get("raw_json"))
        dossier_raw = {"source_topic_id": topic_id, "sync_run_id": run_id}
        if golden_case_id:
            dossier_raw["golden_case_id"] = str(golden_case_id)
        dossier = service.create(
            slug=_slug(str(topic["title"]), topic_id),
            title=str(topic["title"]),
            thesis=str(
                raw.get("thesis")
                or raw.get("summary")
                or f"Investigate the mechanisms, lineage, and executable opportunities in {topic['title']}."
            ),
            priority=str(topic.get("priority") or "p1"),
            privacy_scope="private",
            primary_topic_id=topic_id,
            maturity="live_topic_sync",
            raw=dossier_raw,
        )
    else:
        dossier = repository.get(str(existing_row["id"]))

    if requested_case_id:
        bound_case_id = str(dossier.raw.get("golden_case_id") or "").strip()
        if bound_case_id and bound_case_id != requested_case_id:
            raise ValueError(
                f"dossier {dossier.id} is already bound to golden case {bound_case_id}"
            )
        if bound_case_id != requested_case_id:
            now = utc_now()
            dossier = repository.update(
                replace(
                    dossier,
                    raw={**dossier.raw, "golden_case_id": requested_case_id},
                    version=dossier.version + 1,
                    updated_at=now,
                ),
                expected_version=dossier.version,
            )
            repository.append_event(
                dossier.id,
                event_type="dossier.golden_case_bound",
                actor_type="pipeline",
                actor_id="topic_dossier_sync_v1",
                payload={"golden_case_id": requested_case_id, "run_id": run_id},
            )

    publication_evidence: dict[str, list[str]] = {}
    evidence_batch: list[dict[str, Any]] = []
    attached_publications = 0
    for publication in publications:
        publication_id = str(publication["id"])
        for chunk in publication_chunks[publication_id]:
            evidence_id = f"publication:{publication_id}:chunk:{chunk['chunk_id']}"
            evidence_batch.append(
                {
                    "evidence_id": evidence_id,
                    "evidence_type": "paper_chunk",
                    "ref_type": "publication",
                    "ref_id": publication_id,
                    "relation_type": "paper_lineage_node",
                    "claim_type": "fact",
                    "confidence": 1.0,
                    "privacy_scope": str(chunk.get("privacy_scope") or "public"),
                    "source_document_id": str(chunk["document_id"]),
                    "document_chunk_id": str(chunk["chunk_id"]),
                    "raw": {
                        "source_topic_id": topic_id,
                        "sync_run_id": run_id,
                        "source_url": chunk.get("source_url"),
                    },
                }
            )
            publication_evidence.setdefault(publication_id, []).append(evidence_id)
            attached_publications += 1
    publication_evidence = {
        key: sorted(set(values)) for key, values in publication_evidence.items()
    }

    attached_topic_chunks = 0
    for chunk in topic_chunks:
        evidence_batch.append(
            {
                "evidence_id": (
                    f"topic:{chunk['topic_evidence_id']}:chunk:{chunk['chunk_id']}"
                ),
                "evidence_type": str(chunk.get("evidence_type") or "source_document"),
                "ref_type": "topic_evidence",
                "ref_id": str(chunk["topic_evidence_id"]),
                "relation_type": "topic_source_chunk",
                "claim_type": str(chunk.get("layer") or "fact"),
                "confidence": max(
                    0.0,
                    min(1.0, float(chunk.get("strength") or 0) / 100.0),
                ),
                "privacy_scope": str(chunk.get("privacy_level") or "public"),
                "source_document_id": str(chunk["document_id"]),
                "document_chunk_id": str(chunk["chunk_id"]),
                "raw": {"source_topic_id": topic_id, "sync_run_id": run_id},
            }
        )
        attached_topic_chunks += 1

    new_evidence_count = service.attach_evidence_batch(dossier.id, evidence_batch)
    projection = _project_analysis_to_dossier(
        conn,
        repository=repository,
        dossier_id=dossier.id,
        topic_id=topic_id,
        run_id=run_id,
    )
    branch_coverage = _topic_branch_coverage(
        conn,
        topic_id=topic_id,
        dossier_id=dossier.id,
    )
    snapshot_extensions = (
        {"branch_coverage": branch_coverage} if branch_coverage else None
    )

    snapshot_rebased = False
    try:
        snapshot = service.snapshot(dossier.id, extensions=snapshot_extensions)
    except DossierSnapshotConflict:
        latest_snapshot = repository.latest_snapshot(dossier.id)
        current_dossier = repository.get(dossier.id)
        if (
            latest_snapshot is None
            or latest_snapshot.dossier_version != current_dossier.version
        ):
            raise
        next_version = current_dossier.version + 1
        repository.append_event(
            dossier.id,
            event_type="dossier.snapshot_rebased",
            actor_type="pipeline",
            actor_id="topic_dossier_sync_v1",
            payload={
                "run_id": run_id,
                "topic_id": topic_id,
                "previous_snapshot_id": latest_snapshot.id,
                "previous_snapshot_sha256": latest_snapshot.content_sha256,
                "previous_version": current_dossier.version,
                "next_version": next_version,
                "reason": "event_or_child_state_changed_after_immutable_snapshot",
            },
        )
        now = utc_now()
        dossier = repository.update(
            replace(
                current_dossier,
                version=next_version,
                updated_at=now,
                raw={
                    **current_dossier.raw,
                    "last_snapshot_rebase": {
                        "run_id": run_id,
                        "topic_id": topic_id,
                        "previous_snapshot_id": latest_snapshot.id,
                        "previous_version": current_dossier.version,
                        "rebased_at": now,
                    },
                },
            ),
            expected_version=current_dossier.version,
        )
        snapshot = service.snapshot(dossier.id, extensions=snapshot_extensions)
        snapshot_rebased = True
    changed_nodes = _derive_lineage_evidence(
        conn,
        run_id=run_id,
        topic_id=topic_id,
        dossier_id=dossier.id,
        snapshot_id=snapshot.id,
        snapshot_sha256=snapshot.content_sha256,
        publication_evidence=publication_evidence,
    )
    conn.commit()
    return {
        "status": "pass",
        "run_id": run_id,
        "topic_id": topic_id,
        "dossier_id": dossier.id,
        "publication_count": len(publications),
        "publication_evidence_count": attached_publications,
        "topic_document_evidence_count": attached_topic_chunks,
        "new_evidence_count": new_evidence_count,
        "projected_question_count": projection["question_count"],
        "projected_hypothesis_count": projection["hypothesis_count"],
        "projected_forecast_count": projection["forecast_count"],
        "branch_coverage_count": len(branch_coverage),
        "lineage_nodes_updated": changed_nodes,
        "snapshot_id": snapshot.id,
        "snapshot_sha256": snapshot.content_sha256,
        "snapshot_rebased": snapshot_rebased,
    }
