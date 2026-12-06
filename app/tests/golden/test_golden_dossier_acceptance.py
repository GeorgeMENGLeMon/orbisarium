from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from getinfo.dossiers.golden_benchmark import (
    evaluate_golden_dossier_manifest,
    load_golden_dossier_cases,
)


ROOT = Path(__file__).resolve().parents[2]


def _fixture() -> dict:
    return json.loads(
        (ROOT / "tests" / "fixtures" / "golden" / "kernel_design_autoresearch.complete.json").read_text(
            encoding="utf-8"
        )
    )


def test_golden_dossier_requires_real_research_and_experiment() -> None:
    cases = load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")
    evaluation = evaluate_golden_dossier_manifest(
        _fixture(),
        case=cases["kernel_design_autoresearch"],
    )

    assert evaluation.status == "fixture_pass"
    assert evaluation.evaluator_version == "golden-dossier-evaluator-v6"
    assert evaluation.manifest_mode == "fixture"
    assert evaluation.manifest_origin == "fixture"
    assert evaluation.dossier_snapshot_id == "snapshot_fixture"
    assert len(evaluation.manifest_sha256) == 64
    assert evaluation.evaluation_id.startswith("golden_eval_")
    assert evaluation.conformance_status == "pass"
    assert evaluation.live_acceptance is False
    assert evaluation.live_readiness_blockers == ("live_mode_required", "live_manifest_origin_required")
    assert evaluation.independent_source_families >= 3
    assert evaluation.full_document_count >= 2
    assert evaluation.question_tree_depth >= 2
    assert evaluation.positive_evidence_gain_round_count >= 1
    assert evaluation.falsifiable_hypothesis_count >= 3
    assert evaluation.grounded_operator_contribution_count >= 2
    assert evaluation.neutral_baseline_present is True
    assert evaluation.required_model_stage_status == "pass"
    assert evaluation.materialized_research_action_count >= 1
    assert evaluation.measured_experiment_count >= 1
    assert evaluation.forecast_with_falsifier_count >= 1
    assert evaluation.paper_atlas_evidence_coverage >= 0.95
    assert evaluation.paper_atlas_resolved_node_count >= 2
    assert evaluation.paper_atlas_resolved_edge_count >= 1
    assert evaluation.formal_artifact_review_rounds >= 2
    assert evaluation.critical_visual_blocker_count == 0
    assert evaluation.critical_privacy_blocker_count == 0
    assert evaluation.synthetic_fallback_count == 0
    assert evaluation.output_parity_status == "pass"
    assert evaluation.blockers == ()


def _agent_systems_fixture() -> dict:
    fixture = _fixture()
    fixture["case_id"] = "shunyu_agent_systems"
    fixture["dossier_id"] = "dossier_shunyu_agent_systems"
    fixture["dossier"]["primary_topic_id"] = "topic_shunyu_agent_systems"
    fixture["experiments"][0]["topic_id"] = "topic_shunyu_agent_systems"
    branches = (
        "reasoning_and_planning",
        "tool_use_and_environment_interaction",
        "memory_reflection_and_context",
        "multi_agent_coordination",
        "computer_use_and_gui_agents",
        "embodied_and_world_agents",
        "evaluation_reliability_and_safety",
        "learning_and_self_improvement",
    )
    evidence = []
    coverage = []
    for index, branch_id in enumerate(branches, start=1):
        evidence_id = f"ev_branch_{index}"
        document_id = f"doc_branch_{index}"
        chunk_id = f"chunk_branch_{index}"
        evidence.append(
            {
                "id": evidence_id,
                "source_family": f"agent_systems_family_{index}",
                "full_text_status": "readable",
                "document_id": document_id,
                "chunk_ids": [chunk_id],
            }
        )
        coverage.append(
            {
                "branch_id": branch_id,
                "status": "covered",
                "document_ids": [document_id],
                "chunk_ids": [chunk_id],
                "evidence_ids": [evidence_id],
            }
        )
    fixture["evidence"] = evidence
    fixture["branch_coverage"] = coverage
    fixture["operator_analysis"]["neutral_baseline"]["evidence_ids"] = ["ev_branch_1"]
    for contribution in fixture["operator_analysis"]["contributions"]:
        contribution["evidence_ids"] = ["ev_branch_1"]
    fixture["research_actions"][0]["evidence_ids"] = ["ev_branch_1"]
    fixture["experiments"][0]["evidence_ids"] = ["ev_branch_1"]
    fixture["forecasts"][0]["evidence_ids"] = ["ev_branch_1"]
    return fixture


def test_shunyu_agent_systems_case_requires_all_eight_grounded_branches() -> None:
    cases = load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")
    evaluation = evaluate_golden_dossier_manifest(
        _agent_systems_fixture(),
        case=cases["shunyu_agent_systems"],
    )

    assert evaluation.status == "fixture_pass"
    assert evaluation.required_research_branch_count == 8
    assert evaluation.covered_research_branch_count == 8
    assert evaluation.research_branch_coverage_status == "pass"
    assert evaluation.blockers == ()


def test_shunyu_agent_systems_case_blocks_a_missing_branch() -> None:
    cases = load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")
    fixture = _agent_systems_fixture()
    fixture["branch_coverage"].pop()

    evaluation = evaluate_golden_dossier_manifest(
        fixture,
        case=cases["shunyu_agent_systems"],
    )

    assert evaluation.research_branch_coverage_status == "fail"
    assert "research_branch_missing:learning_and_self_improvement" in evaluation.blockers


def test_branch_coverage_rejects_unresolved_document_and_chunk_ids() -> None:
    cases = load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")
    fixture = _agent_systems_fixture()
    fixture["branch_coverage"][0]["document_ids"] = ["doc_not_in_evidence"]
    fixture["branch_coverage"][0]["chunk_ids"] = ["chunk_not_in_evidence"]

    evaluation = evaluate_golden_dossier_manifest(
        fixture,
        case=cases["shunyu_agent_systems"],
    )

    assert evaluation.research_branch_coverage_status == "fail"
    assert "research_branch_unresolved_documents:reasoning_and_planning" in evaluation.blockers
    assert "research_branch_unresolved_chunks:reasoning_and_planning" in evaluation.blockers


def test_blueprint_executability_is_not_a_measured_research_experiment() -> None:
    cases = load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")
    fixture = _fixture()
    fixture["experiments"][0]["measurement_class"] = "blueprint_validation"
    fixture["experiments"][0]["baseline"] = {
        "name": "blueprint_executability",
        "value": 0.6,
    }
    fixture["experiments"][0]["metric"] = {
        "name": "blueprint_executability",
        "value": 0.9,
    }

    evaluation = evaluate_golden_dossier_manifest(
        fixture,
        case=cases["kernel_design_autoresearch"],
    )

    assert evaluation.measured_experiment_count == 0
    assert "measured_experiments_below_1" in evaluation.blockers


def test_measured_experiment_requires_the_manifest_current_run_binding() -> None:
    cases = load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")
    fixture = _fixture()
    fixture.pop("golden_run_id")

    evaluation = evaluate_golden_dossier_manifest(
        fixture,
        case=cases["kernel_design_autoresearch"],
    )

    assert evaluation.measured_experiment_count == 0
    assert "measured_experiments_below_1" in evaluation.blockers


def test_measured_experiment_from_an_old_run_cannot_satisfy_current_golden() -> None:
    cases = load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")
    fixture = _fixture()
    fixture["experiments"][0]["run_id"] = "previous_golden_run"

    evaluation = evaluate_golden_dossier_manifest(
        fixture,
        case=cases["kernel_design_autoresearch"],
    )

    assert evaluation.measured_experiment_count == 0
    assert "measured_experiments_below_1" in evaluation.blockers


def test_paper_centered_case_rejects_a_single_isolated_paper_node() -> None:
    cases = load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")
    fixture = _fixture()
    fixture["paper_atlas"] = {
        "factual_node_count": 1,
        "evidence_resolved_node_count": 1,
        "factual_edge_count": 0,
        "evidence_resolved_edge_count": 0,
    }

    evaluation = evaluate_golden_dossier_manifest(
        fixture,
        case=cases["kernel_design_autoresearch"],
    )

    assert "paper_atlas_resolved_nodes_below_2" in evaluation.blockers
    assert "paper_atlas_resolved_edges_below_1" in evaluation.blockers


def test_evaluation_identity_is_deterministic_and_snapshot_bound() -> None:
    cases = load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")
    fixture = _fixture()

    first = evaluate_golden_dossier_manifest(fixture, case=cases["kernel_design_autoresearch"])
    second = evaluate_golden_dossier_manifest(fixture, case=cases["kernel_design_autoresearch"])
    changed = _fixture()
    changed["dossier_snapshot"]["content_sha256"] = "different-snapshot"
    third = evaluate_golden_dossier_manifest(changed, case=cases["kernel_design_autoresearch"])

    assert first.evaluation_id == second.evaluation_id
    assert first.manifest_sha256 == second.manifest_sha256
    assert third.evaluation_id != first.evaluation_id
    assert third.manifest_sha256 != first.manifest_sha256


def test_fixture_or_fallback_cannot_impersonate_live_golden_acceptance() -> None:
    cases = load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")
    fixture = _fixture()
    fixture["mode"] = "live"
    fixture["model_runs"].append({"status": "fallback", "provider": "deterministic"})

    evaluation = evaluate_golden_dossier_manifest(
        fixture,
        case=cases["kernel_design_autoresearch"],
    )

    assert evaluation.status == "blocked"
    assert evaluation.conformance_status == "blocked"
    assert evaluation.live_acceptance is False
    assert evaluation.synthetic_fallback_count == 1
    assert "synthetic_or_model_fallback_present" in evaluation.blockers
    assert "live_manifest_origin_required" in evaluation.live_readiness_blockers


def test_fixture_origin_cannot_be_promoted_by_changing_only_mode() -> None:
    cases = load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")
    fixture = _fixture()
    fixture["mode"] = "live"

    evaluation = evaluate_golden_dossier_manifest(
        fixture,
        case=cases["kernel_design_autoresearch"],
    )

    assert evaluation.status == "blocked"
    assert evaluation.conformance_status == "pass"
    assert evaluation.live_acceptance is False
    assert evaluation.blockers == ()
    assert evaluation.live_readiness_blockers == ("live_manifest_origin_required",)


def test_caller_supplied_live_manifest_cannot_bypass_the_trusted_builder() -> None:
    cases = load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")
    forged = _fixture()
    forged["mode"] = "live"
    forged["manifest_origin"] = "persisted_runtime"

    evaluation = evaluate_golden_dossier_manifest(
        forged,
        case=cases["kernel_design_autoresearch"],
    )

    assert evaluation.conformance_status == "pass"
    assert evaluation.status == "blocked"
    assert evaluation.live_acceptance is False
    assert evaluation.live_readiness_blockers == ("persisted_runtime_evaluator_required",)


def test_forecast_requires_horizon_and_grounded_evidence() -> None:
    cases = load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")
    fixture = _fixture()
    fixture["forecasts"][0]["horizon"] = ""
    fixture["forecasts"][0]["evidence_ids"] = []

    evaluation = evaluate_golden_dossier_manifest(
        fixture,
        case=cases["kernel_design_autoresearch"],
    )

    assert evaluation.forecast_with_falsifier_count == 0
    assert "forecasts_with_falsifier_below_1" in evaluation.blockers


def test_visual_review_is_required_even_when_no_visual_blocker_is_recorded() -> None:
    cases = load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")
    fixture = _fixture()
    fixture["reviews"]["visual"] = []

    evaluation = evaluate_golden_dossier_manifest(
        fixture,
        case=cases["kernel_design_autoresearch"],
    )

    assert evaluation.critical_visual_blocker_count == 0
    assert "successful_visual_review_missing" in evaluation.blockers


def test_formal_review_must_converge_to_a_final_pass() -> None:
    cases = load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")
    fixture = _fixture()
    fixture["reviews"]["formal"] = [
        {"round": 1, "status": "revise"},
        {"round": 2, "status": "revise"},
    ]

    evaluation = evaluate_golden_dossier_manifest(
        fixture,
        case=cases["kernel_design_autoresearch"],
    )

    assert evaluation.formal_artifact_review_rounds == 2
    assert "formal_review_final_pass_missing" in evaluation.blockers


def test_failed_formal_review_does_not_count_as_a_completed_round() -> None:
    cases = load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")
    fixture = _fixture()
    fixture["reviews"]["formal"] = [
        {"round": 1, "status": "failed"},
        {"round": 2, "status": "pass"},
    ]

    evaluation = evaluate_golden_dossier_manifest(
        fixture,
        case=cases["kernel_design_autoresearch"],
    )

    assert evaluation.formal_artifact_review_rounds == 1
    assert "formal_review_rounds_below_2" in evaluation.blockers


def test_case_thresholds_are_part_of_the_evaluation_contract() -> None:
    cases = load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")
    case = cases["kernel_design_autoresearch"]
    strict_case = replace(case, minimum_independent_source_families=5)

    evaluation = evaluate_golden_dossier_manifest(_fixture(), case=strict_case)

    assert evaluation.status == "blocked"
    assert "independent_source_families_below_5" in evaluation.blockers


def test_hat_swapping_operator_output_without_corpus_chunks_fails() -> None:
    cases = load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")
    fixture = _fixture()
    fixture["operator_analysis"]["contributions"][0]["expert_corpus_chunk_ids"] = []

    evaluation = evaluate_golden_dossier_manifest(
        fixture,
        case=cases["kernel_design_autoresearch"],
    )

    assert evaluation.status == "blocked"
    assert evaluation.grounded_operator_contribution_count == 1
    assert "grounded_operator_contributions_below_2" in evaluation.blockers


def test_missing_critic_receipt_and_materialized_action_fail() -> None:
    cases = load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")
    fixture = _fixture()
    fixture["model_runs"] = [fixture["model_runs"][1]]
    fixture["research_actions"][0]["artifact_paths"] = []

    evaluation = evaluate_golden_dossier_manifest(
        fixture,
        case=cases["kernel_design_autoresearch"],
    )

    assert evaluation.status == "blocked"
    assert evaluation.required_model_stage_status == "fail"
    assert "required_model_stage_missing_or_unverified:critic" in evaluation.blockers
    assert "materialized_research_actions_below_1" in evaluation.blockers


def test_manifest_build_blocker_is_a_hard_gate() -> None:
    cases = load_golden_dossier_cases(ROOT / "config" / "golden-dossiers.yaml")
    fixture = _fixture()
    fixture["build_receipt"] = {"status": "blocked", "blockers": ["immutable_dossier_snapshot_missing"]}

    evaluation = evaluate_golden_dossier_manifest(
        fixture,
        case=cases["kernel_design_autoresearch"],
    )

    assert evaluation.status == "blocked"
    assert "manifest_build:immutable_dossier_snapshot_missing" in evaluation.blockers
