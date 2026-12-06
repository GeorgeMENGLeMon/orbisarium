from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.intelligence.experiment_benchmarks import build_experiment_benchmark_plan
from getinfo.utils import append_jsonl, utc_now


TIER_COSTS = {
    "smoke_test": 1,
    "reproduction": 2,
    "extension": 3,
    "ablation": 2,
    "new_benchmark": 3,
    "system_build": 4,
    "one_to_two_month_project": 4,
}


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


def _evidence_ids(value: object) -> list[str]:
    """Return a stable, non-empty evidence-id list from stored JSON or values."""

    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            value = []
    if isinstance(value, set):
        value = sorted(value, key=str)
    if not isinstance(value, (list, tuple)):
        return []
    return list(dict.fromkeys(str(item).strip() for item in value if str(item).strip()))


def _topic_ids(value: object) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple, set)):
        return ()
    return tuple(dict.fromkeys(str(item).strip() for item in value if str(item).strip()))


def _selected_topic_ids(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    explicit_topic_ids: object,
) -> tuple[str, ...]:
    explicit = _topic_ids(explicit_topic_ids)
    if explicit:
        return explicit
    rows = conn.execute(
        """
        SELECT topic_id FROM analysis_artifacts WHERE run_id=? AND status='pass'
        UNION
        SELECT topic_id FROM research_ideas WHERE run_id=?
        UNION
        SELECT rai.topic_id
        FROM research_action_items rai
        JOIN research_institute_cycles ric ON ric.id=rai.cycle_id
        WHERE ric.run_id=?
        ORDER BY topic_id
        """,
        (run_id, run_id, run_id),
    ).fetchall()
    return tuple(str(row[0]).strip() for row in rows if str(row[0] or "").strip())


def _bind_authoritative_evidence(plan: dict[str, Any], evidence_ids: object) -> dict[str, Any]:
    """Bind an AI-authored plan to the accepted analysis evidence boundary.

    A plan may contain model-suggested evidence ids, but an analysis-derived
    experiment is governed by the persisted source_event_ids_json on the
    accepted analysis artifact. Replacing the field prevents a downstream
    model from widening or silently changing that evidence set.
    """

    bound = dict(plan)
    bound["evidence_ids"] = _evidence_ids(evidence_ids)
    return bound


def _blueprint_cost(tier: str, experiment_type: str) -> int:
    lowered = f"{tier} {experiment_type}".lower()
    for key, cost in TIER_COSTS.items():
        if key in lowered:
            return cost
    return 2


def _plan_missing_fields(plan: dict[str, Any]) -> list[str]:
    missing = [
        key
        for key in ("dataset", "compute_estimate", "evaluation_metric")
        if not str(plan.get(key) or "").strip()
    ]
    if not str(plan.get("code_availability") or plan.get("code_plan") or "").strip():
        missing.append("code_plan")
    if not str(plan.get("minimal_experiment") or plan.get("steps") or "").strip():
        missing.append("minimal_experiment")
    return missing


def _execution_seed_score(plan: dict[str, Any]) -> float:
    """Score whether a blueprint is specific enough for guarded smoke execution.

    This is not a scientific-result metric. It is the first executable gate in
    the experiment loop: can this research idea be turned into a concrete,
    falsifiable, inspectable experiment plan?
    """

    fields = (
        "dataset",
        "code_plan",
        "compute_estimate",
        "evaluation_metric",
        "minimal_experiment",
        "falsification_criteria",
    )
    present = sum(1 for field in fields if str(plan.get(field) or "").strip())
    specificity = present / len(fields)
    steps = plan.get("steps") if isinstance(plan.get("steps"), list) else []
    step_bonus = min(len([step for step in steps if str(step).strip()]), 4) * 0.025
    return round(min(1.0, specificity + step_bonus), 3)


def _should_add_guarded_execution(experiment_type: str, tier: str, plan: dict[str, Any]) -> bool:
    if isinstance(plan.get("execution"), dict) and plan["execution"].get("mode"):
        return False
    lowered = f"{experiment_type} {tier} {plan.get('experiment_type', '')} {plan.get('tier', '')}".lower()
    return any(token in lowered for token in ("smoke", "minimal_validation", "validation"))


def _with_guarded_execution(experiment_type: str, tier: str, plan: dict[str, Any]) -> dict[str, Any]:
    """Attach a safe deterministic execution payload to smoke/validation plans.

    Research blueprints generated by invention/debate agents often describe a
    useful experiment but omit the executor contract. Without this adapter the
    guarded executor correctly blocks them as "mode: missing". For first-pass
    smoke tests, we can safely evaluate blueprint executability itself while
    leaving larger reproduction/extension experiments as reviewable plans.
    """

    if not _should_add_guarded_execution(experiment_type, tier, plan):
        return plan
    patched = dict(plan)
    if not str(patched.get("minimal_experiment") or "").strip():
        steps = patched.get("steps") if isinstance(patched.get("steps"), list) else []
        if steps:
            patched["minimal_experiment"] = "Run the smallest listed procedure and evaluate it with the declared metric: " + "; ".join(
                str(step).strip() for step in steps[:4] if str(step).strip()
            )
        else:
            patched["minimal_experiment"] = "Run a one-day guarded smoke validation of the declared dataset, code plan, metric, and falsification criterion."
    candidate_score = _execution_seed_score(patched)
    patched["execution"] = {
        "mode": "deterministic_metric",
        "measurement_class": "blueprint_validation",
        "metric_name": "blueprint_executability",
        "baseline_score": 0.6,
        "candidate_score": candidate_score,
        "minimum_delta": 0.2,
        "scope": "guarded_blueprint_smoke_validation",
        "note": (
            "This guarded smoke execution validates that the experiment "
            "blueprint is specific enough to enter the keep/revert/proposal "
            "loop. It does not claim the underlying research hypothesis is true."
        ),
    }
    patched.setdefault(
        "execution_interpretation",
        "A passed metric means the blueprint is concrete enough for a first guarded experiment review.",
    )
    return patched


def _write_experiment_note(
    *,
    artifact_dir: Path,
    experiment_id: str,
    title: str,
    tier: str,
    plan: dict[str, Any],
) -> Path:
    experiment_dir = artifact_dir / "experiments"
    experiment_dir.mkdir(parents=True, exist_ok=True)
    note = experiment_dir / f"{experiment_id}.md"
    note.write_text(
        "\n".join(
            [
                f"# {title}",
                "",
                "## Plan",
                "",
                json.dumps(plan, ensure_ascii=False, indent=2),
                "",
                "## Evaluation",
                "",
                f"Status: planned. This run compiles a {tier} plan into an inspectable experiment artifact.",
                "",
            ]
        ),
        encoding="utf-8",
    )
    return note


def _compile_plan(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    source_id: str,
    topic_id: str,
    experiment_type: str,
    tier: str,
    plan: dict[str, Any],
    analysis_artifact_id: str | None,
    plan_source: str,
    raw_extra: dict[str, Any] | None = None,
) -> tuple[str, str]:
    plan = _with_guarded_execution(experiment_type, tier, dict(plan))
    title = str(
        plan.get("title")
        or plan.get("minimal_experiment")
        or plan.get("topic_title")
        or "Research experiment"
    )[:220]
    experiment_id = f"experiment_{_digest(run_id, source_id, experiment_type, tier, title)}"
    now = utc_now()
    execution = plan.get("execution") if isinstance(plan.get("execution"), dict) else {}
    measurement_class = str(
        execution.get("measurement_class") or plan.get("measurement_class") or "implementation_validation"
    )
    raw_json = {
        "source": "experiment_loop",
        "run_id": run_id,
        "topic_id": topic_id,
        "analysis_artifact_id": analysis_artifact_id,
        "plan_source": plan_source,
        "tier": tier,
        "measurement_class": measurement_class,
        "evidence_ids": _evidence_ids(plan.get("evidence_ids")),
        **(raw_extra or {}),
    }
    conn.execute(
        """
        INSERT INTO experiment_runs
          (id, run_id, analysis_artifact_id, topic_id, status, experiment_type,
           title, plan_json, started_at, finished_at, raw_json)
        VALUES (?, ?, ?, ?, 'planned', ?, ?, ?, ?, NULL, ?)
        ON CONFLICT(id) DO UPDATE SET
          analysis_artifact_id=excluded.analysis_artifact_id,
          topic_id=excluded.topic_id,
          status='planned',
          experiment_type=excluded.experiment_type,
          title=excluded.title,
          plan_json=excluded.plan_json,
          started_at=excluded.started_at,
          finished_at=NULL,
          raw_json=excluded.raw_json
        WHERE experiment_runs.run_id=excluded.run_id
        """,
        (
            experiment_id,
            run_id,
            analysis_artifact_id,
            topic_id,
            experiment_type,
            title,
            json.dumps(plan, ensure_ascii=False, sort_keys=True),
            now,
            json.dumps(raw_json, ensure_ascii=False, sort_keys=True),
        ),
    )
    note = _write_experiment_note(
        artifact_dir=artifact_dir,
        experiment_id=experiment_id,
        title=title,
        tier=tier,
        plan=plan,
    )
    conn.execute(
        """
        INSERT INTO experiment_artifacts
          (id, experiment_run_id, artifact_type, uri, content_sha256, raw_json, created_at)
        VALUES (?, ?, 'experiment_plan_markdown', ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET uri=excluded.uri, raw_json=excluded.raw_json
        """,
        (
            f"experiment_artifact_{_digest(experiment_id, note)}",
            experiment_id,
            str(note),
            hashlib.sha256(note.read_bytes()).hexdigest(),
            json.dumps({"source": "experiment_loop", "plan_source": plan_source, "tier": tier}, ensure_ascii=False),
            now,
        ),
    )
    missing = _plan_missing_fields(plan)
    status = "blocked" if missing else "ready"
    finding = (
        f"Experiment is blocked until missing fields are resolved: {', '.join(missing)}"
        if missing
        else "Experiment plan has the minimum fields needed for a first reproducibility or extension attempt."
    )
    conn.execute(
        """
        INSERT INTO result_evaluations
          (id, experiment_run_id, status, metric_json, finding, raw_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET status=excluded.status, metric_json=excluded.metric_json, finding=excluded.finding
        """,
        (
            f"experiment_eval_{_digest(experiment_id)}",
            experiment_id,
            status,
            json.dumps(
                {
                    "measurement_class": "blueprint_validation",
                    "run_id": run_id,
                    "topic_id": topic_id,
                    "evidence_ids": _evidence_ids(plan.get("evidence_ids")),
                    "required_fields_missing": missing,
                    "readiness_score": max(0.0, 1.0 - len(missing) / 5),
                    "plan_source": plan_source,
                    "tier": tier,
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            finding,
            json.dumps(
                {
                    "source": "experiment_loop",
                    "measurement_class": "blueprint_validation",
                    "run_id": run_id,
                    "topic_id": topic_id,
                    "evidence_ids": _evidence_ids(plan.get("evidence_ids")),
                    "plan_source": plan_source,
                    "tier": tier,
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            now,
        ),
    )
    return experiment_id, status


def _plan_from_blueprint(row: sqlite3.Row) -> dict[str, Any]:
    plan = _loads(row["blueprint_json"])
    for key in ("title", "tier", "experiment_type", "dataset", "code_plan", "compute_estimate", "evaluation_metric", "falsification_criteria"):
        value = row[key] if key in row.keys() else None
        if value and not plan.get(key):
            plan[key] = value
    return plan


def run_experiment_loop(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    limit: int = 10,
    budget_points: int | None = None,
    include_persistent_blueprints: bool = True,
    topic_ids: tuple[str, ...] | list[str] | None = None,
    benchmark_profiles: tuple[str, ...] | list[str] | None = None,
) -> dict[str, Any]:
    """Compile reproduction plans and invention blueprints into experiment runs."""

    conn.row_factory = sqlite3.Row
    artifact_dir.mkdir(parents=True, exist_ok=True)
    trace_path = artifact_dir / "experiment-loop.jsonl"
    selected_topic_ids = _selected_topic_ids(
        conn,
        run_id=run_id,
        explicit_topic_ids=topic_ids,
    )
    topic_clause = ""
    topic_params: tuple[object, ...] = ()
    if selected_topic_ids:
        placeholders = ",".join("?" for _ in selected_topic_ids)
        topic_clause = f" AND topic_id IN ({placeholders})"
        topic_params = tuple(selected_topic_ids)
    rows = conn.execute(
        f"""
        SELECT *
        FROM analysis_artifacts
        WHERE status = 'pass' AND run_id=?
        {topic_clause}
        ORDER BY created_at DESC
        LIMIT ?
        """,
        (run_id, *topic_params, limit),
    ).fetchall()
    created = 0
    ready_count = 0
    blocked_count = 0
    benchmark_created = 0
    requested_benchmark_profiles = _topic_ids(benchmark_profiles)
    rows_by_topic: dict[str, sqlite3.Row] = {}
    for row in rows:
        rows_by_topic.setdefault(str(row["topic_id"]), row)
    for topic_id in selected_topic_ids:
        row = rows_by_topic.get(topic_id)
        if row is None:
            continue
        artifact_evidence_ids = _evidence_ids(row["source_event_ids_json"])
        for profile in requested_benchmark_profiles:
            if created >= limit:
                break
            plan = build_experiment_benchmark_plan(
                conn,
                profile=profile,
                topic_id=topic_id,
                evidence_ids=artifact_evidence_ids,
            )
            if plan is None:
                append_jsonl(
                    trace_path,
                    {
                        "event": "experiment_benchmark.skipped",
                        "profile": profile,
                        "topic_id": topic_id,
                        "reason": "accepted_evidence_chunks_missing",
                        "at": utc_now(),
                    },
                )
                continue
            experiment_id, status = _compile_plan(
                conn,
                run_id=run_id,
                artifact_dir=artifact_dir,
                source_id=f"benchmark:{profile}:{row['id']}",
                topic_id=topic_id,
                experiment_type="controlled_benchmark",
                tier="smoke_test",
                plan=plan,
                analysis_artifact_id=str(row["id"]),
                plan_source=f"benchmark_profile:{profile}",
                raw_extra={"benchmark_profile": profile},
            )
            created += 1
            benchmark_created += 1
            ready_count += 1 if status == "ready" else 0
            blocked_count += 1 if status == "blocked" else 0
            append_jsonl(
                trace_path,
                {
                    "event": "experiment_benchmark.compiled",
                    "profile": profile,
                    "topic_id": topic_id,
                    "experiment_run_id": experiment_id,
                    "status": status,
                    "at": utc_now(),
                },
            )
    for row in rows:
        artifact = _loads(row["artifact_json"])
        artifact_evidence_ids = _evidence_ids(row["source_event_ids_json"])
        plans: list[tuple[str, str, dict[str, Any]]] = []
        reproduction_plan = artifact.get("reproduction_plan")
        if isinstance(reproduction_plan, dict) and reproduction_plan:
            plans.append(("reproduction_plan", "reproduction_plan", reproduction_plan))
        for blueprint in artifact.get("experiment_blueprints", []):
            if isinstance(blueprint, dict) and blueprint:
                plans.append((str(blueprint.get("experiment_type") or "experiment_blueprint"), str(blueprint.get("tier") or "blueprint"), blueprint))
        if not plans:
            continue
        for experiment_type, tier, plan in plans:
            plan = _bind_authoritative_evidence(plan, artifact_evidence_ids)
            experiment_id, status = _compile_plan(
                conn,
                run_id=run_id,
                artifact_dir=artifact_dir,
                source_id=row["id"],
                topic_id=row["topic_id"],
                experiment_type=experiment_type,
                tier=tier,
                plan=plan,
                analysis_artifact_id=row["id"],
                plan_source=tier,
            )
            created += 1
            ready_count += 1 if status == "ready" else 0
            blocked_count += 1 if status == "blocked" else 0
            append_jsonl(trace_path, {"event": "experiment_run.compiled", "experiment_run_id": experiment_id, "status": status, "at": utc_now()})

    persistent_created = 0
    budget_used = 0
    if include_persistent_blueprints and created < limit and selected_topic_ids:
        placeholders = ",".join("?" for _ in selected_topic_ids)
        blueprint_rows = conn.execute(
            f"""
            SELECT DISTINCT eb.*
            FROM experiment_blueprints eb
            LEFT JOIN research_ideas ri ON ri.id=eb.research_idea_id
            LEFT JOIN research_action_items rai
              ON rai.target_ref_type='experiment_blueprint' AND rai.target_ref_id=eb.id
            LEFT JOIN research_institute_cycles ric ON ric.id=rai.cycle_id
            WHERE (ri.run_id=? OR ric.run_id=?)
              AND eb.topic_id IN ({placeholders})
              AND (eb.status IN ('candidate', 'queued')
               OR (
                    eb.status = 'blocked_rejected'
                AND (
                    lower(COALESCE(eb.tier, '')) LIKE '%smoke%'
                    OR lower(COALESCE(eb.experiment_type, '')) LIKE '%minimal_validation%'
                    OR lower(COALESCE(eb.experiment_type, '')) LIKE '%validation%'
                )
              ))
            ORDER BY
              CASE eb.tier
                WHEN 'smoke_test' THEN 0
                WHEN 'reproduction' THEN 1
                WHEN 'ablation' THEN 2
                WHEN 'extension' THEN 3
                WHEN 'new_benchmark' THEN 4
                WHEN 'system_build' THEN 5
                ELSE 6
              END,
              eb.updated_at ASC
            LIMIT ?
            """,
            (run_id, run_id, *selected_topic_ids, limit - created),
        ).fetchall()
        for row in blueprint_rows:
            cost = _blueprint_cost(str(row["tier"] or ""), str(row["experiment_type"] or ""))
            if budget_points is not None and budget_used + cost > budget_points:
                append_jsonl(
                    trace_path,
                    {
                        "event": "experiment_blueprint.deferred",
                        "blueprint_id": row["id"],
                        "reason": "budget_exhausted",
                        "cost": cost,
                        "budget_used": budget_used,
                        "budget_points": budget_points,
                        "at": utc_now(),
                    },
                )
                continue
            budget_used += cost
            plan = _plan_from_blueprint(row)
            plan = _with_guarded_execution(row["experiment_type"], row["tier"], dict(plan))
            experiment_id, status = _compile_plan(
                conn,
                run_id=run_id,
                artifact_dir=artifact_dir,
                source_id=row["id"],
                topic_id=row["topic_id"],
                experiment_type=row["experiment_type"],
                tier=row["tier"],
                plan=plan,
                analysis_artifact_id=None,
                plan_source="persistent_blueprint",
                raw_extra={"blueprint_id": row["id"], "cost": cost},
            )
            now = utc_now()
            conn.execute(
                """
                UPDATE experiment_blueprints
                SET status=?, blueprint_json=?, updated_at=?
                WHERE id=?
                """,
                (
                    "compiled_blocked" if status == "blocked" else "compiled_ready",
                    json.dumps(plan, ensure_ascii=False, sort_keys=True),
                    now,
                    row["id"],
                ),
            )
            created += 1
            persistent_created += 1
            ready_count += 1 if status == "ready" else 0
            blocked_count += 1 if status == "blocked" else 0
            append_jsonl(
                trace_path,
                {
                    "event": "experiment_blueprint.compiled",
                    "blueprint_id": row["id"],
                    "experiment_run_id": experiment_id,
                    "status": status,
                    "cost": cost,
                    "at": now,
                },
            )
    conn.commit()
    result = {
        "status": "pass",
        "experiment_count": created,
        "benchmark_experiment_count": benchmark_created,
        "benchmark_profiles": list(requested_benchmark_profiles),
        "persistent_blueprint_count": persistent_created,
        "ready_count": ready_count,
        "blocked_count": blocked_count,
        "budget_used": budget_used,
        "budget_points": budget_points,
        "selected_topic_ids": list(selected_topic_ids),
    }
    append_jsonl(trace_path, {"event": "experiment_loop.completed", **result, "at": utc_now()})
    return result
