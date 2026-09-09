from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.intelligence.autoresearch_metrics import DEFAULT_METRICS_CONFIG, load_autoresearch_metrics_config
from getinfo.utils import append_jsonl, utc_now, write_json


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


def _metric_lookup(config: dict[str, Any]) -> dict[str, tuple[str, dict[str, Any], dict[str, Any]]]:
    lookup: dict[str, tuple[str, dict[str, Any], dict[str, Any]]] = {}
    for domain, domain_config in config.get("domains", {}).items():
        if not isinstance(domain_config, dict):
            continue
        for metric in domain_config.get("metrics") or []:
            if isinstance(metric, dict) and metric.get("metric_id"):
                lookup[str(metric["metric_id"])] = (str(domain), domain_config, metric)
    return lookup


def _objective_for(metric_id: str, domain: str, raw: dict[str, Any]) -> str:
    if metric_id == "collector_success_rate":
        return "Improve failing collectors and fallback routes until source collection is reliable."
    if metric_id == "document_chunk_quality":
        return "Improve parser/fulltext extraction so high-value sources produce readable document chunks."
    if metric_id == "duplicate_rate":
        return "Reduce duplicated normalized events by improving URL and fingerprint canonicalization."
    if metric_id == "source_link_coverage":
        return "Repair report rendering so every formal item carries source event links."
    if metric_id == "report_quality_pass_rate":
        return "Tighten report quality gates and renderer prompts until shallow reports are downgraded."
    if metric_id == "experiment_blueprint_completeness":
        return "Make research invention output executable experiment blueprints with dataset/code/metric/falsification."
    if metric_id == "research_idea_innovation_rate":
        return "Increase invention mining specificity so research ideas become novel, falsifiable project seeds."
    if metric_id == "expert_lens_depth_pass_rate":
        return "Strengthen expert-lens RAG and debate so lens outputs create distinct experiments and pass depth gates."
    if metric_id == "skill_eval_probation_ready_rate":
        return "Improve skill evaluation fixtures and promotion notes so reusable workflows can graduate safely."
    return f"Improve {domain} metric {metric_id} through proposal-first AutoResearch."


def _expected_value(observation_value: float, metric: dict[str, Any], raw: dict[str, Any]) -> float:
    threshold = float(metric.get("blocking_threshold") or 0.0)
    direction = str(metric.get("direction") or "higher_is_better")
    previous = raw.get("previous_baseline")
    delta = raw.get("delta_vs_previous_baseline")
    threshold_gap = max(0.0, observation_value - threshold) if direction == "lower_is_better" else max(0.0, threshold - observation_value)
    degradation_gap = abs(float(delta or 0.0)) if previous is not None else 0.0
    return round(max(threshold_gap, degradation_gap), 6)


def _risk_for(mutation_type: str) -> str:
    if mutation_type in {"source_registry_proposal", "collector_fallback_change", "expert_lens_debate_prompt_patch"}:
        return "medium"
    if mutation_type in {"runtime_repair_patch_plan", "autopilot_schedule_patch", "health_monitor_guardrail_patch"}:
        return "medium"
    if mutation_type in {"provider_activation", "secret_change", "delete_source"}:
        return "forbidden"
    return "low"


def _latest_observations(conn: sqlite3.Connection, *, run_id: str | None) -> list[dict[str, Any]]:
    if run_id:
        rows = conn.execute(
            """
            SELECT *
            FROM autoresearch_metric_observations
            WHERE run_id = ?
            ORDER BY observed_at DESC, metric_id ASC
            """,
            (run_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT amo.*
            FROM autoresearch_metric_observations amo
            JOIN (
              SELECT metric_id, scope_type, scope_id, MAX(observed_at) AS max_observed_at
              FROM autoresearch_metric_observations
              GROUP BY metric_id, scope_type, scope_id
            ) latest
              ON latest.metric_id = amo.metric_id
             AND latest.scope_type = amo.scope_type
             AND latest.scope_id = amo.scope_id
             AND latest.max_observed_at = amo.observed_at
            ORDER BY amo.metric_id ASC
            """
        ).fetchall()
    return [dict(row) for row in rows]


def _artifact_root(artifact_dir: Path) -> Path:
    resolved = artifact_dir.resolve()
    for parent in [resolved, *resolved.parents]:
        if parent.name == "runs":
            return parent.parent
    return resolved


def _runtime_metric_id(target_type: str) -> str:
    if target_type == "autopilot_repair":
        return "autopilot_readiness_failure_count"
    if target_type == "runtime_ops_repair":
        return "runtime_ops_failure_count"
    return "runtime_health_failure_count"


def _runtime_repair_objective(payload: dict[str, Any]) -> str:
    target = str(payload.get("targetType") or "runtime_health_repair")
    proposal_id = str(payload.get("proposalId") or "runtime_repair")
    failed_ids = []
    summary = payload.get("failureSummary") if isinstance(payload.get("failureSummary"), dict) else {}
    if isinstance(summary.get("failedCheckIds"), list):
        failed_ids = [str(item) for item in summary["failedCheckIds"][:5]]
    scope = ", ".join(failed_ids) if failed_ids else target
    return f"Repair GetInformation runtime/autopilot proposal {proposal_id}: {scope}."


def _runtime_repair_expected_value(payload: dict[str, Any]) -> float:
    summary = payload.get("failureSummary") if isinstance(payload.get("failureSummary"), dict) else {}
    failed_count = float(summary.get("failedCheckCount") or 0)
    schedules = summary.get("failedSchedules") if isinstance(summary.get("failedSchedules"), list) else []
    return max(1.0, failed_count + len(schedules))


def _recommend_runtime_repair_tasks(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    now: str,
    limit: int,
) -> list[dict[str, Any]]:
    root = _artifact_root(artifact_dir)
    repair_dir = root / "evolution" / "runtime-repairs"
    if not repair_dir.exists():
        return []
    tasks: list[dict[str, Any]] = []
    for path in sorted(repair_dir.glob("*.json"), key=lambda item: item.stat().st_mtime, reverse=True):
        if len(tasks) >= limit:
            break
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(payload, dict) or payload.get("status") != "proposal":
            continue
        if payload.get("productionMutationAllowed") is not False:
            continue
        proposal_id = str(payload.get("proposalId") or path.stem)
        target_type = str(payload.get("targetType") or "runtime_health_repair")
        metric_id = _runtime_metric_id(target_type)
        objective = _runtime_repair_objective(payload)
        mutation_type = "runtime_repair_patch_plan"
        risk_level = _risk_for(mutation_type)
        task_id = f"autoresearch_task_runtime_repair_{_digest(proposal_id, metric_id)}"
        required_acceptance = [
            "runtime health targeted tests pass",
            "autopilot readiness passes",
            "runtime repair proposal generator remains proposal-first",
            "WebUI ops feed shows repair proposal state",
        ]
        task_json = {
            "schemaVersion": 1,
            "source": "runtime_repair_proposal_ingest",
            "runtimeRepairProposal": {
                "proposal_id": proposal_id,
                "target_type": target_type,
                "artifact_path": str(path),
                "failed_check_ids": (payload.get("failureSummary") or {}).get("failedCheckIds", []),
                "failed_schedules": (payload.get("failureSummary") or {}).get("failedSchedules", []),
            },
            "repairPlan": payload.get("repairPlan") if isinstance(payload.get("repairPlan"), list) else [],
            "guardrails": [
                "proposal_first",
                "no_secret_mutation",
                "no_provider_activation",
                "no_systemd_restart_without_human_approval",
                "no_deploy_without_human_approval",
            ],
            "methodology_refs": [
                "karpathy_autoresearch",
                "openai_harness_engineering",
                "anthropic_evaluator_optimizer",
            ],
        }
        conn.execute(
            """
            INSERT INTO recommended_autoresearch_tasks
              (id, run_id, domain, objective, status, metric_id, baseline_id,
               mutation_type, risk_level, expected_value, estimated_cost,
               required_acceptance_json, task_json, created_at, updated_at)
            VALUES (?, ?, 'ops_runtime', ?, 'candidate', ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(domain, metric_id, objective) DO UPDATE SET
              run_id=excluded.run_id,
              status=CASE
                WHEN recommended_autoresearch_tasks.status IN ('completed', 'running') THEN recommended_autoresearch_tasks.status
                ELSE excluded.status
              END,
              mutation_type=excluded.mutation_type,
              risk_level=excluded.risk_level,
              expected_value=excluded.expected_value,
              estimated_cost=excluded.estimated_cost,
              required_acceptance_json=excluded.required_acceptance_json,
              task_json=excluded.task_json,
              updated_at=excluded.updated_at
            """,
            (
                task_id,
                run_id,
                objective,
                metric_id,
                mutation_type,
                risk_level,
                _runtime_repair_expected_value(payload),
                "focused_runtime_tests_and_vps_smoke",
                json.dumps(required_acceptance, ensure_ascii=False),
                json.dumps(task_json, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        tasks.append(
            {
                "task_id": task_id,
                "domain": "ops_runtime",
                "metric_id": metric_id,
                "objective": objective,
                "mutation_type": mutation_type,
                "risk_level": risk_level,
                "expected_value": _runtime_repair_expected_value(payload),
                "source_proposal_id": proposal_id,
            }
        )
    return tasks


def recommend_autoresearch_tasks(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    metrics_path: str | Path = DEFAULT_METRICS_CONFIG,
    limit: int = 20,
) -> dict[str, Any]:
    """Turn weak or regressed metric observations into proposal-first AutoResearch tasks."""

    conn.row_factory = sqlite3.Row
    config = load_autoresearch_metrics_config(metrics_path)
    lookup = _metric_lookup(config)
    now = utc_now()
    tasks: list[dict[str, Any]] = []
    for observation in _latest_observations(conn, run_id=run_id):
        metric_id = str(observation["metric_id"])
        if metric_id not in lookup:
            continue
        domain, domain_config, metric = lookup[metric_id]
        raw = _loads(observation["raw_json"])
        if not raw.get("needs_attention"):
            continue
        objective = _objective_for(metric_id, domain, raw)
        mutation_type = str(metric.get("mutation_type") or (domain_config.get("default_mutation_types") or ["proposal"])[0])
        risk_level = _risk_for(mutation_type)
        if risk_level == "forbidden":
            continue
        baseline_id = str(raw.get("baseline_id") or "")
        task_id = f"autoresearch_task_{_digest(domain, metric_id, objective)}"
        required_acceptance = metric.get("required_acceptance") or []
        task_json = {
            "schemaVersion": 1,
            "source": "domain_autoresearch_recommender",
            "metric": {
                "metric_id": metric_id,
                "value": observation["value"],
                "direction": observation["direction"],
                "baseline_id": baseline_id,
                "previous_baseline": raw.get("previous_baseline"),
                "threshold_breached": raw.get("threshold_breached"),
                "degraded": raw.get("degraded"),
            },
            "methodology_refs": [
                "karpathy_autoresearch",
                "khattab_dspy",
                "openai_harness_engineering",
                "anthropic_agent_context_engineering",
            ],
            "guardrails": [
                "proposal_first",
                "no_secret_mutation",
                "no_provider_activation",
                "no_deploy_without_human_approval",
            ],
        }
        conn.execute(
            """
            INSERT INTO recommended_autoresearch_tasks
              (id, run_id, domain, objective, status, metric_id, baseline_id,
               mutation_type, risk_level, expected_value, estimated_cost,
               required_acceptance_json, task_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'candidate', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(domain, metric_id, objective) DO UPDATE SET
              run_id=excluded.run_id,
              status=CASE
                WHEN recommended_autoresearch_tasks.status IN ('completed', 'running') THEN recommended_autoresearch_tasks.status
                ELSE excluded.status
              END,
              baseline_id=excluded.baseline_id,
              mutation_type=excluded.mutation_type,
              risk_level=excluded.risk_level,
              expected_value=excluded.expected_value,
              estimated_cost=excluded.estimated_cost,
              required_acceptance_json=excluded.required_acceptance_json,
              task_json=excluded.task_json,
              updated_at=excluded.updated_at
            """,
            (
                task_id,
                run_id,
                domain,
                objective,
                metric_id,
                baseline_id or None,
                mutation_type,
                risk_level,
                _expected_value(float(observation["value"]), metric, raw),
                "small_fixture_then_guarded_experiment",
                json.dumps(required_acceptance, ensure_ascii=False),
                json.dumps(task_json, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        tasks.append(
            {
                "task_id": task_id,
                "domain": domain,
                "metric_id": metric_id,
                "objective": objective,
                "mutation_type": mutation_type,
                "risk_level": risk_level,
                "expected_value": _expected_value(float(observation["value"]), metric, raw),
            }
        )
        if len(tasks) >= limit:
            break
    if len(tasks) < limit:
        tasks.extend(
            _recommend_runtime_repair_tasks(
                conn,
                run_id=run_id,
                artifact_dir=artifact_dir,
                now=now,
                limit=limit - len(tasks),
            )
        )
    conn.commit()
    result = {
        "status": "pass",
        "run_id": run_id,
        "recommended_task_count": len(tasks),
        "tasks": tasks,
    }
    write_json(artifact_dir / "autoresearch-recommended-tasks.json", result)
    append_jsonl(artifact_dir / "autoresearch-recommender.jsonl", {"event": "autoresearch.tasks_recommended", **result, "at": now})
    return result
