from __future__ import annotations

import json
import sqlite3
from typing import Any


MEASUREMENT_CLASSES = (
    "research_outcome",
    "implementation_validation",
    "blueprint_validation",
)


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


def _strings(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple, set)):
        return []
    return list(dict.fromkeys(str(item).strip() for item in value if str(item).strip()))


def _measurement_class(
    metric: dict[str, Any],
    run_raw: dict[str, Any],
    plan: dict[str, Any],
) -> str:
    execution = plan.get("execution") if isinstance(plan.get("execution"), dict) else {}
    value = str(
        metric.get("measurement_class")
        or run_raw.get("measurement_class")
        or execution.get("measurement_class")
        or plan.get("measurement_class")
        or "implementation_validation"
    ).strip().lower()
    return value if value in MEASUREMENT_CLASSES else "implementation_validation"


def experiment_result_context_for_topic(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    topic_id: str,
    limit: int = 40,
) -> dict[str, Any]:
    """Return run- and topic-bound experiment evidence for synthesis/rendering."""

    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT er.id, er.run_id, er.analysis_artifact_id, er.topic_id, er.status,
               er.experiment_type, er.title, er.plan_json, er.raw_json AS run_raw_json,
               er.started_at, er.finished_at,
               re.status AS evaluation_status, re.metric_json, re.finding,
               re.raw_json AS evaluation_raw_json,
               ed.decision_type, ed.status AS decision_status, ed.rationale,
               ed.proposal_uri, ed.raw_json AS decision_raw_json
               , COALESCE(
                   (
                     SELECT ea.uri
                     FROM experiment_artifacts ea
                     WHERE ea.experiment_run_id=er.id
                     ORDER BY ea.created_at DESC, ea.id ASC
                     LIMIT 1
                   ),
                   ''
                 ) AS artifact_uri
        FROM experiment_runs er
        LEFT JOIN result_evaluations re ON re.experiment_run_id=er.id
        LEFT JOIN experiment_decisions ed ON ed.experiment_run_id=er.id
        WHERE er.run_id=? AND er.topic_id=?
        ORDER BY COALESCE(er.finished_at, er.started_at) DESC, er.id ASC
        LIMIT ?
        """,
        (run_id, topic_id, max(1, limit)),
    ).fetchall()
    records: list[dict[str, Any]] = []
    counts = {
        "total": 0,
        "research_outcome": 0,
        "implementation_validation": 0,
        "blueprint_validation": 0,
        "passed": 0,
        "failed_or_blocked": 0,
        "decided": 0,
    }
    for row in rows:
        plan = _loads(row["plan_json"])
        run_raw = _loads(row["run_raw_json"])
        metric = _loads(row["metric_json"])
        evaluation_raw = _loads(row["evaluation_raw_json"])
        decision_raw = _loads(row["decision_raw_json"])
        measurement_class = _measurement_class(metric, run_raw, plan)
        evidence_ids = _strings(
            metric.get("evidence_ids")
            or evaluation_raw.get("evidence_ids")
            or run_raw.get("evidence_ids")
            or plan.get("evidence_ids")
        )
        evaluation_status = str(row["evaluation_status"] or "not_evaluated")
        run_status = str(row["status"] or "unknown")
        record = {
            "experiment_run_id": str(row["id"]),
            "run_id": str(row["run_id"]),
            "topic_id": str(row["topic_id"]),
            "analysis_artifact_id": str(row["analysis_artifact_id"] or ""),
            "title": str(row["title"] or "Research experiment"),
            "experiment_type": str(row["experiment_type"] or "research_experiment"),
            "measurement_class": measurement_class,
            "run_status": run_status,
            "evaluation_status": evaluation_status,
            "metric": metric,
            "finding": str(row["finding"] or ""),
            "decision_type": str(row["decision_type"] or ""),
            "decision_status": str(row["decision_status"] or ""),
            "decision_rationale": str(row["rationale"] or ""),
            "proposal_uri": str(row["proposal_uri"] or ""),
            "artifact_uri": str(row["artifact_uri"] or ""),
            "evidence_ids": evidence_ids,
            "started_at": str(row["started_at"] or ""),
            "finished_at": str(row["finished_at"] or ""),
            "interpretation": (
                "Measured research outcome"
                if measurement_class == "research_outcome"
                else "Implementation path validation"
                if measurement_class == "implementation_validation"
                else "Blueprint readiness validation; not a research result"
            ),
        }
        records.append(record)
        counts["total"] += 1
        counts[measurement_class] += 1
        if evaluation_status in {"pass", "passed", "completed", "completed_validated"}:
            counts["passed"] += 1
        if (
            evaluation_status in {"fail", "failed", "blocked", "blocked_guardrail", "rejected"}
            or "failed" in run_status
            or "blocked" in run_status
        ):
            counts["failed_or_blocked"] += 1
        if row["decision_type"]:
            counts["decided"] += 1
    return {
        "run_id": run_id,
        "topic_id": topic_id,
        "counts": counts,
        "research_outcomes": [
            record for record in records if record["measurement_class"] == "research_outcome"
        ],
        "implementation_validations": [
            record
            for record in records
            if record["measurement_class"] == "implementation_validation"
        ],
        "blueprint_validations": [
            record
            for record in records
            if record["measurement_class"] == "blueprint_validation"
        ],
        "records": records,
    }
