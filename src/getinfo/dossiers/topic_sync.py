from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import UTC, datetime
from dataclasses import replace
from typing import Any

from getinfo.dossiers.models import (
    DossierAction,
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
        SELECT p.*,
               (
                 SELECT te.source_id
                 FROM topic_evidence te
                 WHERE te.topic_id=?
                   AND (
                        te.ref_id=p.id
                        OR te.evidence_url=p.canonical_url
                        OR te.evidence_url=p.pdf_url
                   )
                 ORDER BY te.strength DESC, te.observed_at DESC, te.id ASC
                 LIMIT 1
               ) AS topic_source_id,
               (
                 SELECT te.observed_at
                 FROM topic_evidence te
                 WHERE te.topic_id=?
                   AND (
                        te.ref_id=p.id
                        OR te.evidence_url=p.canonical_url
                        OR te.evidence_url=p.pdf_url
                   )
                 ORDER BY te.strength DESC, te.observed_at DESC, te.id ASC
                 LIMIT 1
               ) AS topic_observed_at
        FROM publications p
        WHERE EXISTS (
          SELECT 1
          FROM topic_evidence te
          WHERE te.topic_id=?
            AND (
                 te.ref_id=p.id
                 OR te.evidence_url=p.canonical_url
                 OR te.evidence_url=p.pdf_url
            )
        ) OR p.raw_json LIKE ?
        ORDER BY p.published_at DESC, p.id ASC
        """,
        (topic_id, topic_id, topic_id, f'%"{topic_id}"%'),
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
        SELECT sd.id AS document_id, sd.source_url, sd.source_type,
               sd.privacy_scope, sd.raw_json AS document_raw_json,
               sd.created_at AS document_created_at,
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
               te.source_id, te.strength, te.layer, te.privacy_level,
               te.observed_at, sd.id AS document_id, sd.source_url,
               sd.source_type, sd.raw_json AS document_raw_json,
               sd.created_at AS document_created_at,
               dc.id AS chunk_id
        FROM topic_evidence te
        JOIN source_documents sd
          ON sd.normalized_event_id=te.ref_id
          OR (te.evidence_url IS NOT NULL AND sd.source_url=te.evidence_url)
        JOIN document_chunks dc ON dc.document_id=sd.id
        WHERE te.topic_id=?
          AND te.evidence_type!='source_candidate'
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


def _normalized_observed_at(*values: Any) -> str:
    for value in values:
        text = _text(value)
        if not text:
            continue
        candidate = text.replace("Z", "+00:00")
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", candidate):
            candidate = f"{candidate}T00:00:00+00:00"
        try:
            parsed = datetime.fromisoformat(candidate)
        except ValueError:
            continue
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return ""


def _source_metadata(
    *,
    source_id: Any = None,
    source_url: Any = None,
    source_type: Any = None,
    observed_at: Any = None,
    published_at: Any = None,
    document_raw_json: Any = None,
    document_created_at: Any = None,
) -> dict[str, str]:
    document_raw = _loads(document_raw_json)
    normalized_time = _normalized_observed_at(
        published_at,
        observed_at,
        document_raw.get("published_at"),
        document_raw.get("observed_at"),
        document_raw.get("captured_at"),
        document_created_at,
    )
    metadata = {
        "source_id": _text(
            source_id
            or document_raw.get("source_id")
            or document_raw.get("canonical_source_id")
        ),
        "source_url": _text(source_url),
        "source_type": _text(source_type),
        "observed_at": normalized_time,
    }
    return {key: value for key, value in metadata.items() if value}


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


def _dict_items(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def dossier_snapshot_quality_blockers(
    snapshot: dict[str, Any],
    *,
    analysis_run_id: str,
    governed_continuation_available: bool = False,
    validated_experiment_available: bool = False,
) -> list[str]:
    """Return semantic blockers for a dossier snapshot.

    Pre-export sync may retain a dossier when it has a persisted governed
    foresight continuation. Reader export keeps the default strict action gate.
    """

    blockers: list[str] = []
    dossier = snapshot.get("dossier")
    dossier = dossier if isinstance(dossier, dict) else {}
    dossier_raw = dossier.get("raw")
    dossier_raw = dossier_raw if isinstance(dossier_raw, dict) else {}
    bound_analysis_run_id = _text(dossier_raw.get("source_analysis_run_id"))
    if not analysis_run_id or bound_analysis_run_id != analysis_run_id:
        blockers.append("analysis_run_binding_mismatch")

    evidence = _dict_items(snapshot.get("evidence"))
    traceable_evidence_ids = {
        _text(item.get("evidence_id"))
        for item in evidence
        if _text(item.get("evidence_id"))
        and _text(item.get("source_document_id"))
        and _text(item.get("document_chunk_id"))
        and _text(
            (item.get("raw") if isinstance(item.get("raw"), dict) else {}).get(
                "source_url"
            )
        )
    }
    if not traceable_evidence_ids:
        blockers.append("missing_traceable_source_evidence")

    questions = _dict_items(snapshot.get("questions"))
    if not any(
        _text(item.get("question_text") or item.get("question"))
        and traceable_evidence_ids.intersection(_text_list(item.get("evidence_ids")))
        for item in questions
    ):
        blockers.append("missing_evidence_bound_research_question")

    hypotheses = _dict_items(snapshot.get("hypotheses"))
    if not any(
        _text(
            item.get("statement")
            or item.get("claim")
            or item.get("hypothesis")
        )
        and _text(
            item.get("falsification_criteria") or item.get("falsification")
        )
        and traceable_evidence_ids.intersection(_text_list(item.get("evidence_ids")))
        for item in hypotheses
    ):
        blockers.append("missing_evidence_bound_falsifiable_hypothesis")

    experiment_or_closed_action = False
    for action in _dict_items(snapshot.get("actions")):
        action_raw = action.get("raw")
        action_raw = action_raw if isinstance(action_raw, dict) else {}
        if (
            _text(action.get("objective"))
            and _text_list(action.get("success_criteria"))
            and _text(action_raw.get("source_analysis_run_id")) == analysis_run_id
        ):
            is_experiment = (
                _text(action.get("action_type")) == "experiment"
                or _text(action.get("target_ref_type")) == "experiment_blueprint"
            )
            if is_experiment and all(
                _text(action_raw.get(key))
                for key in (
                    "dataset",
                    "code_plan",
                    "evaluation_metric",
                    "falsification_criteria",
                )
            ):
                experiment_or_closed_action = True
                break
            if (
                _text(action.get("status"))
                in {"completed", "completed_validated", "delegated", "passed"}
                and isinstance(action_raw.get("outcome"), dict)
                and action_raw["outcome"]
            ):
                experiment_or_closed_action = True
                break
    if not (
        experiment_or_closed_action
        or governed_continuation_available
        or validated_experiment_available
    ):
        blockers.append("missing_falsifiable_experiment_or_closed_research_action")
    return blockers


def _quality_passes(value: Any) -> bool:
    quality = _loads(value)
    return (
        _text(quality.get("status")).lower()
        in {"pass", "passed", "accepted", "completed", "completed_validated"}
        and not _text_list(quality.get("blockers"))
    )


def _resolve_analysis_run_id(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    topic_id: str,
    requested_analysis_run_id: str | None,
) -> str:
    params: list[Any] = [run_id, topic_id]
    requested_filter = ""
    if requested_analysis_run_id:
        requested_filter = " AND aa.analysis_run_id=?"
        params.append(requested_analysis_run_id)
    rows = conn.execute(
        f"""
        SELECT aa.analysis_run_id, aa.status AS artifact_status, aa.quality_json,
               aa.updated_at, ar.status AS analysis_status
        FROM analysis_artifacts aa
        JOIN analysis_runs ar ON ar.id=aa.analysis_run_id AND ar.run_id=aa.run_id
        WHERE aa.run_id=? AND aa.topic_id=?
          {requested_filter}
        ORDER BY aa.updated_at DESC, aa.id ASC
        """,
        tuple(params),
    ).fetchall()
    for row in rows:
        if (
            _text(row["artifact_status"]).lower()
            in {"accepted", "completed", "completed_validated", "pass"}
            and _text(row["analysis_status"]).lower()
            in {"accepted", "completed", "completed_validated", "pass", "passed"}
            and _quality_passes(row["quality_json"])
        ):
            return _text(row["analysis_run_id"])
    suffix = f" ({requested_analysis_run_id})" if requested_analysis_run_id else ""
    raise ValueError(
        f"current quality-passed analysis run is required for topic {topic_id}{suffix}"
    )


def _analysis_evidence_ids(
    item: dict[str, Any],
    dossier_evidence: list[Any],
) -> tuple[str, ...]:
    known_ids = {str(item.evidence_id) for item in dossier_evidence}
    requested_aliases = {
        value
        for key in ("evidence_ids", "source_evidence_ids")
        for value in _text_list(item.get(key))
    }
    aliases: dict[str, set[str]] = {}
    for evidence in dossier_evidence:
        evidence_id = str(evidence.evidence_id)
        raw = getattr(evidence, "raw", {})
        raw = raw if isinstance(raw, dict) else {}
        values = {
            evidence_id,
            _text(getattr(evidence, "ref_id", "")),
            _text(getattr(evidence, "source_document_id", "")),
            _text(getattr(evidence, "document_chunk_id", "")),
            *(
                _text(raw.get(key))
                for key in (
                    "normalized_event_id",
                    "source_event_id",
                    "raw_event_id",
                    "publication_id",
                    "topic_evidence_id",
                )
            ),
        }
        for value in values:
            if value:
                aliases.setdefault(value, set()).add(evidence_id)
    requested = {
        evidence_id
        for alias in requested_aliases
        for evidence_id in aliases.get(alias, set())
        if evidence_id in known_ids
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
    analysis_run_id: str | None = None,
) -> dict[str, int]:
    analysis_filter = ""
    params: list[Any] = [run_id, topic_id]
    if analysis_run_id:
        analysis_filter = " AND analysis_run_id=?"
        params.append(analysis_run_id)
    rows = conn.execute(
        f"""
        SELECT id, artifact_json, quality_json
        FROM analysis_artifacts
        WHERE run_id=? AND topic_id=?
          {analysis_filter}
          AND status IN ('accepted', 'completed', 'completed_validated', 'pass')
        ORDER BY updated_at ASC, id ASC
        """,
        tuple(params),
    ).fetchall()
    existing_questions = {item.id: item for item in repository.list_questions(dossier_id)}
    existing_hypotheses = {item.id: item for item in repository.list_hypotheses(dossier_id)}
    dossier_evidence = repository.list_evidence(dossier_id)
    projected_questions = 0
    projected_hypotheses = 0
    projected_forecasts = 0
    projected_forecast_candidates = 0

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
            candidate_payload = {
                "schema": "foresight.forecast_candidate.v1",
                "dossier_id": dossier_id,
                "topic_id": topic_id,
                "source_analysis_artifact_id": artifact_id,
                "hypothesis_id": (
                    projected_hypothesis_ids[
                        min(index, len(projected_hypothesis_ids) - 1)
                    ]
                    if projected_hypothesis_ids
                    else None
                ),
                "title": _text(item.get("title")) or forecast_text[:160],
                "statement": forecast_text,
                "horizon": horizon,
                "probability": _confidence(item.get("confidence")),
                "confirmation_triggers": triggers,
                "falsifiers": disconfirming,
                "claim_local_evidence_ids": list(evidence_ids),
                "promotion_path": "governed_foresight_orchestrator",
            }
            candidate_sha256 = hashlib.sha256(
                _canonical_json(candidate_payload).encode("utf-8")
            ).hexdigest()
            candidate_id = _stable_id(
                "foresight_forecast_candidate",
                dossier_id,
                artifact_id,
                str(index),
                candidate_sha256,
            )
            candidate_evidence = {
                **candidate_payload,
                "candidate_sha256": candidate_sha256,
            }
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO candidate_items
                  (id, candidate_type, ref_type, ref_id, fingerprint, status,
                   priority, evidence_json, evidence_count, first_seen_at,
                   last_seen_at)
                VALUES (?, 'foresight_forecast', 'analysis_artifact', ?, ?,
                        'candidate', 'p1', ?, 1, ?, ?)
                """,
                (
                    candidate_id,
                    artifact_id,
                    f"foresight_forecast:{candidate_sha256}",
                    _canonical_json(candidate_evidence),
                    now,
                    now,
                ),
            )
            projected_forecast_candidates += int(cursor.rowcount > 0)

    if (
        projected_questions
        or projected_hypotheses
        or projected_forecasts
        or projected_forecast_candidates
    ):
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
                "forecast_candidate_count": projected_forecast_candidates,
            },
        )
    return {
        "question_count": projected_questions,
        "hypothesis_count": projected_hypotheses,
        "forecast_count": projected_forecasts,
        "forecast_candidate_count": projected_forecast_candidates,
    }


def _project_executable_actions_to_dossier(
    conn: sqlite3.Connection,
    *,
    repository: SQLiteDossierRepository,
    dossier_id: str,
    topic_id: str,
    run_id: str,
    analysis_run_id: str,
) -> int:
    existing_ids = {item.id for item in repository.list_actions(dossier_id)}
    now = utc_now()
    projected = 0
    blueprint_rows = conn.execute(
        """
        SELECT eb.id, eb.title, eb.status, eb.dataset, eb.code_plan,
               eb.evaluation_metric, eb.falsification_criteria, eb.blueprint_json
        FROM experiment_blueprints eb
        JOIN research_ideas ri ON ri.id=eb.research_idea_id
        WHERE eb.topic_id=? AND ri.run_id=?
        ORDER BY CASE eb.tier WHEN 'smoke_test' THEN 0 WHEN 'reproduction' THEN 1 ELSE 2 END,
                 eb.updated_at DESC, eb.id ASC
        """,
        (topic_id, run_id),
    ).fetchall()
    for row in blueprint_rows:
        required = {
            "dataset": _text(row["dataset"]),
            "code_plan": _text(row["code_plan"]),
            "evaluation_metric": _text(row["evaluation_metric"]),
            "falsification_criteria": _text(row["falsification_criteria"]),
        }
        if not all(required.values()):
            continue
        action_id = _stable_id(
            "dossier_action",
            dossier_id,
            "experiment_blueprint",
            _text(row["id"]),
        )
        if action_id in existing_ids:
            continue
        blueprint = _loads(row["blueprint_json"])
        repository.add_action(
            DossierAction(
                id=action_id,
                dossier_id=dossier_id,
                action_type="experiment",
                status="ready",
                priority="p0",
                objective=_text(row["title"]),
                target_ref_type="experiment_blueprint",
                target_ref_id=_text(row["id"]),
                assigned_agent_id=None,
                privacy_scope="private",
                success_criteria=(
                    f"Measure: {required['evaluation_metric']}",
                    f"Falsify if: {required['falsification_criteria']}",
                ),
                due_at=None,
                version=1,
                created_at=now,
                updated_at=now,
                raw={
                    "source_run_id": run_id,
                    "source_analysis_run_id": analysis_run_id,
                    "source": "current_run_experiment_blueprint",
                    "evidence_ids": _text_list(blueprint.get("evidence_ids")),
                    **required,
                },
            )
        )
        existing_ids.add(action_id)
        projected += 1

    closed_action_rows = conn.execute(
        """
        SELECT rai.id, rai.action_type, rai.status, rai.priority,
               rai.target_ref_type, rai.target_ref_id, rai.action_json
        FROM research_action_items rai
        JOIN research_institute_cycles ric ON ric.id=rai.cycle_id
        WHERE ric.run_id=? AND rai.topic_id=?
          AND rai.status IN ('completed', 'completed_validated', 'delegated', 'passed')
        ORDER BY rai.updated_at DESC, rai.id ASC
        """,
        (run_id, topic_id),
    ).fetchall()
    for row in closed_action_rows:
        payload = _loads(row["action_json"])
        objective = _text(payload.get("objective"))
        success_criteria = tuple(_text_list(payload.get("success_criteria")))
        outcome = payload.get("outcome")
        if not objective or not success_criteria or not isinstance(outcome, dict) or not outcome:
            continue
        action_id = _stable_id(
            "dossier_action",
            dossier_id,
            "research_action",
            _text(row["id"]),
        )
        if action_id in existing_ids:
            continue
        repository.add_action(
            DossierAction(
                id=action_id,
                dossier_id=dossier_id,
                action_type=_text(row["action_type"]) or "research_action",
                status=_text(row["status"]),
                priority=_text(row["priority"]) or "p1",
                objective=objective,
                target_ref_type=_text(row["target_ref_type"]) or None,
                target_ref_id=_text(row["target_ref_id"]) or None,
                assigned_agent_id=_text(payload.get("worker_agent_id")) or None,
                privacy_scope="private",
                success_criteria=success_criteria,
                due_at=None,
                version=1,
                created_at=now,
                updated_at=now,
                raw={
                    **payload,
                    "source_run_id": run_id,
                    "source_analysis_run_id": analysis_run_id,
                    "source_research_action_id": _text(row["id"]),
                },
            )
        )
        existing_ids.add(action_id)
        projected += 1
    return projected


def _derive_lineage_evidence(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    topic_id: str,
    dossier_id: str,
    snapshot_id: str,
    snapshot_sha256: str,
    publication_evidence: dict[str, list[str]],
    analysis_run_id: str | None = None,
) -> int:
    analysis_filter = ""
    params: list[Any] = [run_id, topic_id]
    if analysis_run_id:
        analysis_filter = " AND analysis_run_id=?"
        params.append(analysis_run_id)
    rows = conn.execute(
        f"""
        SELECT id, artifact_json FROM analysis_artifacts
        WHERE run_id=? AND topic_id=?
          {analysis_filter}
          AND status IN ('accepted', 'completed', 'completed_validated', 'pass')
        ORDER BY created_at ASC, id ASC
        """,
        tuple(params),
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
    analysis_run_id: str | None = None,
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
    if requested_case_id:
        conflicting_case = conn.execute(
            """
            SELECT id, json_extract(raw_json, '$.golden_case_id') AS golden_case_id
            FROM research_dossiers
            WHERE primary_topic_id=?
              AND json_extract(raw_json, '$.golden_case_id') IS NOT NULL
              AND json_extract(raw_json, '$.golden_case_id')<>?
            ORDER BY updated_at DESC, id ASC
            LIMIT 1
            """,
            (topic_id, requested_case_id),
        ).fetchone()
        if conflicting_case is not None:
            raise ValueError(
                f"dossier {conflicting_case['id']} is already bound to golden case "
                f"{conflicting_case['golden_case_id']}"
            )
    analysis_run_id = _resolve_analysis_run_id(
        conn,
        run_id=run_id,
        topic_id=topic_id,
        requested_analysis_run_id=analysis_run_id,
    )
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
          AND json_extract(raw_json, '$.source_analysis_run_id')=?
        ORDER BY updated_at DESC, id ASC
        LIMIT 1
        """,
        (topic_id, analysis_run_id),
    ).fetchone()
    if existing_row is None:
        raw = _loads(topic.get("raw_json"))
        dossier_raw = {"source_topic_id": topic_id, "sync_run_id": run_id}
        dossier_raw["source_analysis_run_id"] = analysis_run_id
        if golden_case_id:
            dossier_raw["golden_case_id"] = str(golden_case_id)
        dossier = service.create(
            slug=_slug(
                str(topic["title"]),
                f"{topic_id}:{analysis_run_id}" if analysis_run_id else topic_id,
            ),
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
            source_metadata = _source_metadata(
                source_id=publication.get("topic_source_id"),
                source_url=chunk.get("source_url"),
                source_type=chunk.get("source_type"),
                observed_at=publication.get("topic_observed_at"),
                published_at=publication.get("published_at"),
                document_raw_json=chunk.get("document_raw_json"),
                document_created_at=chunk.get("document_created_at"),
            )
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
                        "publication_id": publication_id,
                        **source_metadata,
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
        source_metadata = _source_metadata(
            source_id=chunk.get("source_id"),
            source_url=chunk.get("source_url"),
            source_type=chunk.get("source_type"),
            observed_at=chunk.get("observed_at"),
            document_raw_json=chunk.get("document_raw_json"),
            document_created_at=chunk.get("document_created_at"),
        )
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
                "raw": {
                    "source_topic_id": topic_id,
                    "sync_run_id": run_id,
                    "topic_evidence_id": str(chunk["topic_evidence_id"]),
                    "normalized_event_id": str(chunk.get("ref_id") or ""),
                    **source_metadata,
                },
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
        analysis_run_id=analysis_run_id,
    )
    projected_action_count = _project_executable_actions_to_dossier(
        conn,
        repository=repository,
        dossier_id=dossier.id,
        topic_id=topic_id,
        run_id=run_id,
        analysis_run_id=analysis_run_id,
    )

    snapshot_rebased = False
    try:
        snapshot = service.snapshot(dossier.id)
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
        snapshot = service.snapshot(dossier.id)
        snapshot_rebased = True
    semantic_blockers = dossier_snapshot_quality_blockers(
        snapshot.snapshot,
        analysis_run_id=analysis_run_id,
        governed_continuation_available=(
            projection["forecast_candidate_count"] > 0
        ),
    )
    if semantic_blockers:
        raise ValueError(
            "dossier_semantic_quality_gate_failed: " + ", ".join(semantic_blockers)
        )
    changed_nodes = _derive_lineage_evidence(
        conn,
        run_id=run_id,
        topic_id=topic_id,
        dossier_id=dossier.id,
        snapshot_id=snapshot.id,
        snapshot_sha256=snapshot.content_sha256,
        publication_evidence=publication_evidence,
        analysis_run_id=analysis_run_id,
    )
    conn.commit()
    return {
        "status": "pass",
        "run_id": run_id,
        "topic_id": topic_id,
        "analysis_run_id": analysis_run_id,
        "dossier_id": dossier.id,
        "publication_count": len(publications),
        "publication_evidence_count": attached_publications,
        "topic_document_evidence_count": attached_topic_chunks,
        "new_evidence_count": new_evidence_count,
        "projected_question_count": projection["question_count"],
        "projected_hypothesis_count": projection["hypothesis_count"],
        "projected_forecast_count": projection["forecast_count"],
        "projected_forecast_candidate_count": projection[
            "forecast_candidate_count"
        ],
        "projected_action_count": projected_action_count,
        "semantic_quality_blockers": [],
        "lineage_nodes_updated": changed_nodes,
        "snapshot_id": snapshot.id,
        "snapshot_sha256": snapshot.content_sha256,
        "snapshot_rebased": snapshot_rebased,
    }


_ANALYSIS_ACCEPTED_STATUSES = frozenset(
    {"accepted", "completed", "completed_validated", "pass"}
)
_QUALITY_ACCEPTED_STATUSES = frozenset(
    {"accepted", "completed", "completed_validated", "pass", "passed"}
)


def _eligible_active_analysis_topics(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    limit: int,
    topic_ids: tuple[str, ...] | None = None,
    analysis_run_id: str | None = None,
) -> list[str]:
    if limit < 1:
        raise ValueError("active topic sync limit must be positive")
    conn.row_factory = sqlite3.Row
    topic_filter = ""
    params: list[Any] = [run_id]
    if topic_ids is not None:
        normalized_topic_ids = tuple(
            dict.fromkeys(_text(topic_id) for topic_id in topic_ids if _text(topic_id))
        )
        if not normalized_topic_ids:
            return []
        topic_filter = " AND aa.topic_id IN (" + ",".join("?" for _ in normalized_topic_ids) + ")"
        params.extend(normalized_topic_ids)
    analysis_filter = ""
    if analysis_run_id:
        analysis_filter = " AND aa.analysis_run_id=?"
        params.append(analysis_run_id)
    rows = conn.execute(
        f"""
        SELECT aa.topic_id, aa.status AS artifact_status, aa.quality_json,
               aa.updated_at, rt.priority
        FROM analysis_artifacts aa
        JOIN research_topics rt ON rt.id=aa.topic_id
        WHERE aa.run_id=?
          AND rt.status='active'
          AND aa.status IN ('accepted', 'completed', 'completed_validated', 'pass')
          {topic_filter}
          {analysis_filter}
        ORDER BY
          CASE LOWER(COALESCE(rt.priority, 'p9'))
            WHEN 'p0' THEN 0
            WHEN 'p1' THEN 1
            WHEN 'p2' THEN 2
            WHEN 'p3' THEN 3
            ELSE 9
          END ASC,
          aa.updated_at DESC,
          aa.topic_id ASC
        """,
        tuple(params),
    ).fetchall()
    selected: list[str] = []
    seen: set[str] = set()
    for row in rows:
        topic_id = _text(row["topic_id"])
        if (
            not topic_id
            or topic_id in seen
            or _text(row["artifact_status"]).lower()
            not in _ANALYSIS_ACCEPTED_STATUSES
        ):
            continue
        quality = _loads(row["quality_json"])
        if (
            _text(quality.get("status")).lower() not in _QUALITY_ACCEPTED_STATUSES
            or _text_list(quality.get("blockers"))
        ):
            continue
        selected.append(topic_id)
        seen.add(topic_id)
        if len(selected) >= limit:
            break
    return selected


def sync_active_topics_to_dossiers(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    limit: int = 8,
    dry_run: bool = False,
    topic_ids: tuple[str, ...] | None = None,
    analysis_run_id: str | None = None,
) -> dict[str, Any]:
    """Materialize quality-passed topics from one run without cross-topic failure."""

    topic_ids = _eligible_active_analysis_topics(
        conn,
        run_id=run_id,
        limit=limit,
        topic_ids=topic_ids,
        analysis_run_id=analysis_run_id,
    )
    if dry_run:
        return {
            "status": "planned" if topic_ids else "no_candidates",
            "dry_run": True,
            "run_id": run_id,
            "analysis_run_id": analysis_run_id,
            "eligible_topic_ids": topic_ids,
            "eligible_topic_count": len(topic_ids),
            "synced_topic_count": 0,
            "failed_topic_count": 0,
            "forecast_candidate_count": 0,
            "dossier_ids": [],
            "topic_results": [],
            "failures": [],
        }
    topic_results: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    for topic_id in topic_ids:
        try:
            sync_args: dict[str, Any] = {
                "topic_id": topic_id,
                "run_id": run_id,
            }
            if analysis_run_id is not None:
                sync_args["analysis_run_id"] = analysis_run_id
            topic_results.append(sync_topic_to_dossier(conn, **sync_args))
        except Exception as exc:
            if conn.in_transaction:
                conn.rollback()
            failures.append(
                {
                    "topic_id": topic_id,
                    "error_type": type(exc).__name__,
                    "error": str(exc),
                }
            )
    synced_count = len(topic_results)
    failed_count = len(failures)
    if not topic_ids:
        status = "no_candidates"
    elif failed_count == 0:
        status = "pass"
    elif synced_count:
        status = "partial"
    else:
        status = "failed"
    return {
        "status": status,
        "dry_run": False,
        "run_id": run_id,
        "analysis_run_id": analysis_run_id,
        "eligible_topic_ids": topic_ids,
        "eligible_topic_count": len(topic_ids),
        "synced_topic_count": synced_count,
        "failed_topic_count": failed_count,
        "forecast_candidate_count": sum(
            int(item.get("projected_forecast_candidate_count") or 0)
            for item in topic_results
        ),
        "dossier_ids": [
            _text(item.get("dossier_id"))
            for item in topic_results
            if _text(item.get("dossier_id"))
        ],
        "topic_results": topic_results,
        "failures": failures,
    }
