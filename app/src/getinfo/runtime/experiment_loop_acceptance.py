from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Mapping

from getinfo.intelligence.experiment_executor import SAFE_EXECUTION_MODES
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import read_jsonl, utc_now, write_json


REQUIRED_PLAN_FIELDS = (
    "dataset",
    "code_plan",
    "compute_estimate",
    "evaluation_metric",
    "minimal_experiment",
    "falsification_criteria",
)


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _status(checks: list[dict[str, Any]]) -> str:
    return "fail" if any(check.get("status") == "fail" for check in checks) else "pass"


def _pass(check_id: str, **payload: Any) -> dict[str, Any]:
    return {"id": check_id, "status": "pass", **payload}


def _fail(check_id: str, reason: str, **payload: Any) -> dict[str, Any]:
    return {"id": check_id, "status": "fail", "reason": reason, **payload}


def _load_json(path: Path | None) -> dict[str, Any]:
    if path is None or not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"_load_error": exc.__class__.__name__}
    return payload if isinstance(payload, dict) else {"_load_error": "not_object"}


def _load_embedded_json(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if not isinstance(value, str):
        return {}
    try:
        payload = json.loads(value)
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _resolve_artifact_path(repo: Path, run_dir: Path, raw: Any) -> Path:
    path = Path(str(raw or ""))
    if path.is_absolute():
        return path
    run_relative = run_dir / path
    if run_relative.exists():
        return run_relative
    return repo / path


def _run_dir_candidates(artifact_root: Path, *, run_id: str | None = None) -> list[Path]:
    if not artifact_root.exists():
        return []
    dirs = [path.parents[2] for path in artifact_root.glob("*/*/experiments/*/result.json")]
    if run_id:
        dirs = [path for path in dirs if path.name == run_id]
    return sorted(dirs, key=lambda path: (path / "experiments" / path.name / "result.json").stat().st_mtime, reverse=True)


def _latest_run_dir(artifact_root: Path, *, run_id: str | None = None) -> Path | None:
    candidates = _run_dir_candidates(artifact_root, run_id=run_id)
    return candidates[0] if candidates else None


def _check_summary(
    summary: dict[str, Any],
    path: Path | None,
    *,
    min_executed: int,
    min_passed: int,
) -> dict[str, Any]:
    if path is None or not path.exists():
        return _fail("experiment_loop.summary", "experiment executor result.json is missing")
    if summary.get("_load_error"):
        return _fail("experiment_loop.summary", f"summary could not be loaded: {summary['_load_error']}", path=str(path))
    failures: list[str] = []
    if summary.get("status") != "pass":
        failures.append("status is not pass")
    if _as_int(summary.get("executed_count")) < min_executed:
        failures.append(f"executed_count below {min_executed}")
    if _as_int(summary.get("passed_count")) < min_passed:
        failures.append(f"passed_count below {min_passed}")
    if _as_int(summary.get("failed_count")) > 0:
        failures.append("failed_count is nonzero")
    payload = {
        "path": str(path),
        "executedCount": _as_int(summary.get("executed_count")),
        "passedCount": _as_int(summary.get("passed_count")),
        "failedCount": _as_int(summary.get("failed_count")),
        "guardrailBlockedCount": _as_int(summary.get("guardrail_blocked_count")),
        "budgetUsed": _as_int(summary.get("budget_used")),
        "budgetPoints": _as_int(summary.get("budget_points")),
    }
    if failures:
        return _fail("experiment_loop.summary", "; ".join(failures), **payload)
    return _pass("experiment_loop.summary", **payload)


def _check_compile_trace(run_dir: Path | None) -> dict[str, Any]:
    if run_dir is None:
        return _fail("experiment_loop.compile_trace", "no run directory was found")
    path = run_dir / "experiment-loop.jsonl"
    if not path.exists():
        return _fail("experiment_loop.compile_trace", "experiment-loop.jsonl is missing", path=str(path))
    rows = read_jsonl(path)
    compiled = [
        row
        for row in rows
        if row.get("event") in {"experiment_run.compiled", "experiment_blueprint.compiled"}
    ]
    completed = [row for row in rows if row.get("event") == "experiment_loop.completed"]
    if not compiled:
        return _fail("experiment_loop.compile_trace", "no experiment compilation event was recorded", path=str(path))
    if not completed:
        return _fail("experiment_loop.compile_trace", "completion event is missing", path=str(path))
    if completed[-1].get("status") != "pass":
        return _fail("experiment_loop.compile_trace", "latest completion status is not pass", path=str(path))
    return _pass("experiment_loop.compile_trace", path=str(path), compiledCount=len(compiled), completedCount=len(completed))


def _check_executor_trace(run_dir: Path | None, *, min_executed: int, min_passed: int) -> dict[str, Any]:
    if run_dir is None:
        return _fail("experiment_loop.executor_trace", "no run directory was found")
    path = run_dir / "experiment-executor.jsonl"
    if not path.exists():
        return _fail("experiment_loop.executor_trace", "experiment-executor.jsonl is missing", path=str(path))
    rows = read_jsonl(path)
    executed = [row for row in rows if row.get("event") == "experiment_execution.completed"]
    completed = [row for row in rows if row.get("event") == "experiment_executor.completed"]
    passed = [row for row in executed if row.get("status") == "passed"]
    if len(executed) < min_executed:
        return _fail("experiment_loop.executor_trace", f"fewer than {min_executed} completed execution events", path=str(path), executedCount=len(executed))
    if len(passed) < min_passed:
        return _fail("experiment_loop.executor_trace", f"fewer than {min_passed} passed execution events", path=str(path), passedCount=len(passed))
    if not completed:
        return _fail("experiment_loop.executor_trace", "executor completion event is missing", path=str(path))
    if completed[-1].get("status") != "pass":
        return _fail("experiment_loop.executor_trace", "latest executor completion status is not pass", path=str(path))
    return _pass("experiment_loop.executor_trace", path=str(path), executedCount=len(executed), passedCount=len(passed), completedCount=len(completed))


def _sqlite_summary(db_path: Path, *, run_id: str | None = None) -> dict[str, Any]:
    if not db_path.exists():
        return {"exists": False, "error": "missing"}
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            blueprints = [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT id, tier, title, status, dataset, code_plan, compute_estimate,
                           evaluation_metric, falsification_criteria, blueprint_json
                    FROM experiment_blueprints
                    ORDER BY id
                    """
                ).fetchall()
            ]
            run_query = """
                    SELECT id, run_id, status, experiment_type, title, plan_json, finished_at, raw_json
                    FROM experiment_runs
                    ORDER BY started_at, id
                    """
            run_params: tuple[Any, ...] = ()
            if run_id:
                run_query = """
                    SELECT id, run_id, status, experiment_type, title, plan_json, finished_at, raw_json
                    FROM experiment_runs
                    WHERE run_id = ?
                    ORDER BY started_at, id
                    """
                run_params = (run_id,)
            runs = [
                dict(row)
                for row in conn.execute(run_query, run_params).fetchall()
            ]
            run_ids = {row["id"] for row in runs}
            evaluations = [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT id, experiment_run_id, status, metric_json, finding, raw_json
                    FROM result_evaluations
                    ORDER BY id
                    """
                ).fetchall()
                if row["experiment_run_id"] in run_ids
            ]
            decisions = [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT id, experiment_run_id, decision_type, status, proposal_uri, raw_json
                    FROM experiment_decisions
                    ORDER BY id
                    """
                ).fetchall()
                if row["experiment_run_id"] in run_ids
            ]
            artifacts = [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT id, experiment_run_id, artifact_type, uri, raw_json
                    FROM experiment_artifacts
                    ORDER BY id
                    """
                ).fetchall()
                if row["experiment_run_id"] in run_ids
            ]
    except Exception as exc:
        return {"exists": True, "error": exc.__class__.__name__}
    return {
        "exists": True,
        "blueprintCount": len(blueprints),
        "runCount": len(runs),
        "evaluationCount": len(evaluations),
        "artifactCount": len(artifacts),
        "blueprints": blueprints,
        "runs": runs,
        "evaluations": evaluations,
        "decisions": decisions,
        "artifacts": artifacts,
    }


def _check_sqlite(db_path: Path, summary: dict[str, Any], *, min_executed: int) -> dict[str, Any]:
    if not summary.get("exists"):
        return _fail("experiment_loop.sqlite", "run.sqlite is missing", path=str(db_path))
    if summary.get("error"):
        return _fail("experiment_loop.sqlite", f"run.sqlite could not be inspected: {summary['error']}", path=str(db_path))
    executed = [run for run in summary.get("runs", []) if str(run.get("status") or "").startswith("executed_")]
    failures: list[str] = []
    if int(summary.get("runCount") or 0) < min_executed:
        failures.append(f"experiment_runs below {min_executed}")
    if len(executed) < min_executed:
        failures.append(f"executed experiment_runs below {min_executed}")
    if int(summary.get("evaluationCount") or 0) < min_executed:
        failures.append(f"result_evaluations below {min_executed}")
    if int(summary.get("artifactCount") or 0) < min_executed:
        failures.append(f"experiment_artifacts below {min_executed}")
    payload = {
        "path": str(db_path),
        "blueprintCount": int(summary.get("blueprintCount") or 0),
        "runCount": int(summary.get("runCount") or 0),
        "executedRunCount": len(executed),
        "evaluationCount": int(summary.get("evaluationCount") or 0),
        "artifactCount": int(summary.get("artifactCount") or 0),
    }
    if failures:
        return _fail("experiment_loop.sqlite", "; ".join(failures), **payload)
    return _pass("experiment_loop.sqlite", **payload)


def _check_blueprint_specificity(summary: dict[str, Any]) -> dict[str, Any]:
    failures: list[str] = []
    checked = 0
    linked_blueprint_ids = {
        str(raw.get("blueprint_id"))
        for run in summary.get("runs", [])
        for raw in [_load_embedded_json(run.get("raw_json"))]
        if raw.get("blueprint_id")
    }
    for blueprint in summary.get("blueprints", []):
        blueprint_id = str(blueprint.get("id") or "unknown")
        if linked_blueprint_ids and blueprint_id not in linked_blueprint_ids:
            continue
        status = str(blueprint.get("status") or "")
        if status not in {"compiled_ready", "validated_proposal"}:
            continue
        plan = _load_embedded_json(blueprint.get("blueprint_json"))
        merged = dict(plan)
        for key in REQUIRED_PLAN_FIELDS:
            value = blueprint.get(key)
            if str(value or "").strip():
                merged[key] = value
        missing = [field for field in REQUIRED_PLAN_FIELDS if not str(merged.get(field) or "").strip()]
        if missing:
            failures.append(f"{blueprint_id} missing {', '.join(missing)}")
        if status not in {
            "compiled_ready",
            "validated_proposal",
        }:
            failures.append(f"{blueprint_id} has unexpected status {blueprint.get('status')}")
        checked += 1
    if checked == 0:
        return _pass("experiment_loop.blueprint_specificity", checkedBlueprints=0)
    if failures:
        return _fail("experiment_loop.blueprint_specificity", "; ".join(failures[:5]), checkedBlueprints=checked)
    return _pass("experiment_loop.blueprint_specificity", checkedBlueprints=checked)


def _check_execution_results(summary: dict[str, Any], *, min_executed: int, min_passed: int) -> dict[str, Any]:
    runs = summary.get("runs", [])
    executed = [run for run in runs if str(run.get("status") or "").startswith("executed_")]
    passed = [run for run in runs if run.get("status") == "executed_passed"]
    unfinished = [run.get("id") for run in runs if str(run.get("status") or "").startswith("executed_") and not run.get("finished_at")]
    failures: list[str] = []
    if len(executed) < min_executed:
        failures.append(f"executed runs below {min_executed}")
    if len(passed) < min_passed:
        failures.append(f"passed runs below {min_passed}")
    if unfinished:
        failures.append(f"executed runs missing finished_at: {', '.join(map(str, unfinished[:3]))}")
    for run in executed:
        plan = _load_embedded_json(run.get("plan_json"))
        missing = [field for field in REQUIRED_PLAN_FIELDS if not str(plan.get(field) or "").strip()]
        if missing:
            failures.append(f"{run.get('id')} plan missing {', '.join(missing)}")
        execution = plan.get("execution") if isinstance(plan.get("execution"), dict) else {}
        if str(execution.get("mode") or "").lower() not in SAFE_EXECUTION_MODES:
            failures.append(f"{run.get('id')} uses unsafe or unsupported execution mode")
    if failures:
        return _fail("experiment_loop.execution_results", "; ".join(failures[:6]), executedCount=len(executed), passedCount=len(passed))
    return _pass("experiment_loop.execution_results", executedCount=len(executed), passedCount=len(passed))


def _check_evaluations(summary: dict[str, Any], *, min_passed: int) -> dict[str, Any]:
    failures: list[str] = []
    passed = 0
    for row in summary.get("evaluations", []):
        evaluation_id = str(row.get("id") or "unknown")
        metrics = _load_embedded_json(row.get("metric_json"))
        if row.get("status") == "passed":
            passed += 1
            if not metrics.get("passed_threshold"):
                failures.append(f"{evaluation_id} passed without passed_threshold")
            if not str(metrics.get("execution_mode") or "").strip():
                failures.append(f"{evaluation_id} missing execution_mode")
            if not str(row.get("finding") or "").strip():
                failures.append(f"{evaluation_id} missing finding")
    if passed < min_passed:
        failures.append(f"passed evaluations below {min_passed}")
    if failures:
        return _fail("experiment_loop.evaluations", "; ".join(failures[:5]), passedEvaluationCount=passed)
    return _pass("experiment_loop.evaluations", passedEvaluationCount=passed)


def _check_artifacts(repo: Path, run_dir: Path, summary: dict[str, Any], *, min_executed: int) -> dict[str, Any]:
    execution_artifacts = [
        artifact
        for artifact in summary.get("artifacts", [])
        if artifact.get("artifact_type") == "experiment_execution_result_json"
    ]
    failures: list[str] = []
    for artifact in execution_artifacts:
        path = _resolve_artifact_path(repo, run_dir, artifact.get("uri"))
        if not path.exists():
            failures.append(f"{artifact.get('id')} artifact path is missing: {path}")
            continue
        payload = _load_json(path)
        if payload.get("status") not in {"passed", "failed"}:
            failures.append(f"{artifact.get('id')} execution artifact has invalid status")
        if not isinstance(payload.get("metrics"), dict) or not payload["metrics"]:
            failures.append(f"{artifact.get('id')} execution artifact missing metrics")
    if len(execution_artifacts) < min_executed:
        failures.append(f"execution artifacts below {min_executed}")
    if failures:
        return _fail("experiment_loop.artifacts", "; ".join(failures[:5]), executionArtifactCount=len(execution_artifacts))
    return _pass("experiment_loop.artifacts", executionArtifactCount=len(execution_artifacts))


def _check_guardrails(summary: dict[str, Any]) -> dict[str, Any]:
    failures: list[str] = []
    blocked_runs = [run for run in summary.get("runs", []) if run.get("status") == "blocked_guardrail"]
    for run in summary.get("runs", []):
        plan = _load_embedded_json(run.get("plan_json"))
        execution = plan.get("execution") if isinstance(plan.get("execution"), dict) else {}
        mode = str(execution.get("mode") or "").lower()
        if mode and mode not in SAFE_EXECUTION_MODES and run.get("status") != "blocked_guardrail":
            failures.append(f"{run.get('id')} unsafe mode was not blocked: {mode}")
    if failures:
        return _fail("experiment_loop.guardrails", "; ".join(failures[:5]), blockedGuardrailCount=len(blocked_runs))
    return _pass("experiment_loop.guardrails", blockedGuardrailCount=len(blocked_runs), safeExecutionModes=sorted(SAFE_EXECUTION_MODES))


def _check_decisions(repo: Path, run_dir: Path, summary: dict[str, Any], *, min_passed: int) -> dict[str, Any]:
    decisions = summary.get("decisions", [])
    keep = [row for row in decisions if row.get("decision_type") == "keep_proposal"]
    failures: list[str] = []
    if len(keep) < min_passed:
        failures.append(f"keep proposals below {min_passed}")
    for row in decisions:
        decision_type = str(row.get("decision_type") or "")
        if decision_type not in {"keep_proposal", "revert_recommended", "blocked_rejected", "needs_review"}:
            failures.append(f"{row.get('id')} has invalid decision_type {decision_type}")
        if row.get("status") != "proposal":
            failures.append(f"{row.get('id')} is not a proposal")
        path = _resolve_artifact_path(repo, run_dir, row.get("proposal_uri"))
        if not path.exists():
            failures.append(f"{row.get('id')} proposal path is missing: {path}")
            continue
        payload = _load_json(path)
        if payload.get("requiresHumanApproval") is not True:
            failures.append(f"{row.get('id')} proposal does not require human approval")
        if payload.get("productionMutationAllowed") is not False:
            failures.append(f"{row.get('id')} proposal allows production mutation")
    if not decisions:
        failures.append("no experiment decisions were recorded")
    if failures:
        return _fail("experiment_loop.decisions", "; ".join(failures[:5]), decisionCount=len(decisions), keepProposalCount=len(keep))
    return _pass("experiment_loop.decisions", decisionCount=len(decisions), keepProposalCount=len(keep))


def run_experiment_loop_acceptance(
    *,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    run_id: str | None = None,
    timestamp: str | None = None,
    min_executed: int = 1,
    min_passed: int = 1,
) -> dict[str, Any]:
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo)
    created_at = timestamp or utc_now()
    run_dir = _latest_run_dir(profile.paths["artifacts"], run_id=run_id)
    summary_path = (run_dir / "experiments" / run_dir.name / "result.json") if run_dir is not None else None
    result_summary = _load_json(summary_path)
    db_path = run_dir / "run.sqlite" if run_dir is not None else profile.paths["artifacts"] / "missing-run.sqlite"
    sqlite_summary = _sqlite_summary(db_path, run_id=run_dir.name if run_dir is not None else run_id)

    checks = [
        _check_summary(result_summary, summary_path, min_executed=min_executed, min_passed=min_passed),
        _check_compile_trace(run_dir),
        _check_executor_trace(run_dir, min_executed=min_executed, min_passed=min_passed),
        _check_sqlite(db_path, sqlite_summary, min_executed=min_executed),
        _check_blueprint_specificity(sqlite_summary),
        _check_execution_results(sqlite_summary, min_executed=min_executed, min_passed=min_passed),
        _check_evaluations(sqlite_summary, min_passed=min_passed),
        _check_artifacts(repo, run_dir or repo, sqlite_summary, min_executed=min_executed),
        _check_guardrails(sqlite_summary),
        _check_decisions(repo, run_dir or repo, sqlite_summary, min_passed=min_passed),
    ]
    status = _status(checks)
    deployment_dir = profile.paths["home"] / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True, exist_ok=True)
    artifact_path = deployment_dir / f"experiment-loop-acceptance-{_artifact_stamp(created_at)}.json"
    summary = {
        "executedCount": _as_int(result_summary.get("executed_count")),
        "passedCount": _as_int(result_summary.get("passed_count")),
        "failedCount": _as_int(result_summary.get("failed_count")),
        "blueprintCount": int(sqlite_summary.get("blueprintCount") or 0),
        "runCount": int(sqlite_summary.get("runCount") or 0),
        "evaluationCount": int(sqlite_summary.get("evaluationCount") or 0),
        "decisionCount": len(sqlite_summary.get("decisions", [])),
        "artifactCount": int(sqlite_summary.get("artifactCount") or 0),
    }
    payload = {
        "status": status,
        "createdAt": created_at,
        "profile": profile.name,
        "repoRoot": str(repo),
        "runArtifactDir": str(run_dir) if run_dir is not None else None,
        "summary": summary,
        "checks": checks,
    }
    write_json(artifact_path, payload)
    return {**payload, "artifactPath": str(artifact_path)}
