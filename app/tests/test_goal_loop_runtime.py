from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from getinfo.runtime.goal_loop import run_goal_loop_status


def _write_goal_config(repo: Path) -> Path:
    config = {
        "goal_id": "private_research_os",
        "status_levels": [
            "planned",
            "scaffolded",
            "implemented",
            "tested",
            "exercised_end_to_end",
            "production_ready",
        ],
        "dimensions": [
            {
                "id": "deep_research_agent",
                "label": "Deep Research Agent",
                "target_status": "production_ready",
                "phase_gates": {
                    "scaffolded": [
                        {
                            "id": "architecture_doc",
                            "kind": "path_exists",
                            "path": "docs/architecture/deep-research-agent.md",
                        }
                    ],
                    "implemented": [
                        {
                            "id": "runtime_module",
                            "kind": "path_exists",
                            "path": "src/getinfo/intelligence/deep_research_agent.py",
                        }
                    ],
                    "tested": [
                        {
                            "id": "unit_tests",
                            "kind": "path_exists",
                            "path": "tests/test_deep_research_agent.py",
                        }
                    ],
                    "exercised_end_to_end": [
                        {
                            "id": "e2e_artifact",
                            "kind": "glob_exists",
                            "path": "artifacts/runs/*/*/deep-research-trace.json",
                        }
                    ],
                    "production_ready": [
                        {
                            "id": "acceptance_artifact",
                            "kind": "glob_exists",
                            "path": "artifacts/deployment/acceptance-*.json",
                        }
                    ],
                },
            }
        ],
    }
    path = repo / "config" / "goal-loop.yaml"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(config), encoding="utf-8")
    return path


def test_goal_loop_status_writes_progress_and_scoreboard_with_next_gap(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    config_path = _write_goal_config(repo)
    (repo / "docs" / "architecture").mkdir(parents=True)
    (repo / "docs" / "architecture" / "deep-research-agent.md").write_text("# Deep Research\n", encoding="utf-8")
    (repo / "src" / "getinfo" / "intelligence").mkdir(parents=True)
    (repo / "src" / "getinfo" / "intelligence" / "deep_research_agent.py").write_text("", encoding="utf-8")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_deep_research_agent.py").write_text("def test_placeholder(): pass\n", encoding="utf-8")

    result = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-06-13T01:02:03Z",
    )

    assert result["status"] == "in_progress"
    dimension = result["dimensions"][0]
    assert dimension["id"] == "deep_research_agent"
    assert dimension["current_status"] == "tested"
    assert dimension["next_gap"]["target_status"] == "exercised_end_to_end"
    assert dimension["next_gap"]["missing_evidence"][0]["id"] == "e2e_artifact"
    assert result["summary"]["weakest_high_impact_dimension"] == "deep_research_agent"

    progress_path = Path(result["artifact_paths"]["progress"])
    scoreboard_path = Path(result["artifact_paths"]["scoreboard"])
    latest_progress = repo / "artifacts" / "goals" / "latest" / "progress.json"
    latest_scoreboard = repo / "artifacts" / "goals" / "latest" / "scoreboard.md"
    assert progress_path.exists()
    assert scoreboard_path.exists()
    assert latest_progress.exists()
    assert latest_scoreboard.exists()
    persisted = json.loads(progress_path.read_text(encoding="utf-8"))
    assert persisted["dimensions"][0]["current_status"] == "tested"
    scoreboard = scoreboard_path.read_text(encoding="utf-8")
    assert "Deep Research Agent" in scoreboard
    assert "tested" in scoreboard
    assert "exercised_end_to_end" in scoreboard


def test_goal_loop_status_script_help_bootstraps_repo_src_without_pythonpath() -> None:
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "scripts/goal_loop_status.py", "--help"],
        cwd=repo,
        env={"PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "--config" in result.stdout
    assert "--timestamp" in result.stdout


def test_goal_loop_json_field_min_requires_matching_artifact_value(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    artifact = repo / "artifacts" / "runs" / "2026-06-13" / "deep" / "deep-research-trace.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text(json.dumps({"round_count": 0, "inserted_event_count": 0}), encoding="utf-8")
    config = {
        "goal_id": "private_research_os",
        "dimensions": [
            {
                "id": "deep_research_agent",
                "label": "Deep Research Agent",
                "target_status": "exercised_end_to_end",
                "phase_gates": {
                    "scaffolded": [{"id": "doc", "kind": "path_exists", "path": "README.md"}],
                    "implemented": [{"id": "module", "kind": "path_exists", "path": "README.md"}],
                    "tested": [{"id": "test", "kind": "path_exists", "path": "README.md"}],
                    "exercised_end_to_end": [
                        {
                            "id": "rounds",
                            "kind": "json_field_min",
                            "path": "artifacts/runs/*/*/deep-research-trace.json",
                            "field": "round_count",
                            "min": 1,
                        },
                        {
                            "id": "events",
                            "kind": "json_field_min",
                            "path": "artifacts/runs/*/*/deep-research-trace.json",
                            "field": "inserted_event_count",
                            "min": 1,
                        },
                    ],
                },
            }
        ],
    }
    (repo / "README.md").write_text("ok", encoding="utf-8")
    config_path = repo / "config" / "goal-loop.yaml"
    config_path.parent.mkdir()
    config_path.write_text(json.dumps(config), encoding="utf-8")

    result = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-06-13T02:00:00Z",
    )

    dimension = result["dimensions"][0]
    assert dimension["current_status"] == "tested"
    missing = dimension["next_gap"]["missing_evidence"]
    assert {item["id"] for item in missing} == {"rounds", "events"}
    assert all(item["status"] == "below_min" for item in missing)

    artifact.write_text(json.dumps({"round_count": 1, "inserted_event_count": 2}), encoding="utf-8")
    result = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-06-13T02:01:00Z",
    )

    assert result["dimensions"][0]["current_status"] == "exercised_end_to_end"


def test_goal_loop_searches_runtime_home_for_artifact_evidence(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "runtime" / "repo"
    repo.mkdir(parents=True)
    runtime_home = repo.parent
    artifact = runtime_home / "artifacts" / "deployment" / "acceptance-runtime.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text(json.dumps({"status": "pass", "completeProof": True}), encoding="utf-8")
    (repo / "README.md").write_text("ok", encoding="utf-8")
    config = {
        "goal_id": "private_research_os",
        "dimensions": [
            {
                "id": "deployment_ops_migration",
                "label": "Deployment / Ops / Migration",
                "target_status": "production_ready",
                "phase_gates": {
                    "scaffolded": [{"id": "doc", "kind": "path_exists", "path": "README.md"}],
                    "implemented": [{"id": "module", "kind": "path_exists", "path": "README.md"}],
                    "tested": [{"id": "test", "kind": "path_exists", "path": "README.md"}],
                    "exercised_end_to_end": [
                        {"id": "acceptance", "kind": "glob_exists", "path": "artifacts/deployment/acceptance-*.json"}
                    ],
                    "production_ready": [
                        {
                            "id": "proof",
                            "kind": "json_fields_match",
                            "path": "artifacts/deployment/acceptance-*.json",
                            "conditions": [
                                {"field": "status", "equals": "pass"},
                                {"field": "completeProof", "equals": True},
                            ],
                        }
                    ],
                },
            }
        ],
    }
    config_path = repo / "config" / "goal-loop.yaml"
    config_path.parent.mkdir()
    config_path.write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setenv("GETINFO_HOME", str(runtime_home))

    result = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-06-13T02:01:30Z",
    )

    assert result["status"] == "complete"
    dimension = result["dimensions"][0]
    assert dimension["current_status"] == "production_ready"
    glob_check = dimension["checks_by_stage"]["exercised_end_to_end"][0]
    assert glob_check["match_count"] == 1
    assert str(artifact) in glob_check["matches"]
    proof_check = dimension["checks_by_stage"]["production_ready"][0]
    assert proof_check["status"] == "pass"
    assert proof_check["best_path"] == str(artifact)


def test_goal_loop_summary_includes_ai_provider_blocker_snapshot(tmp_path: Path) -> None:
    repo = tmp_path / "runtime" / "repo"
    repo.mkdir(parents=True)
    runtime_home = repo.parent
    handoff = runtime_home / "artifacts" / "deployment" / "ai-provider-handoff-20260617T010000Z.json"
    handoff.parent.mkdir(parents=True)
    handoff.write_text(
        json.dumps(
            {
                "status": "blocked",
                "recommendedPath": {
                    "provider": "vertex_gemini",
                    "reason": "ADC login is closest.",
                },
                "blockers": ["application-default credentials are missing"],
                "providerWaitingProgress": {
                    "expertCorpusDocumentCount": 65,
                    "documentChunkCount": 7952,
                    "completedTaskCount": 16,
                },
            }
        ),
        encoding="utf-8",
    )
    (repo / "README.md").write_text("ok", encoding="utf-8")
    config = {
        "goal_id": "private_research_os",
        "dimensions": [
            {
                "id": "deployment_ops_migration",
                "label": "Deployment / Ops / Migration",
                "target_status": "production_ready",
                "phase_gates": {
                    "scaffolded": [{"id": "doc", "kind": "path_exists", "path": "README.md"}],
                    "implemented": [{"id": "module", "kind": "path_exists", "path": "README.md"}],
                    "tested": [{"id": "test", "kind": "path_exists", "path": "README.md"}],
                    "exercised_end_to_end": [{"id": "e2e", "kind": "path_exists", "path": "README.md"}],
                    "production_ready": [
                        {
                            "id": "ai_provider_readiness_passed",
                            "kind": "json_fields_match",
                            "path": "artifacts/deployment/ai-provider-readiness-*.json",
                            "conditions": [{"field": "status", "equals": "pass"}],
                        }
                    ],
                },
            }
        ],
    }
    config_path = repo / "config" / "goal-loop.yaml"
    config_path.parent.mkdir()
    config_path.write_text(json.dumps(config), encoding="utf-8")

    result = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-06-17T01:02:03Z",
    )

    blockers = result["summary"]["known_blockers"]
    assert blockers == [
        {
            "id": "ai_provider_readiness",
            "status": "blocked",
            "artifactPath": str(handoff),
            "recommendedProvider": "vertex_gemini",
            "recommendedReason": "ADC login is closest.",
            "blockers": ["application-default credentials are missing"],
            "providerWaitingProgress": {
                "expertCorpusDocumentCount": 65,
                "documentChunkCount": 7952,
                "completedTaskCount": 16,
            },
        }
    ]


def test_goal_loop_json_field_equals_requires_matching_artifact_value(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    artifact = repo / "artifacts" / "runs" / "2026-06-13" / "expert" / "expert-lens-debate.json"
    artifact.parent.mkdir(parents=True)
    artifact.write_text(json.dumps({"status": "fail", "lens_count": 3}), encoding="utf-8")
    (repo / "README.md").write_text("ok", encoding="utf-8")
    config = {
        "goal_id": "private_research_os",
        "dimensions": [
            {
                "id": "expert_lens_rag_debate",
                "label": "Expert Lens RAG + Debate",
                "target_status": "exercised_end_to_end",
                "phase_gates": {
                    "scaffolded": [{"id": "doc", "kind": "path_exists", "path": "README.md"}],
                    "implemented": [{"id": "module", "kind": "path_exists", "path": "README.md"}],
                    "tested": [{"id": "test", "kind": "path_exists", "path": "README.md"}],
                    "exercised_end_to_end": [
                        {
                            "id": "debate_passed",
                            "kind": "json_field_equals",
                            "path": "artifacts/runs/*/*/expert-lens-debate.json",
                            "field": "status",
                            "equals": "pass",
                        }
                    ],
                },
            }
        ],
    }
    config_path = repo / "config" / "goal-loop.yaml"
    config_path.parent.mkdir()
    config_path.write_text(json.dumps(config), encoding="utf-8")

    result = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-06-13T02:02:00Z",
    )

    assert result["dimensions"][0]["current_status"] == "tested"
    assert result["dimensions"][0]["next_gap"]["missing_evidence"][0]["status"] == "value_mismatch"

    artifact.write_text(json.dumps({"status": "pass", "lens_count": 3}), encoding="utf-8")
    result = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-06-13T02:03:00Z",
    )

    assert result["dimensions"][0]["current_status"] == "exercised_end_to_end"


def test_goal_loop_json_field_equals_reports_non_matching_validation_receipts(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    deployment_dir = repo / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "remote-vps-acceptance-20260613T021000Z.json").write_text(
        json.dumps({"status": "pass", "preflight": {"status": "pass"}, "remote": {"status": "pass"}}),
        encoding="utf-8",
    )
    (deployment_dir / "remote-vps-acceptance-20260613T021500Z.json").write_text(
        json.dumps({"status": "validation_pass", "mode": "validate_only"}),
        encoding="utf-8",
    )
    (repo / "README.md").write_text("ok", encoding="utf-8")
    config = {
        "goal_id": "private_research_os",
        "dimensions": [
            {
                "id": "deployment_ops_migration",
                "label": "Deployment",
                "target_status": "production_ready",
                "phase_gates": {
                    "scaffolded": [{"id": "doc", "kind": "path_exists", "path": "README.md"}],
                    "implemented": [{"id": "module", "kind": "path_exists", "path": "README.md"}],
                    "tested": [{"id": "test", "kind": "path_exists", "path": "README.md"}],
                    "exercised_end_to_end": [{"id": "e2e", "kind": "path_exists", "path": "README.md"}],
                    "production_ready": [
                        {
                            "id": "remote_vps_acceptance_receipt_passed",
                            "kind": "json_field_equals",
                            "path": "artifacts/deployment/remote-vps-acceptance-*.json",
                            "field": "status",
                            "equals": "pass",
                        }
                    ],
                },
            }
        ],
    }
    config_path = repo / "config" / "goal-loop.yaml"
    config_path.parent.mkdir()
    config_path.write_text(json.dumps(config), encoding="utf-8")

    result = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-06-13T02:04:00Z",
    )

    check = result["dimensions"][0]["checks_by_stage"]["production_ready"][0]
    assert check["status"] == "pass"
    assert check["non_matching_values"] == {"validation_pass": 1}
    assert check["match_count"] == 2


def test_private_research_goal_loop_deployment_ops_requires_cost_and_secret_guards() -> None:
    repo = Path(__file__).resolve().parents[1]
    config = json.loads((repo / "config" / "goal-loop.yaml").read_text(encoding="utf-8"))
    dimension = next(item for item in config["dimensions"] if item["id"] == "deployment_ops_migration")
    gates = dimension["phase_gates"]
    production_ready_ids = {item["id"] for item in gates["production_ready"]}

    assert "azure_cost_guard_passed" in production_ready_ids
    assert "secrets_inventory_passed" in production_ready_ids


def test_private_research_goal_loop_deployment_ops_requires_remote_vps_runner_receipt() -> None:
    repo = Path(__file__).resolve().parents[1]
    config = json.loads((repo / "config" / "goal-loop.yaml").read_text(encoding="utf-8"))
    dimension = next(item for item in config["dimensions"] if item["id"] == "deployment_ops_migration")
    gates = dimension["phase_gates"]
    production_ready_ids = {item["id"] for item in gates["production_ready"]}

    assert "remote_vps_single_receipt_complete" in production_ready_ids
    assert "remote_vps_acceptance_receipt_passed" in production_ready_ids
    assert "remote_vps_preflight_passed" in production_ready_ids
    assert "remote_vps_execution_passed" in production_ready_ids
    assert "remote_vps_imported_artifacts" in production_ready_ids
    assert "remote_acceptance_suite_complete" in production_ready_ids


def test_private_research_goal_loop_deployment_ops_requires_live_remote_probe() -> None:
    repo = Path(__file__).resolve().parents[1]
    config = json.loads((repo / "config" / "goal-loop.yaml").read_text(encoding="utf-8"))
    dimension = next(item for item in config["dimensions"] if item["id"] == "deployment_ops_migration")
    production = {item["id"]: item for item in dimension["phase_gates"]["production_ready"]}

    assert production["remote_vps_probe_passed"] == {
        "id": "remote_vps_probe_passed",
        "kind": "json_fields_match",
        "path": "artifacts/deployment/remote-vps-probe-*.json",
        "conditions": [
            {"field": "status", "equals": "pass"},
            {"field": "returncode", "equals": 0},
        ],
    }


def test_private_research_goal_loop_requires_remote_acceptance_suite_runtime_and_tests() -> None:
    repo = Path(__file__).resolve().parents[1]
    config = json.loads((repo / "config" / "goal-loop.yaml").read_text(encoding="utf-8"))
    deployment = next(item for item in config["dimensions"] if item["id"] == "deployment_ops_migration")
    implemented_ids = {item["id"] for item in deployment["phase_gates"]["implemented"]}
    tested_ids = {item["id"] for item in deployment["phase_gates"]["tested"]}

    assert "remote_acceptance_suite_runtime" in implemented_ids
    assert "remote_acceptance_suite_tests" in tested_ids


def test_private_research_goal_loop_requires_deployment_proof_verifier_pass() -> None:
    repo = Path(__file__).resolve().parents[1]
    config = json.loads((repo / "config" / "goal-loop.yaml").read_text(encoding="utf-8"))
    deployment = next(item for item in config["dimensions"] if item["id"] == "deployment_ops_migration")
    gates = {item["id"]: item for item in deployment["phase_gates"]["production_ready"]}

    assert gates["deployment_proof_verification_complete"] == {
        "id": "deployment_proof_verification_complete",
        "kind": "json_fields_match",
        "path": "artifacts/deployment/deployment-proof-verification-*.json",
        "conditions": [
            {"field": "status", "equals": "pass"},
            {"field": "completeProof", "equals": True},
        ],
    }
    assert gates["remote_acceptance_suite_complete"] == {
        "id": "remote_acceptance_suite_complete",
        "kind": "json_fields_match",
        "path": "artifacts/deployment/remote-acceptance-suite-*.json",
        "conditions": [
            {"field": "status", "equals": "pass"},
            {"field": "deployment.status", "equals": "pass"},
            {"field": "deployment.proofVerification.status", "equals": "pass"},
            {"field": "deployment.proofVerification.completeProof", "equals": True},
        ],
    }


def test_private_research_goal_loop_requires_deep_research_depth_contract() -> None:
    repo = Path(__file__).resolve().parents[1]
    config = json.loads((repo / "config" / "goal-loop.yaml").read_text(encoding="utf-8"))
    deep_research = next(item for item in config["dimensions"] if item["id"] == "deep_research_agent")
    gates = {item["id"]: item for item in deep_research["phase_gates"]["production_ready"]}

    assert gates["deep_research_acceptance_contract"] == {
        "id": "deep_research_acceptance_contract",
        "kind": "json_fields_match",
        "path": "artifacts/deployment/deep-research-acceptance-*.json",
        "conditions": [
            {"field": "status", "equals": "pass"},
            {"field": "summary.roundCount", "min": 2},
            {"field": "summary.synthesisCount", "min": 1},
            {"field": "summary.generatedTaskCount", "min": 1},
            {"field": "summary.persistedChildTaskCount", "min": 1},
        ],
    }


def test_private_research_goal_loop_requires_research_invention_depth_contract() -> None:
    repo = Path(__file__).resolve().parents[1]
    config = json.loads((repo / "config" / "goal-loop.yaml").read_text(encoding="utf-8"))
    invention = next(item for item in config["dimensions"] if item["id"] == "research_invention_layer")
    gates = {item["id"]: item for item in invention["phase_gates"]["production_ready"]}

    assert gates["research_invention_acceptance_contract"] == {
        "id": "research_invention_acceptance_contract",
        "kind": "json_fields_match",
        "path": "artifacts/deployment/research-invention-acceptance-*.json",
        "conditions": [
            {"field": "status", "equals": "pass"},
            {"field": "summary.researchIdeaCount", "min": 1},
            {"field": "summary.experimentBlueprintCount", "min": 2},
            {"field": "summary.methodPatternCount", "min": 1},
            {"field": "summary.ideaEdgeCount", "min": 1},
        ],
    }


def test_private_research_goal_loop_requires_expert_lens_depth_contract() -> None:
    repo = Path(__file__).resolve().parents[1]
    config = json.loads((repo / "config" / "goal-loop.yaml").read_text(encoding="utf-8"))
    expert = next(item for item in config["dimensions"] if item["id"] == "expert_lens_rag_debate")
    gates = {item["id"]: item for item in expert["phase_gates"]["production_ready"]}

    corpus_gate = gates["expert_corpus_activation_acceptance"]
    assert corpus_gate["id"] == "expert_corpus_activation_acceptance"
    assert corpus_gate["kind"] == "json_fields_match"
    assert corpus_gate["path"] == "artifacts/deployment/expert-corpus-activation-*.json"
    corpus_conditions = corpus_gate["conditions"]
    for condition in [
        {"field": "status", "equals": "pass"},
        {"field": "checks.profiles_loaded", "equals": True},
        {"field": "checks.people_synced", "equals": True},
        {"field": "checks.source_channels_synced", "equals": True},
        {"field": "checks.corpus_documents_seeded", "equals": True},
        {"field": "checks.idea_signatures_seeded", "equals": True},
        {"field": "checks.backfill_tasks_queued", "equals": True},
        {"field": "checks.operator_coverage_audited", "equals": True},
        {"field": "checks.operator_coverage_passed", "equals": True},
        {"field": "summary.operatorCoveragePassCount", "min": 8},
    ]:
        assert condition in corpus_conditions
    assert gates["expert_lens_acceptance_contract"] == {
        "id": "expert_lens_acceptance_contract",
        "kind": "json_fields_match",
        "path": "artifacts/deployment/expert-lens-acceptance-*.json",
        "latest": True,
        "conditions": [
            {"field": "status", "equals": "pass"},
            {"field": "profile", "equals": "vps_public"},
            {"field": "summary.lensCount", "min": 3},
            {"field": "summary.combinedExperimentCount", "min": 3},
            {"field": "summary.overallScore", "min": 9.5},
        ],
    }


def test_private_research_goal_loop_requires_postgres_primary_profile_readiness() -> None:
    repo = Path(__file__).resolve().parents[1]
    config = json.loads((repo / "config" / "goal-loop.yaml").read_text(encoding="utf-8"))
    deployment = next(item for item in config["dimensions"] if item["id"] == "deployment_ops_migration")
    gates = {item["id"]: item for item in deployment["phase_gates"]["production_ready"]}

    assert gates["postgres_primary_profile_ready"] == {
        "id": "postgres_primary_profile_ready",
        "kind": "json_fields_match",
        "path": "artifacts/readiness/runtime-readiness-*.json",
        "latest": True,
        "conditions": [
            {"field": "status", "equals": "pass"},
            {"field": "profile", "equals": "vps_public"},
            {"field": "databaseUrlRequired", "equals": True},
            {"field": "databaseUrlConfigured", "equals": True},
        ],
    }
    assert gates["postgres_primary_acceptance_passed"] == {
        "id": "postgres_primary_acceptance_passed",
        "kind": "json_fields_match",
        "path": "artifacts/deployment/postgres-primary-acceptance-*.json",
        "latest": True,
        "conditions": [
            {"field": "status", "equals": "pass"},
            {"field": "profile", "equals": "vps_public"},
            {"field": "databaseUrlConfigured", "equals": True},
            {"field": "summary.coreTableCount", "min": 8},
            {"field": "summary.populatedCoreTableCount", "min": 8},
            {"field": "summary.totalPostgresRows", "min": 1},
            {"field": "summary.pgDumpStatus", "equals": "pass"},
        ],
    }


def test_private_research_goal_loop_requires_document_grounding_contract() -> None:
    repo = Path(__file__).resolve().parents[1]
    config = json.loads((repo / "config" / "goal-loop.yaml").read_text(encoding="utf-8"))
    document_layer = next(item for item in config["dimensions"] if item["id"] == "source_document_layer")
    gates = {item["id"]: item for item in document_layer["phase_gates"]["production_ready"]}

    assert gates["document_gate_acceptance_contract"] == {
        "id": "document_gate_acceptance_contract",
        "kind": "json_fields_match",
        "path": "artifacts/deployment/document-grounding-acceptance-*.json",
        "conditions": [
            {"field": "status", "equals": "pass"},
            {"field": "summary.documentCount", "min": 1},
            {"field": "summary.chunkCount", "min": 1},
            {"field": "summary.chunkArtifactRowCount", "min": 1},
            {"field": "summary.evidenceSpanCount", "min": 1},
        ],
    }


def test_private_research_goal_loop_requires_real_collector_coverage_contract() -> None:
    repo = Path(__file__).resolve().parents[1]
    config = json.loads((repo / "config" / "goal-loop.yaml").read_text(encoding="utf-8"))
    coverage = next(item for item in config["dimensions"] if item["id"] == "collector_coverage")
    gates = {item["id"]: item for item in coverage["phase_gates"]["production_ready"]}

    assert gates["collector_coverage_contract"] == {
        "id": "collector_coverage_contract",
        "kind": "json_fields_match",
        "path": "artifacts/runs/*/*/source-coverage.json",
        "conditions": [
            {"field": "status", "equals": "pass"},
            {"field": "dry_run", "equals": False},
            {"field": "source_count", "min": 1},
            {"field": "source_type_count", "min": 1},
            {"field": "event_count", "min": 1},
            {"field": "event_source_count", "min": 1},
        ],
    }


def test_private_research_goal_loop_requires_experiment_loop_contract() -> None:
    repo = Path(__file__).resolve().parents[1]
    config = json.loads((repo / "config" / "goal-loop.yaml").read_text(encoding="utf-8"))
    experiment = next(item for item in config["dimensions"] if item["id"] == "experiment_loop")
    gates = {item["id"]: item for item in experiment["phase_gates"]["production_ready"]}

    assert gates["experiment_acceptance_contract"] == {
        "id": "experiment_acceptance_contract",
        "kind": "json_fields_match",
        "path": "artifacts/deployment/experiment-loop-acceptance-*.json",
        "conditions": [
            {"field": "status", "equals": "pass"},
            {"field": "summary.executedCount", "min": 1},
            {"field": "summary.passedCount", "min": 1},
            {"field": "summary.blueprintCount", "min": 1},
            {"field": "summary.runCount", "min": 1},
            {"field": "summary.evaluationCount", "min": 1},
            {"field": "summary.artifactCount", "min": 1},
        ],
    }


def test_private_research_goal_loop_requires_single_file_vps_and_webui_acceptance() -> None:
    repo = Path(__file__).resolve().parents[1]
    config = json.loads((repo / "config" / "goal-loop.yaml").read_text(encoding="utf-8"))
    deployment = next(item for item in config["dimensions"] if item["id"] == "deployment_ops_migration")
    webui = next(item for item in config["dimensions"] if item["id"] == "webui_monitoring")
    deployment_gates = {item["id"]: item for item in deployment["phase_gates"]["production_ready"]}
    webui_gates = {item["id"]: item for item in webui["phase_gates"]["production_ready"]}

    assert deployment_gates["vps_acceptance_single_artifact"] == {
        "id": "vps_acceptance_single_artifact",
        "kind": "json_fields_match",
        "path": "artifacts/deployment/vps-acceptance-*.json",
        "conditions": [
            {"field": "status", "equals": "pass"},
            {"field": "profile", "equals": "vps_public"},
        ],
    }
    assert webui_gates["webui_remote_acceptance_suite_linked"] == {
        "id": "webui_remote_acceptance_suite_linked",
        "kind": "json_fields_match",
        "path": "artifacts/deployment/remote-acceptance-suite-*.json",
        "conditions": [
            {"field": "status", "equals": "pass"},
            {"field": "deployment.acceptance.status", "equals": "pass"},
            {"field": "deployment.proofVerification.contracts.webuiRemoteAcceptance.status", "equals": "pass"},
        ],
    }
    assert webui_gates["webui_remote_acceptance_single_artifact"] == {
        "id": "webui_remote_acceptance_single_artifact",
        "kind": "json_fields_match",
        "path": "artifacts/deployment/webui-remote-acceptance-*.json",
        "conditions": [
            {"field": "status", "equals": "pass"},
            {"field": "profile", "equals": "vps_public"},
        ],
    }


def test_goal_loop_json_fields_match_requires_one_artifact_to_satisfy_all_conditions(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    deployment_dir = repo / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "remote-vps-acceptance-a.json").write_text(
        json.dumps(
            {
                "status": "pass",
                "preflight": {"status": "fail"},
                "remote": {"status": "fail"},
                "import": {"importedCount": 0},
            }
        ),
        encoding="utf-8",
    )
    (deployment_dir / "remote-vps-acceptance-b.json").write_text(
        json.dumps(
            {
                "status": "fail",
                "preflight": {"status": "pass"},
                "remote": {"status": "pass"},
                "import": {"importedCount": 2},
            }
        ),
        encoding="utf-8",
    )
    (repo / "README.md").write_text("ok", encoding="utf-8")
    config = {
        "goal_id": "private_research_os",
        "dimensions": [
            {
                "id": "deployment_ops_migration",
                "label": "Deployment",
                "target_status": "production_ready",
                "phase_gates": {
                    "scaffolded": [{"id": "doc", "kind": "path_exists", "path": "README.md"}],
                    "implemented": [{"id": "module", "kind": "path_exists", "path": "README.md"}],
                    "tested": [{"id": "test", "kind": "path_exists", "path": "README.md"}],
                    "exercised_end_to_end": [{"id": "e2e", "kind": "path_exists", "path": "README.md"}],
                    "production_ready": [
                        {
                            "id": "remote_vps_single_receipt_complete",
                            "kind": "json_fields_match",
                            "path": "artifacts/deployment/remote-vps-acceptance-*.json",
                            "conditions": [
                                {"field": "status", "equals": "pass"},
                                {"field": "preflight.status", "equals": "pass"},
                                {"field": "remote.status", "equals": "pass"},
                                {"field": "import.importedCount", "min": 2},
                            ],
                        }
                    ],
                },
            }
        ],
    }
    config_path = repo / "config" / "goal-loop.yaml"
    config_path.parent.mkdir()
    config_path.write_text(json.dumps(config), encoding="utf-8")

    result = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-06-13T02:05:00Z",
    )

    dimension = result["dimensions"][0]
    assert dimension["current_status"] == "exercised_end_to_end"
    check = dimension["next_gap"]["missing_evidence"][0]
    assert check["id"] == "remote_vps_single_receipt_complete"
    assert check["status"] == "no_single_match"
    assert check["match_count"] == 2

    (deployment_dir / "remote-vps-acceptance-c.json").write_text(
        json.dumps(
            {
                "status": "pass",
                "preflight": {"status": "pass"},
                "remote": {"status": "pass"},
                "import": {"importedCount": 2},
            }
        ),
        encoding="utf-8",
    )
    result = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-06-13T02:06:00Z",
    )

    dimension = result["dimensions"][0]
    assert dimension["current_status"] == "production_ready"
    check = dimension["checks_by_stage"]["production_ready"][0]
    assert check["status"] == "pass"
    assert check["best_path"].endswith("remote-vps-acceptance-c.json")


def test_private_research_goal_loop_deployment_ops_requires_report_push_delivery() -> None:
    repo = Path(__file__).resolve().parents[1]
    config = json.loads((repo / "config" / "goal-loop.yaml").read_text(encoding="utf-8"))
    dimension = next(item for item in config["dimensions"] if item["id"] == "deployment_ops_migration")
    gates = dimension["phase_gates"]
    production_ready_ids = {item["id"] for item in gates["production_ready"]}

    assert "report_push_notification_sent" in production_ready_ids
    assert "report_push_state_artifact" in production_ready_ids


def test_private_research_goal_loop_deployment_ops_requires_restore_acceptance() -> None:
    repo = Path(__file__).resolve().parents[1]
    config = json.loads((repo / "config" / "goal-loop.yaml").read_text(encoding="utf-8"))
    dimension = next(item for item in config["dimensions"] if item["id"] == "deployment_ops_migration")
    gates = dimension["phase_gates"]
    production_ready_ids = {item["id"] for item in gates["production_ready"]}

    assert "runtime_restore_acceptance_passed" in production_ready_ids
    assert "runtime_restore_mode" in production_ready_ids


def test_private_research_goal_loop_deployment_ops_requires_ai_provider_readiness() -> None:
    repo = Path(__file__).resolve().parents[1]
    config = json.loads((repo / "config" / "goal-loop.yaml").read_text(encoding="utf-8"))
    dimension = next(item for item in config["dimensions"] if item["id"] == "deployment_ops_migration")
    production_ready = dimension["phase_gates"]["production_ready"]
    gates = {item["id"]: item for item in production_ready}

    assert gates["ai_provider_readiness_passed"] == {
        "id": "ai_provider_readiness_passed",
        "kind": "json_fields_match",
        "path": "artifacts/deployment/ai-provider-readiness-*.json",
        "latest": True,
        "conditions": [
            {"field": "status", "equals": "pass"},
            {"field": "profile", "equals": "vps_public"},
        ],
    }


def test_private_research_goal_loop_expert_lens_acceptance_requires_vps_profile() -> None:
    repo = Path(__file__).resolve().parents[1]
    config = json.loads((repo / "config" / "goal-loop.yaml").read_text(encoding="utf-8"))
    dimension = next(item for item in config["dimensions"] if item["id"] == "expert_lens_rag_debate")
    production_ready = dimension["phase_gates"]["production_ready"]
    gates = {item["id"]: item for item in production_ready}

    assert {"field": "profile", "equals": "vps_public"} in gates["expert_lens_acceptance_contract"]["conditions"]
    assert gates["expert_lens_acceptance_contract"]["latest"] is True


def test_private_research_goal_loop_expert_lens_e2e_requires_single_debate_artifact() -> None:
    repo = Path(__file__).resolve().parents[1]
    config = json.loads((repo / "config" / "goal-loop.yaml").read_text(encoding="utf-8"))
    dimension = next(item for item in config["dimensions"] if item["id"] == "expert_lens_rag_debate")
    gates = dimension["phase_gates"]["exercised_end_to_end"]

    assert gates == [
        {
            "id": "expert_lens_debate_single_artifact",
            "kind": "json_fields_match",
            "path": "artifacts/runs/*/*/expert-lens-debate.json",
            "conditions": [
                {"field": "status", "equals": "pass"},
                {"field": "lens_count", "min": 3},
                {"field": "combined_experiment_count", "min": 3},
            ],
        }
    ]


def test_goal_loop_does_not_combine_expert_lens_debate_fields_across_artifacts(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "README.md").write_text("ok", encoding="utf-8")
    debate_a = repo / "artifacts" / "runs" / "2026-06-17" / "a" / "expert-lens-debate.json"
    debate_b = repo / "artifacts" / "runs" / "2026-06-17" / "b" / "expert-lens-debate.json"
    debate_a.parent.mkdir(parents=True)
    debate_b.parent.mkdir(parents=True)
    debate_a.write_text(
        json.dumps({"status": "pass", "lens_count": 1, "combined_experiment_count": 0}),
        encoding="utf-8",
    )
    debate_b.write_text(
        json.dumps({"status": "fail", "lens_count": 6, "combined_experiment_count": 4}),
        encoding="utf-8",
    )
    config = {
        "goal_id": "private_research_os",
        "dimensions": [
            {
                "id": "expert_lens_rag_debate",
                "label": "Expert Lens",
                "target_status": "exercised_end_to_end",
                "phase_gates": {
                    "scaffolded": [{"id": "doc", "kind": "path_exists", "path": "README.md"}],
                    "implemented": [{"id": "runtime", "kind": "path_exists", "path": "README.md"}],
                    "tested": [{"id": "tests", "kind": "path_exists", "path": "README.md"}],
                    "exercised_end_to_end": [
                        {
                            "id": "expert_lens_debate_single_artifact",
                            "kind": "json_fields_match",
                            "path": "artifacts/runs/*/*/expert-lens-debate.json",
                            "conditions": [
                                {"field": "status", "equals": "pass"},
                                {"field": "lens_count", "min": 3},
                                {"field": "combined_experiment_count", "min": 3},
                            ],
                        }
                    ],
                },
            }
        ],
    }
    config_path = repo / "config" / "goal-loop.yaml"
    config_path.parent.mkdir()
    config_path.write_text(json.dumps(config), encoding="utf-8")

    result = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-06-17T12:45:00Z",
    )

    dimension = result["dimensions"][0]
    assert dimension["current_status"] == "tested"
    check = dimension["next_gap"]["missing_evidence"][0]
    assert check["id"] == "expert_lens_debate_single_artifact"
    assert check["status"] == "no_single_match"
    assert check["match_count"] == 2

    debate_c = repo / "artifacts" / "runs" / "2026-06-17" / "c" / "expert-lens-debate.json"
    debate_c.parent.mkdir(parents=True)
    debate_c.write_text(
        json.dumps({"status": "pass", "lens_count": 3, "combined_experiment_count": 3}),
        encoding="utf-8",
    )
    result = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-06-17T12:46:00Z",
    )

    dimension = result["dimensions"][0]
    assert dimension["current_status"] == "exercised_end_to_end"
    check = dimension["checks_by_stage"]["exercised_end_to_end"][0]
    assert check["best_path"].endswith("expert-lens-debate.json")


def test_goal_loop_does_not_accept_local_profile_for_production_ai_provider(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "README.md").write_text("ok", encoding="utf-8")
    deployment_dir = repo / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "ai-provider-readiness-local.json").write_text(
        json.dumps({"status": "pass", "profile": "local_dev"}),
        encoding="utf-8",
    )
    config = {
        "goal_id": "private_research_os",
        "dimensions": [
            {
                "id": "deployment_ops_migration",
                "label": "Deployment",
                "target_status": "production_ready",
                "phase_gates": {
                    "scaffolded": [{"id": "doc", "kind": "path_exists", "path": "README.md"}],
                    "implemented": [{"id": "module", "kind": "path_exists", "path": "README.md"}],
                    "tested": [{"id": "test", "kind": "path_exists", "path": "README.md"}],
                    "exercised_end_to_end": [{"id": "e2e", "kind": "path_exists", "path": "README.md"}],
                    "production_ready": [
                        {
                            "id": "ai_provider_readiness_passed",
                            "kind": "json_fields_match",
                            "path": "artifacts/deployment/ai-provider-readiness-*.json",
                            "latest": True,
                            "conditions": [
                                {"field": "status", "equals": "pass"},
                                {"field": "profile", "equals": "vps_public"},
                            ],
                        }
                    ],
                },
            }
        ],
    }
    config_path = repo / "config" / "goal-loop.yaml"
    config_path.parent.mkdir()
    config_path.write_text(json.dumps(config), encoding="utf-8")

    result = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-06-17T12:30:00Z",
    )

    dimension = result["dimensions"][0]
    assert dimension["current_status"] == "exercised_end_to_end"
    check = dimension["next_gap"]["missing_evidence"][0]
    assert check["id"] == "ai_provider_readiness_passed"
    assert check["status"] == "no_single_match"
    assert check["candidates"][0]["failed_conditions"][0]["field"] == "profile"


def test_goal_loop_adds_postgres_primary_profile_remediation(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "README.md").write_text("ok", encoding="utf-8")
    readiness_dir = repo / "artifacts" / "readiness"
    readiness_dir.mkdir(parents=True)
    (readiness_dir / "runtime-readiness-missing-db.json").write_text(
        json.dumps(
            {
                "status": "fail",
                "profile": "vps_public",
                "databaseUrlRequired": True,
                "databaseUrlConfigured": False,
            }
        ),
        encoding="utf-8",
    )
    config = {
        "goal_id": "private_research_os",
        "dimensions": [
            {
                "id": "deployment_ops_migration",
                "label": "Deployment",
                "target_status": "production_ready",
                "phase_gates": {
                    "scaffolded": [{"id": "doc", "kind": "path_exists", "path": "README.md"}],
                    "implemented": [{"id": "module", "kind": "path_exists", "path": "README.md"}],
                    "tested": [{"id": "test", "kind": "path_exists", "path": "README.md"}],
                    "exercised_end_to_end": [{"id": "e2e", "kind": "path_exists", "path": "README.md"}],
                    "production_ready": [
                        {
                            "id": "postgres_primary_profile_ready",
                            "kind": "json_fields_match",
                            "path": "artifacts/readiness/runtime-readiness-*.json",
                            "latest": True,
                            "conditions": [
                                {"field": "status", "equals": "pass"},
                                {"field": "profile", "equals": "vps_public"},
                                {"field": "databaseUrlRequired", "equals": True},
                                {"field": "databaseUrlConfigured", "equals": True},
                            ],
                        }
                    ],
                },
            }
        ],
    }
    config_path = repo / "config" / "goal-loop.yaml"
    config_path.parent.mkdir()
    config_path.write_text(json.dumps(config), encoding="utf-8")

    result = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-06-17T12:30:00Z",
    )

    check = result["dimensions"][0]["next_gap"]["missing_evidence"][0]
    assert check["id"] == "postgres_primary_profile_ready"
    assert "sudoedit /opt/getinformation/secrets/env/getinformation.env" in check["remediationCommand"]
    assert "scripts/runtime_readiness.py --profile vps_public --require-database-url" in check["remediationCommand"]
    assert "scripts/init_runtime_db.py --profile vps_public" in check["remediationCommand"]
    assert "GETINFO_DATABASE_URL" in check["remediationDescription"]


def test_goal_loop_adds_postgres_primary_acceptance_remediation(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "README.md").write_text("ok", encoding="utf-8")
    deployment_dir = repo / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "postgres-primary-acceptance-fail.json").write_text(
        json.dumps(
            {
                "status": "fail",
                "profile": "vps_public",
                "databaseUrlConfigured": True,
                "summary": {
                    "coreTableCount": 8,
                    "populatedCoreTableCount": 3,
                    "totalPostgresRows": 10,
                    "pgDumpStatus": "pass",
                },
            }
        ),
        encoding="utf-8",
    )
    config = {
        "goal_id": "private_research_os",
        "dimensions": [
            {
                "id": "deployment_ops_migration",
                "label": "Deployment",
                "target_status": "production_ready",
                "phase_gates": {
                    "scaffolded": [{"id": "doc", "kind": "path_exists", "path": "README.md"}],
                    "implemented": [{"id": "module", "kind": "path_exists", "path": "README.md"}],
                    "tested": [{"id": "test", "kind": "path_exists", "path": "README.md"}],
                    "exercised_end_to_end": [{"id": "e2e", "kind": "path_exists", "path": "README.md"}],
                    "production_ready": [
                        {
                            "id": "postgres_primary_acceptance_passed",
                            "kind": "json_fields_match",
                            "path": "artifacts/deployment/postgres-primary-acceptance-*.json",
                            "latest": True,
                            "conditions": [
                                {"field": "status", "equals": "pass"},
                                {"field": "profile", "equals": "vps_public"},
                                {"field": "databaseUrlConfigured", "equals": True},
                                {"field": "summary.coreTableCount", "min": 8},
                                {"field": "summary.populatedCoreTableCount", "min": 8},
                                {"field": "summary.totalPostgresRows", "min": 1},
                                {"field": "summary.pgDumpStatus", "equals": "pass"},
                            ],
                        }
                    ],
                },
            }
        ],
    }
    config_path = repo / "config" / "goal-loop.yaml"
    config_path.parent.mkdir()
    config_path.write_text(json.dumps(config), encoding="utf-8")

    result = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-06-17T12:30:00Z",
    )

    check = result["dimensions"][0]["next_gap"]["missing_evidence"][0]
    assert check["id"] == "postgres_primary_acceptance_passed"
    assert "scripts/bootstrap_local_postgres.py --profile vps_public --install-missing --execute" in check["remediationCommand"]
    assert "scripts/postgres_primary_acceptance.py --profile vps_public" in check["remediationCommand"]
    assert "populated Postgres primary acceptance artifact" in check["remediationDescription"]


def test_goal_loop_latest_json_evidence_uses_latest_artifact_not_historical_pass(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "README.md").write_text("ok", encoding="utf-8")
    deployment_dir = repo / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "ai-provider-readiness-old.json").write_text(
        json.dumps({"status": "pass", "profile": "vps_public", "createdAt": "2026-06-17T01:00:00+00:00"}),
        encoding="utf-8",
    )
    (deployment_dir / "ai-provider-readiness-new.json").write_text(
        json.dumps({"status": "fail", "profile": "vps_public", "createdAt": "2026-06-17T02:00:00+00:00"}),
        encoding="utf-8",
    )
    config = {
        "goal_id": "private_research_os",
        "dimensions": [
            {
                "id": "deployment_ops_migration",
                "label": "Deployment",
                "target_status": "production_ready",
                "phase_gates": {
                    "scaffolded": [{"id": "doc", "kind": "path_exists", "path": "README.md"}],
                    "implemented": [{"id": "module", "kind": "path_exists", "path": "README.md"}],
                    "tested": [{"id": "test", "kind": "path_exists", "path": "README.md"}],
                    "exercised_end_to_end": [{"id": "e2e", "kind": "path_exists", "path": "README.md"}],
                    "production_ready": [
                        {
                            "id": "ai_provider_readiness_passed",
                            "kind": "json_fields_match",
                            "path": "artifacts/deployment/ai-provider-readiness-*.json",
                            "latest": True,
                            "conditions": [
                                {"field": "status", "equals": "pass"},
                                {"field": "profile", "equals": "vps_public"},
                            ],
                        }
                    ],
                },
            }
        ],
    }
    config_path = repo / "config" / "goal-loop.yaml"
    config_path.parent.mkdir()
    config_path.write_text(json.dumps(config), encoding="utf-8")

    result = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-06-17T13:00:00Z",
    )

    dimension = result["dimensions"][0]
    assert dimension["current_status"] == "exercised_end_to_end"
    check = dimension["next_gap"]["missing_evidence"][0]
    assert check["status"] == "no_single_match"
    assert check["latestOnly"] is True
    assert check["match_count"] == 1
    assert check["total_match_count"] == 2
    assert check["latestPath"].endswith("ai-provider-readiness-new.json")
    assert check["candidates"][0]["failed_conditions"][0]["field"] == "status"

    (deployment_dir / "ai-provider-readiness-newer.json").write_text(
        json.dumps({"status": "pass", "profile": "vps_public", "createdAt": "2026-06-17T03:00:00+00:00"}),
        encoding="utf-8",
    )
    result = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-06-17T13:01:00Z",
    )

    assert result["dimensions"][0]["current_status"] == "production_ready"


def test_goal_loop_adds_deployment_remediation_commands_from_atlas_handoff(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "README.md").write_text("ok", encoding="utf-8")
    deployment_dir = repo / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "atlas-handoff-20260614T010000Z.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "ready",
                "commands": {
                    "localProofReturn": [
                        "python3 scripts/remote_vps_deploy.py --host azureuser@203.0.113.10"
                    ]
                },
                "proofReturn": {
                    "proofVerificationCommand": "python3 scripts/verify_deployment_proof.py artifacts/deployment --profile local_dev"
                },
                "webuiProof": {
                    "tunnelCommand": "ssh -N -L 8765:127.0.0.1:8765 azureuser@203.0.113.10",
                    "acceptanceCommand": "python3 scripts/webui_remote_acceptance.py --profile vps_public --webui-url http://127.0.0.1:8765 --allow-loopback",
                },
                "operatorTaskPack": {
                    "runnerCommand": "python3 scripts/run_atlas_task_pack.py --handoff artifacts/deployment/atlas-handoff-20260614T010000Z.json --dry-run",
                    "steps": [
                        {
                            "id": "run_remote_vps_deploy",
                            "command": "python3 scripts/remote_vps_deploy.py --host azureuser@203.0.113.10",
                        },
                        {
                            "id": "run_webui_remote_acceptance",
                            "command": "python3 scripts/webui_remote_acceptance.py --profile vps_public --webui-url http://127.0.0.1:8765 --allow-loopback",
                        },
                        {
                            "id": "run_remote_acceptance_suite",
                            "command": "python3 scripts/remote_acceptance_suite.py --host azureuser@203.0.113.10",
                        },
                    ],
                    "completionGate": {
                        "command": "python3 scripts/verify_deployment_proof.py artifacts/deployment --profile local_dev"
                    },
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    config = {
        "goal_id": "private_research_os",
        "dimensions": [
            {
                "id": "deployment_ops_migration",
                "label": "Deployment",
                "target_status": "production_ready",
                "phase_gates": {
                    "scaffolded": [{"id": "doc", "kind": "path_exists", "path": "README.md"}],
                    "implemented": [{"id": "module", "kind": "path_exists", "path": "README.md"}],
                    "tested": [{"id": "test", "kind": "path_exists", "path": "README.md"}],
                    "exercised_end_to_end": [{"id": "e2e", "kind": "path_exists", "path": "README.md"}],
                    "production_ready": [
                        {
                            "id": "deployment_proof_verification_complete",
                            "kind": "json_fields_match",
                            "path": "artifacts/deployment/deployment-proof-verification-*.json",
                            "conditions": [
                                {"field": "status", "equals": "pass"},
                                {"field": "completeProof", "equals": True},
                            ],
                        },
                        {
                            "id": "remote_acceptance_suite_complete",
                            "kind": "json_fields_match",
                            "path": "artifacts/deployment/remote-acceptance-suite-*.json",
                            "conditions": [
                                {"field": "status", "equals": "pass"},
                                {"field": "deployment.status", "equals": "pass"},
                                {"field": "deployment.proofVerification.status", "equals": "pass"},
                                {"field": "deployment.proofVerification.completeProof", "equals": True},
                            ],
                        },
                        {
                            "id": "remote_vps_single_receipt_complete",
                            "kind": "json_fields_match",
                            "path": "artifacts/deployment/remote-vps-acceptance-*.json",
                            "conditions": [
                                {"field": "status", "equals": "pass"},
                                {"field": "preflight.status", "equals": "pass"},
                                {"field": "remote.status", "equals": "pass"},
                                {"field": "import.importedCount", "min": 2},
                            ],
                        },
                        {
                            "id": "ai_provider_readiness_passed",
                            "kind": "json_fields_match",
                            "path": "artifacts/deployment/ai-provider-readiness-*.json",
                            "conditions": [{"field": "status", "equals": "pass"}],
                        },
                    ],
                },
            },
            {
                "id": "webui_monitoring",
                "label": "WebUI",
                "target_status": "production_ready",
                "phase_gates": {
                    "scaffolded": [{"id": "doc", "kind": "path_exists", "path": "README.md"}],
                    "implemented": [{"id": "server", "kind": "path_exists", "path": "README.md"}],
                    "tested": [{"id": "tests", "kind": "path_exists", "path": "README.md"}],
                    "exercised_end_to_end": [{"id": "e2e", "kind": "path_exists", "path": "README.md"}],
                    "production_ready": [
                        {
                            "id": "webui_remote_acceptance_single_artifact",
                            "kind": "json_fields_match",
                            "path": "artifacts/deployment/webui-remote-acceptance-*.json",
                            "conditions": [
                                {"field": "status", "equals": "pass"},
                                {"field": "profile", "equals": "vps_public"},
                            ],
                        }
                    ],
                },
            },
        ],
    }
    config_path = repo / "config" / "goal-loop.yaml"
    config_path.parent.mkdir()
    config_path.write_text(json.dumps(config), encoding="utf-8")

    result = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-06-14T01:10:00Z",
    )

    deployment = next(item for item in result["dimensions"] if item["id"] == "deployment_ops_migration")
    deployment_missing = {
        item["id"]: item for item in deployment["next_gap"]["missing_evidence"]
    }
    assert (
        deployment_missing["deployment_proof_verification_complete"]["remediationCommand"]
        == "python3 scripts/verify_deployment_proof.py artifacts/deployment --profile local_dev"
    )
    assert (
        deployment_missing["remote_vps_single_receipt_complete"]["remediationCommand"]
        == "python3 scripts/remote_vps_deploy.py --host azureuser@203.0.113.10"
    )
    assert (
        deployment_missing["remote_acceptance_suite_complete"]["remediationCommand"]
        == "python3 scripts/remote_acceptance_suite.py --host azureuser@203.0.113.10"
    )
    assert (
        deployment_missing["ai_provider_readiness_passed"]["remediationCommand"]
        == "python3 scripts/expert_lens_backlog_bridge.py --repo-root /opt/getinformation/repo --profile vps_public && "
        "python3 scripts/expert_lens_backlog_executor.py --repo-root /opt/getinformation/repo --profile vps_public --ai-mode off && "
        "python3 scripts/ai_provider_readiness.py --profile vps_public"
    )
    assert deployment_missing["remote_vps_single_receipt_complete"]["remediationSource"] == "atlas_handoff"

    webui = next(item for item in result["dimensions"] if item["id"] == "webui_monitoring")
    webui_missing = webui["next_gap"]["missing_evidence"][0]
    assert (
        webui_missing["remediationCommand"]
        == "ssh -N -L 8765:127.0.0.1:8765 azureuser@203.0.113.10 && python3 scripts/webui_remote_acceptance.py --profile vps_public --webui-url http://127.0.0.1:8765 --allow-loopback"
    )
    assert webui_missing["remediationSource"] == "atlas_handoff"


def test_goal_loop_adds_expert_lens_remediation_chain(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "README.md").write_text("ok", encoding="utf-8")
    config = {
        "goal_id": "private_research_os",
        "dimensions": [
            {
                "id": "expert_lens_rag_debate",
                "label": "Expert Lens",
                "target_status": "production_ready",
                "phase_gates": {
                    "scaffolded": [{"id": "doc", "kind": "path_exists", "path": "README.md"}],
                    "implemented": [{"id": "runtime", "kind": "path_exists", "path": "README.md"}],
                    "tested": [{"id": "tests", "kind": "path_exists", "path": "README.md"}],
                    "exercised_end_to_end": [
                        {
                            "id": "expert_lens_debate_passed",
                            "kind": "json_field_equals",
                            "path": "artifacts/runs/*/*/expert-lens-debate.json",
                            "field": "status",
                            "equals": "pass",
                        }
                    ],
                },
            }
        ],
    }
    config_path = repo / "config" / "goal-loop.yaml"
    config_path.parent.mkdir()
    config_path.write_text(json.dumps(config), encoding="utf-8")

    result = run_goal_loop_status(
        repo_root=repo,
        config_path=config_path,
        timestamp="2026-06-17T06:00:00Z",
    )

    expert = result["dimensions"][0]
    missing = expert["next_gap"]["missing_evidence"][0]
    assert missing["id"] == "expert_lens_debate_passed"
    assert "scripts/expert_lens_backlog_bridge.py --repo-root /opt/getinformation/repo --profile vps_public" in missing["remediationCommand"]
    assert "scripts/expert_lens_backlog_executor.py --repo-root /opt/getinformation/repo --profile vps_public --ai-mode off" in missing["remediationCommand"]
    assert "scripts/ai_provider_readiness.py --profile vps_public" in missing["remediationCommand"]
    assert "scripts/run_contract.py --contract contracts/daily-heavy-intelligence.yaml" in missing["remediationCommand"]
    assert "scripts/expert_lens_acceptance.py --profile vps_public" in missing["remediationCommand"]
