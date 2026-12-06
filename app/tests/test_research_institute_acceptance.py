from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.runtime.research_institute_acceptance import run_research_institute_acceptance
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import append_jsonl, utc_now, write_json


def _write_institute_run(runtime: Path, run_id: str = "research_institute_acceptance_run", *, shallow: bool = False) -> Path:
    run_dir = runtime / "artifacts" / "runs" / "2026-06-15" / run_id
    run_dir.mkdir(parents=True)
    status = "pass"
    portfolio_score = 20.0 if shallow else 77.5
    portfolio = [
        {
            "topic_id": "topic_world_models",
            "topic_title": "World model evaluation",
            "status": "needs_exploration" if shallow else "ready_for_experiment",
            "score": portfolio_score,
            "thesis": "World model progress depends on controllable evaluation",
            "next_action": {
                "type": "execute_hypothesis_stress_test",
                "target_ref_type": "exploration_task",
                "target_ref_id": "task_world_model_stress",
            },
        }
    ]
    actions = [
        {
            "id": "action_world_model",
            "topic_id": "topic_world_models",
            "action_type": "execute_hypothesis_stress_test",
            "status": "queued",
            "title": "Stress-test world-model evaluation hypothesis",
        }
    ]
    write_json(
        run_dir / "research-institute-cycle.json",
        {
            "schemaVersion": 1,
            "status": status,
            "run_id": run_id,
            "cycle_id": "cycle_world_models",
            "summary": {
                "selected_topic_count": 1,
                "portfolio_item_count": len(portfolio),
                "action_count": len(actions),
                "created_blueprints": 1,
                "created_exploration_tasks": 1,
                "created_forecasts": 1,
            },
            "portfolio": portfolio,
            "actions": actions,
        },
    )
    append_jsonl(
        run_dir / "research-institute-loop.jsonl",
        {
            "event": "research_institute.portfolio_item",
            "cycle_id": "cycle_world_models",
            "topic_id": "topic_world_models",
            "status": portfolio[0]["status"],
            "score": portfolio_score,
        },
    )
    append_jsonl(
        run_dir / "research-institute-loop.jsonl",
        {
            "event": "research_institute.completed",
            "status": status,
            "portfolio_item_count": len(portfolio),
            "action_count": len(actions),
        },
    )
    db = run_dir / "run.sqlite"
    init_sqlite(db)
    now = utc_now()
    with sqlite3.connect(db) as conn:
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_world_models', 'World model evaluation', 'active', 'p0', '{}', ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO research_institute_cycles
              (id, run_id, cycle_type, status, selected_topics_json, portfolio_json,
               action_summary_json, artifact_path, created_at, updated_at)
            VALUES ('cycle_world_models', ?, 'private_research_institute_loop', 'pass',
                    '[]', ?, '{"action_count": 1}', ?, ?, ?)
            """,
            (run_id, json.dumps(portfolio), str(run_dir / "research-institute-cycle.json"), now, now),
        )
        conn.execute(
            """
            INSERT INTO hypothesis_portfolio_items
              (id, cycle_id, topic_id, hypothesis_id, research_idea_id, status, score,
               thesis, evidence_ids_json, next_action_json, created_at, updated_at)
            VALUES ('portfolio_world_models', 'cycle_world_models', 'topic_world_models',
                    'hyp_world_models', NULL, ?, ?,
                    'World model progress depends on controllable evaluation',
                    '["ne_world_model"]', ?, ?, ?)
            """,
            (
                portfolio[0]["status"],
                portfolio_score,
                json.dumps(portfolio[0]["next_action"]),
                now,
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO research_action_items
              (id, cycle_id, topic_id, action_type, status, priority, target_ref_type,
               target_ref_id, action_json, created_at, updated_at)
            VALUES ('action_world_model', 'cycle_world_models', 'topic_world_models',
                    'execute_hypothesis_stress_test', 'queued', 'p0',
                    'exploration_task', 'task_world_model_stress',
                    '{"title": "Stress-test world-model evaluation hypothesis"}',
                    ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO experiment_blueprints
              (id, topic_id, research_idea_id, tier, experiment_type, title, status,
               dataset, code_plan, compute_estimate, evaluation_metric, falsification_criteria,
               blueprint_json, created_at, updated_at)
            VALUES ('blueprint_world_model', 'topic_world_models', NULL, 'smoke_test',
                    'hypothesis_stress_test', 'World-model evaluation smoke test', 'queued',
                    'synthetic scenes', 'baseline plus intervention runner',
                    'local CPU/API', 'state consistency', 'no baseline delta',
                    '{}', ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO forecast_items
              (id, analysis_run_id, topic_id, title, forecast_text, trigger_conditions_json,
               horizon, confidence, status, raw_json, created_at, updated_at)
            VALUES ('forecast_world_model', 'cycle_world_models', 'topic_world_models',
                    'World model evaluation forecast',
                    'Intervention-aware evaluation will separate useful world models.',
                    '[]', '30-90 days', 0.6, 'watching', '{}', ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
               query, rationale, task_json, created_at, updated_at)
            VALUES ('task_world_model_stress', 'topic_world_models', 'hyp_world_models',
                    'hypothesis_stress_test', 'queued', 'p0', 'public',
                    'world model controllable evaluation benchmark contradiction',
                    'Generated by research_institute_loop.',
                    '{"generated_by": "research_institute_loop"}', ?, ?)
            """,
            (now, now),
        )
    return run_dir


def test_research_institute_acceptance_passes_on_cycle_artifact(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = _write_institute_run(runtime)

    result = run_research_institute_acceptance(
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "portable_pc"},
        run_id=run_dir.name,
        timestamp="2026-06-15T07:00:00Z",
        min_portfolio_score=35,
    )

    assert result["status"] == "pass"
    assert result["runArtifactDir"] == str(run_dir)
    checks = {check["id"]: check["status"] for check in result["checks"]}
    assert checks == {
        "research_institute.summary": "pass",
        "research_institute.trace": "pass",
        "research_institute.sqlite": "pass",
        "research_institute.portfolio_quality": "pass",
    }
    persisted = json.loads(Path(result["artifactPath"]).read_text(encoding="utf-8"))
    assert persisted["summary"]["portfolioItemCount"] == 1
    assert persisted["summary"]["actionCount"] == 1
    assert persisted["summary"]["forecastCount"] == 1


def test_research_institute_acceptance_fails_low_quality_portfolio(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = _write_institute_run(runtime, run_id="shallow_research_institute_run", shallow=True)

    result = run_research_institute_acceptance(
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "portable_pc"},
        run_id=run_dir.name,
        timestamp="2026-06-15T07:05:00Z",
        min_portfolio_score=35,
    )

    assert result["status"] == "fail"
    checks = {check["id"]: check for check in result["checks"]}
    assert checks["research_institute.portfolio_quality"]["status"] == "fail"
    assert "score below" in checks["research_institute.portfolio_quality"]["reason"]
