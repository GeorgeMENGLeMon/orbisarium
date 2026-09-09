from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.intelligence.experiment_executor import run_guarded_experiments
from getinfo.intelligence.experiment_loop import run_experiment_loop
from getinfo.storage.sqlite_capsule import init_sqlite


def _conn(tmp_path: Path) -> sqlite3.Connection:
    db = tmp_path / "experiment-workbench.sqlite"
    init_sqlite(db)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    return conn


def _seed_topic(conn: sqlite3.Connection, *, run_id: str) -> None:
    conn.execute(
        """
        INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES ('topic_formal_reasoning', 'Formal reasoning systems', 'active', 'p0', '{}', 'now', 'now')
        """
    )
    conn.execute(
        """
        INSERT INTO research_ideas
          (id, topic_id, run_id, title, status, innovation_score, evidence_ids_json, idea_json, created_at, updated_at)
        VALUES ('idea_formal_reasoning_transfer', 'topic_formal_reasoning', ?,
                'Transfer proof search into optimizer design', 'candidate', 0.82,
                '[]', '{}', 'now', 'now')
        """,
        (run_id,),
    )


def _insert_blueprint(
    conn: sqlite3.Connection,
    *,
    blueprint_id: str,
    tier: str,
    title: str,
    experiment_type: str = "research_extension",
    dataset: str = "miniF2F subset and synthetic optimizer traces",
    code_plan: str = "Implement a proof-search inspired verifier loop and baseline comparison.",
    compute_estimate: str = "One local GPU or small cloud instance for a smoke test.",
    evaluation_metric: str = "Pass rate improvement over baseline and verifier rejection accuracy.",
    falsification_criteria: str = "No improvement over baseline after controlled ablations.",
) -> None:
    payload = {
        "title": title,
        "tier": tier,
        "experiment_type": experiment_type,
        "dataset": dataset,
        "code_plan": code_plan,
        "compute_estimate": compute_estimate,
        "evaluation_metric": evaluation_metric,
        "falsification_criteria": falsification_criteria,
        "minimal_experiment": "Run the verifier loop on ten tasks and compare with a no-verifier baseline.",
        "steps": ["prepare data", "run baseline", "run verifier loop", "evaluate deltas"],
    }
    conn.execute(
        """
        INSERT INTO experiment_blueprints
          (id, topic_id, research_idea_id, tier, experiment_type, title, status,
           dataset, code_plan, compute_estimate, evaluation_metric, falsification_criteria,
           blueprint_json, created_at, updated_at)
        VALUES (?, 'topic_formal_reasoning', 'idea_formal_reasoning_transfer', ?, ?, ?,
                'candidate', ?, ?, ?, ?, ?, ?, 'now', 'now')
        """,
        (
            blueprint_id,
            tier,
            experiment_type,
            title,
            dataset,
            code_plan,
            compute_estimate,
            evaluation_metric,
            falsification_criteria,
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
        ),
    )


def _seed_evidence_bound_analysis(conn: sqlite3.Connection, *, run_id: str) -> None:
    conn.execute(
        """
        INSERT INTO normalized_events
          (id, raw_event_id, canonical_url, fingerprint, normalized_json)
        VALUES ('event_autoresearch_primary', NULL,
                'https://example.test/autoresearch-primary',
                'fingerprint_autoresearch_primary',
                '{"title":"AutoResearch verifier loop"}')
        """
    )
    conn.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES ('document_autoresearch_primary', 'event_autoresearch_primary', NULL,
                'https://example.test/autoresearch-primary',
                'AutoResearch verifier loop', 'research_page', 'public',
                'private_review_required', 'test_fixture', NULL, NULL, '{}', 'now', 'now')
        """
    )
    conn.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES ('chunk_autoresearch_primary', 'document_autoresearch_primary', 0, '[]',
                ?, ?, 'hash_autoresearch_primary', '{}', 'now')
        """,
        (
            "A verifier must preserve the fixed baseline, bind every promoted claim "
            "to exact evidence, and reject a candidate whose measurement contract drifts.",
            145,
        ),
    )
    conn.execute(
        """
        INSERT INTO analysis_artifacts
          (id, analysis_run_id, run_id, topic_id, status, artifact_json, quality_json,
           source_event_ids_json, artifact_path, created_at, updated_at)
        VALUES ('analysis_autoresearch_primary', 'analysis_run_autoresearch_primary', ?,
                'topic_formal_reasoning', 'pass', ?, '{"status":"pass"}',
                '["event_autoresearch_primary"]', 'analysis.json', 'now', 'now')
        """,
        (
            run_id,
            json.dumps(
                {
                    "source_evidence_ids": ["event_autoresearch_primary"],
                    "research_problem_reframe": {
                        "question": "Does evidence-bound verification reduce false promotion?"
                    },
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
        ),
    )


def test_experiment_loop_compiles_persistent_blueprints_with_budget(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _seed_topic(conn, run_id="phase6_test")
        _insert_blueprint(
            conn,
            blueprint_id="blueprint_smoke",
            tier="smoke_test",
            title="One-day proof verifier smoke test",
            experiment_type="smoke_test",
        )
        _insert_blueprint(
            conn,
            blueprint_id="blueprint_reproduction_blocked",
            tier="reproduction",
            title="Reproduce verifier-augmented proof search",
            compute_estimate="",
            evaluation_metric="",
        )
        _insert_blueprint(
            conn,
            blueprint_id="blueprint_extension_deferred",
            tier="extension",
            title="Transfer proof search to optimizer design",
        )
        conn.commit()

        result = run_experiment_loop(
            conn,
            run_id="phase6_test",
            artifact_dir=tmp_path,
            limit=10,
            budget_points=3,
        )

        runs = conn.execute(
            "SELECT title, raw_json FROM experiment_runs ORDER BY title"
        ).fetchall()
        evaluations = {
            row["experiment_run_id"]: row["status"]
            for row in conn.execute("SELECT experiment_run_id, status FROM result_evaluations")
        }
        statuses = {
            row["id"]: row["status"]
            for row in conn.execute("SELECT id, status FROM experiment_blueprints")
        }

    assert result["status"] == "pass"
    assert result["persistent_blueprint_count"] == 2
    assert result["experiment_count"] == 2
    assert result["budget_used"] == 3
    assert {row["title"] for row in runs} == {
        "One-day proof verifier smoke test",
        "Reproduce verifier-augmented proof search",
    }
    assert set(evaluations.values()) == {"ready", "blocked"}
    assert statuses["blueprint_smoke"] == "compiled_ready"
    assert statuses["blueprint_reproduction_blocked"] == "compiled_blocked"
    assert statuses["blueprint_extension_deferred"] == "candidate"
    assert all(json.loads(row["raw_json"])["plan_source"] == "persistent_blueprint" for row in runs)


def test_experiment_loop_writes_inspectable_experiment_artifacts(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _seed_topic(conn, run_id="phase6_artifact_test")
        _insert_blueprint(
            conn,
            blueprint_id="blueprint_smoke",
            tier="smoke_test",
            title="One-day proof verifier smoke test",
            experiment_type="smoke_test",
        )
        conn.commit()

        result = run_experiment_loop(
            conn,
            run_id="phase6_artifact_test",
            artifact_dir=tmp_path,
            limit=5,
            budget_points=4,
        )

        artifact_row = conn.execute(
            "SELECT uri, raw_json FROM experiment_artifacts LIMIT 1"
        ).fetchone()

    assert result["experiment_count"] == 1
    assert artifact_row is not None
    note_path = Path(artifact_row["uri"])
    assert note_path.exists()
    assert "One-day proof verifier smoke test" in note_path.read_text(encoding="utf-8")
    assert json.loads(artifact_row["raw_json"])["plan_source"] == "persistent_blueprint"


def test_legacy_smoke_blueprint_is_classified_but_not_executed(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _seed_topic(conn, run_id="compile_with_execution")
        _insert_blueprint(
            conn,
            blueprint_id="blueprint_smoke",
            tier="smoke_test",
            title="One-day proof verifier smoke test",
            experiment_type="minimal_validation",
        )
        conn.commit()

        compile_result = run_experiment_loop(
            conn,
            run_id="compile_with_execution",
            artifact_dir=tmp_path,
            limit=5,
            budget_points=4,
        )
        execute_result = run_guarded_experiments(
            conn,
            run_id="compile_with_execution",
            artifact_dir=tmp_path,
            limit=5,
            budget_points=4,
        )
        run_row = conn.execute("SELECT status, plan_json FROM experiment_runs LIMIT 1").fetchone()
        evaluation = conn.execute("SELECT status, metric_json FROM result_evaluations LIMIT 1").fetchone()

    plan = json.loads(run_row["plan_json"])
    metrics = json.loads(evaluation["metric_json"])
    assert compile_result["ready_count"] == 1
    assert plan["execution"]["mode"] == "deterministic_metric"
    assert plan["execution"]["metric_name"] == "blueprint_executability"
    assert execute_result["executed_count"] == 0
    assert execute_result["legacy_classified_count"] == 1
    assert run_row["status"] == "planned"
    assert evaluation["status"] == "ready"
    assert metrics["measurement_class"] == "blueprint_validation"


def test_experiment_loop_retries_repairable_blocked_smoke_blueprints_only(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _seed_topic(conn, run_id="repair_blocked_smoke")
        _insert_blueprint(
            conn,
            blueprint_id="blueprint_blocked_smoke",
            tier="smoke_test",
            title="Previously blocked smoke validation",
            experiment_type="minimal_validation",
        )
        _insert_blueprint(
            conn,
            blueprint_id="blueprint_blocked_extension",
            tier="extension",
            title="Previously blocked extension project",
            experiment_type="one_to_two_month_project",
        )
        conn.execute("UPDATE experiment_blueprints SET status='blocked_rejected'")
        conn.commit()

        result = run_experiment_loop(
            conn,
            run_id="repair_blocked_smoke",
            artifact_dir=tmp_path,
            limit=5,
            budget_points=4,
        )
        statuses = {
            row["id"]: row["status"]
            for row in conn.execute("SELECT id, status FROM experiment_blueprints ORDER BY id")
        }
        runs = [dict(row) for row in conn.execute("SELECT title, plan_json FROM experiment_runs")]

    assert result["experiment_count"] == 1
    assert statuses["blueprint_blocked_smoke"] == "compiled_ready"
    assert statuses["blueprint_blocked_extension"] == "blocked_rejected"
    assert [row["title"] for row in runs] == ["Previously blocked smoke validation"]
    assert json.loads(runs[0]["plan_json"])["execution"]["mode"] == "deterministic_metric"


def test_experiment_loop_fills_minimal_experiment_for_legacy_smoke_blueprint(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _seed_topic(conn, run_id="legacy_smoke")
        _insert_blueprint(
            conn,
            blueprint_id="blueprint_legacy_smoke",
            tier="smoke_test",
            title="Legacy smoke validation",
            experiment_type="minimal_validation",
        )
        payload = json.loads(
            conn.execute("SELECT blueprint_json FROM experiment_blueprints WHERE id='blueprint_legacy_smoke'").fetchone()[0]
        )
        payload.pop("minimal_experiment", None)
        conn.execute(
            "UPDATE experiment_blueprints SET blueprint_json=? WHERE id='blueprint_legacy_smoke'",
            (json.dumps(payload, ensure_ascii=False, sort_keys=True),),
        )
        conn.commit()

        result = run_experiment_loop(
            conn,
            run_id="legacy_smoke",
            artifact_dir=tmp_path,
            limit=5,
            budget_points=4,
        )
        plan = json.loads(conn.execute("SELECT plan_json FROM experiment_runs LIMIT 1").fetchone()[0])
        blueprint = json.loads(
            conn.execute("SELECT blueprint_json FROM experiment_blueprints WHERE id='blueprint_legacy_smoke'").fetchone()[0]
        )

    assert result["ready_count"] == 1
    assert plan["minimal_experiment"].startswith("Run the smallest listed procedure")
    assert blueprint["minimal_experiment"] == plan["minimal_experiment"]
    assert plan["execution"]["mode"] == "deterministic_metric"


def test_experiment_loop_does_not_rebind_existing_experiment_to_a_new_run(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _seed_topic(conn, run_id="first_compile")
        _insert_blueprint(
            conn,
            blueprint_id="blueprint_smoke",
            tier="smoke_test",
            title="One-day proof verifier smoke test",
            experiment_type="smoke_test",
        )
        conn.commit()

        first = run_experiment_loop(
            conn,
            run_id="first_compile",
            artifact_dir=tmp_path / "first",
            limit=5,
            budget_points=4,
        )
        conn.execute("UPDATE experiment_blueprints SET status='queued' WHERE id='blueprint_smoke'")
        conn.execute(
            "UPDATE research_ideas SET run_id='second_compile' WHERE id='idea_formal_reasoning_transfer'"
        )
        conn.commit()
        second = run_experiment_loop(
            conn,
            run_id="second_compile",
            artifact_dir=tmp_path / "second",
            limit=5,
            budget_points=4,
        )
        run_rows = conn.execute(
            "SELECT run_id, status, finished_at FROM experiment_runs ORDER BY run_id"
        ).fetchall()

    assert first["experiment_count"] == 1
    assert second["experiment_count"] == 1
    assert [row["run_id"] for row in run_rows] == ["first_compile", "second_compile"]
    assert all(row["status"] == "planned" for row in run_rows)
    assert all(row["finished_at"] is None for row in run_rows)


def test_legacy_evidence_benchmark_is_classified_but_not_executed(
    tmp_path: Path,
) -> None:
    with _conn(tmp_path) as conn:
        _seed_topic(conn, run_id="evidence_benchmark_run")
        _seed_evidence_bound_analysis(conn, run_id="evidence_benchmark_run")
        conn.commit()

        compile_result = run_experiment_loop(
            conn,
            run_id="evidence_benchmark_run",
            artifact_dir=tmp_path,
            limit=5,
            budget_points=8,
            topic_ids=("topic_formal_reasoning",),
            benchmark_profiles=("evidence_bound_promotion",),
        )
        run_row = conn.execute(
            "SELECT id, plan_json, raw_json FROM experiment_runs "
            "WHERE run_id='evidence_benchmark_run' AND experiment_type='controlled_benchmark'"
        ).fetchone()
        execute_result = run_guarded_experiments(
            conn,
            run_id="evidence_benchmark_run",
            artifact_dir=tmp_path,
            topic_ids=("topic_formal_reasoning",),
            limit=5,
            budget_points=8,
        )
        evaluation = conn.execute(
            "SELECT status, metric_json, raw_json FROM result_evaluations "
            "WHERE experiment_run_id=?",
            (run_row["id"],),
        ).fetchone()

    plan = json.loads(run_row["plan_json"])
    run_raw = json.loads(run_row["raw_json"])
    metrics = json.loads(evaluation["metric_json"])
    evaluation_raw = json.loads(evaluation["raw_json"])
    assert compile_result["benchmark_experiment_count"] == 1
    assert compile_result["ready_count"] >= 1
    assert plan["execution"]["mode"] == "python_script_smoke_test"
    assert plan["execution"]["measurement_class"] == "implementation_validation"
    assert plan["execution"]["benchmark_generated_from_live_evidence"] is True
    assert plan["evidence_ids"] == ["event_autoresearch_primary"]
    assert run_raw["benchmark_profile"] == "evidence_bound_promotion"
    assert execute_result["executed_count"] == 0
    assert execute_result["legacy_classifications"]["synthetic"] == 1
    assert evaluation["status"] == "ready"
    assert metrics["measurement_class"] == "blueprint_validation"
    assert evaluation_raw["source"] == "experiment_loop"


def test_experiment_loop_ignores_blueprints_from_an_older_run(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _seed_topic(conn, run_id="old_run")
        _insert_blueprint(
            conn,
            blueprint_id="blueprint_old",
            tier="smoke_test",
            title="Old unrelated blueprint",
            experiment_type="smoke_test",
        )
        conn.commit()

        result = run_experiment_loop(
            conn,
            run_id="current_run",
            artifact_dir=tmp_path,
            topic_ids=("topic_formal_reasoning",),
            limit=5,
            budget_points=4,
        )

        experiment_count = conn.execute("SELECT COUNT(*) FROM experiment_runs").fetchone()[0]
        blueprint_status = conn.execute(
            "SELECT status FROM experiment_blueprints WHERE id='blueprint_old'"
        ).fetchone()[0]

    assert result["experiment_count"] == 0
    assert experiment_count == 0
    assert blueprint_status == "candidate"
