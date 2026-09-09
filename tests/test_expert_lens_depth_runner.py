from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from getinfo.intelligence.expert_lens import load_expert_lens_profiles
from getinfo.intelligence.expert_lens_depth_runner import (
    _build_governed_context,
    _compact_governed_records,
    _debate_output_contract,
    _dynamic_provider_preflight,
    _governed_stage_id,
    _governance_wall_budget,
    _neutral_output_contract,
    _operator_output_contract,
    _select_governed_stage_attempt,
    _state_binding_hmac,
    run_ai_json_agent,
    run_expert_lens_depth_iteration,
    run_expert_lens_depth_loop,
)
from getinfo.harness.adapters.codex_cli import _strict_codex_schema
from getinfo.harness.contracts import Observation
from getinfo.intelligence.ai_agents import _legacy_contract_json_schema


TASK11_KEY = b"task-11-test-integrity-key-32-bytes!!"


def test_governed_neutral_contract_preserves_research_lists_for_strict_codex() -> None:
    required_fields = [
        "answer_markdown",
        "key_claims",
        "research_hypotheses",
        "experiment_ideas",
        "missing_evidence",
        "source_urls",
        "uncertainty",
    ]

    schema = _strict_codex_schema(
        _legacy_contract_json_schema(_neutral_output_contract(required_fields))
    )

    properties = schema["properties"]
    assert properties["answer_markdown"]["type"] == "string"
    assert properties["key_claims"]["type"] == "array"
    assert properties["research_hypotheses"]["type"] == "array"
    assert properties["experiment_ideas"]["type"] == "array"
    assert properties["missing_evidence"]["type"] == "array"
    assert properties["source_urls"]["type"] == "array"
    assert properties["uncertainty"]["type"] == "string"


def test_governed_operator_contract_preserves_nested_types_for_strict_codex() -> None:
    required_fields = [
        "contribution_id",
        "operator_id",
        "task_id",
        "research_object_kind",
        "claims",
        "mechanism",
        "hypothesis",
        "experiment",
        "evidence_chunk_ids",
        "context_id",
        "context_receipt_sha256",
        "uncertainty",
        "conflicts",
        "next_questions",
    ]

    schema = _strict_codex_schema(
        _legacy_contract_json_schema(_operator_output_contract(required_fields))
    )

    properties = schema["properties"]
    assert properties["claims"]["type"] == "array"
    assert properties["claims"]["items"]["type"] == "object"
    assert properties["claims"]["items"]["properties"]["evidence_chunk_ids"]["type"] == "array"
    assert properties["experiment"]["type"] == "object"
    assert properties["experiment"]["properties"]["metrics"]["type"] == "array"
    assert properties["evidence_chunk_ids"]["type"] == "array"
    assert properties["uncertainty"]["type"] == "array"


def test_governed_debate_contract_preserves_nested_types_for_strict_codex() -> None:
    required_fields = [
        "debate_id",
        "context_id",
        "context_receipt_sha256",
        "consensus",
        "disagreements",
        "rejected_claims",
        "blind_spots",
        "combined_experiments",
        "operator_contribution_matrix",
        "winning_contribution_fragments",
        "next_questions",
        "critic",
        "source_contribution_ids",
    ]

    schema = _strict_codex_schema(
        _legacy_contract_json_schema(_debate_output_contract(required_fields))
    )

    properties = schema["properties"]
    assert properties["consensus"]["type"] == "array"
    assert properties["consensus"]["items"]["type"] == "object"
    assert properties["disagreements"]["items"]["properties"]["positions"]["type"] == "array"
    assert properties["combined_experiments"]["type"] == "array"
    assert properties["combined_experiments"]["items"]["properties"]["falsifiers"]["type"] == "array"
    assert properties["critic"]["type"] == "object"
    assert properties["critic"]["properties"]["scores"]["type"] == "object"
    assert properties["critic"]["properties"]["hat_swapping_detected"]["type"] == "boolean"
    assert properties["source_contribution_ids"]["type"] == "array"


def _rich_text(label: str, repeats: int = 80) -> str:
    return " ".join(f"{label} mechanism experiment evidence transfer falsification {i}" for i in range(repeats))


def _strong_lens_output(evidence_pack: dict[str, Any], marker: str) -> dict:
    lens_packet = evidence_pack["lens_packet"]
    contract = lens_packet["typed_contribution_contract"]
    governed_scope = evidence_pack["governed_scope"]
    chunk_ids = list(contract["operator_evidence_chunk_ids"])
    source_urls = [
        chunk["source_url"]
        for chunk in lens_packet["expert_corpus_chunks"]
        if chunk["chunk_id"] in chunk_ids
    ]
    return {
        "contribution_id": f"contribution_{contract['operator_id']}",
        "operator_id": contract["operator_id"],
        "task_id": contract["task_id"],
        "research_object_kind": contract["research_object_kind"],
        "claims": [
            {
                "claim_id": f"claim_{contract['operator_id']}",
                "text": f"{marker} isolates a bounded mechanism with an inspectable failure trace.",
                "evidence_chunk_ids": [chunk_ids[0]],
            }
        ],
        "mechanism": f"{marker} links the bounded research object to an observable intervention trace.",
        "hypothesis": f"Changing the {marker} variable will improve a fixed metric against the governed baseline.",
        "experiment": {
            "variables": [f"{marker} intervention"],
            "baselines": [f"{marker} fixed baseline"],
            "metrics": [f"{marker} validated delta"],
            "falsifiers": [f"no {marker} improvement over baseline"],
        },
        "evidence_chunk_ids": chunk_ids,
        "context_id": governed_scope["context_id"],
        "context_receipt_sha256": governed_scope["context_receipt_sha256"],
        "conflicts": [f"{marker} may conflict with a neighboring operator assumption"],
        "next_questions": [f"Which boundary condition reverses the {marker} result?"],
        "answer_markdown": _rich_text(marker, 80),
        "key_claims": [{"claim": f"{marker} claim {i}", "evidence_chunk_ids": [chunk_ids[0]]} for i in range(5)],
        "research_hypotheses": [{"hypothesis": f"{marker} hypothesis {i}", "falsification": "ablation"} for i in range(3)],
        "experiment_ideas": [{"title": f"{marker} experiment {i}", "metric": "transfer delta"} for i in range(2)],
        "method_transfer": [{"from": marker, "to": "new domain"}, {"from": "workflow", "to": marker}],
        "cognitive_operator_output": {
            "operator_id": contract["operator_id"],
            "research_object": f"{marker} research object",
            "operator_steps": [
                f"extract {marker} mechanism",
                f"turn {marker} into an experiment",
                f"test {marker} under a falsification condition",
            ],
            "unique_contribution": f"{marker} contributes a different research object beyond the neutral baseline.",
            "experiment_shape": f"{marker} operator experiment with baseline, metric, and trace.",
            "falsification": f"{marker} fails if it does not improve experiment specificity or transfer.",
        },
        "blind_spots": [{"risk": "negative result missing"}, {"risk": "benchmark leakage"}],
        "source_urls": source_urls,
        "uncertainty": ["medium; requires stronger corpus evidence"],
    }


def _strong_experiment(index: int) -> dict:
    return {
        "title": f"Experiment {index}",
        "dataset": "curated benchmark slice",
        "baselines": ["retrieval-only baseline"],
        "metrics": ["validated insight gain"],
        "variables": [f"governed operator intervention {index}"],
        "falsifiers": ["no validated insight gain over baseline"],
        "baseline": ["retrieval-only baseline"],
        "metric": ["validated insight gain"],
        "code_plan": "implement runner, trace logger, and ablation switch",
        "model_or_system": "shared-context expert-lens workflow",
        "compute_estimate": "single workstation or small VPS",
        "minimal_experiment": "run ten signals through baseline and lens workflow",
        "expected_result": "lens workflow produces more falsifiable experiments",
        "falsification": "fails if experiments are not more specific than baseline",
    }


def _strong_debate(evidence_pack: dict[str, Any]) -> dict:
    contributions = evidence_pack["contributions"]
    operator_ids = [item["operator_id"] for item in contributions]
    contribution_ids = [item["contribution_id"] for item in contributions]
    chunks_by_operator = {
        item["operator_id"]: list(item["evidence_chunk_ids"])
        for item in contributions
    }
    def owned(ids: list[str]) -> list[str]:
        return [chunks_by_operator[operator_id][0] for operator_id in ids]

    experiments = []
    pairs = [operator_ids[:2], operator_ids[1:3], [operator_ids[0], operator_ids[2]]]
    for index, pair in enumerate(pairs, start=10):
        experiments.append(
            {
                **_strong_experiment(index),
                "experiment_id": f"combined_experiment_{index}",
                "operator_ids": pair,
                "evidence_chunk_ids": owned(pair),
            }
        )
    governed_scope = evidence_pack["governed_scope"]
    receipt = governed_scope["context_receipt_sha256"]
    return {
        "debate_id": "debate_governed_runner",
        "context_id": governed_scope["context_id"],
        "context_receipt_sha256": receipt,
        "consensus": [
            {
                "text": f"consensus {index} preserves operator-specific evidence ownership",
                "operator_ids": [operator_id],
                "evidence_chunk_ids": owned([operator_id]),
            }
            for index, operator_id in enumerate(operator_ids)
        ],
        "disagreements": [
            {
                "issue": f"incompatible intervention axis {index}",
                "positions": ["instrument the current mechanism", "replace the mechanism"],
                "operator_ids": pair,
                "evidence_chunk_ids": owned(pair),
            }
            for index, pair in enumerate(pairs[:2])
        ],
        "rejected_claims": [
            {
                "text": f"unsupported generalization {index}",
                "reason": "the owned evidence requires a bounded falsification test",
                "operator_ids": [operator_id],
                "evidence_chunk_ids": owned([operator_id]),
            }
            for index, operator_id in enumerate(operator_ids[:2])
        ],
        "blind_spots": [
            {
                "text": f"uncovered boundary condition {index}",
                "operator_ids": [operator_id],
                "evidence_chunk_ids": owned([operator_id]),
            }
            for index, operator_id in enumerate(operator_ids)
        ],
        "combined_experiments": experiments,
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
            {
                "question": f"Which failure distribution reverses operator result {index}?",
                "operator_ids": [operator_id],
                "evidence_chunk_ids": owned([operator_id]),
            }
            for index, operator_id in enumerate(operator_ids)
        ],
        "critic": {
            "status": "pass",
            "context_receipt_sha256": receipt,
            "hat_swapping_detected": False,
            "scores": {
                "operator_distinctness": 0.94,
                "novelty": 0.9,
                "experiment_specificity": 0.96,
                "falsifiability": 0.95,
                "evidence_grounding": 0.98,
            },
            "findings": ["Each named operator owns at least one cited exact corpus chunk."],
            "evidence_chunk_ids": owned(operator_ids),
        },
        "source_contribution_ids": contribution_ids,
        "implementation_path": ["implement governed experiment", "run fixed baseline", "record exact receipts", "audit falsifiers"],
        "personal_research_fit": _rich_text("governed research fit", 30),
    }


def _validated_loop_history() -> list[dict[str, Any]]:
    return [
        {
            "iteration_id": "validated_repair_01",
            "status": "completed",
            "completed_tasks": ["depth_loop_source_document_grounding"],
            "new_evidence_ids": ["source_document_repair_1"],
            "receipts": [
                {
                    "receipt_id": "receipt_source_document_repair_1",
                    "task_id": "depth_loop_source_document_grounding",
                    "status": "validated",
                    "evidence_ids": ["source_document_repair_1"],
                }
            ],
            "score_delta": 1.0,
            "baseline_average_score": 8.5,
            "observed_average_score": 9.5,
        }
    ]


def _strong_corpus() -> list[dict]:
    docs: list[dict] = []
    markers = {
        "minimal_builder_systems_lens": "build eval runnable loop trace",
        "world_model_causal_lens": "world causal predictive planning state",
        "representation_ablation_lens": "ablation metric representation benchmark",
    }
    for lens_id, marker in markers.items():
        for index in range(8):
            docs.append(
                {
                    "id": f"{lens_id}_doc_{index}",
                    "document_id": f"{lens_id}_doc_{index}",
                    "evidence_id": f"{lens_id}_evidence_{index}",
                    "lens_id": lens_id,
                    "document_type": ["paper", "blog", "talk", "github"][index % 4],
                    "trust_tier": "official" if index == 0 else "primary",
                    "source_url": f"https://example.com/{lens_id}/{index}",
                    "title": f"{lens_id} document {index}",
                    "text": _rich_text(marker, 8),
                    "source_kind": ["paper", "blog", "talk", "github"][index % 4],
                    "corpus_role": "verified_public_work",
                    "method_evidence_eligible": True,
                    "primary_source": True,
                    "valid_from": "2024-01-01",
                    "valid_to": None,
                    "method_signal": f"{marker} with controlled variables and explicit failure conditions",
                    "negative_evidence": index % 2 == 1,
                    "confidence": 0.9,
                    "provenance": {"source_title": f"source {index}", "profile_seed": False},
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


def _profiles() -> list[dict[str, Any]]:
    allowed = {"minimal_builder_systems_lens", "world_model_causal_lens", "representation_ablation_lens"}
    return [profile for profile in load_expert_lens_profiles() if profile["id"] in allowed]


def _duplicate_heavy_source_chunks() -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    for source_index in range(12):
        source_url = f"https://example.com/kernel-source/{source_index}"
        text = _rich_text(f"kernel source {source_index} build benchmark ablation", 4)
        for duplicate_index in range(5):
            chunks.append(
                {
                    "chunk_id": f"kernel_source_{source_index}_copy_{duplicate_index}",
                    "document_id": f"kernel_document_{source_index}",
                    "evidence_id": f"kernel_evidence_{source_index}",
                    "source_url": source_url,
                    "title": f"Kernel source {source_index}",
                    "text": text,
                    "trust_tier": "official",
                }
            )
    return chunks


def test_governed_context_compacts_exact_duplicates_deterministically() -> None:
    signal = {
        "dossier_id": "dossier_context_compaction",
        "title": "Kernel design agent benchmark loop",
        "summary": "Build a runnable kernel optimization loop with ablations and falsifiable metrics.",
        "topics": ["kernel", "build", "benchmark", "ablation"],
        "source_url": "https://example.com/signal",
        "as_of": "2026-07-21",
    }
    source_chunks = _duplicate_heavy_source_chunks()

    governed, expert_chunks, context, manifest = _build_governed_context(
        signal_context=signal,
        source_document_chunks=source_chunks,
        expert_corpus_documents=_strong_corpus(),
    )
    reversed_result = _build_governed_context(
        signal_context=signal,
        source_document_chunks=list(reversed(source_chunks)),
        expert_corpus_documents=list(reversed(_strong_corpus())),
    )

    assert manifest["input_chunk_count"] == 84
    assert manifest["duplicate_chunk_count"] >= 48
    assert len(context.chunks) <= 36
    assert sum(chunk.char_count for chunk in context.chunks) <= 18_000
    assert manifest["manifest_sha256"] == reversed_result[3]["manifest_sha256"]
    assert list(context.receipt.chunk_ids) == list(reversed_result[2].receipt.chunk_ids)
    assert set(governed["source_chunk_ids"]).issubset(context.receipt.chunk_ids)
    assert {chunk["chunk_id"] for chunk in expert_chunks}.issubset(context.receipt.chunk_ids)
    assert manifest["omitted_chunks"]

    selected_by_lens: dict[str, list[dict[str, Any]]] = {}
    for chunk in expert_chunks:
        selected_by_lens.setdefault(str(chunk["lens_id"]), []).append(chunk)
    assert set(selected_by_lens) == {
        "minimal_builder_systems_lens",
        "world_model_causal_lens",
        "representation_ablation_lens",
    }
    for chunks in selected_by_lens.values():
        assert any(chunk["primary_source"] and not chunk["negative_evidence"] for chunk in chunks)
        assert any(chunk["negative_evidence"] for chunk in chunks)


def test_governed_context_accepts_distinct_primary_documents_that_also_discuss_limits() -> None:
    signal = {
        "dossier_id": "dossier_dual_role_evidence",
        "title": "Kernel design agent benchmark loop",
        "summary": "Build a runnable kernel optimization loop with ablations and falsifiable metrics.",
        "topics": ["kernel", "build", "benchmark", "ablation"],
        "source_url": "https://example.com/signal",
        "as_of": "2026-07-21",
    }
    corpus = _strong_corpus()
    for document in corpus:
        if document["lens_id"] == "minimal_builder_systems_lens":
            document["negative_evidence"] = True

    _, expert_chunks, _, _ = _build_governed_context(
        signal_context=signal,
        source_document_chunks=_strong_chunks(),
        expert_corpus_documents=corpus,
    )

    selected_by_lens: dict[str, list[dict[str, Any]]] = {}
    for chunk in expert_chunks:
        selected_by_lens.setdefault(str(chunk["lens_id"]), []).append(chunk)
    assert set(selected_by_lens) == {
        "minimal_builder_systems_lens",
        "world_model_causal_lens",
        "representation_ablation_lens",
    }
    builder_chunks = selected_by_lens["minimal_builder_systems_lens"]
    assert len({chunk["chunk_id"] for chunk in builder_chunks}) >= 2
    assert all(chunk["primary_source"] for chunk in builder_chunks)
    assert all(chunk["negative_evidence"] for chunk in builder_chunks)


def test_governed_context_uses_smaller_lens_anchor_when_top_candidate_does_not_fit() -> None:
    signal = {
        "dossier_id": "dossier_anchor_fallback",
        "title": "Kernel design agent benchmark loop",
        "summary": "Build a runnable kernel optimization loop with ablations and falsifiable metrics.",
        "topics": ["kernel", "build", "benchmark", "ablation"],
        "source_url": "https://example.com/signal",
        "as_of": "2026-07-21",
    }
    corpus = _strong_corpus()
    for negative, suffix in ((False, "primary"), (True, "contrasting")):
        corpus.append(
            {
                "id": f"representation_oversized_{suffix}",
                "chunk_id": f"representation_oversized_{suffix}",
                "document_id": f"representation_oversized_{suffix}",
                "evidence_id": f"representation_oversized_{suffix}",
                "lens_id": "representation_ablation_lens",
                "document_type": "paper",
                "trust_tier": "primary",
                "source_url": f"https://example.com/representation/{suffix}",
                "title": f"Oversized {suffix} evidence",
                "text": (
                    "kernel design agent benchmark loop build runnable ablation falsifiable metrics "
                    * 180
                ),
                "source_kind": "paper",
                "corpus_role": "verified_public_work",
                "method_evidence_eligible": True,
                "primary_source": True,
                "valid_from": "2024-01-01",
                "valid_to": None,
                "method_signal": "controlled representation ablation with a fixed benchmark",
                "negative_evidence": negative,
                "confidence": 0.95,
                "provenance": {"profile_seed": False},
            }
        )

    _, expert_chunks, context, manifest = _build_governed_context(
        signal_context=signal,
        source_document_chunks=_strong_chunks(),
        expert_corpus_documents=corpus,
    )

    selected_ids = {chunk["chunk_id"] for chunk in expert_chunks}
    representation = [
        chunk
        for chunk in expert_chunks
        if chunk["lens_id"] == "representation_ablation_lens"
    ]
    assert "representation_oversized_primary" not in selected_ids
    assert "representation_oversized_contrasting" not in selected_ids
    assert any(chunk["primary_source"] and not chunk["negative_evidence"] for chunk in representation)
    assert any(chunk["negative_evidence"] for chunk in representation)
    representation_reasons = {
        str(item["selection_reason"])
        for item in manifest["selected_chunks"]
        if item["lens_id"] == "representation_ablation_lens"
    }
    assert "expert_primary_anchor:representation_ablation_lens" in representation_reasons
    assert "expert_contrasting_anchor:representation_ablation_lens" in representation_reasons
    assert sum(chunk.char_count for chunk in context.chunks) <= 18_000
    assert manifest["selected_char_count"] <= 18_000


def test_governed_context_keeps_primary_and_contrasting_evidence_atomic_under_budget(
    tmp_path: Path,
) -> None:
    policy_path = tmp_path / "context-policy.json"
    policy_path.write_text(
        json.dumps(
            {
                "default": {"max_chars": 1_000, "max_chunks": 20},
                "pack_types": {
                    "expert_lens_pack": {"max_chars": 1_000, "max_chunks": 20}
                },
            }
        ),
        encoding="utf-8",
    )
    task_terms = "alpha beta gamma delta epsilon zeta eta theta"

    def sized_text(terms: str, size: int) -> str:
        return (terms + " " + ("evidence " * size))[:size]

    source_chunks = [
        {
            "chunk_id": "source_anchor",
            "document_id": "source_anchor_doc",
            "evidence_id": "source_anchor_evidence",
            "source_url": "https://example.test/source/anchor",
            "text": sized_text(task_terms, 80),
            "trust_tier": "official",
        },
        *[
            {
                "chunk_id": f"source_fill_{index}",
                "document_id": f"source_fill_doc_{index}",
                "evidence_id": f"source_fill_evidence_{index}",
                "source_url": f"https://example.test/source/fill/{index}",
                "text": sized_text("archival material", 120),
                "trust_tier": "official",
            }
            for index in range(3)
        ],
    ]
    expert_chunks: list[dict[str, Any]] = []

    def add_pair(
        lens_id: str,
        *,
        terms: str,
        size: int,
        suffix: str,
    ) -> None:
        for negative_evidence, polarity in ((False, "primary"), (True, "contrast")):
            expert_chunks.append(
                {
                    "chunk_id": f"{lens_id}_{suffix}_{polarity}",
                    "document_id": f"{lens_id}_{suffix}_{polarity}_doc",
                    "evidence_id": f"{lens_id}_{suffix}_{polarity}_evidence",
                    "source_url": f"https://example.test/{lens_id}/{suffix}/{polarity}",
                    "text": sized_text(terms, size),
                    "lens_id": lens_id,
                    "trust_tier": "primary",
                    "primary_source": True,
                    "negative_evidence": negative_evidence,
                    "method_evidence_eligible": True,
                    "corpus_role": "verified_public_work",
                }
            )

    add_pair(
        "lens_alpha",
        terms=task_terms,
        size=210,
        suffix="high_relevance_large",
    )
    add_pair("lens_alpha", terms="alpha", size=90, suffix="smaller_valid")
    add_pair(
        "lens_beta",
        terms="alpha beta gamma delta epsilon zeta",
        size=100,
        suffix="valid",
    )
    add_pair(
        "lens_gamma",
        terms="alpha beta gamma delta epsilon",
        size=100,
        suffix="valid",
    )

    selected, manifest = _compact_governed_records(
        signal_context={
            "title": task_terms,
            "summary": task_terms,
            "topics": task_terms.split(),
            "context_policy_path": str(policy_path),
        },
        source_document_chunks=source_chunks,
        expert_chunks=expert_chunks,
    )

    selected_experts: dict[str, list[dict[str, Any]]] = {}
    for record in selected:
        if record["kind"] == "expert":
            selected_experts.setdefault(str(record["lens_id"]), []).append(record)

    assert set(selected_experts) == {"lens_alpha", "lens_beta", "lens_gamma"}
    for records in selected_experts.values():
        assert any(record["primary_source"] and not record["negative_evidence"] for record in records)
        assert any(record["negative_evidence"] for record in records)
    assert {
        record["canonical_chunk_id"] for record in selected_experts["lens_alpha"]
    } == {"lens_alpha_smaller_valid_primary", "lens_alpha_smaller_valid_contrast"}
    assert manifest["selected_char_count"] <= 1_000


def test_depth_iteration_compacts_large_context_before_operator_validation(tmp_path: Path) -> None:
    def unexpected_ai(**_kwargs: Any) -> dict[str, Any]:
        raise AssertionError("AI must not run without evidence-backed expert operators")

    result = run_expert_lens_depth_iteration(
        signal_context={
            "dossier_id": "dossier_large_context",
            "title": "Kernel design agent benchmark loop",
            "summary": "Build and benchmark a kernel optimization loop.",
            "topics": ["kernel", "build", "benchmark"],
            "source_url": "https://example.com/signal",
        },
        profiles=_profiles(),
        expert_corpus_documents=[],
        source_document_chunks=_duplicate_heavy_source_chunks(),
        idea_signatures=[],
        artifact_dir=tmp_path,
        run_id="large_context_compaction_test",
        ai_runner=unexpected_ai,
        iteration_id="iter_large_context",
    )

    assert result["status"] == "fail"
    assert result["blocked_reason"] == "insufficient_evidence_backed_operators"
    manifest_path = tmp_path / "expert-lens-depth-run" / "iter_large_context" / "governance" / "context-compaction.json"
    assert manifest_path.exists()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["input_chunk_count"] == 60
    assert manifest["selected_chunk_count"] <= 36


def _write_dynamic_agent_config(tmp_path: Path) -> Path:
    config_path = tmp_path / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "default": {
                    "provider_chain": ["cpa_chatgpt", "gemini_api_key"],
                    "models": {"cpa_chatgpt": "gpt-5.5-high", "gemini_api_key": "gemini-2.5-pro"},
                }
            }
        ),
        encoding="utf-8",
    )
    return config_path


def test_depth_iteration_runner_executes_neutral_lens_critic_and_writes_artifacts(tmp_path: Path) -> None:
    observed_provider_cost_caps: list[str | None] = []
    observed_timeouts: list[float] = []
    observed_agent_ids: list[str] = []
    observed_source_pack_counts: list[int] = []

    def fake_ai_runner(
        *,
        agent_id: str,
        task: str,
        evidence_pack: dict[str, Any],
        output_contract: dict[str, Any],
        artifact_dir: Path,
        run_id: str,
        mode: str,
        fallback: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        observed_agent_ids.append(agent_id)
        observed_provider_cost_caps.append(os.environ.get("GETINFO_MODEL_MAX_COST_USD"))
        observed_timeouts.append(timeout)
        if isinstance(evidence_pack.get("source_document_chunks"), list):
            observed_source_pack_counts.append(len(evidence_pack["source_document_chunks"]))
        if agent_id == "neutral_frontier_researcher_baseline":
            return {
                "answer_markdown": " ".join(["neutral mechanism hypothesis experiment evidence"] * 120),
                "key_claims": [{"claim": f"claim {i}", "evidence_ids": ["chunk_0"]} for i in range(5)],
                "research_hypotheses": [{"hypothesis": f"h{i}"} for i in range(3)],
                "experiment_ideas": [{"title": f"e{i}"} for i in range(2)],
                "missing_evidence": ["negative results"],
                "source_urls": ["https://example.com/a", "https://example.com/b"],
                "uncertainty": "medium",
                "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            }
        if agent_id == "expert_lens_worker":
            typed_contract = evidence_pack["lens_packet"]["typed_contribution_contract"]
            governed_scope = evidence_pack["governed_scope"]
            assert typed_contract["context_id"] == governed_scope["context_id"]
            assert (
                typed_contract["context_receipt_sha256"]
                == governed_scope["context_receipt_sha256"]
            )
            lens_id = evidence_pack["lens_packet"]["lens_id"]
            marker = {
                "minimal_builder_systems_lens": "builder alpha trace",
                "world_model_causal_lens": "causal beta planning",
                "representation_ablation_lens": "ablation gamma benchmark",
            }[lens_id]
            payload = _strong_lens_output(evidence_pack, marker)
            payload["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-high"}
            return payload
        debate = _strong_debate(evidence_pack)
        debate["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-xhigh"}
        return debate

    signal_context = {
        "title": "Shared-context agent research signal",
        "summary": "A signal about expert-lens RAG, debate, experiments, and loop closure.",
        "topics": ["build", "world", "ablation", "eval"],
        "source_url": "https://example.com/signal",
    }
    idea_signatures = [
        {"lens_id": "minimal_builder_systems_lens"},
        {"lens_id": "world_model_causal_lens"},
        {"lens_id": "representation_ablation_lens"},
    ]
    loop_history = _validated_loop_history()
    source_chunks = [
        *_strong_chunks(),
        *[
            {
                "chunk_id": f"irrelevant_chunk_{index}",
                "document_id": f"irrelevant_document_{index}",
                "source_url": f"https://example.com/irrelevant/{index}",
                "title": f"Irrelevant source {index}",
                "text": "unrelated archival material " * 80,
            }
            for index in range(120)
        ],
    ]
    result = run_expert_lens_depth_iteration(
        signal_context=signal_context,
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=source_chunks,
        idea_signatures=idea_signatures,
        loop_history=loop_history,
        artifact_dir=tmp_path,
        run_id="runner_test",
        ai_runner=fake_ai_runner,
        integrity_key=TASK11_KEY,
        iteration_id="iter_001",
    )

    assert result["status"] == "pass"
    assert Path(result["state_path"]).exists()
    assert Path(result["evaluation_path"]).exists()
    debate_artifact_path = tmp_path / "expert-lens-debate.json"
    assert debate_artifact_path.exists()
    debate_artifact = json.loads(debate_artifact_path.read_text(encoding="utf-8"))
    assert debate_artifact["run_id"] == "runner_test"
    assert debate_artifact["iteration_id"] == "iter_001"
    assert debate_artifact["lens_count"] == 3
    assert debate_artifact["combined_experiment_count"] >= 3
    assert debate_artifact["provider_status"] == "ready"
    assert debate_artifact["blocked_reason"] == ""
    state = json.loads(Path(result["state_path"]).read_text(encoding="utf-8"))
    assert len(state["lens_outputs"]) == 3
    assert len(state["contributions"]) == 3
    assert state["operator_selection"]["status"] == "ready"
    assert state["debate_output"]["status"] == "validated"
    assert state["operator_debate"]["status"] == "validated"
    assert state["context_envelope"]["receipt"]["receipt_sha256"] == state["operator_selection"]["context_receipt_sha256"]
    assert "https://example.com/signal" not in {
        citation["source_url"]
        for contribution in state["contributions"]
        for citation in contribution["corpus_citations"]
    }
    assert "survived_critique" not in json.dumps(state["debate_output"], sort_keys=True)
    assert state["execution_trace"][-1]["agent_id"] == "expert_lens_cross_debate_critic"
    governed = state["governed_executions"]
    assert [item["stage"] for item in governed] == [
        "neutral_baseline",
        "operator:minimal_build_loop_operator",
        "operator:predictive_state_causal_operator",
        "operator:representation_ablation_operator",
        "operator_debate",
    ]
    assert all(item["status"] == "completed_validated" for item in governed)
    assert all(item["permit_id"] and item["context_receipt_sha256"] for item in governed)
    assert all(item["allowed_tools"] == [] for item in governed)
    assert all(0 < item["model_cost_usd"] <= item["max_cost_usd"] for item in governed)
    assert set(observed_provider_cost_caps) == {"0.05"}
    assert set(observed_timeouts) == {900.0}
    assert observed_source_pack_counts
    assert max(observed_source_pack_counts) < len(source_chunks)
    full_chunk_ids = set(state["context_envelope"]["receipt"]["chunk_ids"])
    operator_scopes = [item for item in governed if item["stage"].startswith("operator:")]
    assert all(set(item["chunk_ids"]) < full_chunk_ids for item in operator_scopes)
    assert all(
        len([chunk_id for chunk_id in item["chunk_ids"] if chunk_id.startswith("expert_chunk_")]) <= 4
        for item in operator_scopes
    )

    model_call_count = len(observed_agent_ids)
    resumed = run_expert_lens_depth_iteration(
        signal_context=signal_context,
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=source_chunks,
        idea_signatures=idea_signatures,
        loop_history=loop_history,
        artifact_dir=tmp_path,
        run_id="runner_test",
        ai_runner=fake_ai_runner,
        integrity_key=TASK11_KEY,
        iteration_id="iter_001",
    )

    assert resumed["status"] == "pass"
    assert len(observed_agent_ids) == model_call_count


def test_governance_wall_budget_covers_provider_timeout_with_bounded_grace() -> None:
    assert _governance_wall_budget(900.0) >= 900.0
    assert _governance_wall_budget(900.0) <= 960.0
    assert _governance_wall_budget(180.0) > 180.0


def test_governed_stage_identity_changes_with_evidence_and_execution_policy() -> None:
    observation = Observation(
        dossier_id="dossier_stage_identity",
        observation_id="observation_1",
        evidence_ids=("evidence_1",),
        chunk_id="chunk_1",
        text="Exact governed evidence.",
        source_ref="https://example.com/evidence",
    )
    base = _governed_stage_id(
        run_id="run_stage_identity",
        stage="operator:minimal_build_loop_operator",
        observations=[observation],
        task="Build one bounded experiment.",
        output_contract={"required_fields": ["experiment"]},
        timeout=180.0,
        reasoning_tier="high",
        execution_signature={
            "generation_epoch": "epoch-1",
            "resolved_route": {"provider": "codex", "model": "gpt-5.6"},
            "code_revision": "revision-1",
        },
    )
    policy_changed = _governed_stage_id(
        run_id="run_stage_identity",
        stage="operator:minimal_build_loop_operator",
        observations=[observation],
        task="Build one bounded experiment.",
        output_contract={"required_fields": ["experiment"]},
        timeout=900.0,
        reasoning_tier="high",
        execution_signature={
            "generation_epoch": "epoch-1",
            "resolved_route": {"provider": "codex", "model": "gpt-5.6"},
            "code_revision": "revision-1",
        },
    )
    evidence_changed = _governed_stage_id(
        run_id="run_stage_identity",
        stage="operator:minimal_build_loop_operator",
        observations=[
            Observation(
                dossier_id=observation.dossier_id,
                observation_id=observation.observation_id,
                evidence_ids=observation.evidence_ids,
                chunk_id=observation.chunk_id,
                text="Changed governed evidence.",
                source_ref=observation.source_ref,
            )
        ],
        task="Build one bounded experiment.",
        output_contract={"required_fields": ["experiment"]},
        timeout=180.0,
        reasoning_tier="high",
        execution_signature={
            "generation_epoch": "epoch-1",
            "resolved_route": {"provider": "codex", "model": "gpt-5.6"},
            "code_revision": "revision-1",
        },
    )
    execution_changed = _governed_stage_id(
        run_id="run_stage_identity",
        stage="operator:minimal_build_loop_operator",
        observations=[observation],
        task="Build one bounded experiment.",
        output_contract={"required_fields": ["experiment"]},
        timeout=180.0,
        reasoning_tier="high",
        execution_signature={
            "generation_epoch": "epoch-2",
            "resolved_route": {"provider": "codex", "model": "gpt-5.6"},
            "code_revision": "revision-1",
        },
    )

    assert base != policy_changed
    assert base != evidence_changed
    assert base != execution_changed


def test_depth_iteration_runner_preflights_dynamic_provider_before_fallback_outputs(tmp_path: Path, monkeypatch) -> None:
    config_path = _write_dynamic_agent_config(tmp_path)
    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.delenv("CPA_API_KEY", raising=False)
    monkeypatch.delenv("GETINFO_CPA_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GETINFO_GEMINI_API_KEY", raising=False)
    monkeypatch.setattr("getinfo.intelligence.ai_agents._provider_available", lambda provider: False)

    result = run_expert_lens_depth_iteration(
        signal_context={"title": "Blocked provider signal", "summary": "provider missing for build, world-model, and ablation research", "topics": ["build", "world", "ablation"], "source_url": "https://example.com/signal"},
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        artifact_dir=tmp_path,
        run_id="provider_preflight_runner_test",
        iteration_id="iter_provider_preflight",
        mode="dynamic",
    )

    assert result["status"] == "fail"
    assert result["provider_status"] == "blocked"
    assert result["blocked_reason"] == "ai_provider_missing_credentials"
    state = json.loads(Path(result["state_path"]).read_text(encoding="utf-8"))
    debate_artifact = json.loads((tmp_path / "expert-lens-debate.json").read_text(encoding="utf-8"))
    assert state["lens_outputs"] == []
    assert state["neutral_output"] == {}
    assert state["debate_output"] == {}
    assert state["provider_preflight"]["missing_agent_ids"] == [
        "neutral_frontier_researcher_baseline",
        "expert_lens_worker",
        "expert_lens_cross_debate_critic",
    ]
    assert debate_artifact["status"] == "blocked"
    assert debate_artifact["combined_experiment_count"] == 0
    assert "activate_ai_provider_after_auth.py" in debate_artifact["next_action"]
    assert any(
        task.get("task_type") == "ai_provider_readiness_repair"
        for task in result["evaluation"]["next_loop_tasks"]
    )


def test_dynamic_provider_preflight_stops_after_first_available_provider(monkeypatch) -> None:
    probes: list[str] = []
    monkeypatch.setattr(
        "getinfo.intelligence.ai_agents._agent_route",
        lambda _agent_id: {"route_id": "route_test"},
    )
    monkeypatch.setattr(
        "getinfo.intelligence.ai_agents._provider_chain",
        lambda _route: ("cpa_chatgpt", "codex"),
    )

    def provider_available(provider: str) -> bool:
        probes.append(provider)
        return provider == "cpa_chatgpt"

    monkeypatch.setattr("getinfo.intelligence.ai_agents._provider_available", provider_available)
    monkeypatch.setattr(
        "getinfo.intelligence.ai_agents._route_model_for_provider",
        lambda _route, provider: f"model-{provider}",
    )

    result = _dynamic_provider_preflight(
        ["expert_lens_worker"],
        mode="dynamic",
        ai_runner=run_ai_json_agent,
    )

    assert result["status"] == "pass"
    assert result["agents"][0]["selected_provider"] == "cpa_chatgpt"
    assert probes == ["cpa_chatgpt"]
    assert result["agents"][0]["provider_chain"] == [
        {
            "provider": "cpa_chatgpt",
            "available": True,
            "model": "model-cpa_chatgpt",
        }
    ]


def test_depth_iteration_runner_blocks_missing_source_context_before_ai(tmp_path: Path) -> None:
    def unexpected_ai(**_kwargs: Any) -> dict[str, Any]:
        raise AssertionError("AI must not run without governed source context")

    result = run_expert_lens_depth_iteration(
        signal_context={
            "title": "Missing source context",
            "summary": "Build, world-model, and ablation research without source chunks.",
            "topics": ["build", "world", "ablation"],
            "source_url": "https://example.com/signal",
        },
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=[],
        idea_signatures=[],
        artifact_dir=tmp_path,
        run_id="missing_context_runner_test",
        ai_runner=unexpected_ai,
        iteration_id="iter_missing_context",
    )

    assert result["status"] == "fail"
    assert result["blocked_reason"] == "invalid_governed_context"


def test_depth_iteration_runner_blocks_fewer_than_three_relevant_operators_before_ai(tmp_path: Path) -> None:
    def unexpected_ai(**_kwargs: Any) -> dict[str, Any]:
        raise AssertionError("AI must not run with an operator coverage gap")

    result = run_expert_lens_depth_iteration(
        signal_context={
            "title": "Builder-only signal",
            "summary": "Build a runnable loop with a visible evaluation trace.",
            "topics": ["build", "eval"],
            "source_url": "https://example.com/signal",
        },
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[],
        artifact_dir=tmp_path,
        run_id="coverage_gap_runner_test",
        ai_runner=unexpected_ai,
        iteration_id="iter_coverage_gap",
    )

    assert result["status"] == "fail"
    assert result["blocked_reason"] == "insufficient_evidence_backed_operators"
    state = json.loads(Path(result["state_path"]).read_text(encoding="utf-8"))
    assert state["operator_selection"]["status"] == "blocked_coverage_gap"
    assert state["contributions"] == []


def test_depth_iteration_runner_does_not_fake_success_when_ai_falls_back(tmp_path: Path) -> None:
    def fallback_ai_runner(
        *,
        agent_id: str,
        task: str,
        evidence_pack: dict[str, Any],
        output_contract: dict[str, Any],
        artifact_dir: Path,
        run_id: str,
        mode: str,
        fallback: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        return {**fallback, "_ai": {"status": "skipped_missing_credentials", "provider": "fake"}}

    result = run_expert_lens_depth_iteration(
        signal_context={"title": "Fallback signal", "summary": "fallback during build, world-model, and ablation research", "topics": ["build", "world", "ablation"], "source_url": "https://example.com/signal"},
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        artifact_dir=tmp_path,
        run_id="fallback_runner_test",
        ai_runner=fallback_ai_runner,
        integrity_key=TASK11_KEY,
        iteration_id="iter_fallback",
    )

    assert result["status"] == "fail"
    assert result["provider_status"] == "blocked"
    assert result["blocked_reason"] == "ai_provider_missing_credentials"
    debate_artifact = json.loads((tmp_path / "expert-lens-debate.json").read_text(encoding="utf-8"))
    assert debate_artifact["provider_status"] == "blocked"
    assert debate_artifact["blocked_reason"] == "ai_provider_missing_credentials"
    assert "activate_ai_provider_after_auth.py" in debate_artifact["next_action"]
    assert debate_artifact["ai_trace_summary"]["status_counts"]["skipped_missing_credentials"] >= 1
    assert any(
        item["dimension"] == "live_execution_trace" and item["status"] == "fail"
        for item in result["evaluation"]["dimensions"]
    )
    readiness_tasks = [
        task
        for task in result["evaluation"]["next_loop_tasks"]
        if task.get("task_type") == "ai_provider_readiness_repair"
    ]
    assert readiness_tasks
    assert readiness_tasks[0]["readiness_command"] == "python3 scripts/ai_provider_readiness.py --profile vps_public"
    assert "GEMINI_API_KEY + optional GETINFO_GEMINI_API_MODEL" in readiness_tasks[0]["acceptable_provider_paths"]


def test_depth_iteration_runner_treats_disabled_provider_skip_as_blocked(tmp_path: Path) -> None:
    def skipped_ai_runner(
        *,
        agent_id: str,
        task: str,
        evidence_pack: dict[str, Any],
        output_contract: dict[str, Any],
        artifact_dir: Path,
        run_id: str,
        mode: str,
        fallback: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        return {**fallback, "_ai": {"status": "skipped", "provider": "off"}}

    result = run_expert_lens_depth_iteration(
        signal_context={"title": "Disabled provider signal", "summary": "provider off for build, world-model, and ablation research", "topics": ["build", "world", "ablation"], "source_url": "https://example.com/signal"},
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        artifact_dir=tmp_path,
        run_id="provider_off_runner_test",
        ai_runner=skipped_ai_runner,
        integrity_key=TASK11_KEY,
        iteration_id="iter_provider_off",
    )

    debate_artifact = json.loads((tmp_path / "expert-lens-debate.json").read_text(encoding="utf-8"))
    assert result["provider_status"] == "blocked"
    assert debate_artifact["provider_status"] == "blocked"
    assert debate_artifact["blocked_reason"] == "ai_provider_missing_credentials"


def test_depth_iteration_runner_blocks_partial_legacy_contribution_shapes(tmp_path: Path) -> None:
    def partial_ai_runner(
        *,
        agent_id: str,
        task: str,
        evidence_pack: dict[str, Any],
        output_contract: dict[str, Any],
        artifact_dir: Path,
        run_id: str,
        mode: str,
        fallback: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        if agent_id == "neutral_frontier_researcher_baseline":
            return {
                "answer_markdown": _rich_text("neutral partial", 20),
                "key_claims": {"claim": "structured context changes research output"},
                "research_hypotheses": "structured debate can improve experiment specificity",
                "experiment_ideas": "compare structured JSON debate with unstructured chat debate",
                "missing_evidence": "needs benchmark slice",
                "source_urls": "https://example.com/signal",
                "uncertainty": {"level": "medium"},
                "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            }
        if agent_id == "expert_lens_worker":
            lens_id = evidence_pack["lens_packet"]["lens_id"]
            return {
                "lens_id": lens_id,
                "answer_markdown": _rich_text(lens_id, 20),
                "key_claims": {"claim": f"{lens_id} contributes a distinct operator"},
                "research_hypotheses": "lens-specific retrieval improves novelty",
                "experiment_ideas": "run an ablation over lens corpus on/off",
                "method_transfer": "transfer the lens protocol to paper reproduction planning",
                "cognitive_operator_output": {
                    "operator_id": f"{lens_id}_operator",
                    "research_object": f"{lens_id} partial research object",
                    "operator_steps": ["retrieve corpus", "generate operator", "test specificity"],
                    "unique_contribution": "partial shape still carries an explicit operator contribution",
                    "experiment_shape": "operator ablation over corpus on/off",
                    "falsification": "fails if the operator does not improve specificity",
                },
                "blind_spots": "may reward format over genuine invention",
                "source_urls": "https://example.com/source",
                "uncertainty": {"level": "medium"},
                "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            }
        return {
            "consensus": {"point": "structured debate needs executable evals"},
            "disagreement": {"axis": "minimal prototype versus benchmark rigor"},
            "blind_spots": "cost and semantic drift",
            "hat_swapping_risks": "lens language can become style transfer",
            "combined_experiments": {
                "title": "Structured Debate Bottleneck Test",
                "independent_variable": "communication format",
                "dependent_variables": ["specificity", "grounding"],
                "baseline": "single-pass RAG",
            },
            "operator_contribution_matrix": {
                "lens_id": "representation_ablation_lens",
                "operator": "representation_ablation_operator",
                "added_beyond_baseline": "explicit ablation variable",
            },
            "winning_lens_contributions": {"lens": "representation", "contribution": "ablation grid"},
            "rejected_lens_claims": {"claim": "persona alone improves research", "reason": "unsupported"},
            "critic_score": {"experiment_specificity": "medium"},
            "next_exploration_tasks": "build the benchmark slice",
            "_ai": {"status": "pass", "provider": "fake", "model": "fake-xhigh"},
        }

    result = run_expert_lens_depth_iteration(
        signal_context={"title": "Partial shape signal", "summary": "partial AI shapes for build, world-model, and ablation research", "topics": ["build", "world", "ablation"], "source_url": "https://example.com/signal"},
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        artifact_dir=tmp_path,
        run_id="partial_shape_runner_test",
        ai_runner=partial_ai_runner,
        integrity_key=TASK11_KEY,
        iteration_id="iter_partial_shape",
    )

    assert result["status"] == "fail"
    assert result["blocked_reason"] == "operator_contribution_validation_failed"
    state = json.loads(Path(result["state_path"]).read_text(encoding="utf-8"))
    assert state["analysis_artifact"] == {}
    assert state["contributions"] == []


def test_depth_iteration_runner_blocks_sparse_debate_without_completion(tmp_path: Path) -> None:
    def sparse_debate_runner(
        *,
        agent_id: str,
        task: str,
        evidence_pack: dict[str, Any],
        output_contract: dict[str, Any],
        artifact_dir: Path,
        run_id: str,
        mode: str,
        fallback: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        if agent_id == "neutral_frontier_researcher_baseline":
            return {
                "answer_markdown": " ".join(["neutral mechanism hypothesis experiment evidence"] * 120),
                "key_claims": [{"claim": f"claim {i}", "evidence_ids": ["chunk_0"]} for i in range(5)],
                "research_hypotheses": [{"hypothesis": f"h{i}"} for i in range(3)],
                "experiment_ideas": [{"title": f"e{i}"} for i in range(2)],
                "missing_evidence": ["negative results"],
                "source_urls": ["https://example.com/a", "https://example.com/b"],
                "uncertainty": "medium",
                "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            }
        if agent_id == "expert_lens_worker":
            lens_id = evidence_pack["lens_packet"]["lens_id"]
            marker = {
                "minimal_builder_systems_lens": "builder alpha implementation trace",
                "world_model_causal_lens": "causal beta predictive transition",
                "representation_ablation_lens": "ablation gamma benchmark probe",
            }[lens_id]
            payload = _strong_lens_output(evidence_pack, marker)
            payload["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-high"}
            return payload
        return {
            "consensus": [],
            "disagreement": [],
            "blind_spots": [],
            "combined_experiments": [],
            "operator_contribution_matrix": [],
            "winning_lens_contributions": [],
            "rejected_lens_claims": [],
            "next_exploration_tasks": [],
            "critic_score": 0,
            "_ai": {"status": "pass", "provider": "fake", "model": "fake-xhigh"},
        }

    result = run_expert_lens_depth_iteration(
        signal_context={
            "title": "Sparse critic signal",
            "summary": "A signal where the critic returns sparse structure despite successful execution.",
            "topics": ["build", "world", "ablation", "eval"],
            "source_url": "https://example.com/signal",
        },
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        loop_history=[
            {"status": "completed", "completed_tasks": ["a", "b"], "new_evidence_ids": ["ev1", "ev2"], "score_delta": 1.0},
            {"status": "completed", "completed_tasks": ["c", "d"], "new_evidence_ids": ["ev3", "ev4"], "score_delta": 1.0},
            {"status": "completed", "completed_tasks": ["e", "f"], "new_evidence_ids": ["ev5", "ev6"], "score_delta": 1.0},
        ],
        artifact_dir=tmp_path,
        run_id="sparse_debate_runner_test",
        ai_runner=sparse_debate_runner,
        integrity_key=TASK11_KEY,
        iteration_id="iter_sparse_debate",
    )

    assert result["status"] == "fail"
    assert result["blocked_reason"] == "operator_debate_validation_failed"
    state = json.loads(Path(result["state_path"]).read_text(encoding="utf-8"))
    assert state["debate_output"]["combined_experiments"] == []
    assert state["analysis_artifact"] == {}
    assert len(state["contributions"]) == 3
    assert state["execution_trace"][-1]["status"] == "pass"


def test_depth_loop_runner_does_not_repeat_static_inputs_without_improvement_executor(tmp_path: Path) -> None:
    def fake_ai_runner(
        *,
        agent_id: str,
        task: str,
        evidence_pack: dict[str, Any],
        output_contract: dict[str, Any],
        artifact_dir: Path,
        run_id: str,
        mode: str,
        fallback: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        if agent_id == "neutral_frontier_researcher_baseline":
            return {
                "answer_markdown": " ".join(["neutral mechanism hypothesis experiment evidence"] * 120),
                "key_claims": [{"claim": f"claim {i}", "evidence_ids": ["chunk_0"]} for i in range(5)],
                "research_hypotheses": [{"hypothesis": f"h{i}"} for i in range(3)],
                "experiment_ideas": [{"title": f"e{i}"} for i in range(2)],
                "missing_evidence": ["negative results"],
                "source_urls": ["https://example.com/a", "https://example.com/b"],
                "uncertainty": "medium",
                "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            }
        if agent_id == "expert_lens_worker":
            lens_id = evidence_pack["lens_packet"]["lens_id"]
            marker = {
                "minimal_builder_systems_lens": "tiny runnable notebook visible trace implementation",
                "world_model_causal_lens": "predictive state causal planning transition model",
                "representation_ablation_lens": "bottleneck probe benchmark metric ablation",
            }[lens_id]
            payload = _strong_lens_output(evidence_pack, marker)
            payload["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-high"}
            return payload
        debate = _strong_debate(evidence_pack)
        debate["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-xhigh"}
        return debate

    result = run_expert_lens_depth_loop(
        signal_context={
            "title": "Loop closure signal",
            "summary": "A signal about expert-lens loop closure.",
            "topics": ["build", "world", "ablation", "eval"],
            "source_url": "https://example.com/signal",
        },
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        artifact_dir=tmp_path,
        run_id="loop_runner_test",
        ai_runner=fake_ai_runner,
        integrity_key=TASK11_KEY,
        max_iterations=4,
        iteration_prefix="loop_test",
    )

    assert result["status"] == "fail"
    assert result["loop_history"] == []
    assert result["iteration_id"] == "loop_test_01"
    assert Path(result["state_path"]).exists()


def test_depth_loop_resume_retries_a_definitive_model_unavailable_result(tmp_path: Path) -> None:
    first_calls: list[str] = []

    def unavailable_ai_runner(**kwargs: Any) -> dict[str, Any]:
        first_calls.append(str(kwargs["agent_id"]))
        return {
            **kwargs["fallback"],
            "_ai": {"status": "fallback", "provider": "fake-unavailable"},
        }

    common = {
        "signal_context": {
            "title": "Recoverable provider outage",
            "summary": "A governed expert-lens run should resume after a definitive provider outage.",
            "topics": ["build", "world", "ablation", "eval"],
            "source_url": "https://example.com/signal",
        },
        "profiles": _profiles(),
        "expert_corpus_documents": _strong_corpus(),
        "source_document_chunks": _strong_chunks(),
        "idea_signatures": [
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        "artifact_dir": tmp_path,
        "run_id": "recoverable_provider_resume",
        "integrity_key": TASK11_KEY,
        "max_iterations": 1,
        "iteration_prefix": "recoverable_provider",
        "initial_loop_history": _validated_loop_history(),
    }
    first = run_expert_lens_depth_loop(ai_runner=unavailable_ai_runner, **common)

    first_state = json.loads(Path(first["state_path"]).read_text(encoding="utf-8"))
    assert first_state["blocked_reason"] == "neutral_baseline_not_validated"
    assert first_calls == ["neutral_frontier_researcher_baseline"]

    resumed_calls: list[str] = []

    def recovered_ai_runner(**kwargs: Any) -> dict[str, Any]:
        agent_id = str(kwargs["agent_id"])
        evidence_pack = kwargs["evidence_pack"]
        resumed_calls.append(agent_id)
        if agent_id == "neutral_frontier_researcher_baseline":
            return {
                "answer_markdown": " ".join(["neutral mechanism hypothesis experiment evidence"] * 120),
                "key_claims": [{"claim": f"claim {i}", "evidence_ids": ["chunk_0"]} for i in range(5)],
                "research_hypotheses": [{"hypothesis": f"h{i}"} for i in range(3)],
                "experiment_ideas": [{"title": f"e{i}"} for i in range(2)],
                "missing_evidence": ["negative results"],
                "source_urls": ["https://example.com/a", "https://example.com/b"],
                "uncertainty": "medium",
                "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            }
        if agent_id == "expert_lens_worker":
            lens_id = evidence_pack["lens_packet"]["lens_id"]
            marker = {
                "minimal_builder_systems_lens": "tiny runnable notebook visible trace implementation",
                "world_model_causal_lens": "predictive state causal planning transition model",
                "representation_ablation_lens": "bottleneck probe benchmark metric ablation",
            }[lens_id]
            payload = _strong_lens_output(evidence_pack, marker)
            payload["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-high"}
            return payload
        debate = _strong_debate(evidence_pack)
        debate["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-xhigh"}
        return debate

    resumed = run_expert_lens_depth_loop(ai_runner=recovered_ai_runner, **common)

    assert resumed["status"] == "pass"
    assert resumed["iteration_id"] != first["iteration_id"]
    assert resumed_calls[0] == "neutral_frontier_researcher_baseline"
    completed_call_count = len(resumed_calls)

    replayed = run_expert_lens_depth_loop(ai_runner=recovered_ai_runner, **common)

    assert replayed["status"] == "pass"
    assert len(resumed_calls) == completed_call_count


def test_governed_stage_attempt_never_retries_an_unknown_external_outcome(tmp_path: Path) -> None:
    logical_stage_dir = tmp_path / "governance" / "stage_unknown"
    checkpoint_path = logical_stage_dir / "orchestrator" / "orchestration-checkpoint.json"
    checkpoint_path.parent.mkdir(parents=True)
    checkpoint = {
        "run_status": "blocked_unknown_external_outcome",
        "task_states": {"task_unknown": "blocked_unknown_external_outcome"},
        "cumulative_model_cost_usd": 0.05,
    }
    checkpoint["checkpoint_hmac_sha256"] = _state_binding_hmac(TASK11_KEY, checkpoint)
    checkpoint_path.write_text(json.dumps(checkpoint), encoding="utf-8")

    selection = _select_governed_stage_attempt(
        logical_stage_dir=logical_stage_dir,
        integrity_key=TASK11_KEY,
        max_recovery_attempts=2,
    )

    assert selection["attempt_id"] == "initial"
    assert selection["status"] == "blocked_unknown_external_outcome"
    assert selection["created"] is False
    assert not (logical_stage_dir / "attempts").exists()


def test_execution_signature_rotation_opens_a_new_stage_after_retry_exhaustion(
    tmp_path: Path,
) -> None:
    observation = Observation(
        dossier_id="dossier_recovered_route",
        observation_id="observation_recovered_route",
        evidence_ids=("evidence_recovered_route",),
        chunk_id="chunk_recovered_route",
        text="The provider was unavailable before its route recovered.",
        source_ref="https://example.com/recovered-route",
    )
    shared = {
        "run_id": "run_recovered_route",
        "stage": "neutral_baseline",
        "observations": [observation],
        "task": "Produce a governed neutral baseline.",
        "output_contract": {"required_fields": ["analysis"]},
        "timeout": 180.0,
        "reasoning_tier": "high",
    }
    exhausted_id = _governed_stage_id(
        **shared,
        execution_signature={
            "generation_epoch": "outage",
            "resolved_route": {"provider": "codex", "model": "gpt-5.6"},
            "code_revision": "revision-1",
        },
    )
    exhausted_dir = tmp_path / "governance" / exhausted_id
    checkpoint_path = exhausted_dir / "orchestrator" / "orchestration-checkpoint.json"
    checkpoint_path.parent.mkdir(parents=True)
    checkpoint = {
        "run_status": "blocked_model_unavailable",
        "task_states": {"task_outage": "blocked_model_unavailable"},
        "cumulative_model_cost_usd": 0.15,
    }
    checkpoint["checkpoint_hmac_sha256"] = _state_binding_hmac(TASK11_KEY, checkpoint)
    checkpoint_path.write_text(json.dumps(checkpoint), encoding="utf-8")

    exhausted = _select_governed_stage_attempt(
        logical_stage_dir=exhausted_dir,
        integrity_key=TASK11_KEY,
        max_recovery_attempts=0,
    )
    assert exhausted["status"] == "blocked_model_unavailable"
    assert exhausted["created"] is False

    recovered_id = _governed_stage_id(
        **shared,
        execution_signature={
            "generation_epoch": "provider-recovered",
            "resolved_route": {"provider": "codex", "model": "gpt-5.6"},
            "code_revision": "revision-1",
        },
    )
    assert recovered_id != exhausted_id
    recovered = _select_governed_stage_attempt(
        logical_stage_dir=tmp_path / "governance" / recovered_id,
        integrity_key=TASK11_KEY,
        max_recovery_attempts=0,
    )
    assert recovered["attempt_id"] == "initial"
    assert recovered["status"] == "pending"


def test_depth_loop_runner_repeats_only_after_validated_new_evidence(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []

    def fake_ai_runner(
        *,
        agent_id: str,
        task: str,
        evidence_pack: dict[str, Any],
        output_contract: dict[str, Any],
        artifact_dir: Path,
        run_id: str,
        mode: str,
        fallback: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        calls.append({"agent_id": agent_id, "run_id": run_id})
        if agent_id == "neutral_frontier_researcher_baseline":
            return {
                "answer_markdown": " ".join(["neutral mechanism hypothesis experiment evidence"] * 120),
                "key_claims": [{"claim": f"claim {i}", "evidence_ids": ["chunk_0"]} for i in range(5)],
                "research_hypotheses": [{"hypothesis": f"h{i}"} for i in range(3)],
                "experiment_ideas": [{"title": f"e{i}"} for i in range(2)],
                "missing_evidence": ["negative results"],
                "source_urls": ["https://example.com/a", "https://example.com/b"],
                "uncertainty": "medium",
                "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            }
        if agent_id == "expert_lens_worker":
            lens_id = evidence_pack["lens_packet"]["lens_id"]
            marker = {
                "minimal_builder_systems_lens": "tiny runnable notebook visible trace implementation",
                "world_model_causal_lens": "predictive state causal planning transition model",
                "representation_ablation_lens": "bottleneck probe benchmark metric ablation",
            }[lens_id]
            payload = _strong_lens_output(evidence_pack, marker)
            payload["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-high"}
            return payload
        debate = _strong_debate(evidence_pack)
        debate["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-xhigh"}
        return debate

    initial_corpus = [
        document
        for document in _strong_corpus()
        if not (
            document["lens_id"] == "minimal_builder_systems_lens"
            and document["document_type"] == "paper"
        )
    ]
    executor_calls: list[dict[str, Any]] = []

    def improvement_executor(**payload: Any) -> dict[str, Any]:
        executor_calls.append(payload)
        documents = [*payload["expert_corpus_documents"]]
        new_ids = ["expert_pub_doc_a", "expert_pub_doc_b"]
        for index, document_id in enumerate(new_ids):
            documents.append(
                {
                    "id": document_id,
                    "document_id": document_id,
                    "lens_id": "minimal_builder_systems_lens",
                    "document_type": "publication",
                    "trust_tier": "primary",
                    "source_url": f"https://arxiv.org/abs/1412.230{index + 6}",
                    "title": f"Verified Karpathy paper {index}",
                    "text": "Verified paper method evidence with a controlled evaluation and falsifier.",
                }
            )
        return {
            "status": "completed",
            "completed_task_ids": ["depth_loop_expert_corpus_coverage"],
            "new_evidence_ids": new_ids,
            "receipts": [
                {
                    "receipt_id": "receipt_corpus_hydration",
                    "task_id": "depth_loop_expert_corpus_coverage",
                    "status": "validated",
                    "evidence_ids": new_ids,
                }
            ],
            "expert_corpus_documents": documents,
            "source_document_chunks": payload["source_document_chunks"],
            "idea_signatures": payload["idea_signatures"],
        }

    result = run_expert_lens_depth_loop(
        signal_context={
            "title": "Receipt-backed loop closure signal",
            "summary": "A signal that requires real expert-corpus evidence before reevaluation.",
            "topics": ["build", "world", "ablation", "eval"],
            "source_url": "https://example.com/signal",
        },
        profiles=_profiles(),
        expert_corpus_documents=initial_corpus,
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        artifact_dir=tmp_path,
        run_id="receipt_loop_runner_test",
        ai_runner=fake_ai_runner,
        improvement_executor=improvement_executor,
        integrity_key=TASK11_KEY,
        max_iterations=3,
        iteration_prefix="receipt_loop_test",
    )

    assert result["status"] == "pass"
    assert len(executor_calls) == 1
    assert len(result["loop_history"]) == 1
    history = result["loop_history"][0]
    assert history["completed_tasks"] == ["depth_loop_expert_corpus_coverage"]
    assert history["new_evidence_ids"] == ["expert_pub_doc_a", "expert_pub_doc_b"]
    assert history["receipts"][0]["status"] == "validated"
    assert history["score_delta"] > 0
    assert any(call["run_id"].endswith("_02") for call in calls)


def test_depth_loop_runner_stops_when_executor_returns_no_new_evidence(tmp_path: Path) -> None:
    def fake_ai_runner(**kwargs: Any) -> dict[str, Any]:
        agent_id = kwargs["agent_id"]
        evidence_pack = kwargs["evidence_pack"]
        if agent_id == "neutral_frontier_researcher_baseline":
            return {
                "answer_markdown": " ".join(["neutral mechanism hypothesis experiment evidence"] * 120),
                "key_claims": list(range(5)),
                "research_hypotheses": list(range(3)),
                "experiment_ideas": list(range(2)),
                "missing_evidence": ["negative results"],
                "source_urls": ["https://example.com/a", "https://example.com/b"],
                "uncertainty": "medium",
                "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            }
        if agent_id == "expert_lens_worker":
            payload = _strong_lens_output(evidence_pack, evidence_pack["lens_packet"]["lens_id"])
            payload["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-high"}
            return payload
        debate = _strong_debate(evidence_pack)
        debate["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-xhigh"}
        return debate

    result = run_expert_lens_depth_loop(
        signal_context={"title": "No-op repair", "summary": "No evidence changes.", "topics": ["build", "world", "ablation"], "source_url": "https://example.com/signal"},
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        artifact_dir=tmp_path,
        run_id="noop_loop_runner_test",
        ai_runner=fake_ai_runner,
        improvement_executor=lambda **payload: {
            "status": "completed",
            "completed_task_ids": ["depth_loop_loop_closure"],
            "new_evidence_ids": [],
            "receipts": [],
            "expert_corpus_documents": payload["expert_corpus_documents"],
            "source_document_chunks": payload["source_document_chunks"],
            "idea_signatures": payload["idea_signatures"],
        },
        integrity_key=TASK11_KEY,
        max_iterations=4,
        iteration_prefix="noop_loop_test",
    )

    assert result["status"] == "fail"
    assert result["loop_history"] == []
    assert result["iteration_id"] == "noop_loop_test_01"


def test_depth_loop_runner_closes_receipt_backed_loop_when_quality_does_not_regress(
    tmp_path: Path,
) -> None:
    def fake_ai_runner(**kwargs: Any) -> dict[str, Any]:
        agent_id = kwargs["agent_id"]
        evidence_pack = kwargs["evidence_pack"]
        if agent_id == "neutral_frontier_researcher_baseline":
            return {
                "answer_markdown": " ".join(
                    ["neutral mechanism hypothesis experiment evidence"] * 120
                ),
                "key_claims": list(range(5)),
                "research_hypotheses": list(range(3)),
                "experiment_ideas": list(range(2)),
                "missing_evidence": ["negative results"],
                "source_urls": ["https://example.com/a", "https://example.com/b"],
                "uncertainty": "medium",
                "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            }
        if agent_id == "expert_lens_worker":
            lens_id = evidence_pack["lens_packet"]["lens_id"]
            marker = {
                "minimal_builder_systems_lens": "tiny runnable notebook visible trace implementation",
                "world_model_causal_lens": "predictive state causal planning transition model",
                "representation_ablation_lens": "bottleneck probe benchmark metric ablation",
            }[lens_id]
            payload = _strong_lens_output(evidence_pack, marker)
            payload["_ai"] = {
                "status": "pass",
                "provider": "fake",
                "model": "fake-high",
            }
            return payload
        debate = _strong_debate(evidence_pack)
        debate["_ai"] = {
            "status": "pass",
            "provider": "fake",
            "model": "fake-xhigh",
        }
        return debate

    new_chunk_id = "chunk_loop_closure_new"

    def improvement_executor(**payload: Any) -> dict[str, Any]:
        new_chunk = {
            "chunk_id": new_chunk_id,
            "document_id": "doc_loop_closure_new",
            "source_url": "https://example.com/new-loop-evidence",
            "title": "New loop evidence",
            "text": _rich_text("new receipt backed loop evidence", 4),
        }
        return {
            "status": "completed",
            "completed_task_ids": ["depth_loop_loop_closure"],
            "new_evidence_ids": [new_chunk_id],
            "receipts": [
                {
                    "receipt_id": "receipt_loop_closure_new",
                    "task_id": "depth_loop_loop_closure",
                    "status": "validated",
                    "evidence_ids": [new_chunk_id],
                }
            ],
            "expert_corpus_documents": payload["expert_corpus_documents"],
            "source_document_chunks": [
                *payload["source_document_chunks"],
                new_chunk,
            ],
            "idea_signatures": payload["idea_signatures"],
        }

    result = run_expert_lens_depth_loop(
        signal_context={
            "title": "Non-regressing loop closure",
            "summary": "All substantive dimensions already pass before evidence expansion.",
            "topics": ["build", "world", "ablation"],
            "source_url": "https://example.com/signal",
        },
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        artifact_dir=tmp_path,
        run_id="non_regressing_loop_test",
        ai_runner=fake_ai_runner,
        improvement_executor=improvement_executor,
        integrity_key=TASK11_KEY,
        max_iterations=3,
        iteration_prefix="non_regressing_loop",
    )

    assert result["status"] == "pass"
    assert result["iteration_id"] == "non_regressing_loop_02"
    history = result["loop_history"][0]
    assert history["score_delta"] == 0.0
    assert history["evidence_gain_count"] == 1
    assert history["reanalyzed_with_new_evidence"] is True
    assert history["reanalyzed_evidence_ids"] == [new_chunk_id]
    assert history["reanalyzed_evidence_count"] == 1
    assert history["observed_iteration_id"] == "non_regressing_loop_02"


def test_depth_loop_runner_reuses_validated_prior_history_without_replaying_repair(tmp_path: Path) -> None:
    def fake_ai_runner(
        *,
        agent_id: str,
        task: str,
        evidence_pack: dict[str, Any],
        output_contract: dict[str, Any],
        artifact_dir: Path,
        run_id: str,
        mode: str,
        fallback: dict[str, Any],
        timeout: float,
    ) -> dict[str, Any]:
        if run_id.endswith("_04") and agent_id == "expert_lens_worker":
            return {**fallback, "_ai": {"status": "fallback", "provider": "fake"}}
        if agent_id == "neutral_frontier_researcher_baseline":
            return {
                "answer_markdown": " ".join(["neutral mechanism hypothesis experiment evidence"] * 120),
                "key_claims": [{"claim": f"claim {i}", "evidence_ids": ["chunk_0"]} for i in range(5)],
                "research_hypotheses": [{"hypothesis": f"h{i}"} for i in range(3)],
                "experiment_ideas": [{"title": f"e{i}"} for i in range(2)],
                "missing_evidence": ["negative results"],
                "source_urls": ["https://example.com/a", "https://example.com/b"],
                "uncertainty": "medium",
                "_ai": {"status": "pass", "provider": "fake", "model": "fake-high"},
            }
        if agent_id == "expert_lens_worker":
            lens_id = evidence_pack["lens_packet"]["lens_id"]
            marker = {
                "minimal_builder_systems_lens": "tiny runnable notebook visible trace implementation",
                "world_model_causal_lens": "predictive state causal planning transition model",
                "representation_ablation_lens": "bottleneck probe benchmark metric ablation",
            }[lens_id]
            payload = _strong_lens_output(evidence_pack, marker)
            payload["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-high"}
            return payload
        debate = _strong_debate(evidence_pack)
        debate["_ai"] = {"status": "pass", "provider": "fake", "model": "fake-xhigh"}
        return debate

    result = run_expert_lens_depth_loop(
        signal_context={"title": "Best artifact signal", "summary": "best artifact should survive", "topics": ["build", "world", "ablation"], "source_url": "https://example.com/signal"},
        profiles=_profiles(),
        expert_corpus_documents=_strong_corpus(),
        source_document_chunks=_strong_chunks(),
        idea_signatures=[
            {"lens_id": "minimal_builder_systems_lens"},
            {"lens_id": "world_model_causal_lens"},
            {"lens_id": "representation_ablation_lens"},
        ],
        artifact_dir=tmp_path,
        run_id="loop_regression_test",
        ai_runner=fake_ai_runner,
        initial_loop_history=_validated_loop_history(),
        integrity_key=TASK11_KEY,
        max_iterations=4,
        iteration_prefix="loop_regression",
    )

    assert result["status"] == "pass"
    assert result["iteration_id"] == "loop_regression_01"
    assert result["loop_history"] == _validated_loop_history()
