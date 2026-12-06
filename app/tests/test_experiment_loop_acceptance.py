from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.runtime.experiment_loop_acceptance import run_experiment_loop_acceptance
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import append_jsonl, utc_now, write_json


def _rich_plan(*, mode: str = "deterministic_metric") -> dict[str, object]:
    execution: dict[str, object]
    if mode == "deterministic_metric":
        execution = {
            "mode": "deterministic_metric",
            "metric_name": "score",
            "baseline_score": 0.4,
            "candidate_score": 0.72,
            "minimum_delta": 0.1,
        }
    else:
        execution = {
            "mode": "python_script_smoke_test",
            "timeout_seconds": 5,
            "entrypoint": "run_experiment.py",
            "files": [
                {
                    "path": "run_experiment.py",
                    "content": (
                        "import json\n"
                        "delta = 0.18\n"
                        "open('metrics.json', 'w', encoding='utf-8').write(json.dumps({'delta': delta, 'passed': True}))\n"
                    ),
                }
            ],
            "expected_metrics_file": "metrics.json",
            "pass_condition": {"metric": "delta", "op": ">=", "value": 0.05},
        }
    return {
        "title": "Artifact-grounded verifier loop smoke experiment",
        "dataset": "10 fixture reasoning tasks and baseline logs",
        "code_plan": "Run a candidate verifier loop against a baseline and record metric deltas.",
        "compute_estimate": "Local CPU, under one minute for the smoke run.",
        "evaluation_metric": "score_delta",
        "minimal_experiment": "Compare candidate and baseline scores on a tiny deterministic fixture.",
        "falsification_criteria": "No metric improvement over the configured baseline threshold.",
        "execution": execution,
    }


def _write_experiment_loop_run(runtime: Path, run_id: str = "experiment_loop_acceptance_run") -> Path:
    run_dir = runtime / "artifacts" / "runs" / "2026-06-13" / run_id
    run_dir.mkdir(parents=True)
    db = run_dir / "run.sqlite"
    init_sqlite(db)
    now = utc_now()
    plan = _rich_plan()
    execution_artifact = run_dir / "experiment-executions" / "experiment_acceptance_metric.experiment_execution_result_json.json"
    decision_proposal = runtime / "artifacts" / "evolution" / "experiment-decisions" / "experiment_decision_acceptance.json"
    write_json(
        execution_artifact,
        {
            "experiment_run_id": "experiment_acceptance_metric",
            "run_id": run_id,
            "title": plan["title"],
            "status": "passed",
            "metrics": {
                "execution_mode": "deterministic_metric",
                "metric_name": "score",
                "baseline_score": 0.4,
                "candidate_score": 0.72,
                "delta": 0.32,
                "minimum_delta": 0.1,
                "passed_threshold": True,
            },
            "executed_at": now,
        },
    )
    result_path = run_dir / "experiments" / run_id / "result.json"
    write_json(
        result_path,
        {
            "status": "pass",
            "run_id": run_id,
            "inspected": 1,
            "executed_count": 1,
            "passed_count": 1,
            "failed_count": 0,
            "guardrail_blocked_count": 0,
            "deferred_count": 0,
            "budget_used": 1,
            "budget_points": 4,
        },
    )
    append_jsonl(
        run_dir / "experiment-loop.jsonl",
        {
            "event": "experiment_blueprint.compiled",
            "blueprint_id": "blueprint_acceptance_metric",
            "experiment_run_id": "experiment_acceptance_metric",
            "status": "ready",
            "cost": 1,
            "at": now,
        },
    )
    append_jsonl(
        run_dir / "experiment-loop.jsonl",
        {
            "event": "experiment_loop.completed",
            "status": "pass",
            "experiment_count": 1,
            "persistent_blueprint_count": 1,
            "ready_count": 1,
            "blocked_count": 0,
            "budget_used": 1,
            "budget_points": 4,
            "at": now,
        },
    )
    append_jsonl(
        run_dir / "experiment-executor.jsonl",
        {
            "event": "experiment_execution.completed",
            "experiment_run_id": "experiment_acceptance_metric",
            "status": "passed",
            "cost": 1,
            "at": now,
        },
    )
    append_jsonl(
        run_dir / "experiment-executor.jsonl",
        {
            "event": "experiment_executor.completed",
            "status": "pass",
            "run_id": run_id,
            "inspected": 1,
            "executed_count": 1,
            "passed_count": 1,
            "failed_count": 0,
            "guardrail_blocked_count": 0,
            "deferred_count": 0,
            "budget_used": 1,
            "budget_points": 4,
            "at": now,
        },
    )
    with sqlite3.connect(db) as conn:
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_experiment_acceptance', 'Experiment acceptance', 'active', 'p0', '{}', ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO research_ideas
              (id, topic_id, run_id, title, status, innovation_score, evidence_ids_json,
               idea_json, created_at, updated_at)
            VALUES ('idea_experiment_acceptance', 'topic_experiment_acceptance', ?, 'Verifier loop experiment',
                    'candidate', 0.82, '["norm_signal"]', ?, ?, ?)
            """,
            (
                run_id,
                json.dumps({"experiment_blueprints": [plan], "invention_hypotheses": [{"title": "Verifier loop improves recovery"}]}, ensure_ascii=False),
                now,
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO experiment_blueprints
              (id, topic_id, research_idea_id, tier, experiment_type, title, status,
               dataset, code_plan, compute_estimate, evaluation_metric, falsification_criteria,
               blueprint_json, created_at, updated_at)
            VALUES ('blueprint_acceptance_metric', 'topic_experiment_acceptance', 'idea_experiment_acceptance',
                    'smoke_test', 'smoke_test', ?, 'validated_proposal', ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                plan["title"],
                plan["dataset"],
                plan["code_plan"],
                plan["compute_estimate"],
                plan["evaluation_metric"],
                plan["falsification_criteria"],
                json.dumps(plan, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO experiment_runs
              (id, run_id, analysis_artifact_id, topic_id, status, experiment_type,
               title, plan_json, started_at, finished_at, raw_json)
            VALUES ('experiment_acceptance_metric', ?, NULL, 'topic_experiment_acceptance',
                    'executed_passed', 'smoke_test', ?, ?, ?, ?,
                    '{"source": "experiment_loop", "plan_source": "persistent_blueprint", "blueprint_id": "blueprint_acceptance_metric"}')
            """,
            (run_id, plan["title"], json.dumps(plan, ensure_ascii=False, sort_keys=True), now, now),
        )
        conn.execute(
            """
            INSERT INTO result_evaluations
              (id, experiment_run_id, status, metric_json, finding, raw_json, created_at)
            VALUES ('evaluation_acceptance_metric', 'experiment_acceptance_metric', 'passed', ?,
                    'Deterministic metric passed with a clear delta.', ?, ?)
            """,
            (
                json.dumps(
                    {
                        "execution_mode": "deterministic_metric",
                        "metric_name": "score",
                        "baseline_score": 0.4,
                        "candidate_score": 0.72,
                        "delta": 0.32,
                        "minimum_delta": 0.1,
                        "passed_threshold": True,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ),
                json.dumps({"source": "guarded_experiment_executor", "mode": "deterministic_metric"}, ensure_ascii=False),
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO experiment_artifacts
              (id, experiment_run_id, artifact_type, uri, content_sha256, raw_json, created_at)
            VALUES ('artifact_acceptance_metric', 'experiment_acceptance_metric',
                    'experiment_execution_result_json', ?, 'sha256-fixture',
                    '{"source": "guarded_experiment_executor"}', ?)
            """,
            (str(execution_artifact), now),
        )
        write_json(
            decision_proposal,
            {
                "status": "proposal",
                "proposalType": "experiment_decision",
                "proposalId": "experiment_decision_acceptance",
                "experimentRunId": "experiment_acceptance_metric",
                "decision": "keep_proposal",
                "metrics": {"passed_threshold": True, "delta": 0.32},
                "requiresHumanApproval": True,
                "productionMutationAllowed": False,
            },
        )
        conn.execute(
            """
            INSERT INTO experiment_decisions
              (id, experiment_run_id, topic_id, decision_type, status, metric_json,
               rationale, proposal_uri, raw_json, created_at, updated_at)
            VALUES ('decision_acceptance_metric', 'experiment_acceptance_metric',
                    'topic_experiment_acceptance', 'keep_proposal', 'proposal', ?,
                    'keep_proposal: candidate_improves_metric', ?, ?, ?, ?)
            """,
            (
                json.dumps({"passed_threshold": True, "delta": 0.32}, ensure_ascii=False, sort_keys=True),
                str(decision_proposal),
                json.dumps({"proposalType": "experiment_decision"}, ensure_ascii=False),
                now,
                now,
            ),
        )
    return run_dir


def test_experiment_loop_acceptance_writes_pass_artifact(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = _write_experiment_loop_run(runtime)

    result = run_experiment_loop_acceptance(
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "portable_pc"},
        timestamp="2026-06-13T10:40:00Z",
        run_id=run_dir.name,
        min_executed=1,
        min_passed=1,
    )

    assert result["status"] == "pass"
    assert result["runArtifactDir"] == str(run_dir)
    assert result["artifactPath"].endswith("artifacts/deployment/experiment-loop-acceptance-20260613T104000Z.json")
    checks = {check["id"]: check["status"] for check in result["checks"]}
    assert checks == {
        "experiment_loop.summary": "pass",
        "experiment_loop.compile_trace": "pass",
        "experiment_loop.executor_trace": "pass",
        "experiment_loop.sqlite": "pass",
        "experiment_loop.blueprint_specificity": "pass",
        "experiment_loop.execution_results": "pass",
        "experiment_loop.evaluations": "pass",
        "experiment_loop.artifacts": "pass",
        "experiment_loop.guardrails": "pass",
        "experiment_loop.decisions": "pass",
    }
    persisted = json.loads(Path(result["artifactPath"]).read_text(encoding="utf-8"))
    assert persisted["summary"]["executedCount"] == 1
    assert persisted["summary"]["passedCount"] == 1


def test_experiment_loop_acceptance_fails_when_summary_pass_but_no_execution_evidence(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = _write_experiment_loop_run(runtime, run_id="shallow_experiment_loop_run")
    (run_dir / "experiment-executor.jsonl").unlink()
    with sqlite3.connect(run_dir / "run.sqlite") as conn:
        conn.execute("DELETE FROM experiment_artifacts")
        conn.execute("UPDATE experiment_runs SET status = 'planned', finished_at = NULL")

    result = run_experiment_loop_acceptance(
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "portable_pc"},
        timestamp="2026-06-13T10:41:00Z",
        run_id=run_dir.name,
        min_executed=1,
        min_passed=1,
    )

    assert result["status"] == "fail"
    checks = {check["id"]: check for check in result["checks"]}
    assert checks["experiment_loop.executor_trace"]["status"] == "fail"
    assert checks["experiment_loop.execution_results"]["status"] == "fail"
    assert checks["experiment_loop.artifacts"]["status"] == "fail"
