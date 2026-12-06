from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.utils import append_jsonl, load_data, utc_now, write_json


DEFAULT_METRICS_CONFIG = Path("config/autoresearch-metrics.yaml")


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


def _ratio(numerator: float, denominator: float, *, empty_value: float = 0.0) -> float:
    if denominator <= 0:
        return empty_value
    return max(0.0, min(1.0, numerator / denominator))


def load_autoresearch_metrics_config(path: str | Path = DEFAULT_METRICS_CONFIG) -> dict[str, Any]:
    config_path = Path(path)
    if not config_path.exists():
        bundled = Path(__file__).resolve().parents[3] / DEFAULT_METRICS_CONFIG
        config_path = bundled if bundled.exists() else config_path
    data = load_data(config_path)
    domains = data.get("domains")
    if not isinstance(domains, dict) or not domains:
        raise ValueError(f"{path} must contain domains")
    return data


def _collector_success_rate(conn: sqlite3.Connection) -> tuple[float, dict[str, Any]]:
    row = conn.execute(
        "SELECT COALESCE(SUM(success_count), 0), COALESCE(SUM(failure_count), 0) FROM source_health"
    ).fetchone()
    success = float(row[0] or 0)
    failure = float(row[1] or 0)
    return _ratio(success, success + failure), {"success_count": success, "failure_count": failure}


def _document_chunk_quality(conn: sqlite3.Connection) -> tuple[float, dict[str, Any]]:
    doc_count = conn.execute("SELECT COUNT(*) FROM source_documents").fetchone()[0]
    with_chunks = conn.execute(
        """
        SELECT COUNT(DISTINCT sd.id)
        FROM source_documents sd
        JOIN document_chunks dc ON dc.document_id = sd.id
        WHERE dc.char_count >= 300 OR LENGTH(dc.text) >= 300
        """
    ).fetchone()[0]
    avg_chars = conn.execute("SELECT COALESCE(AVG(char_count), 0) FROM document_chunks").fetchone()[0]
    return _ratio(float(with_chunks), float(doc_count)), {
        "source_document_count": doc_count,
        "documents_with_useful_chunks": with_chunks,
        "avg_chunk_chars": float(avg_chars or 0),
    }


def _duplicate_rate(conn: sqlite3.Connection) -> tuple[float, dict[str, Any]]:
    total = conn.execute("SELECT COUNT(*) FROM normalized_events").fetchone()[0]
    rows = conn.execute(
        """
        SELECT fingerprint, COUNT(*) AS n
        FROM normalized_events
        WHERE COALESCE(fingerprint, '') != ''
        GROUP BY fingerprint
        HAVING COUNT(*) > 1
        """
    ).fetchall()
    duplicate_count = sum(int(row[1]) - 1 for row in rows)
    return _ratio(float(duplicate_count), float(total), empty_value=0.0), {
        "normalized_event_count": total,
        "duplicate_event_count": duplicate_count,
        "duplicate_fingerprint_count": len(rows),
    }


def _source_link_coverage(conn: sqlite3.Connection) -> tuple[float, dict[str, Any]]:
    rows = conn.execute("SELECT id, source_event_ids_json FROM report_outputs WHERE status = 'rendered'").fetchall()
    covered = 0
    for row in rows:
        try:
            ids = json.loads(row[1] or "[]")
        except json.JSONDecodeError:
            ids = []
        if isinstance(ids, list) and ids:
            covered += 1
    return _ratio(float(covered), float(len(rows))), {
        "rendered_report_count": len(rows),
        "reports_with_source_events": covered,
    }


def _report_quality_pass_rate(conn: sqlite3.Connection) -> tuple[float, dict[str, Any]]:
    rows = conn.execute("SELECT status FROM quality_reports").fetchall()
    passed = sum(1 for row in rows if str(row[0]).lower() in {"pass", "passed", "success"})
    return _ratio(float(passed), float(len(rows))), {
        "quality_report_count": len(rows),
        "passed_quality_report_count": passed,
    }


def _experiment_blueprint_completeness(conn: sqlite3.Connection) -> tuple[float, dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT id, dataset, code_plan, compute_estimate, evaluation_metric, falsification_criteria
        FROM experiment_blueprints
        """
    ).fetchall()
    complete = 0
    for row in rows:
        if all(str(row[index] or "").strip() for index in range(1, 6)):
            complete += 1
    return _ratio(float(complete), float(len(rows))), {
        "experiment_blueprint_count": len(rows),
        "complete_blueprint_count": complete,
    }


def _research_idea_innovation_rate(conn: sqlite3.Connection) -> tuple[float, dict[str, Any]]:
    rows = conn.execute("SELECT innovation_score FROM research_ideas").fetchall()
    strong = sum(1 for row in rows if float(row[0] or 0) >= 0.75)
    return _ratio(float(strong), float(len(rows))), {
        "research_idea_count": len(rows),
        "high_innovation_idea_count": strong,
    }


def _research_action_states(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    states: dict[str, dict[str, Any]] = {}
    for row in conn.execute("SELECT status, action_json FROM research_action_items").fetchall():
        action = _loads(row[1])
        candidate_id = str(action.get("candidate_id") or "").strip()
        if not candidate_id:
            continue
        state = states.setdefault(candidate_id, {"statuses": set(), "depth": 0})
        state["statuses"].add(str(row[0] or ""))
        state["depth"] = max(int(state["depth"]), int(action.get("depth") or 0))
    return states


def _research_action_materialization_rate(conn: sqlite3.Connection) -> tuple[float, dict[str, Any]]:
    states = _research_action_states(conn)
    terminal = {"completed_validated", "delegated"}
    materialized = sum(1 for state in states.values() if state["statuses"] & terminal)
    return _ratio(float(materialized), float(len(states))), {
        "research_action_candidate_count": len(states),
        "materialized_candidate_count": materialized,
        "terminal_statuses": sorted(terminal),
    }


def _recursive_action_followthrough_rate(conn: sqlite3.Connection) -> tuple[float, dict[str, Any]]:
    states = _research_action_states(conn)
    recursive = [state for state in states.values() if int(state["depth"]) > 0]
    terminal = {"completed_validated", "delegated"}
    followed = sum(1 for state in recursive if state["statuses"] & terminal)
    return _ratio(float(followed), float(len(recursive))), {
        "recursive_candidate_count": len(recursive),
        "followed_through_candidate_count": followed,
        "terminal_statuses": sorted(terminal),
    }


def _expert_lens_depth_pass_rate(conn: sqlite3.Connection) -> tuple[float, dict[str, Any]]:
    rows = conn.execute("SELECT quality_json, artifact_json FROM analysis_artifacts").fetchall()
    required = 0
    passed = 0
    for row in rows:
        quality = _loads(row[0])
        artifact = _loads(row[1])
        quality_text = json.dumps(quality, ensure_ascii=False)
        artifact_text = json.dumps(artifact, ensure_ascii=False)
        has_expert = "expert_lens_depth" in quality_text or "expert_lens_depth" in artifact_text
        if not has_expert:
            continue
        required += 1
        blockers = quality.get("blockers") if isinstance(quality.get("blockers"), list) else []
        status = str(quality.get("status") or artifact.get("status") or "").lower()
        if "expert_lens_depth_below_9_5" not in blockers and status in {"pass", "passed", "accepted", ""}:
            passed += 1
    return _ratio(float(passed), float(required)), {
        "expert_lens_required_artifact_count": required,
        "expert_lens_pass_artifact_count": passed,
    }


def _skill_eval_probation_ready_rate(conn: sqlite3.Connection) -> tuple[float, dict[str, Any]]:
    rows = conn.execute("SELECT status FROM skill_evaluations").fetchall()
    ready = sum(1 for row in rows if str(row[0]).lower() in {"probation_ready", "pass", "passed"})
    return _ratio(float(ready), float(len(rows))), {
        "skill_evaluation_count": len(rows),
        "probation_ready_count": ready,
    }


def _runtime_repair_proposal_backlog(conn: sqlite3.Connection) -> tuple[float, dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT target_type, COUNT(*) AS n
        FROM promotion_notes
        WHERE target_type IN ('runtime_health_repair', 'autopilot_repair', 'runtime_ops_repair')
          AND decision = 'proposal'
        GROUP BY target_type
        """
    ).fetchall()
    counts = {str(row[0]): int(row[1]) for row in rows}
    total = sum(counts.values())
    return float(total), {
        "runtime_repair_proposal_count": total,
        "runtime_repair_proposal_counts": counts,
    }


METRIC_CALCULATORS = {
    "collector_success_rate": _collector_success_rate,
    "document_chunk_quality": _document_chunk_quality,
    "duplicate_rate": _duplicate_rate,
    "source_link_coverage": _source_link_coverage,
    "report_quality_pass_rate": _report_quality_pass_rate,
    "experiment_blueprint_completeness": _experiment_blueprint_completeness,
    "research_idea_innovation_rate": _research_idea_innovation_rate,
    "research_action_materialization_rate": _research_action_materialization_rate,
    "recursive_action_followthrough_rate": _recursive_action_followthrough_rate,
    "expert_lens_depth_pass_rate": _expert_lens_depth_pass_rate,
    "skill_eval_probation_ready_rate": _skill_eval_probation_ready_rate,
    "runtime_repair_proposal_backlog": _runtime_repair_proposal_backlog,
}


def _baseline_status(
    *,
    value: float,
    previous_baseline: float | None,
    direction: str,
    minimum_delta: float,
    blocking_threshold: float,
) -> dict[str, Any]:
    if direction == "lower_is_better":
        threshold_breached = value > blocking_threshold
        degraded = previous_baseline is not None and value > previous_baseline + minimum_delta
        delta = None if previous_baseline is None else previous_baseline - value
    else:
        threshold_breached = value < blocking_threshold
        degraded = previous_baseline is not None and value < previous_baseline - minimum_delta
        delta = None if previous_baseline is None else value - previous_baseline
    return {
        "threshold_breached": threshold_breached,
        "degraded": degraded,
        "needs_attention": bool(threshold_breached or degraded),
        "delta_vs_previous_baseline": delta,
    }


def _upsert_observation_and_baseline(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    domain: str,
    metric: dict[str, Any],
    value: float,
    evidence: dict[str, Any],
    observed_at: str,
) -> dict[str, Any]:
    metric_id = str(metric["metric_id"])
    direction = str(metric.get("direction") or "higher_is_better")
    scope_type = "global"
    scope_id = "global"
    baseline_id = f"autoresearch_baseline_{_digest(metric_id, scope_type, scope_id)}"
    row = conn.execute(
        """
        SELECT baseline_value, sample_count, created_at
        FROM autoresearch_baselines
        WHERE metric_id = ? AND scope_type = ? AND scope_id = ?
        """,
        (metric_id, scope_type, scope_id),
    ).fetchone()
    previous_baseline = float(row[0]) if row else None
    previous_sample_count = int(row[1]) if row else 0
    status = _baseline_status(
        value=value,
        previous_baseline=previous_baseline,
        direction=direction,
        minimum_delta=float(metric.get("minimum_delta") or 0),
        blocking_threshold=float(metric.get("blocking_threshold") or 0),
    )
    raw = {
        "metric": metric,
        "baseline_id": baseline_id,
        "previous_baseline": previous_baseline,
        **status,
    }
    observation_id = f"autoresearch_observation_{_digest(run_id, metric_id, scope_type, scope_id)}"
    conn.execute(
        """
        INSERT INTO autoresearch_metric_observations
          (id, run_id, metric_id, domain, scope_type, scope_id, value, direction,
           observed_at, evidence_json, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(run_id, metric_id, scope_type, scope_id) DO UPDATE SET
          value=excluded.value,
          observed_at=excluded.observed_at,
          evidence_json=excluded.evidence_json,
          raw_json=excluded.raw_json
        """,
        (
            observation_id,
            run_id,
            metric_id,
            domain,
            scope_type,
            scope_id,
            float(value),
            direction,
            observed_at,
            json.dumps(evidence, ensure_ascii=False, sort_keys=True),
            json.dumps(raw, ensure_ascii=False, sort_keys=True),
        ),
    )
    sample_count = previous_sample_count + 1
    baseline_value = value if previous_baseline is None else ((previous_baseline * previous_sample_count) + value) / sample_count
    conn.execute(
        """
        INSERT INTO autoresearch_baselines
          (id, metric_id, domain, scope_type, scope_id, baseline_value, sample_count,
           window_started_at, window_ended_at, raw_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(metric_id, scope_type, scope_id) DO UPDATE SET
          baseline_value=excluded.baseline_value,
          sample_count=excluded.sample_count,
          window_ended_at=excluded.window_ended_at,
          raw_json=excluded.raw_json,
          updated_at=excluded.updated_at
        """,
        (
            baseline_id,
            metric_id,
            domain,
            scope_type,
            scope_id,
            float(baseline_value),
            sample_count,
            row[2] if row else observed_at,
            observed_at,
            json.dumps({"last_observation_id": observation_id, "rolling_average": True}, ensure_ascii=False),
            row[2] if row else observed_at,
            observed_at,
        ),
    )
    return {
        "observation_id": observation_id,
        "baseline_id": baseline_id,
        "metric_id": metric_id,
        "domain": domain,
        "value": round(float(value), 6),
        "previous_baseline": previous_baseline,
        "updated_baseline": round(float(baseline_value), 6),
        **status,
    }


def observe_autoresearch_metrics(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    metrics_path: str | Path = DEFAULT_METRICS_CONFIG,
) -> dict[str, Any]:
    """Observe domain-specific AutoResearch metrics and update rolling baselines."""

    conn.row_factory = sqlite3.Row
    config = load_autoresearch_metrics_config(metrics_path)
    observed_at = utc_now()
    observations: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for domain, domain_config in config["domains"].items():
        metrics = domain_config.get("metrics") if isinstance(domain_config, dict) else []
        for metric in metrics or []:
            metric_id = str(metric.get("metric_id") or "")
            calculator = METRIC_CALCULATORS.get(metric_id)
            if calculator is None:
                skipped.append({"domain": domain, "metric_id": metric_id, "reason": "missing_calculator"})
                continue
            value, evidence = calculator(conn)
            observations.append(
                _upsert_observation_and_baseline(
                    conn,
                    run_id=run_id,
                    domain=str(domain),
                    metric=metric,
                    value=float(value),
                    evidence=evidence,
                    observed_at=observed_at,
                )
            )
    conn.commit()
    result = {
        "status": "pass",
        "run_id": run_id,
        "metric_registry_id": config.get("registry_id"),
        "observation_count": len(observations),
        "attention_count": sum(1 for item in observations if item.get("needs_attention")),
        "skipped_count": len(skipped),
        "observations": observations,
        "skipped": skipped,
    }
    out_path = artifact_dir / "autoresearch-metrics.json"
    write_json(out_path, result)
    append_jsonl(artifact_dir / "autoresearch-metrics.jsonl", {"event": "autoresearch.metrics_observed", **result, "at": observed_at})
    return result
