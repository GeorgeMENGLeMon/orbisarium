from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.utils import append_jsonl, utc_now, write_json


PROMOTION_VERSION = "analysis-ready-signal-promotion-v1"
NON_RENDER_BLOCKERS = {"expert_lens_depth_below_9_5"}


def _digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:size]


def _loads(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def _load_json_list(raw: str | None) -> list[Any]:
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return value if isinstance(value, list) else []


def _compact_strategy_field(value: Any, *, list_limit: int = 8) -> Any:
    if isinstance(value, list):
        return [_compact_strategy_field(item, list_limit=list_limit) for item in value[:list_limit]]
    if not isinstance(value, dict):
        return value
    compact: dict[str, Any] = {}
    for key, item in value.items():
        if isinstance(item, list):
            compact[key] = [_compact_strategy_field(child, list_limit=list_limit) for child in item[:list_limit]]
        elif isinstance(item, dict):
            compact[key] = _compact_strategy_field(item, list_limit=list_limit)
        else:
            compact[key] = item
    return compact


def _strategy_payload_from_artifact(artifact: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    for key in (
        "lab_strategy_card",
        "cross_lab_movement_map",
        "resource_allocation_signal",
        "developer_pain_points",
    ):
        value = artifact.get(key)
        if value:
            payload[key] = _compact_strategy_field(value)
    lab_strategy = artifact.get("lab_strategy") if isinstance(artifact.get("lab_strategy"), dict) else {}
    for key in (
        "lab_strategy_card",
        "cross_lab_movement_map",
        "resource_allocation_signal",
        "developer_pain_points",
    ):
        if key not in payload and lab_strategy.get(key):
            payload[key] = _compact_strategy_field(lab_strategy[key])
    return payload


def _quality_score(quality: dict[str, Any]) -> float:
    for key in ("weighted_score", "overall_score", "score"):
        try:
            return float(quality.get(key) or 0.0)
        except (TypeError, ValueError):
            continue
    return 0.0


def _blockers(quality: dict[str, Any]) -> set[str]:
    raw = quality.get("blockers")
    if isinstance(raw, list):
        return {str(item) for item in raw if str(item)}
    return set()


def _document_chunk_count(artifact: dict[str, Any]) -> int:
    context = artifact.get("source_document_context")
    if not isinstance(context, dict):
        return 0
    try:
        return int(context.get("chunk_count") or 0)
    except (TypeError, ValueError):
        return 0


def _record_insight_generation_blockers(insight: dict[str, Any]) -> list[str]:
    blockers: list[str] = []
    generation = insight.get("_generation") if isinstance(insight.get("_generation"), dict) else {}
    generation_source = str(generation.get("source") or "")
    generation_status = str(generation.get("status") or "")
    if generation_source in {"deterministic_record_insight_fallback", "synthetic_renderer_fallback"}:
        blockers.append(f"record_insight_{generation_source}")
    if generation_status in {"candidate_only", "needs_repair", "blocked"}:
        blockers.append(f"record_insight_generation_{generation_status}")
    ai = insight.get("_ai") if isinstance(insight.get("_ai"), dict) else {}
    ai_status = str(ai.get("status") or "")
    if ai_status in {"skipped", "skipped_missing_credentials", "fallback"}:
        blockers.append(f"record_insight_ai_{ai_status}")
    quality = insight.get("_quality") if isinstance(insight.get("_quality"), dict) else {}
    quality_status = str(quality.get("status") or "")
    semantic_status = str(quality.get("semantic_status") or "")
    if quality_status and quality_status != "pass":
        blockers.append(f"record_insight_quality_{quality_status}")
    if semantic_status and semantic_status not in {"pass", "pass_after_dispatch"}:
        blockers.append(f"record_insight_semantic_{semantic_status}")
    return sorted(set(blockers))


def _record_insight_for_event(artifact: dict[str, Any], normalized_event_id: str) -> dict[str, Any]:
    insights = artifact.get("record_insights")
    if not isinstance(insights, dict):
        return {}
    direct = insights.get(normalized_event_id)
    return direct if isinstance(direct, dict) else {}


def _has_text(value: Any, *, min_len: int = 16) -> bool:
    return len(str(value or "").strip()) >= min_len


def _record_has_gap_map(insight: dict[str, Any]) -> bool:
    novelty = insight.get("novelty_gap_map") if isinstance(insight.get("novelty_gap_map"), dict) else {}
    for key in ("gaps", "ignored_variables", "unresolved_questions"):
        value = novelty.get(key)
        if isinstance(value, list) and any(_has_text(item, min_len=24) for item in value):
            return True
    return False


def _record_has_method_transfer(insight: dict[str, Any]) -> bool:
    transfers = insight.get("method_transfer_candidates")
    if not isinstance(transfers, list):
        return False
    for item in transfers:
        if not isinstance(item, dict):
            continue
        target = item.get("target_domain") or item.get("target") or item.get("pattern")
        how = item.get("how_to_try") or item.get("experiment") or item.get("validation") or item.get("first_metric")
        if _has_text(target, min_len=8) and _has_text(how, min_len=32):
            return True
    return False


def _record_has_next_exploration(insight: dict[str, Any]) -> bool:
    tasks = insight.get("next_exploration_tasks")
    if not isinstance(tasks, list):
        return False
    for item in tasks:
        if not isinstance(item, dict):
            continue
        query = item.get("query") or item.get("task") or item.get("title")
        rationale = item.get("rationale") or item.get("why") or item.get("success_criteria")
        if _has_text(query, min_len=16) and _has_text(rationale, min_len=24):
            return True
    return False


def _record_has_personal_or_build_path(insight: dict[str, Any]) -> bool:
    personal = insight.get("personal_research_fit") if isinstance(insight.get("personal_research_fit"), dict) else {}
    if _has_text(personal.get("why_it_matters_for_user"), min_len=48):
        return True
    study_path = personal.get("study_path")
    if isinstance(study_path, list) and any(_has_text(item, min_len=16) for item in study_path):
        return True
    implementation = (
        insight.get("implementation_architecture")
        if isinstance(insight.get("implementation_architecture"), dict)
        else {}
    )
    build_path = implementation.get("build_path")
    if isinstance(build_path, list) and any(_has_text(item, min_len=24) for item in build_path):
        return True
    tasks = insight.get("next_build_tasks")
    if isinstance(tasks, list):
        for item in tasks:
            if isinstance(item, dict) and _has_text(item.get("title") or item.get("query"), min_len=20):
                return True
    return False


def _record_insight_is_renderable(insight: dict[str, Any]) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    if not insight:
        return False, ["missing_record_specific_analysis"]
    reasons.extend(_record_insight_generation_blockers(insight))
    reading = insight.get("source_document_reading") if isinstance(insight.get("source_document_reading"), dict) else {}
    try:
        chunk_count = int(reading.get("chunk_count") or 0)
    except (TypeError, ValueError):
        chunk_count = 0
    key_claims = reading.get("key_claims") if isinstance(reading.get("key_claims"), list) else []
    content_digest = str(reading.get("content_digest") or "").strip()
    if chunk_count <= 0:
        reasons.append("missing_record_source_chunk_reading")
    if not key_claims and not content_digest:
        reasons.append("missing_record_key_claims")
    if len(str(insight.get("mechanism_explanation") or "").strip()) < 80:
        reasons.append("missing_record_mechanism")
    reframe = insight.get("research_problem_reframe") if isinstance(insight.get("research_problem_reframe"), dict) else {}
    if len(str(reframe.get("research_question") or "").strip()) < 40:
        reasons.append("missing_record_research_question")
    if not _record_has_gap_map(insight):
        reasons.append("missing_record_gap_map")
    if not _record_has_method_transfer(insight):
        reasons.append("missing_record_method_transfer")
    hypotheses = insight.get("invention_hypotheses")
    if not (
        isinstance(hypotheses, list)
        and any(isinstance(item, dict) and (item.get("title") or item.get("claim")) for item in hypotheses)
    ):
        reasons.append("missing_record_invention_hypothesis")
    experiments = insight.get("experiment_blueprints")
    if not (
        isinstance(experiments, list)
        and any(
            isinstance(item, dict)
            and item.get("title")
            and (item.get("evaluation_metric") or item.get("metric"))
            and (item.get("minimal_experiment") or item.get("code_plan") or item.get("implementation_path"))
            for item in experiments
        )
    ):
        reasons.append("missing_record_experiment_blueprint")
    if not _record_has_personal_or_build_path(insight):
        reasons.append("missing_record_personal_or_build_path")
    if not _record_has_next_exploration(insight):
        reasons.append("missing_record_next_exploration_task")
    return not reasons, sorted(set(reasons))


def _analysis_is_renderable(
    artifact: dict[str, Any],
    quality: dict[str, Any],
    *,
    min_analysis_score: float,
    normalized_event_id: str,
) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    status = str(quality.get("status") or artifact.get("status") or "")
    blockers = _blockers(quality)
    score = _quality_score(quality)
    if _document_chunk_count(artifact) <= 0:
        reasons.append("missing_source_document_chunks")
    insight_ok, insight_reasons = _record_insight_is_renderable(_record_insight_for_event(artifact, normalized_event_id))
    if not insight_ok:
        reasons.extend(insight_reasons)
    if status == "pass":
        return (not reasons), reasons
    if status == "backlog" and score >= min_analysis_score and blockers.issubset(NON_RENDER_BLOCKERS):
        return (not reasons), reasons
    if status:
        reasons.append(f"analysis_status_{status}")
    if score < min_analysis_score:
        reasons.append("analysis_score_below_threshold")
    disallowed = sorted(blockers - NON_RENDER_BLOCKERS)
    reasons.extend(f"analysis_blocker_{item}" for item in disallowed)
    return False, reasons


def _topic_analysis_rows(
    conn: sqlite3.Connection,
    normalized_event_id: str,
    *,
    analysis_run_id: str | None = None,
) -> list[dict[str, Any]]:
    run_filter = " AND aa.analysis_run_id = ?" if analysis_run_id else ""
    params: tuple[str, ...] = (
        (normalized_event_id, analysis_run_id)
        if analysis_run_id
        else (normalized_event_id,)
    )
    rows = conn.execute(
        f"""
        SELECT aa.*
        FROM topic_evidence te
        JOIN analysis_artifacts aa ON aa.topic_id = te.topic_id
        WHERE te.evidence_type = 'normalized_event'
          AND te.ref_id = ?
          {run_filter}
        ORDER BY aa.updated_at DESC, aa.created_at DESC
        """,
        params,
    ).fetchall()
    return [dict(row) for row in rows]


def _direct_analysis_rows(
    conn: sqlite3.Connection,
    normalized_event_id: str,
    *,
    analysis_run_id: str | None = None,
) -> list[dict[str, Any]]:
    run_filter = " AND analysis_run_id = ?" if analysis_run_id else ""
    params: tuple[str, ...] = (
        (f"%{normalized_event_id}%", analysis_run_id)
        if analysis_run_id
        else (f"%{normalized_event_id}%",)
    )
    rows = conn.execute(
        f"""
        SELECT *
        FROM analysis_artifacts
        WHERE source_event_ids_json LIKE ?
          {run_filter}
        ORDER BY updated_at DESC, created_at DESC
        """,
        params,
    ).fetchall()
    return [dict(row) for row in rows]


def _best_analysis_for_event(
    conn: sqlite3.Connection,
    normalized_event_id: str,
    *,
    min_analysis_score: float,
    analysis_run_id: str | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, list[str]]:
    inspected: list[str] = []
    seen: set[str] = set()
    rows = _topic_analysis_rows(
        conn,
        normalized_event_id,
        analysis_run_id=analysis_run_id,
    ) + _direct_analysis_rows(
        conn,
        normalized_event_id,
        analysis_run_id=analysis_run_id,
    )
    for row in rows:
        if row["id"] in seen:
            continue
        seen.add(row["id"])
        artifact = _loads(row.get("artifact_json"))
        quality = _loads(row.get("quality_json"))
        source_ids = [str(item) for item in _load_json_list(row.get("source_event_ids_json")) if str(item)]
        if source_ids and normalized_event_id not in source_ids:
            topic_ids = [
                str(item["topic_id"])
                for item in conn.execute(
                    """
                    SELECT topic_id
                    FROM topic_evidence
                    WHERE evidence_type = 'normalized_event'
                      AND ref_id = ?
                    """,
                    (normalized_event_id,),
                ).fetchall()
            ]
            if str(row.get("topic_id")) not in topic_ids:
                inspected.append("analysis_not_linked_to_event")
                continue
        ok, reasons = _analysis_is_renderable(
            artifact,
            quality,
            min_analysis_score=min_analysis_score,
            normalized_event_id=normalized_event_id,
        )
        if ok:
            return row, quality, inspected
        inspected.extend(reasons)
    return None, None, inspected


def latest_analysis_run_id(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    analysis_phase: str | None = None,
) -> str | None:
    phase_filter = ""
    params: list[str] = [run_id]
    if analysis_phase:
        phase_filter = " AND json_extract(raw_json, '$.analysis_phase') = ?"
        params.append(analysis_phase)
    row = conn.execute(
        f"""
        SELECT id
        FROM analysis_runs
        WHERE run_id=?
          AND contract_id='daily-heavy-intelligence'
          AND status='completed'
          {phase_filter}
        ORDER BY started_at DESC, id DESC
        LIMIT 1
        """,
        tuple(params),
    ).fetchone()
    if row is None:
        return None
    return str(row["id"] if isinstance(row, sqlite3.Row) else row[0])


def _fact_status(conn: sqlite3.Connection, normalized_event_id: str) -> str:
    row = conn.execute(
        """
        SELECT s.platform, s.type, s.raw_json
        FROM normalized_events ne
        JOIN raw_events re ON re.id = ne.raw_event_id
        JOIN sources s ON s.id = re.source_id
        WHERE ne.id = ?
        """,
        (normalized_event_id,),
    ).fetchone()
    if not row:
        return "candidate_signal"
    raw = _loads(row["raw_json"])
    if row["platform"] == "x" or row["type"] in {"personal_x", "x_official"}:
        return "commentary_source"
    if row["platform"] == "zhihu" or raw.get("privacy", {}).get("visibility") == "private_personalized":
        return "private_personalized_signal"
    return "candidate_signal"


def promote_analysis_ready_signals(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    min_score: float = 65.0,
    analysis_floor_score: float = 45.0,
    min_analysis_score: float = 0.75,
    limit: int = 50,
    current_run_only: bool = False,
    analysis_run_id: str | None = None,
) -> dict[str, Any]:
    """Promote scored events whose topic analysis is already grounded and renderable.

    This bridge is intentionally conservative. It exists for long-running runtime
    state where scoring, topic analysis, and report rendering may happen in
    different contracts. It never creates new analysis and never promotes an item
    unless a linked analysis artifact has original document chunks and passes the
    analysis-first gate.
    """

    conn.row_factory = sqlite3.Row
    effective_floor = min(min_score, analysis_floor_score)
    params: list[Any] = [effective_floor]
    run_filter = ""
    if current_run_only:
        run_filter = "AND ss.run_id = ?"
        params.append(run_id)
    rows = conn.execute(
        f"""
        SELECT
          ss.id AS score_id,
          ss.run_id AS score_run_id,
          ss.final_score,
          ss.status AS score_status,
          ss.explanation,
          ci.id AS candidate_id,
          ci.ref_id AS normalized_event_id,
          ne.normalized_json,
          re.url AS source_url,
          re.source_id
        FROM signal_scores ss
        JOIN candidate_items ci ON ci.id = ss.candidate_id
        JOIN normalized_events ne ON ne.id = ci.ref_id
        JOIN raw_events re ON re.id = ne.raw_event_id
        WHERE ci.ref_type = 'normalized_event'
          AND ss.final_score >= ?
          {run_filter}
        ORDER BY ss.final_score DESC, ss.created_at DESC
        LIMIT ?
        """,
        (*params, limit * 4),
    ).fetchall()
    analyzed_event_ids: list[str] = []
    analyzed_run_filter = "WHERE analysis_run_id = ?" if analysis_run_id else ""
    analyzed_run_params: tuple[str, ...] = (analysis_run_id,) if analysis_run_id else ()
    for artifact_row in conn.execute(
        f"""
        SELECT source_event_ids_json
        FROM analysis_artifacts
        {analyzed_run_filter}
        ORDER BY updated_at DESC, created_at DESC
        LIMIT 20
        """,
        analyzed_run_params,
    ).fetchall():
        for raw_event_id in _load_json_list(artifact_row["source_event_ids_json"]):
            event_id = str(raw_event_id)
            if event_id and event_id not in analyzed_event_ids:
                analyzed_event_ids.append(event_id)
    if analyzed_event_ids:
        placeholders = ",".join("?" for _ in analyzed_event_ids)
        order_cases = " ".join(f"WHEN ? THEN {idx}" for idx, _ in enumerate(analyzed_event_ids))
        analyzed_score_run_filter = "AND ss.run_id = ?" if current_run_only else ""
        analyzed_score_run_params: tuple[str, ...] = (run_id,) if current_run_only else ()
        analyzed_rows = conn.execute(
            f"""
            WITH ranked_scores AS (
            SELECT
              ss.id AS score_id,
              ss.run_id AS score_run_id,
              ss.final_score,
              ss.status AS score_status,
              ss.explanation,
              ci.id AS candidate_id,
              ci.ref_id AS normalized_event_id,
              ne.normalized_json,
              re.url AS source_url,
              re.source_id,
              ROW_NUMBER() OVER (
                PARTITION BY ci.ref_id
                ORDER BY ss.final_score DESC, ss.created_at DESC
              ) AS score_rank
            FROM signal_scores ss
            JOIN candidate_items ci ON ci.id = ss.candidate_id
            JOIN normalized_events ne ON ne.id = ci.ref_id
            JOIN raw_events re ON re.id = ne.raw_event_id
            WHERE ci.ref_type = 'normalized_event'
              AND ci.ref_id IN ({placeholders})
              AND ss.final_score >= ?
              {analyzed_score_run_filter}
            )
            SELECT
              score_id,
              score_run_id,
              final_score,
              score_status,
              explanation,
              candidate_id,
              normalized_event_id,
              normalized_json,
              source_url,
              source_id
            FROM ranked_scores
            WHERE score_rank = 1
            ORDER BY
              CASE normalized_event_id
                {order_cases}
                ELSE {len(analyzed_event_ids)}
              END,
              final_score DESC
            LIMIT ?
            """,
            (
                *analyzed_event_ids,
                effective_floor,
                *analyzed_score_run_params,
                *analyzed_event_ids,
                limit * 8,
            ),
        ).fetchall()
        rows = [*analyzed_rows, *rows]

    promoted: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    seen_events: set[str] = set()
    for row in rows:
        event_id = str(row["normalized_event_id"])
        if event_id in seen_events:
            continue
        seen_events.add(event_id)
        analysis_row, quality, reasons = _best_analysis_for_event(
            conn,
            event_id,
            min_analysis_score=min_analysis_score,
            analysis_run_id=analysis_run_id,
        )
        if analysis_row is None or quality is None:
            skipped.append(
                {
                    "normalized_event_id": event_id,
                    "score": float(row["final_score"]),
                    "reasons": reasons or ["missing_renderable_analysis_artifact"],
                }
            )
            continue
        signal_id = "sig_analysis_" + _digest(event_id, analysis_row["id"])
        normalized = _loads(row["normalized_json"])
        analysis_artifact = _loads(analysis_row.get("artifact_json"))
        strategy_payload = _strategy_payload_from_artifact(analysis_artifact)
        payload = {
            "candidate_id": row["candidate_id"],
            "promoted_by": PROMOTION_VERSION,
            "promotion_reason": "analysis_ready_cross_run_bridge",
            "analysis_artifact_id": analysis_row["id"],
            "analysis_run_id": analysis_row["analysis_run_id"],
            "analysis_contract_run_id": analysis_row["run_id"],
            "analysis_topic_id": analysis_row["topic_id"],
            "analysis_quality": quality,
            "score_id": row["score_id"],
            "score_run_id": row["score_run_id"],
            "score_status": row["score_status"],
            "score_gate": "ranker_gate" if float(row["final_score"]) >= min_score else "analysis_depth_override",
            "min_score": min_score,
            "analysis_floor_score": analysis_floor_score,
            "fact_status": _fact_status(conn, event_id),
            "source_id": row["source_id"],
            "source_url": row["source_url"],
            "title": normalized.get("title"),
        }
        payload.update(strategy_payload)
        if strategy_payload:
            payload["strategy_signal_fields"] = sorted(strategy_payload)
        conn.execute(
            """
            INSERT INTO signal_events (id, normalized_event_id, branch, score, signal_json)
            VALUES (?, ?, 'daily_brief', ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              score=excluded.score,
              signal_json=excluded.signal_json
            """,
            (
                signal_id,
                event_id,
                float(row["final_score"]),
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
            ),
        )
        promoted.append(
            {
                "signal_id": signal_id,
                "normalized_event_id": event_id,
                "score": float(row["final_score"]),
                "analysis_artifact_id": analysis_row["id"],
                "topic_id": analysis_row["topic_id"],
            }
        )
        if len(promoted) >= limit:
            break
    conn.commit()

    artifact = {
        "schemaVersion": 1,
        "version": PROMOTION_VERSION,
        "status": "pass" if promoted else "repair_proposed",
        "runId": run_id,
        "createdAt": utc_now(),
        "minScore": min_score,
        "analysisFloorScore": analysis_floor_score,
        "minAnalysisScore": min_analysis_score,
        "currentRunOnly": current_run_only,
        "analysisRunId": analysis_run_id,
        "summary": {
            "inspectedScoreCount": len(rows),
            "promotedSignalEventCount": len(promoted),
            "skippedCount": len(skipped),
        },
        "promoted": promoted,
        "skipped": skipped[:20],
    }
    artifact_dir.mkdir(parents=True, exist_ok=True)
    write_json(artifact_dir / "analysis-ready-signal-promotion.json", artifact)
    append_jsonl(
        artifact_dir / "analysis-ready-signal-promotion.jsonl",
        {
            "event": "analysis_ready_signal_promotion.completed",
            "run_id": run_id,
            "summary": artifact["summary"],
            "at": artifact["createdAt"],
        },
    )
    return artifact
