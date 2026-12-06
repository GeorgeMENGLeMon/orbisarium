from __future__ import annotations

import json
from pathlib import Path

from getinfo.intelligence.expert_lens_depth_loop import (
    _canonical_sha256,
    _depth_non_loop_evaluation_sha256,
    _depth_state_projection_sha256,
    _loop_closure_attestation_hmac,
    _score_loop_closure,
    build_depth_improvement_tasks,
    evaluate_expert_lens_depth,
    write_depth_loop_evaluation,
)


LOOP_KEY = b"expert-lens-loop-test-integrity-key"


def _workflow() -> dict:
    return {
        "lens_packets": [
            {"lens_id": "minimal_builder_systems_lens", "task": "Do not claim to be a person."},
            {"lens_id": "world_model_causal_lens", "task": "Do not claim to be a person."},
            {"lens_id": "representation_ablation_lens", "task": "Do not claim to be a person."},
        ]
    }


def _rich_text(label: str, repeats: int = 80) -> str:
    return " ".join(f"{label} mechanism experiment evidence transfer falsification {i}" for i in range(repeats))


def _strong_lens_output(lens_id: str, marker: str) -> dict:
    return {
        "lens_id": lens_id,
        "answer_markdown": _rich_text(marker, 80),
        "key_claims": [{"claim": f"{marker} claim {i}", "evidence_ids": [f"ev_{i}"]} for i in range(5)],
        "research_hypotheses": [{"hypothesis": f"{marker} hypothesis {i}", "falsification": "ablation"} for i in range(3)],
        "experiment_ideas": [{"title": f"{marker} experiment {i}", "metric": "transfer delta"} for i in range(2)],
        "method_transfer": [{"from": marker, "to": "new domain"}, {"from": "workflow", "to": marker}],
        "cognitive_operator_output": {
            "operator_id": f"{lens_id}_operator",
            "research_object": f"{marker} research object",
            "operator_steps": [
                f"extract {marker} mechanism",
                f"build {marker} experiment",
                f"falsify {marker} transfer",
            ],
            "unique_contribution": f"{marker} adds a distinct research object beyond neutral analysis.",
            "experiment_shape": f"{marker} experiment with baseline, metric, and falsification.",
            "falsification": f"{marker} fails if specificity and transfer do not improve.",
        },
        "blind_spots": [{"risk": "negative result missing"}, {"risk": "benchmark leakage"}],
        "source_urls": ["https://example.com/source", "https://example.com/paper"],
        "uncertainty": "medium; requires stronger corpus evidence",
    }


def _strong_experiment(index: int) -> dict:
    return {
        "title": f"Experiment {index}",
        "dataset": "curated benchmark slice",
        "baseline": "retrieval-only baseline",
        "metric": "validated insight gain",
        "code_plan": "implement runner, trace logger, and ablation switch",
        "model_or_system": "shared-context expert-lens workflow",
        "compute_estimate": "single workstation or small VPS",
        "minimal_experiment": "run ten signals through baseline and lens workflow",
        "expected_result": "lens workflow produces more falsifiable experiments",
        "falsification": "fails if experiments are not more specific than baseline",
    }


def _strong_artifact() -> dict:
    return {
        "research_problem_reframe": _rich_text("problem", 40),
        "novelty_gap_map": [{"gap": f"gap {i}", "evidence_ids": [f"ev_{i}"]} for i in range(5)],
        "invention_hypotheses": [{"hypothesis": f"h{i}", "falsification": "controlled ablation"} for i in range(5)],
        "experiment_blueprints": [_strong_experiment(0), _strong_experiment(1), _strong_experiment(2)],
        "implementation_path": [{"step": f"build step {i}", "artifact": "code"} for i in range(5)],
        "method_transfer_candidates": [{"pattern": f"pattern {i}", "target": "new domain"} for i in range(3)],
        "failure_modes": [{"mode": f"failure {i}", "test": "negative control"} for i in range(3)],
        "personal_research_fit": _rich_text("personal research fit", 40),
        "next_exploration_tasks": [{"task": f"explore {i}", "why": "close evidence gap"} for i in range(4)],
        "lens_trace": {"trace": "complete"},
        "source_urls": ["https://example.com/source", "https://example.com/paper"],
    }


def _strong_debate() -> dict:
    return {
        "status": "validated",
        "context_id": "ctx_depth_loop",
        "context_receipt_sha256": "a" * 64,
        "source_contribution_ids": [f"contribution_{i}" for i in range(3)],
        "consensus": [{"point": f"consensus {i}"} for i in range(3)],
        "disagreement": [{"axis": f"axis {i}"} for i in range(2)],
        "blind_spots": [{"risk": f"risk {i}"} for i in range(3)],
        "combined_experiments": [_strong_experiment(10), _strong_experiment(11)],
        "operator_contribution_matrix": [
            {"lens_id": f"lens_{i}", "operator": f"operator_{i}", "added_beyond_baseline": "different research object"}
            for i in range(3)
        ],
        "winning_lens_contributions": [{"lens": f"lens {i}", "contribution": "specific experiment"} for i in range(3)],
        "rejected_lens_claims": [{"claim": f"weak {i}", "reason": "unsupported"} for i in range(2)],
        "next_exploration_tasks": [{"task": f"search {i}"} for i in range(3)],
    }


def _sign_loop_item(
    item: dict,
    *,
    state_binding: dict | None = None,
    observed_state_projection_sha256: str = "b" * 64,
    observed_non_loop_evaluation_sha256: str = "d" * 64,
) -> None:
    reanalyzed = list(
        item.get("reanalyzed_evidence_ids") or [item["new_evidence_ids"][0]]
    )
    references = dict(
        item.get("evidence_references")
        or {
            evidence_id: [
                f"neutral_output.key_claims[{index}].evidence_ids[0]"
            ]
            for index, evidence_id in enumerate(reanalyzed)
        }
    )
    improvement_receipt_sha256 = _canonical_sha256(
        {
            "completed_tasks": item.get("completed_tasks") or [],
            "new_evidence_ids": item.get("new_evidence_ids") or [],
            "new_evidence_fingerprints": item.get("new_evidence_fingerprints") or {},
            "receipts": item.get("receipts") or [],
        }
    )
    attestation = {
        "schema_version": 2 if state_binding is not None else 1,
        "baseline_iteration_id": str(item.get("iteration_id") or ""),
        "observed_iteration_id": str(item.get("observed_iteration_id") or "repair_02"),
        "completed_tasks": list(item.get("completed_tasks") or []),
        "new_evidence_ids": list(item.get("new_evidence_ids") or []),
        "reanalyzed_evidence_ids": reanalyzed,
        "reanalyzed_evidence_count": len(reanalyzed),
        "evidence_references": references,
        "score_delta": float(item.get("score_delta") or 0.0),
        "baseline_non_loop_average_score": float(
            item.get("baseline_non_loop_average_score") or 8.25
        ),
        "observed_non_loop_average_score": float(
            item.get("observed_non_loop_average_score") or 9.5
        ),
        "quality_target_score": float(item.get("quality_target_score") or 9.5),
        "baseline_state_projection_sha256": "a" * 64,
        "observed_state_projection_sha256": observed_state_projection_sha256,
        "baseline_non_loop_evaluation_sha256": "c" * 64,
        "observed_non_loop_evaluation_sha256": observed_non_loop_evaluation_sha256,
        "improvement_receipt_sha256": improvement_receipt_sha256,
        "receipts_sha256": _canonical_sha256(item.get("receipts") or []),
    }
    if state_binding is not None:
        attestation["state_binding"] = state_binding
    item["closure_attestation"] = attestation
    item["closure_attestation_hmac_sha256"] = _loop_closure_attestation_hmac(
        LOOP_KEY,
        attestation,
    )


def _validated_loop_history(*, signed: bool = False) -> list[dict]:
    history = [
        {
            "iteration_id": "repair_01",
            "status": "completed",
            "completed_tasks": ["depth_loop_expert_corpus_coverage"],
            "new_evidence_ids": ["expert_pub_doc_a", "expert_pub_doc_b"],
            "receipts": [
                {
                    "receipt_id": "receipt_repair_01",
                    "task_id": "depth_loop_expert_corpus_coverage",
                    "status": "validated",
                    "evidence_ids": ["expert_pub_doc_a", "expert_pub_doc_b"],
                }
            ],
            "score_delta": 1.25,
            "baseline_average_score": 8.25,
            "observed_average_score": 9.5,
            "baseline_non_loop_average_score": 8.25,
            "observed_non_loop_average_score": 9.5,
            "quality_target_score": 9.5,
            "reanalyzed_evidence_ids": ["expert_pub_doc_a"],
            "reanalyzed_evidence_count": 1,
            "reanalyzed_with_new_evidence": True,
            "evidence_references": {
                "expert_pub_doc_a": [
                    "neutral_output.key_claims[0].evidence_ids[0]"
                ]
            },
        }
    ]
    if signed:
        _sign_loop_item(history[0])
    return history


def _governed_contracts() -> tuple[dict, dict, list[dict]]:
    operator_ids = [f"operator_{i}" for i in range(3)]
    contributions = []
    for index, operator_id in enumerate(operator_ids):
        chunk_id = f"expert_chunk_{index}"
        contributions.append(
            {
                "contribution_id": f"contribution_{index}",
                "operator_id": operator_id,
                "task_id": f"task_{index}",
                "research_object_kind": f"research_object_{index}",
                "claims": [{"claim_id": f"claim_{index}", "text": "bounded claim", "evidence_chunk_ids": [chunk_id]}],
                "mechanism": f"distinct mechanism {index}",
                "hypothesis": f"falsifiable hypothesis {index}",
                "experiment": {"variables": ["v"], "baselines": ["b"], "metrics": ["m"], "falsifiers": ["f"]},
                "evidence_chunk_ids": [chunk_id],
                "corpus_citations": [
                    {
                        "chunk_id": chunk_id,
                        "document_id": f"document_{index}",
                        "evidence_id": f"evidence_{index}",
                        "source_url": f"https://example.com/operator/{index}",
                    }
                ],
                "context_id": "ctx_depth_loop",
                "context_receipt_sha256": "a" * 64,
                "uncertainty": ["bounded uncertainty"],
                "conflicts": ["explicit conflict"],
                "next_questions": ["bounded next question"],
            }
        )
    context = {
        "context_id": "ctx_depth_loop",
        "receipt": {"receipt_sha256": "a" * 64},
    }
    selection = {
        "status": "ready",
        "selected_operator_ids": operator_ids,
        "context_receipt_sha256": "a" * 64,
    }
    return context, selection, contributions


def _strong_corpus() -> list[dict]:
    docs: list[dict] = []
    for lens_id in ["minimal_builder_systems_lens", "world_model_causal_lens", "representation_ablation_lens"]:
        for index in range(8):
            docs.append(
                {
                    "document_id": f"{lens_id}_doc_{index}",
                    "lens_id": lens_id,
                    "document_type": ["paper", "blog", "talk", "github"][index % 4],
                    "trust_tier": "official" if index == 0 else "primary",
                    "source_url": f"https://example.com/{lens_id}/{index}",
                    "title": f"{lens_id} document {index}",
                    "text": _rich_text(lens_id, 8),
                }
            )
    return docs


def _strong_chunks() -> list[dict]:
    return [
        {
            "chunk_id": f"chunk_{i}",
            "document_id": f"doc_{i}",
            "source_url": f"https://example.com/source/{i % 6}",
            "title": f"Source chunk {i}",
            "text": _rich_text(f"chunk {i}", 3),
        }
        for i in range(16)
    ]


def test_depth_loop_rejects_shallow_scaffold_and_creates_next_tasks() -> None:
    evaluation = evaluate_expert_lens_depth(
        workflow=_workflow(),
        neutral_output={"answer_markdown": "Looks important."},
        lens_outputs=[
            {"lens_id": "a", "answer_markdown": "This matters. Do experiments."},
            {"lens_id": "b", "answer_markdown": "This matters. Do experiments."},
        ],
        debate_output={},
        analysis_artifact={},
        expert_corpus_documents=[],
        source_document_chunks=[],
    )

    assert evaluation["status"] == "fail"
    assert evaluation["target_score"] == 9.5
    assert evaluation["overall_score"] < 9.5
    assert evaluation["next_loop_tasks"]
    assert {task["dimension"] for task in evaluation["next_loop_tasks"]} >= {
        "expert_corpus_coverage",
        "loop_closure",
        "live_execution_trace",
    }


def test_depth_loop_uses_minimum_dimension_not_average() -> None:
    evaluation = evaluate_expert_lens_depth(
        workflow=_workflow(),
        neutral_output={
            "answer_markdown": _rich_text("neutral", 80),
            "key_claims": list(range(5)),
            "research_hypotheses": list(range(3)),
            "experiment_ideas": list(range(2)),
            "missing_evidence": ["none"],
            "source_urls": ["https://example.com/a", "https://example.com/b"],
            "uncertainty": "medium",
        },
        lens_outputs=[
            _strong_lens_output("minimal_builder_systems_lens", "builder alpha"),
            _strong_lens_output("world_model_causal_lens", "world model beta"),
            _strong_lens_output("representation_ablation_lens", "representation gamma"),
        ],
        debate_output=_strong_debate(),
        analysis_artifact=_strong_artifact(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        loop_history=[],
        execution_trace=[{"event": "ai_agent.completed", "agent_id": "neutral_frontier_researcher_baseline"}],
    )

    assert evaluation["average_score"] > evaluation["overall_score"]
    assert evaluation["status"] == "fail"
    assert any(item["dimension"] == "loop_closure" and item["status"] == "fail" for item in evaluation["dimensions"])


def test_depth_loop_can_pass_only_when_every_dimension_is_strong() -> None:
    lens_outputs = [
        _strong_lens_output("minimal_builder_systems_lens", "builder alpha trace"),
        _strong_lens_output("world_model_causal_lens", "causal beta planning"),
        _strong_lens_output("representation_ablation_lens", "ablation gamma benchmark"),
    ]
    context_envelope, operator_selection, contributions = _governed_contracts()
    evaluation = evaluate_expert_lens_depth(
        workflow=_workflow(),
        neutral_output={
            "answer_markdown": _rich_text("neutral baseline", 90),
            "key_claims": list(range(5)),
            "research_hypotheses": list(range(3)),
            "experiment_ideas": list(range(2)),
            "missing_evidence": ["missing negative results"],
            "source_urls": ["https://example.com/a", "https://example.com/b"],
            "uncertainty": "medium",
        },
        lens_outputs=lens_outputs,
        debate_output=_strong_debate(),
        analysis_artifact=_strong_artifact(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        loop_history=_validated_loop_history(signed=True),
        loop_history_integrity_key=LOOP_KEY,
        execution_trace=[
            {"event": "ai_agent.completed", "agent_id": "neutral_frontier_researcher_baseline"},
            {"event": "ai_agent.completed", "agent_id": "expert_lens_worker"},
            {"event": "ai_agent.completed", "agent_id": "expert_lens_worker"},
            {"event": "ai_agent.completed", "agent_id": "expert_lens_worker"},
            {"event": "expert_lens.critic_completed", "agent_id": "expert_lens_cross_debate_critic"},
        ],
        context_envelope=context_envelope,
        operator_selection=operator_selection,
        contributions=contributions,
    )

    assert evaluation["status"] == "pass"
    assert evaluation["overall_score"] >= 9.5
    assert all(item["score"] >= 9.5 for item in evaluation["dimensions"])


def test_evaluator_binds_loop_closure_to_current_state() -> None:
    context_envelope, operator_selection, contributions = _governed_contracts()
    binding = {
        "run_id": "run_a",
        "execution_run_id": "run_a_02",
        "topic_id": "agent_systems",
        "dossier_id": "dossier_a",
        "dossier_snapshot_sha256": "3" * 64,
        "context_compaction_manifest_sha256": "4" * 64,
    }
    kwargs = {
        "workflow": _workflow(),
        "neutral_output": {
            "answer_markdown": _rich_text("neutral baseline", 90),
            "key_claims": list(range(5)),
            "research_hypotheses": list(range(3)),
            "experiment_ideas": list(range(2)),
            "missing_evidence": ["missing negative results"],
            "source_urls": ["https://example.com/a", "https://example.com/b"],
            "uncertainty": "medium",
        },
        "lens_outputs": [
            _strong_lens_output("minimal_builder_systems_lens", "builder alpha trace"),
            _strong_lens_output("world_model_causal_lens", "causal beta planning"),
            _strong_lens_output("representation_ablation_lens", "ablation gamma benchmark"),
        ],
        "debate_output": _strong_debate(),
        "analysis_artifact": _strong_artifact(),
        "expert_corpus_documents": _strong_corpus(),
        "source_document_chunks": _strong_chunks(),
        "idea_signatures": [
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        "execution_trace": [
            {"event": "ai_agent.completed", "agent_id": "neutral_frontier_researcher_baseline"},
            {"event": "ai_agent.completed", "agent_id": "expert_lens_worker"},
            {"event": "ai_agent.completed", "agent_id": "expert_lens_worker"},
            {"event": "ai_agent.completed", "agent_id": "expert_lens_worker"},
            {"event": "expert_lens.critic_completed", "agent_id": "expert_lens_cross_debate_critic"},
        ],
        "context_envelope": context_envelope,
        "operator_selection": operator_selection,
        "contributions": contributions,
        "state_binding": binding,
    }
    unsigned = evaluate_expert_lens_depth(**kwargs)
    observed_non_loop_sha256 = _depth_non_loop_evaluation_sha256(unsigned)
    observed_state_sha256 = _depth_state_projection_sha256(
        {
            **kwargs,
            "context_compaction": {},
            "operator_debate": kwargs["debate_output"],
            "governed_executions": [],
        }
    )
    history = _validated_loop_history()
    history[0]["new_evidence_fingerprints"] = {
        "expert_pub_doc_a": "1" * 64,
        "expert_pub_doc_b": "2" * 64,
    }
    _sign_loop_item(
        history[0],
        state_binding=binding,
        observed_state_projection_sha256=observed_state_sha256,
        observed_non_loop_evaluation_sha256=observed_non_loop_sha256,
    )

    accepted = evaluate_expert_lens_depth(
        **kwargs,
        loop_history=history,
        loop_history_integrity_key=LOOP_KEY,
    )
    replayed = evaluate_expert_lens_depth(
        **{**kwargs, "state_binding": {**binding, "dossier_id": "dossier_b"}},
        loop_history=history,
        loop_history_integrity_key=LOOP_KEY,
    )

    assert accepted["status"] == "pass"
    assert replayed["status"] == "fail"
    assert next(
        item for item in replayed["dimensions"] if item["dimension"] == "loop_closure"
    )["status"] == "fail"


def test_loop_closure_rejects_queued_tasks_without_validated_execution_receipt() -> None:
    score, blockers = _score_loop_closure(
        [
            {
                "status": "completed",
                "completed_tasks": [
                    "run_neutral_baseline",
                    "depth_loop_expert_corpus_coverage",
                ],
                "new_evidence_ids": ["existing_document_1"],
                "score_delta": 1.0,
                "receipts": [],
            }
        ]
    )

    assert score == 0.0
    assert blockers == ["loop_not_closed_with_validated_evidence_improvement"]


def test_loop_closure_requires_receipt_to_cover_every_new_evidence_id() -> None:
    history = _validated_loop_history()
    history[0]["receipts"][0]["evidence_ids"] = ["expert_pub_doc_a"]

    score, blockers = _score_loop_closure(history)

    assert score == 0.0
    assert blockers == ["loop_not_closed_with_validated_evidence_improvement"]


def test_loop_closure_accepts_validated_reanalysis_at_saturated_quality() -> None:
    history = _validated_loop_history()
    history[0].update(
        {
            "score_delta": 0.0,
            "baseline_non_loop_average_score": 9.96,
            "observed_non_loop_average_score": 9.96,
            "non_loop_score_delta": 0.0,
            "quality_target_score": 9.5,
            "quality_preserved_at_target": True,
            "reanalyzed_evidence_ids": ["expert_pub_doc_a"],
            "reanalyzed_evidence_count": 1,
            "reanalyzed_with_new_evidence": True,
        }
    )
    _sign_loop_item(history[0])

    score, blockers = _score_loop_closure(history, integrity_key=LOOP_KEY)

    assert score == 10.0
    assert blockers == []


def test_loop_closure_rejects_saturated_quality_without_new_evidence_reanalysis() -> None:
    history = _validated_loop_history()
    history[0].update(
        {
            "score_delta": 0.0,
            "baseline_non_loop_average_score": 9.96,
            "observed_non_loop_average_score": 9.96,
            "non_loop_score_delta": 0.0,
            "quality_target_score": 9.5,
            "quality_preserved_at_target": True,
            "reanalyzed_evidence_ids": [],
            "reanalyzed_evidence_count": 0,
            "reanalyzed_with_new_evidence": False,
        }
    )

    score, blockers = _score_loop_closure(history)

    assert score == 0.0
    assert blockers == ["loop_not_closed_with_validated_evidence_improvement"]


def test_loop_closure_rejects_saturated_reanalysis_when_quality_regresses() -> None:
    history = _validated_loop_history()
    history[0].update(
        {
            "score_delta": 0.0,
            "baseline_non_loop_average_score": 9.96,
            "observed_non_loop_average_score": 9.5,
            "non_loop_score_delta": -0.46,
            "quality_target_score": 9.5,
            "quality_preserved_at_target": False,
            "reanalyzed_evidence_ids": ["expert_pub_doc_a"],
            "reanalyzed_evidence_count": 1,
            "reanalyzed_with_new_evidence": True,
        }
    )

    score, blockers = _score_loop_closure(history)

    assert score == 0.0
    assert blockers == ["loop_not_closed_with_validated_evidence_improvement"]


def test_loop_closure_rejects_unattested_caller_supplied_history() -> None:
    score, blockers = _score_loop_closure(_validated_loop_history())

    assert score == 0.0
    assert blockers == ["loop_not_closed_with_validated_evidence_improvement"]


def test_loop_closure_rejects_signed_history_replayed_across_state_binding() -> None:
    history = _validated_loop_history()
    history[0]["new_evidence_fingerprints"] = {
        "expert_pub_doc_a": "1" * 64,
        "expert_pub_doc_b": "2" * 64,
    }
    original_binding = {
        "run_id": "run_a",
        "execution_run_id": "run_a_02",
        "topic_id": "agent_systems",
        "dossier_id": "dossier_a",
        "dossier_snapshot_sha256": "3" * 64,
        "context_compaction_manifest_sha256": "4" * 64,
    }
    _sign_loop_item(history[0], state_binding=original_binding)

    score, blockers = _score_loop_closure(
        history,
        integrity_key=LOOP_KEY,
        expected_state_binding={**original_binding, "dossier_id": "dossier_b"},
        expected_observed_state_projection_sha256="b" * 64,
        expected_observed_non_loop_evaluation_sha256="d" * 64,
    )

    assert score == 0.0
    assert blockers == ["loop_not_closed_with_validated_evidence_improvement"]


def test_loop_closure_accepts_matching_state_bound_attestation() -> None:
    history = _validated_loop_history()
    history[0]["new_evidence_fingerprints"] = {
        "expert_pub_doc_a": "1" * 64,
        "expert_pub_doc_b": "2" * 64,
    }
    binding = {
        "run_id": "run_a",
        "execution_run_id": "run_a_02",
        "topic_id": "agent_systems",
        "dossier_id": "dossier_a",
        "dossier_snapshot_sha256": "3" * 64,
        "context_compaction_manifest_sha256": "4" * 64,
    }
    _sign_loop_item(history[0], state_binding=binding)

    score, blockers = _score_loop_closure(
        history,
        integrity_key=LOOP_KEY,
        expected_state_binding=binding,
        expected_observed_state_projection_sha256="b" * 64,
        expected_observed_non_loop_evaluation_sha256="d" * 64,
    )

    assert score == 10.0
    assert blockers == []


def test_loop_closure_rejects_resigned_placeholder_current_state_hash() -> None:
    history = _validated_loop_history()
    history[0]["new_evidence_fingerprints"] = {
        "expert_pub_doc_a": "1" * 64,
        "expert_pub_doc_b": "2" * 64,
    }
    binding = {
        "run_id": "run_a",
        "execution_run_id": "run_a_02",
        "topic_id": "agent_systems",
        "dossier_id": "dossier_a",
        "dossier_snapshot_sha256": "3" * 64,
        "context_compaction_manifest_sha256": "4" * 64,
    }
    _sign_loop_item(
        history[0],
        state_binding=binding,
        observed_state_projection_sha256="f" * 64,
    )

    score, blockers = _score_loop_closure(
        history,
        integrity_key=LOOP_KEY,
        expected_state_binding=binding,
        expected_observed_state_projection_sha256="b" * 64,
        expected_observed_non_loop_evaluation_sha256="d" * 64,
    )

    assert score == 0.0
    assert blockers == ["loop_not_closed_with_validated_evidence_improvement"]


def test_loop_closure_rejects_resigned_improvement_receipt_mismatch() -> None:
    history = _validated_loop_history()
    history[0]["new_evidence_fingerprints"] = {
        "expert_pub_doc_a": "1" * 64,
        "expert_pub_doc_b": "2" * 64,
    }
    binding = {
        "run_id": "run_a",
        "execution_run_id": "run_a_02",
        "topic_id": "agent_systems",
        "dossier_id": "dossier_a",
        "dossier_snapshot_sha256": "3" * 64,
        "context_compaction_manifest_sha256": "4" * 64,
    }
    _sign_loop_item(history[0], state_binding=binding)
    history[0]["closure_attestation"]["improvement_receipt_sha256"] = "e" * 64
    history[0]["closure_attestation_hmac_sha256"] = _loop_closure_attestation_hmac(
        LOOP_KEY,
        history[0]["closure_attestation"],
    )

    score, blockers = _score_loop_closure(
        history,
        integrity_key=LOOP_KEY,
        expected_state_binding=binding,
        expected_observed_state_projection_sha256="b" * 64,
        expected_observed_non_loop_evaluation_sha256="d" * 64,
    )

    assert score == 0.0
    assert blockers == ["loop_not_closed_with_validated_evidence_improvement"]


def test_loop_closure_rejects_non_finite_score_delta() -> None:
    history = _validated_loop_history()
    history[0]["score_delta"] = "inf"
    _sign_loop_item(history[0])

    score, blockers = _score_loop_closure(history, integrity_key=LOOP_KEY)

    assert score == 0.0
    assert blockers == ["loop_not_closed_with_validated_evidence_improvement"]


def test_loop_closure_handles_malformed_reanalysis_count_as_failure() -> None:
    history = _validated_loop_history()
    history[0].update(
        {
            "score_delta": 0.0,
            "baseline_non_loop_average_score": 9.96,
            "observed_non_loop_average_score": 9.96,
            "quality_target_score": 9.5,
            "quality_preserved_at_target": True,
            "reanalyzed_evidence_ids": ["expert_pub_doc_a"],
            "reanalyzed_evidence_count": "not-a-number",
            "reanalyzed_with_new_evidence": True,
        }
    )
    _sign_loop_item(history[0])
    history[0]["closure_attestation"]["reanalyzed_evidence_count"] = "not-a-number"
    history[0]["closure_attestation_hmac_sha256"] = _loop_closure_attestation_hmac(
        LOOP_KEY,
        history[0]["closure_attestation"],
    )

    score, blockers = _score_loop_closure(history, integrity_key=LOOP_KEY)

    assert score == 0.0
    assert blockers == ["loop_not_closed_with_validated_evidence_improvement"]


def test_depth_gates_accept_governed_typed_contracts_without_legacy_extras() -> None:
    context_envelope, operator_selection, contributions = _governed_contracts()
    typed_lens_outputs = [
        {"lens_id": f"typed_lens_{index}", **contribution}
        for index, contribution in enumerate(contributions)
    ]
    operator_ids = [item["operator_id"] for item in contributions]
    chunk_ids = [item["evidence_chunk_ids"][0] for item in contributions]
    typed_experiments = [
        {
            "experiment_id": f"typed_experiment_{index}",
            "title": f"Governed cross-operator experiment {index}",
            "operator_ids": operator_ids[:2] if index == 0 else operator_ids[1:],
            "variables": [f"intervention_{index}"],
            "baselines": ["neutral frontier baseline"],
            "metrics": ["validated evidence gain"],
            "falsifiers": ["no gain over the neutral baseline"],
            "evidence_chunk_ids": chunk_ids[:2] if index == 0 else chunk_ids[1:],
        }
        for index in range(2)
    ]
    typed_debate = {
        "status": "validated",
        "context_id": context_envelope["context_id"],
        "context_receipt_sha256": context_envelope["receipt"]["receipt_sha256"],
        "source_contribution_ids": [item["contribution_id"] for item in contributions],
        "consensus": [
            {"text": f"consensus {index}", "operator_ids": [operator_id], "evidence_chunk_ids": [chunk_id]}
            for index, (operator_id, chunk_id) in enumerate(zip(operator_ids, chunk_ids))
        ],
        "disagreements": [
            {
                "issue": f"bounded disagreement {index}",
                "positions": ["retain mechanism", "replace mechanism"],
                "operator_ids": operator_ids[:2],
                "evidence_chunk_ids": chunk_ids[:2],
            }
            for index in range(2)
        ],
        "rejected_claims": [
            {"text": f"rejected {index}", "reason": "unsupported", "operator_ids": [operator_ids[index]], "evidence_chunk_ids": [chunk_ids[index]]}
            for index in range(2)
        ],
        "blind_spots": [
            {"text": f"blind spot {index}", "operator_ids": [operator_id], "evidence_chunk_ids": [chunk_id]}
            for index, (operator_id, chunk_id) in enumerate(zip(operator_ids, chunk_ids))
        ],
        "combined_experiments": typed_experiments,
        "operator_contribution_matrix": [
            {
                "contribution_id": item["contribution_id"],
                "operator_id": item["operator_id"],
                "added_beyond_baseline": item["mechanism"],
                "evidence_chunk_ids": item["evidence_chunk_ids"],
            }
            for item in contributions
        ],
        "winning_contribution_fragments": [
            {
                "contribution_id": item["contribution_id"],
                "claim_id": item["claims"][0]["claim_id"],
                "evidence_chunk_ids": item["claims"][0]["evidence_chunk_ids"],
            }
            for item in contributions
        ],
        "next_questions": [
            {"text": f"next question {index}", "operator_ids": [operator_id], "evidence_chunk_ids": [chunk_id]}
            for index, (operator_id, chunk_id) in enumerate(zip(operator_ids, chunk_ids))
        ],
    }
    typed_artifact = {
        "research_problem_reframe": "Bound the research problem to validated operator evidence.",
        "operator_selection": operator_selection,
        "contributions": contributions,
        "operator_debate": typed_debate,
        "experiment_blueprints": typed_experiments,
    }

    evaluation = evaluate_expert_lens_depth(
        workflow=_workflow(),
        neutral_output={
            "answer_markdown": _rich_text("neutral baseline", 90),
            "key_claims": list(range(5)),
            "research_hypotheses": list(range(3)),
            "experiment_ideas": list(range(2)),
            "missing_evidence": ["negative evidence"],
            "source_urls": ["https://example.com/a", "https://example.com/b"],
            "uncertainty": "bounded",
        },
        lens_outputs=typed_lens_outputs,
        debate_output=typed_debate,
        analysis_artifact=typed_artifact,
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        context_envelope=context_envelope,
        operator_selection=operator_selection,
        contributions=contributions,
    )
    dimensions = {item["dimension"]: item for item in evaluation["dimensions"]}

    assert dimensions["lens_research_invention"]["score"] >= 9.5
    assert dimensions["cross_lens_debate_quality"]["score"] >= 9.5
    assert dimensions["analysis_artifact_depth"]["score"] >= 9.5
    assert dimensions["experiment_blueprint_specificity"]["score"] >= 9.5


def test_depth_loop_writes_inspectable_artifact(tmp_path: Path) -> None:
    evaluation = {
        "status": "fail",
        "overall_score": 4.0,
        "next_loop_tasks": build_depth_improvement_tasks(
            {
                "dimensions": [
                    {
                        "dimension": "expert_corpus_coverage",
                        "score": 3.0,
                        "target_score": 9.5,
                        "status": "fail",
                        "blockers": ["insufficient_expert_corpus:test"],
                    }
                ]
            }
        ),
    }
    path = write_depth_loop_evaluation(tmp_path, evaluation, iteration_id="iter_001")

    assert path.exists()
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["next_loop_tasks"][0]["dimension"] == "expert_corpus_coverage"


def test_evaluator_accepts_metadata_from_a_persisted_blocked_state() -> None:
    evaluation = evaluate_expert_lens_depth(
        workflow={"lens_packets": []},
        neutral_output={},
        lens_outputs=[],
        debate_output={},
        analysis_artifact={},
        expert_corpus_documents=[],
        source_document_chunks=[],
        blocked_reason="ai_provider_missing_credentials",
        blocked_detail="No governed provider was available.",
        provider_preflight={"status": "blocked"},
    )

    assert evaluation["status"] == "fail"
