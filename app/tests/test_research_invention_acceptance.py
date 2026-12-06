from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.runtime.research_invention_acceptance import run_research_invention_acceptance
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import append_jsonl, utc_now


def _rich_idea_payload() -> dict[str, object]:
    return {
        "research_problem_reframe": {
            "research_question": "How can agent artifacts become a falsifiable research substrate?",
            "why_this_is_research": "It converts a workflow signal into a measurable recovery and reproducibility problem.",
        },
        "novelty_gap_map": {
            "gaps": ["Missing benchmark for artifact-grounded recovery"],
            "ignored_variables": ["baseline strength", "failure-case coverage"],
            "unresolved_questions": ["Which artifact granularity is enough?"],
        },
        "method_transfer_candidates": [
            {
                "method": "artifact_centered_agent_loop",
                "target_domain": "research notebooks",
                "how_to_try": "Run the same recovery loop on notebook tasks.",
            }
        ],
        "invention_hypotheses": [
            {"title": "Artifacts improve recovery", "claim": "Grounded artifacts reduce restart cost.", "confidence": 0.7},
            {"title": "Verifier matters", "claim": "Verification quality dominates prose quality.", "confidence": 0.62},
            {"title": "Failure maps transfer", "claim": "Failure taxonomies transfer across workflows.", "confidence": 0.58},
        ],
        "experiment_blueprints": [
            {
                "tier": "smoke_test",
                "title": "1-day artifact recovery smoke test",
                "dataset": "10 fixture tasks",
                "code_plan": "Implement baseline and artifact-grounded runners.",
                "compute_estimate": "Laptop/API batch",
                "evaluation_metric": "task recovery rate",
                "falsification_criteria": "No recovery improvement over baseline.",
            },
            {
                "tier": "reproduction",
                "title": "1-week artifact recovery ablation",
                "dataset": "30 fixture tasks",
                "code_plan": "Ablate trace, chunks, and synthesis artifacts.",
                "compute_estimate": "API batch",
                "evaluation_metric": "recovery rate and correction cost",
                "falsification_criteria": "Gains vanish under blind evaluation.",
            },
        ],
        "implementation_architecture": {
            "build_path": ["dataset loader", "runner", "verifier", "artifact writer"],
            "components": ["dataset", "model caller", "verifier"],
        },
        "personal_research_fit": {
            "why_it_matters_for_user": "This can become a personal StudyOS research workbench.",
            "project_seed": "Build an artifact-grounded agent recovery benchmark.",
        },
        "failure_modes": [
            {"mode": "headline_mirage", "test": "Compare against stronger baseline."},
            {"mode": "non_transferable_method", "test": "Run adjacent domain transfer."},
        ],
        "next_build_tasks": [
            {"task_type": "build_fixture", "title": "Create fixture dataset"},
            {"task_type": "run_ablation", "title": "Run artifact ablation"},
        ],
        "method_patterns": [
            {"name": "artifact_centered_agent_loop", "pattern_type": "research_method_loop"}
        ],
    }


def _write_research_invention_run(runtime: Path, run_id: str = "research_invention_acceptance_run") -> Path:
    run_dir = runtime / "artifacts" / "runs" / "2026-06-13" / run_id
    run_dir.mkdir(parents=True)
    (run_dir / "research-invention.json").write_text(
        json.dumps(
            {
                "status": "pass",
                "run_id": run_id,
                "round_count": 7,
                "research_idea_count": 1,
                "experiment_blueprint_count": 2,
                "method_pattern_count": 1,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    append_jsonl(
        run_dir / "research-invention.jsonl",
        {
            "event": "research_invention.topic_completed",
            "topic_id": "topic_agent_artifacts",
            "research_idea_id": "idea_agent_artifacts",
            "experiment_blueprints": 2,
        },
    )
    append_jsonl(
        run_dir / "research-invention.jsonl",
        {
            "event": "research_invention.completed",
            "status": "pass",
            "round_count": 7,
            "research_idea_count": 1,
            "experiment_blueprint_count": 2,
            "method_pattern_count": 1,
        },
    )
    db = run_dir / "run.sqlite"
    init_sqlite(db)
    now = utc_now()
    idea_json = _rich_idea_payload()
    with sqlite3.connect(db) as conn:
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_agent_artifacts', 'Agent Artifact Research', 'active', 'p0', '{}', ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO research_ideas
              (id, topic_id, run_id, title, status, innovation_score, evidence_ids_json,
               idea_json, created_at, updated_at)
            VALUES ('idea_agent_artifacts', 'topic_agent_artifacts', ?, 'Artifact-grounded recovery',
                    'candidate', 0.82, '["norm_signal"]', ?, ?, ?)
            """,
            (run_id, json.dumps(idea_json, ensure_ascii=False), now, now),
        )
        for tier, title in [
            ("smoke_test", "1-day artifact recovery smoke test"),
            ("reproduction", "1-week artifact recovery ablation"),
        ]:
            conn.execute(
                """
                INSERT INTO experiment_blueprints
                  (id, topic_id, research_idea_id, tier, experiment_type, title, status,
                   dataset, code_plan, compute_estimate, evaluation_metric, falsification_criteria,
                   blueprint_json, created_at, updated_at)
                VALUES (?, 'topic_agent_artifacts', 'idea_agent_artifacts', ?, 'research_experiment',
                        ?, 'candidate', 'fixture tasks', 'implement runner', 'API batch',
                        'recovery rate', 'no improvement', ?, ?, ?)
                """,
                (
                    f"blueprint_{tier}",
                    tier,
                    title,
                    json.dumps({"tier": tier, "title": title, "falsification_criteria": "no improvement"}),
                    now,
                    now,
                ),
            )
        conn.execute(
            """
            INSERT INTO method_patterns
              (id, name, topic_id, status, pattern_type, reusable_in_json,
               pattern_json, created_at, updated_at)
            VALUES ('pattern_artifact_loop', 'artifact_centered_agent_loop', 'topic_agent_artifacts',
                    'candidate', 'research_method_loop', '["research notebooks"]', '{}', ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO idea_edges
              (id, from_idea_id, to_ref_type, to_ref_id, edge_type, confidence,
               evidence_ids_json, raw_json, created_at, updated_at)
            VALUES ('edge_idea_norm', 'idea_agent_artifacts', 'normalized_event', 'norm_signal',
                    'grounded_by', 0.8, '["norm_signal"]', '{}', ?, ?)
            """,
            (now, now),
        )
    return run_dir


def test_research_invention_acceptance_writes_pass_artifact(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = _write_research_invention_run(runtime)

    result = run_research_invention_acceptance(
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "portable_pc"},
        timestamp="2026-06-13T09:10:00Z",
        run_id=run_dir.name,
        min_ideas=1,
        min_blueprints=2,
        min_method_patterns=1,
    )

    assert result["status"] == "pass"
    assert result["runArtifactDir"] == str(run_dir)
    assert result["artifactPath"].endswith("artifacts/deployment/research-invention-acceptance-20260613T091000Z.json")
    checks = {check["id"]: check["status"] for check in result["checks"]}
    assert checks == {
        "research_invention.summary": "pass",
        "research_invention.trace": "pass",
        "research_invention.sqlite": "pass",
        "research_invention.idea_depth": "pass",
        "research_invention.blueprint_specificity": "pass",
        "research_invention.method_patterns": "pass",
        "research_invention.idea_edges": "pass",
    }
    persisted = json.loads(Path(result["artifactPath"]).read_text(encoding="utf-8"))
    assert persisted["summary"]["researchIdeaCount"] == 1
    assert persisted["summary"]["experimentBlueprintCount"] == 2


def test_research_invention_acceptance_fails_on_shallow_idea(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = _write_research_invention_run(runtime, run_id="shallow_invention_run")
    db = run_dir / "run.sqlite"
    with sqlite3.connect(db) as conn:
        conn.execute(
            "UPDATE research_ideas SET idea_json = ? WHERE id = 'idea_agent_artifacts'",
            (json.dumps({"research_problem_reframe": {"research_question": "Too shallow"}}),),
        )

    result = run_research_invention_acceptance(
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "portable_pc"},
        timestamp="2026-06-13T09:11:00Z",
        run_id=run_dir.name,
        min_ideas=1,
        min_blueprints=2,
        min_method_patterns=1,
    )

    assert result["status"] == "fail"
    checks = {check["id"]: check for check in result["checks"]}
    assert checks["research_invention.idea_depth"]["status"] == "fail"
    assert "missing invention fields" in checks["research_invention.idea_depth"]["reason"]
