from __future__ import annotations

import json
from pathlib import Path

import pytest

from getinfo.harness.context import ContextAllocator
from getinfo.harness.contracts import ContextBudget, Observation, TaskNode
from getinfo.intelligence.expert_lens import load_expert_lens_profiles
from getinfo.intelligence.expert_lens_rag import (
    build_cognitive_operator_contract,
    build_ai_cross_lens_debate_task,
    build_expert_lens_rag_workflow,
    build_neutral_baseline_task,
    evaluate_lens_distinctiveness,
    retrieve_expert_corpus_chunks,
)


FIXTURE_PATH = Path("tests/fixtures/expert_corpus/verified_operator_chunks.json")


def _verified_fixture() -> tuple[dict, list[dict]]:
    payload = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    return payload["signal_context"], payload["chunks"]


def _context(signal_context: dict, chunks: list[dict]):
    observations = [
        Observation(
            dossier_id=signal_context["dossier_id"],
            observation_id="rag_signal_observation",
            evidence_ids=("rag_signal_evidence",),
            chunk_id="source_chunk_agent_signal",
            text=signal_context["summary"],
            source_ref=signal_context["source_url"],
        )
    ]
    observations.extend(
        Observation(
            dossier_id=signal_context["dossier_id"],
            observation_id=f"rag_observation_{chunk['chunk_id']}",
            evidence_ids=(chunk["evidence_id"],),
            chunk_id=chunk["chunk_id"],
            text=chunk["text"],
            source_ref=chunk["source_url"],
        )
        for chunk in chunks
    )
    task = TaskNode(
        task_id="rag_operator_context",
        dossier_id=signal_context["dossier_id"],
        objective="Build a governed operator workflow.",
        task_type="research_operator_selection",
        evidence_ids=tuple(
            sorted({evidence_id for item in observations for evidence_id in item.evidence_ids})
        ),
    )
    return ContextAllocator().allocate(
        task=task,
        observations=observations,
        budget=ContextBudget(max_chars=100_000, max_chunks=100, max_tokens=30_000),
        sequence_no=2,
    )


def test_retrieve_expert_corpus_chunks_uses_profile_evidence_and_signal_overlap() -> None:
    profile = next(
        item
        for item in load_expert_lens_profiles("config/expert-lens-profiles.yaml")
        if item["id"] == "agent_trajectory_react_lens"
    )
    chunks = [
        {
            "chunk_id": "expert_chunk_react_exact",
            "document_id": "doc_react",
            "evidence_id": "src_shunyu_yao_scholar",
            "lens_id": "agent_trajectory_react_lens",
            "title": "ReAct paper note",
            "text": "ReAct interleaves reasoning and acting with tool use, search, observation, reflection, and agent trajectories.",
            "method_signal": "Interleave reasoning with actions and observations in tool trajectories.",
            "source_url": "https://arxiv.org/abs/2210.03629",
            "source_kind": "primary_paper",
            "trust_tier": "primary",
            "valid_from": "2022-10-06",
            "method_evidence_eligible": True,
            "corpus_role": "verified_public_work",
        },
        {
            "chunk_id": "expert_chunk_unrelated_exact",
            "document_id": "doc_unrelated",
            "evidence_id": "src_kaiming_he_scholar",
            "lens_id": "representation_ablation_lens",
            "title": "Vision benchmark note",
            "text": "Image classification benchmark and residual representation learning.",
            "method_signal": "Run image benchmark representation ablations.",
            "source_url": "https://arxiv.org/abs/1512.03385",
            "source_kind": "primary_paper",
            "trust_tier": "primary",
            "valid_from": "2015-12-10",
            "method_evidence_eligible": True,
            "corpus_role": "verified_public_work",
        },
        {
            "chunk_id": "expert_chunk_profile_seed_overlap",
            "document_id": "doc_profile_seed",
            "evidence_id": "src_shunyu_yao_scholar",
            "lens_id": "agent_trajectory_react_lens",
            "title": "Profile seed",
            "text": "Agent workflow reliability tool search reflection trajectory " * 20,
            "source_url": "https://example.com/profile",
            "source_kind": "profile",
            "trust_tier": "official",
            "valid_from": "2026-01-01",
            "method_evidence_eligible": False,
            "corpus_role": "profile_discovery_seed",
        },
        {
            "chunk_id": "expert_chunk_unclassified_overlap",
            "document_id": "doc_unclassified",
            "evidence_id": "src_shunyu_yao_scholar",
            "lens_id": "agent_trajectory_react_lens",
            "title": "Legacy chunk without evidence governance",
            "text": "Agent workflow reliability tool search reflection trajectory " * 30,
            "source_url": "https://example.com/unclassified",
            "source_kind": "unknown",
            "trust_tier": "official",
            "valid_from": "2026-01-01",
        },
    ]

    chunks = retrieve_expert_corpus_chunks(
        profile,
        {
            "title": "Agent workflow reliability",
            "summary": "Shared context, search, tool use, reflection, and trajectory reliability.",
        },
        chunks,
        max_chunks=2,
    )

    assert chunks
    assert chunks[0]["chunk_id"] == "expert_chunk_react_exact"
    assert chunks[0]["document_id"] == "doc_react"
    assert chunks[0]["evidence_id"] == "src_shunyu_yao_scholar"
    assert chunks[0]["retrieval_score"] > 0
    assert chunks[0]["retrieval_vector"]["evidence_confidence"] is None
    assert all(chunk["chunk_id"] != "expert_chunk_profile_seed_overlap" for chunk in chunks)
    assert all(chunk["chunk_id"] != "expert_chunk_unclassified_overlap" for chunk in chunks)


def test_cognitive_operator_contract_turns_lens_into_research_operator() -> None:
    profile = next(
        item
        for item in load_expert_lens_profiles("config/expert-lens-profiles.yaml")
        if item["id"] == "world_model_causal_lens"
    )

    contract = build_cognitive_operator_contract(profile)

    assert contract["operator_id"] == "predictive_state_causal_operator"
    assert contract["lens_id"] == "world_model_causal_lens"
    assert "what state is represented" in contract["must_generate"]
    assert "prompt" in contract["experiment_shape"].lower() or "predictive" in contract["experiment_shape"].lower()


def test_unknown_profile_has_no_generic_operator_contract() -> None:
    with pytest.raises(ValueError, match="no governed research operator contract"):
        build_cognitive_operator_contract(
            {
                "id": "generic_famous_person_lens",
                "research_school": "generic advice",
                "task_rubric": {"primary": "give advice"},
            }
        )


def test_neutral_baseline_task_is_not_persona_or_lens_prompt() -> None:
    task = build_neutral_baseline_task(
        {
            "title": "Role prompting signal",
            "source_url": "https://example.com/role",
            "evidence_summary": "Persona prompts may trade clarity for expertise depth.",
        }
    )

    assert "neutral frontier researcher baseline" in task.lower()
    assert "You are" not in task
    assert "expert lens" not in task.lower()


def test_rag_workflow_contains_neutral_baseline_and_distinct_lens_packets() -> None:
    profiles = load_expert_lens_profiles("config/expert-lens-profiles.yaml")
    signal_context, chunks = _verified_fixture()
    context = _context(signal_context, chunks)
    workflow = build_expert_lens_rag_workflow(
        signal_context=signal_context,
        profiles=profiles,
        expert_documents=chunks,
        context_envelope=context,
        min_lenses=3,
        max_lenses=6,
    )

    assert workflow["neutral_baseline"]["task"]
    assert workflow["operator_selection"]["status"] == "ready"
    assert workflow["operator_selection"]["context_receipt_sha256"] == context.receipt.receipt_sha256
    assert workflow["operator_tasks"]
    assert workflow["contributions"] == []
    assert 3 <= len(workflow["lens_packets"]) <= 6
    assert all(packet["expert_corpus_chunks"] for packet in workflow["lens_packets"])
    assert all(
        chunk["chunk_id"].startswith("expert_chunk_")
        for packet in workflow["lens_packets"]
        for chunk in packet["expert_corpus_chunks"]
    )
    assert all(packet["cognitive_operator_contract"]["operator_id"] for packet in workflow["lens_packets"])
    assert "contribution_id" in workflow["lens_packets"][0]["required_output_fields"]
    assert "context_receipt_sha256" in workflow["lens_packets"][0]["required_output_fields"]
    assert all(
        receipt["confidences"]
        for receipt in workflow["operator_selection"]["evidence_receipts"]
    )
    assert all("Use the following verified research operators" in packet["task"] for packet in workflow["lens_packets"])
    assert all("You are" not in packet["task"] for packet in workflow["lens_packets"])
    assert "operator_selection" in workflow["artifact_contract"]["must_include"]
    assert "contributions" in workflow["artifact_contract"]["must_include"]
    assert workflow["critic_contract"]["must_compare_against_neutral_baseline"] is True
    assert workflow["critic_contract"]["formal_debate_allowed"] is True


def test_rag_workflow_without_governed_context_exposes_no_executable_operator_packets() -> None:
    profiles = load_expert_lens_profiles("config/expert-lens-profiles.yaml")
    signal_context, chunks = _verified_fixture()

    workflow = build_expert_lens_rag_workflow(
        signal_context=signal_context,
        profiles=profiles,
        expert_documents=chunks,
        min_lenses=3,
        max_lenses=6,
    )

    assert workflow["operator_selection"]["status"] == "blocked_missing_governed_context"
    assert workflow["lens_packets"] == []
    assert workflow["operator_tasks"] == []
    assert workflow["critic_contract"]["formal_debate_allowed"] is False


def test_ai_cross_lens_debate_task_requires_evidence_based_comparison() -> None:
    task = build_ai_cross_lens_debate_task(
        signal_context={"title": "Agent workflow signal", "source_url": "https://example.com/signal"},
        neutral_output={"answer_markdown": "Neutral analysis", "experiment_ideas": ["baseline eval"]},
        lens_outputs=[
            {
                "lens_id": "minimal_builder_systems_lens",
                "answer_markdown": "Build the smallest loop.",
                "experiment_ideas": ["smoke test"],
                "source_urls": ["https://example.com/signal"],
            },
            {
                "lens_id": "agent_trajectory_react_lens",
                "answer_markdown": "Trace the observation-action loop.",
                "experiment_ideas": ["trajectory eval"],
                "source_urls": ["https://example.com/signal"],
            },
        ],
    )

    assert "neutral baseline" in task.lower()
    assert "consensus" in task
    assert "disagreement" in task
    assert "combined_experiments" in task
    assert "operator_contribution_matrix" in task
    assert "novelty / experiment specificity / falsifiability" in task
    assert "rejected_claims" in task
    assert "next_questions" in task
    assert "You are" not in task


def test_distinctiveness_flags_hat_swapping_outputs() -> None:
    weak = evaluate_lens_distinctiveness(
        [
            {"lens_id": "a", "answer_markdown": "This is important. It matters. Do experiments."},
            {"lens_id": "b", "answer_markdown": "This is important. It matters. Do experiments."},
            {"lens_id": "c", "answer_markdown": "This is important. It matters. Do experiments."},
        ]
    )
    strong = evaluate_lens_distinctiveness(
        [
            {"lens_id": "builder", "answer_markdown": "Build a minimal traceable loop with an eval."},
            {"lens_id": "world_model", "answer_markdown": "Test predictive state and planning under perturbation."},
            {"lens_id": "ablation", "answer_markdown": "Run benchmark slices and representation ablations."},
        ]
    )

    assert weak["status"] == "fail_hat_swapping"
    assert strong["status"] == "pass"
