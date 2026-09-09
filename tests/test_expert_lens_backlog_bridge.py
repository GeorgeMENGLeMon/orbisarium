from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.runtime.expert_lens_backlog_bridge import (
    _task_type_for_dimension,
    run_expert_lens_backlog_bridge,
)


def _write_profile_config(repo: Path, runtime: Path) -> None:
    config_dir = repo / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "runtime-profiles.yaml").write_text(
        json.dumps(
            {
                "default_profile": "vps_public",
                "profiles": {
                    "vps_public": {
                        "home": str(runtime),
                        "runtime_state_db": "{home}/data/runtime.sqlite",
                        "capabilities": {"systemd_timers": True, "private_browser_sources": False},
                    }
                },
                "paths": {
                    "repo": "{repo}",
                    "artifacts": "{home}/artifacts/runs",
                    "reports": "{home}/artifacts/reports",
                    "cache": "{home}/data/cache",
                    "data": "{home}/data",
                    "secrets": "{home}/secrets",
                    "browser_profiles": "{home}/secrets/browser-profiles",
                    "backups": "{home}/backups",
                    "logs": "{home}/logs",
                },
            }
        ),
        encoding="utf-8",
    )


def _write_lens_profiles(repo: Path) -> None:
    config_dir = repo / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "expert-lens-profiles.yaml").write_text(
        json.dumps(
            {
                "expert_lens_profiles": [
                    {
                        "id": "minimal_builder_systems_lens",
                        "display_name": "Minimal Builder Systems Lens",
                        "public_label": "Andrej Karpathy public work",
                        "source_person_id": "person_andrej_karpathy",
                        "research_school": "minimal systems, code, agents, education",
                        "method_priors": ["build the smallest loop"],
                        "evidence_ids": ["src_karpathy_homepage", "src_karpathy_github"],
                    },
                    {
                        "id": "world_model_causal_lens",
                        "display_name": "World Model Lens",
                        "public_label": "Yann LeCun public work",
                        "source_person_id": "person_yann_lecun",
                        "research_school": "world models, causality, predictive learning",
                        "method_priors": ["separate architecture from prompting"],
                        "evidence_ids": ["src_lecun_homepage", "src_lecun_scholar"],
                    },
                ]
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def _write_expert_lens_artifacts(runtime: Path) -> Path:
    run_dir = runtime / "artifacts" / "runs" / "2026-06-17" / "expert_lens_bridge_fixture"
    eval_dir = run_dir / "expert-lens-depth-loop"
    eval_dir.mkdir(parents=True)
    evaluation_path = eval_dir / "iter.json"
    evaluation_path.write_text(
        json.dumps(
            {
                "status": "fail",
                "next_loop_tasks": [
                    {
                        "task_id": "depth_loop_expert_corpus_coverage",
                        "status": "queued",
                        "priority": "P0",
                        "dimension": "expert_corpus_coverage",
                        "current_score": 7.25,
                        "target_score": 9.5,
                        "title": "Build verified expert corpus and idea signatures",
                        "objective": "Collect papers, blogs, talks, GitHub, interviews, and Scholar graph evidence for selected lenses.",
                        "blockers": ["insufficient_expert_corpus:minimal_builder_systems_lens"],
                        "required_evidence": ["expert_corpus_documents", "verified source URLs"],
                        "success_criteria": ["The dimension score is >= target_score."],
                    },
                    {
                        "task_id": "depth_loop_live_execution_trace",
                        "status": "queued",
                        "priority": "P0",
                        "dimension": "live_execution_trace",
                        "task_type": "ai_provider_readiness_repair",
                        "title": "Run live AI calls with trace",
                        "objective": "Execute neutral, lens, worker, and critic agents without fallback/missing-key outputs.",
                        "acceptable_provider_paths": [
                            "CPA_API_KEY + optional CPA_BASE_URL",
                            "gcloud application-default credentials for Vertex Gemini",
                        ],
                    },
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    debate_path = run_dir / "expert-lens-debate.json"
    debate_path.write_text(
        json.dumps(
            {
                "status": "fail",
                "provider_status": "blocked",
                "blocked_reason": "ai_provider_missing_credentials",
                "evaluation_path": str(evaluation_path),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return debate_path


def test_expert_lens_backlog_bridge_persists_depth_tasks(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    debate_path = _write_expert_lens_artifacts(runtime)

    result = run_expert_lens_backlog_bridge(
        repo_root=repo,
        profile_name="vps_public",
        debate_path=debate_path,
        timestamp="2026-06-17T15:00:00+00:00",
        run_id="bridge_test",
    )

    assert result["status"] == "pass"
    assert result["insertedTaskCount"] == 2
    assert result["candidateTaskCount"] == 1
    assert result["manualBlockedTaskCount"] == 1
    assert Path(result["artifactPath"]).exists()
    assert Path(result["runArtifactPath"]).exists()

    with sqlite3.connect(runtime / "data" / "runtime.sqlite") as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT task_type, status, query, task_json
            FROM exploration_tasks
            WHERE topic_id='topic_expert_lens_depth_backlog'
            ORDER BY task_type
            """
        ).fetchall()

    assert [row["task_type"] for row in rows] == ["ai_provider_readiness_repair", "expert_corpus_backfill"]
    assert {row["task_type"]: row["status"] for row in rows} == {
        "ai_provider_readiness_repair": "blocked",
        "expert_corpus_backfill": "candidate",
    }
    payload = json.loads(rows[1]["task_json"])
    assert payload["generated_by"] == "expert_lens_depth_bridge"
    assert payload["dimension"] == "expert_corpus_coverage"


def test_operator_coverage_failure_routes_to_targeted_corpus_backfill() -> None:
    assert (
        _task_type_for_dimension("governed_research_operator_contracts")
        == "expert_corpus_backfill"
    )


def test_bridge_infers_operator_coverage_dimension_from_evaluator_task_id(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    _write_lens_profiles(repo)
    debate_path = _write_expert_lens_artifacts(runtime)
    debate = json.loads(debate_path.read_text(encoding="utf-8"))
    evaluation_path = Path(debate["evaluation_path"])
    evaluation_path.write_text(
        json.dumps(
            {
                "status": "fail",
                "next_loop_tasks": [
                    {
                        "task_id": "repair_governed_research_operator_contracts",
                        "status": "queued",
                        "priority": "P0",
                        "objective": json.dumps(
                            {
                                "available_count": 2,
                                "eligible_operator_ids": [
                                    "agent_trajectory_operator",
                                    "representation_ablation_operator",
                                ],
                                "missing_count": 1,
                                "required_count": 3,
                            }
                        ),
                    }
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    result = run_expert_lens_backlog_bridge(
        repo_root=repo,
        profile_name="vps_public",
        debate_path=debate_path,
        timestamp="2026-06-17T15:03:00+00:00",
        run_id="bridge_inferred_dimension_test",
    )

    assert result["status"] == "pass"
    assert result["insertedTaskCount"] == 2
    assert all(
        item["taskType"] == "expert_corpus_backfill"
        for item in result["insertedTasks"]
    )
    assert all(
        item["dimension"] == "governed_research_operator_contracts"
        for item in result["insertedTasks"]
    )

    with sqlite3.connect(runtime / "data" / "runtime.sqlite") as conn:
        rows = conn.execute(
            """
            SELECT task_type, task_json
            FROM exploration_tasks
            WHERE topic_id='topic_expert_lens_depth_backlog'
            ORDER BY task_type, query
            """
        ).fetchall()

    assert {row[0] for row in rows} == {"expert_corpus_backfill"}
    assert all(
        json.loads(row[1])["dimension"] == "governed_research_operator_contracts"
        for row in rows
    )


def test_expert_lens_backlog_bridge_expands_corpus_coverage_per_lens(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    _write_lens_profiles(repo)
    debate_path = _write_expert_lens_artifacts(runtime)

    result = run_expert_lens_backlog_bridge(
        repo_root=repo,
        profile_name="vps_public",
        debate_path=debate_path,
        timestamp="2026-06-17T15:05:00+00:00",
        run_id="bridge_profiles_test",
    )

    assert result["status"] == "pass"
    assert result["insertedTaskCount"] == 3
    assert result["candidateTaskCount"] == 2
    assert result["manualBlockedTaskCount"] == 1

    with sqlite3.connect(runtime / "data" / "runtime.sqlite") as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT task_type, status, query, task_json
            FROM exploration_tasks
            WHERE topic_id='topic_expert_lens_depth_backlog'
            ORDER BY task_type, query
            """
        ).fetchall()

    corpus_rows = [row for row in rows if row["task_type"] == "expert_corpus_backfill"]
    assert len(corpus_rows) == 2
    payloads = [json.loads(row["task_json"]) for row in corpus_rows]
    assert {payload["lens_id"] for payload in payloads} == {
        "minimal_builder_systems_lens",
        "world_model_causal_lens",
    }
    assert {payload["source_person_id"] for payload in payloads} == {
        "person_andrej_karpathy",
        "person_yann_lecun",
    }
    assert all("github_repos" in payload["provider_hints"] for payload in payloads)
    assert all("arxiv_api" in payload["provider_hints"] for payload in payloads)
    assert all("Do not impersonate the source person." in payload["non_goals"] for payload in payloads)
    assert any("minimal systems" in row["query"] for row in corpus_rows)
    assert any("world models" in row["query"] for row in corpus_rows)


def test_expert_lens_backlog_bridge_fails_without_evaluation(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)

    result = run_expert_lens_backlog_bridge(
        repo_root=repo,
        profile_name="vps_public",
        timestamp="2026-06-17T15:01:00+00:00",
        run_id="bridge_missing",
    )

    assert result["status"] == "fail"
    assert result["checks"]["debate_artifact_found"] is False
    assert result["insertedTaskCount"] == 0
