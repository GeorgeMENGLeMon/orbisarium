from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.intelligence.autoresearch_metrics import observe_autoresearch_metrics
from getinfo.intelligence.autoresearch_mutations import propose_autoresearch_mutations
from getinfo.intelligence.autoresearch_patch_execution import (
    dispatch_autoresearch_patch_executions,
    evaluate_autoresearch_candidate_patches,
    execute_autoresearch_candidate_patches,
    prepare_autoresearch_candidate_patches,
    preflight_autoresearch_patch_executions,
)
from getinfo.intelligence.autoresearch_patch_bundles import bundle_autoresearch_patches
from getinfo.intelligence.autoresearch_patch_planner import _build_patch_plan, plan_autoresearch_patches
from getinfo.intelligence.autoresearch_recommender import recommend_autoresearch_tasks
from getinfo.storage.sqlite_capsule import init_sqlite


def _connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def _seed_weak_runtime_state(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        INSERT INTO source_health
          (source_id, success_count, failure_count, last_status, last_run_id, updated_at)
        VALUES ('src_flaky', 1, 4, 'fail', 'seed_run', '2026-06-16T00:00:00Z')
        """
    )
    conn.execute(
        """
        INSERT INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, raw_json, created_at, updated_at)
        VALUES ('doc_empty', NULL, NULL, 'https://example.com/empty', 'Empty doc',
                'official_blog', 'public', 'private_review_required', 'fixture', '{}',
                '2026-06-16T00:00:00Z', '2026-06-16T00:00:00Z')
        """
    )
    conn.execute(
        """
        INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json)
        VALUES
          ('ne_1', NULL, 'https://example.com/a', 'same', '{}'),
          ('ne_2', NULL, 'https://example.com/a?utm=1', 'same', '{}')
        """
    )
    conn.execute(
        """
        INSERT INTO report_outputs
          (id, run_id, product_id, title, status, source_event_ids_json,
           target_channels_json, created_at, updated_at, raw_json)
        VALUES ('report_without_sources', 'seed_run', 'ai_daily_brief_obsidian_private',
                'Weak report', 'rendered', '[]', '[]',
                '2026-06-16T00:00:00Z', '2026-06-16T00:00:00Z', '{}')
        """
    )
    conn.execute(
        """
        INSERT INTO quality_reports (id, run_id, status, report_json, created_at)
        VALUES ('quality_failed', 'seed_run', 'fail', '{}', '2026-06-16T00:00:00Z')
        """
    )
    conn.execute(
        """
        INSERT INTO research_ideas
          (id, topic_id, run_id, title, status, innovation_score, evidence_ids_json,
           idea_json, created_at, updated_at)
        VALUES ('idea_weak', 'topic_seed', 'seed_run', 'Weak idea', 'candidate',
                0.2, '[]', '{}', '2026-06-16T00:00:00Z', '2026-06-16T00:00:00Z')
        """
    )
    conn.execute(
        """
        INSERT INTO experiment_blueprints
          (id, topic_id, research_idea_id, tier, experiment_type, title, status,
           dataset, code_plan, compute_estimate, evaluation_metric, falsification_criteria,
           blueprint_json, created_at, updated_at)
        VALUES ('blueprint_incomplete', 'topic_seed', 'idea_weak', 'smoke_test',
                'fixture', 'Incomplete blueprint', 'candidate', '', '', '', '',
                '', '{}', '2026-06-16T00:00:00Z', '2026-06-16T00:00:00Z')
        """
    )
    conn.commit()


def _write_runtime_repair_proposal(artifact_dir: Path) -> Path:
    repair_dir = artifact_dir.parents[2] / "evolution" / "runtime-repairs"
    repair_dir.mkdir(parents=True, exist_ok=True)
    path = repair_dir / "runtime_health_repair_seed.json"
    payload = {
        "schemaVersion": 1,
        "status": "proposal",
        "targetType": "runtime_health_repair",
        "proposalId": "runtime_health_repair_seed",
        "productionMutationAllowed": False,
        "requiresHumanApproval": True,
        "activationAllowed": False,
        "failureSummary": {
            "failedCheckCount": 2,
            "failedCheckIds": [
                "health.latest_report",
                "schedule.service_references_target",
            ],
            "failedSchedules": [
                {
                    "id": "daily_heavy_intelligence",
                    "systemdTimer": "getinfo-daily-heavy.timer",
                }
            ],
        },
        "repairPlan": [
            "Run report-producing contract to restore latest report pointer.",
            "Patch repo-local service ExecStart template if it references the wrong contract.",
        ],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def test_domain_autoresearch_observes_metrics_and_baselines(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    artifact_dir = tmp_path / "artifacts"
    init_sqlite(db)
    with _connect(db) as conn:
        _seed_weak_runtime_state(conn)
        result = observe_autoresearch_metrics(conn, run_id="autoresearch_run", artifact_dir=artifact_dir)

        assert result["status"] == "pass"
        assert result["observation_count"] >= 9
        assert result["attention_count"] >= 1
        assert (artifact_dir / "autoresearch-metrics.json").exists()
        baseline_count = conn.execute("SELECT COUNT(*) FROM autoresearch_baselines").fetchone()[0]
        observation_count = conn.execute("SELECT COUNT(*) FROM autoresearch_metric_observations").fetchone()[0]

    assert baseline_count >= 9
    assert observation_count >= 9


def test_domain_autoresearch_observes_runtime_repair_backlog_metric(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    artifact_dir = tmp_path / "artifacts"
    init_sqlite(db)
    with _connect(db) as conn:
        conn.execute(
            """
            INSERT INTO promotion_notes (id, target_type, target_id, decision, note_md, created_at)
            VALUES ('runtime_repair_note_seed', 'runtime_health_repair', 'runtime_health_repair_seed',
                    'proposal', 'Runtime health repair proposal.', '2026-06-16T00:00:00Z')
            """
        )
        conn.commit()
        result = observe_autoresearch_metrics(conn, run_id="autoresearch_run", artifact_dir=artifact_dir)
        row = conn.execute(
            """
            SELECT value, evidence_json, raw_json
            FROM autoresearch_metric_observations
            WHERE metric_id = 'runtime_repair_proposal_backlog'
            ORDER BY observed_at DESC
            LIMIT 1
            """
        ).fetchone()

    assert result["status"] == "pass"
    assert row is not None
    assert float(row["value"]) == 1.0
    raw = json.loads(row["raw_json"])
    evidence = json.loads(row["evidence_json"])
    assert raw["needs_attention"] is True
    assert evidence["runtime_repair_proposal_count"] == 1


def test_domain_autoresearch_measures_do_agent_materialization_and_recursive_followthrough(
    tmp_path: Path,
) -> None:
    db = tmp_path / "run.sqlite"
    artifact_dir = tmp_path / "artifacts"
    init_sqlite(db)
    with _connect(db) as conn:
        rows = [
            ("action_root_done", "cycle_metrics_1", "completed_validated", "root_done", 0),
            ("action_child_done", "cycle_metrics_2", "delegated", "child_done", 1),
            ("action_child_old", "cycle_metrics_1", "resumed", "child_done", 1),
            ("action_child_waiting", "cycle_metrics_1", "queued_next_cycle", "child_waiting", 1),
            ("action_blocked", "cycle_metrics_1", "blocked_quality_gate", "blocked", 0),
        ]
        for action_id, cycle_id, status, candidate_id, depth in rows:
            conn.execute(
                """
                INSERT INTO research_action_items
                  (id, cycle_id, topic_id, action_type, status, priority,
                   target_ref_type, target_ref_id, action_json, created_at, updated_at)
                    VALUES (?, ?, 'topic_metrics', 'transfer_method', ?, 'p1',
                        'research_action_candidate', ?, ?, 'now', 'now')
                """,
                (
                        action_id,
                        cycle_id,
                        status,
                    candidate_id,
                    json.dumps(
                        {
                            "candidate_id": candidate_id,
                            "depth": depth,
                            "evidence_ids": ["event_metrics"],
                        },
                        ensure_ascii=False,
                    ),
                ),
            )
        conn.commit()
        result = observe_autoresearch_metrics(
            conn,
            run_id="autoresearch_do_agent",
            artifact_dir=artifact_dir,
        )
        observations = {
            row["metric_id"]: row
            for row in conn.execute(
                """
                SELECT metric_id, value, evidence_json
                FROM autoresearch_metric_observations
                WHERE run_id='autoresearch_do_agent'
                """
            ).fetchall()
        }

    assert result["skipped_count"] == 0
    assert float(observations["research_action_materialization_rate"]["value"]) == 0.5
    assert float(observations["recursive_action_followthrough_rate"]["value"]) == 0.5
    recursive_evidence = json.loads(observations["recursive_action_followthrough_rate"]["evidence_json"])
    assert recursive_evidence["recursive_candidate_count"] == 2
    assert recursive_evidence["followed_through_candidate_count"] == 1


def test_research_action_autoresearch_plan_targets_the_do_agent_loop() -> None:
    plan = _build_patch_plan(
        {
            "id": "proposal_research_action",
            "task_id": "task_research_action",
            "run_id": "run_research_action",
            "domain": "research_action",
            "mutation_type": "research_action_worker_rubric_patch",
            "proposal_json": json.dumps(
                {
                    "domain": "research_action",
                    "metricId": "recursive_action_followthrough_rate",
                    "mutationType": "research_action_worker_rubric_patch",
                    "objective": "Improve evidence-grounded recursive action follow-through.",
                    "plan": {"acceptance": ["Materialization and follow-through improve without fake completion."]},
                }
            ),
        }
    )

    assert "src/getinfo/intelligence/research_action_loop.py" in plan["targetFiles"]
    assert "tests/test_research_action_loop.py" in plan["fixtureTargets"]
    assert any("original document chunks" in step for step in plan["patchSteps"])
    assert any("queued_next_cycle" in step for step in plan["patchSteps"])
    assert any("fallback" in step for step in plan["patchSteps"])
    assert any("tests/test_research_action_loop.py" in command for command in plan["acceptanceCommands"])


def test_domain_autoresearch_recommends_tasks_and_mutation_proposals(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    artifact_dir = tmp_path / "artifacts" / "runs" / "2026-06-16" / "autoresearch_run"
    init_sqlite(db)
    with _connect(db) as conn:
        _seed_weak_runtime_state(conn)
        observe_autoresearch_metrics(conn, run_id="autoresearch_run", artifact_dir=artifact_dir)
        recommended = recommend_autoresearch_tasks(conn, run_id="autoresearch_run", artifact_dir=artifact_dir, limit=20)
        proposed = propose_autoresearch_mutations(conn, run_id="autoresearch_run", artifact_dir=artifact_dir, limit=20)
        planned = plan_autoresearch_patches(conn, run_id="autoresearch_run", artifact_dir=artifact_dir, limit=20)
        bundled = bundle_autoresearch_patches(conn, run_id="autoresearch_run", artifact_dir=artifact_dir, limit=20)
        dispatched = dispatch_autoresearch_patch_executions(
            conn,
            run_id="autoresearch_run",
            artifact_dir=artifact_dir,
            limit=20,
            execution_mode="proposal_only",
        )
        preflighted = preflight_autoresearch_patch_executions(
            conn,
            run_id="autoresearch_run",
            artifact_dir=artifact_dir,
            project_root=Path(__file__).resolve().parents[1],
            limit=20,
        )
        prepared = prepare_autoresearch_candidate_patches(
            conn,
            run_id="autoresearch_run",
            artifact_dir=artifact_dir,
            project_root=Path(__file__).resolve().parents[1],
            limit=20,
            dry_run=True,
        )
        evaluated = evaluate_autoresearch_candidate_patches(
            conn,
            run_id="autoresearch_run",
            artifact_dir=artifact_dir,
            limit=20,
        )
        executed = execute_autoresearch_candidate_patches(
            conn,
            run_id="autoresearch_run",
            artifact_dir=artifact_dir,
            project_root=Path(__file__).resolve().parents[1],
            limit=20,
            dry_run=True,
            allow_execution=False,
        )

        assert recommended["recommended_task_count"] >= 1
        assert proposed["proposal_count"] >= 1
        assert planned["patch_plan_count"] == proposed["proposal_count"]
        assert bundled["patch_bundle_count"] == planned["patch_plan_count"]
        assert dispatched["patch_execution_count"] == bundled["patch_bundle_count"]
        assert preflighted["inspected_count"] == dispatched["patch_execution_count"]
        assert preflighted["ready_count"] == dispatched["patch_execution_count"]
        assert prepared["candidate_patch_run_count"] == preflighted["ready_count"]
        assert evaluated["candidate_patch_evaluation_count"] == prepared["candidate_patch_run_count"]
        assert executed["candidate_patch_execution_result_count"] == prepared["candidate_patch_run_count"]
        task_rows = conn.execute("SELECT * FROM recommended_autoresearch_tasks").fetchall()
        proposal_rows = conn.execute("SELECT * FROM autoresearch_mutation_proposals").fetchall()
        plan_rows = conn.execute("SELECT * FROM autoresearch_patch_plans").fetchall()
        bundle_rows = conn.execute("SELECT * FROM autoresearch_patch_bundles").fetchall()
        execution_rows = conn.execute("SELECT * FROM autoresearch_patch_executions").fetchall()
        candidate_rows = conn.execute("SELECT * FROM autoresearch_candidate_patch_runs").fetchall()
        evaluation_rows = conn.execute("SELECT * FROM autoresearch_candidate_patch_evaluations").fetchall()
        execution_result_rows = conn.execute("SELECT * FROM autoresearch_candidate_patch_execution_results").fetchall()
        blueprint_count = conn.execute(
            "SELECT COUNT(*) FROM experiment_blueprints WHERE experiment_type = 'domain_autoresearch_validation'"
        ).fetchone()[0]
        note_count = conn.execute(
            "SELECT COUNT(*) FROM promotion_notes WHERE target_type = 'autoresearch_patch_plan'"
        ).fetchone()[0]
        bundle_note_count = conn.execute(
            "SELECT COUNT(*) FROM promotion_notes WHERE target_type = 'autoresearch_patch_bundle'"
        ).fetchone()[0]
        execution_note_count = conn.execute(
            "SELECT COUNT(*) FROM promotion_notes WHERE target_type = 'autoresearch_patch_execution'"
        ).fetchone()[0]
        candidate_note_count = conn.execute(
            "SELECT COUNT(*) FROM promotion_notes WHERE target_type = 'autoresearch_candidate_patch_run'"
        ).fetchone()[0]
        evaluation_note_count = conn.execute(
            "SELECT COUNT(*) FROM promotion_notes WHERE target_type = 'autoresearch_candidate_patch_evaluation'"
        ).fetchone()[0]
        execution_result_note_count = conn.execute(
            "SELECT COUNT(*) FROM promotion_notes WHERE target_type = 'autoresearch_candidate_patch_execution_result'"
        ).fetchone()[0]

    assert task_rows
    assert proposal_rows
    assert plan_rows
    assert bundle_rows
    assert execution_rows
    assert candidate_rows
    assert evaluation_rows
    assert execution_result_rows
    assert note_count == len(plan_rows)
    assert bundle_note_count == len(bundle_rows)
    assert execution_note_count == len(execution_rows)
    assert candidate_note_count == len(candidate_rows)
    assert evaluation_note_count == len(evaluation_rows)
    assert execution_result_note_count == len(execution_result_rows)
    assert blueprint_count == len(proposal_rows)
    for row in proposal_rows:
        payload = json.loads(row["proposal_json"])
        assert payload["requiresHumanApproval"] is True
        assert payload["activationAllowed"] is False
        assert Path(row["proposal_uri"]).exists()
    for row in plan_rows:
        plan = json.loads(row["plan_json"])
        assert plan["humanApproval"]["required"] is True
        assert plan["targetFiles"]
        assert plan["acceptanceCommands"]
        assert Path(row["plan_uri"]).exists()
        assert Path(row["markdown_uri"]).exists()
    for row in bundle_rows:
        bundle = json.loads(row["bundle_json"])
        assert bundle["approval"]["humanApprovalRequired"] is True
        assert bundle["approval"]["safeToAutoMerge"] is False
        assert bundle["candidateBranch"].startswith("autoresearch/")
        assert bundle["allowedEditTargets"]
        assert bundle["beforeAfterEval"]["observationTable"] == "autoresearch_metric_observations"
        assert bundle["codexExecutionPrompt"]
        assert bundle["guardrails"]
        assert Path(row["bundle_uri"]).exists()
        assert Path(row["markdown_uri"]).exists()
    for row in execution_rows:
        request = json.loads(row["result_json"])
        assert request["executionMode"] == "proposal_only"
        assert request["dispatchPolicy"]["proposalFirst"] is True
        assert request["dispatchPolicy"]["autonomousProductionMutationAllowed"] is False
        assert request["expectedArtifacts"]
        assert "proposal-only mode" in request["codexExecutionPrompt"]
        assert request["_preflight"]["ready"] is True
        assert request["_preflight"]["status"] == "ready_for_candidate_patch"
        assert Path(row["execution_uri"]).exists()
        assert Path(row["markdown_uri"]).exists()
        assert Path(row["trace_uri"]).exists()
    for row in candidate_rows:
        candidate = json.loads(row["result_json"])
        assert candidate["status"] == "prepared_dry_run"
        assert candidate["workspacePlan"]["strategy"] in {"git_worktree", "manual_or_external_worktree_required"}
        assert candidate["beforeMetric"]["command"]
        assert candidate["beforeMetric"]["status"] == "deferred_dry_run"
        assert candidate["afterMetric"]["status"] == "pending_candidate_patch"
        assert candidate["codexWorkOrder"]
        assert Path(row["artifact_uri"]).exists()
        assert Path(row["markdown_uri"]).exists()
    for row in evaluation_rows:
        evaluation = json.loads(row["evaluation_json"])
        assert evaluation["decision"] == "needs_after_metric"
        assert evaluation["status"] == "awaiting_candidate_patch"
        assert evaluation["beforeValue"] is not None
        assert evaluation["afterValue"] is None
        assert evaluation["nextAction"] == "execute_candidate_patch_and_record_after_metric"
        assert Path(row["evaluation_uri"]).exists()
        assert Path(row["markdown_uri"]).exists()
    for row in execution_result_rows:
        result = json.loads(row["result_json"])
        assert result["status"] == "deferred_dry_run"
        assert result["gate"]["allowed"] is False
        assert result["commands"]["beforeMetric"]
        assert result["nextAction"] == "run_non_dry_candidate_patch_with_explicit_safety_flag"
        assert Path(row["result_uri"]).exists()
        assert Path(row["markdown_uri"]).exists()


def test_runtime_repair_proposal_enters_autoresearch_patch_loop(tmp_path: Path) -> None:
    db = tmp_path / "run.sqlite"
    artifact_dir = tmp_path / "artifacts" / "runs" / "2026-06-16" / "autoresearch_runtime_repair"
    init_sqlite(db)
    proposal_path = _write_runtime_repair_proposal(artifact_dir)
    with _connect(db) as conn:
        recommended = recommend_autoresearch_tasks(
            conn,
            run_id="autoresearch_runtime_repair",
            artifact_dir=artifact_dir,
            limit=20,
        )
        proposed = propose_autoresearch_mutations(
            conn,
            run_id="autoresearch_runtime_repair",
            artifact_dir=artifact_dir,
            limit=20,
        )
        planned = plan_autoresearch_patches(
            conn,
            run_id="autoresearch_runtime_repair",
            artifact_dir=artifact_dir,
            limit=20,
        )
        bundled = bundle_autoresearch_patches(
            conn,
            run_id="autoresearch_runtime_repair",
            artifact_dir=artifact_dir,
            limit=20,
        )
        dispatched = dispatch_autoresearch_patch_executions(
            conn,
            run_id="autoresearch_runtime_repair",
            artifact_dir=artifact_dir,
            limit=20,
            execution_mode="proposal_only",
        )
        preflighted = preflight_autoresearch_patch_executions(
            conn,
            run_id="autoresearch_runtime_repair",
            artifact_dir=artifact_dir,
            project_root=Path(__file__).resolve().parents[1],
            limit=20,
        )

        task = conn.execute("SELECT * FROM recommended_autoresearch_tasks").fetchone()
        proposal = conn.execute("SELECT * FROM autoresearch_mutation_proposals").fetchone()
        plan = conn.execute("SELECT * FROM autoresearch_patch_plans").fetchone()
        bundle = conn.execute("SELECT * FROM autoresearch_patch_bundles").fetchone()
        execution = conn.execute("SELECT * FROM autoresearch_patch_executions").fetchone()

    assert proposal_path.exists()
    assert recommended["recommended_task_count"] == 1
    assert recommended["tasks"][0]["domain"] == "ops_runtime"
    assert recommended["tasks"][0]["mutation_type"] == "runtime_repair_patch_plan"
    assert proposed["proposal_count"] == 1
    assert planned["patch_plan_count"] == 1
    assert bundled["patch_bundle_count"] == 1
    assert dispatched["patch_execution_count"] == 1
    assert preflighted["ready_count"] == 1
    assert task is not None
    assert task["domain"] == "ops_runtime"
    task_json = json.loads(task["task_json"])
    assert task_json["runtimeRepairProposal"]["artifact_path"] == str(proposal_path)
    assert "no_systemd_restart_without_human_approval" in task_json["guardrails"]
    assert proposal is not None
    proposal_payload = json.loads(proposal["proposal_json"])
    assert proposal_payload["domain"] == "ops_runtime"
    assert proposal_payload["mutationType"] == "runtime_repair_patch_plan"
    assert proposal_payload["requiresHumanApproval"] is True
    assert proposal_payload["activationAllowed"] is False
    assert "Patch only repo-local runtime templates" in " ".join(proposal_payload["plan"]["domain_actions"])
    assert plan is not None
    plan_payload = json.loads(plan["plan_json"])
    assert "systemd/" in plan_payload["targetFiles"]
    assert any("autopilot_readiness.py" in command for command in plan_payload["acceptanceCommands"])
    assert any("never run systemctl" in step for step in plan_payload["patchSteps"])
    assert bundle is not None
    bundle_payload = json.loads(bundle["bundle_json"])
    assert bundle_payload["candidateBranch"].startswith("autoresearch/ops-runtime/")
    assert "systemd/" in bundle_payload["allowedEditTargets"]
    assert bundle_payload["approval"]["humanApprovalRequired"] is True
    assert bundle_payload["approval"]["safeToAutoMerge"] is False
    assert execution is not None
    execution_payload = json.loads(execution["result_json"])
    assert execution_payload["dispatchPolicy"]["autonomousProductionMutationAllowed"] is False
    assert execution_payload["_preflight"]["ready"] is True
