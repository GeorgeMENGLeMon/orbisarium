from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from getinfo.harness.context import ContextAllocator
from getinfo.harness.contracts import ContextBudget, ContextEnvelope, Observation, TaskNode
from getinfo.harness import research_operators as operators
from getinfo.intelligence.expert_corpus import (
    build_expert_corpus_seed,
    build_source_chunks_from_expert_corpus,
)
from getinfo.intelligence.expert_lens import load_expert_lens_profiles


FIXTURE_PATH = Path(__file__).parents[1] / "fixtures" / "expert_corpus" / "verified_operator_chunks.json"


def _fixture() -> dict[str, object]:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def _governed_context(
    signal_context: dict[str, object],
    chunks: list[dict[str, object]],
) -> ContextEnvelope:
    dossier_id = str(signal_context["dossier_id"])
    observations = [
        Observation(
            dossier_id=dossier_id,
            observation_id="observation_signal",
            evidence_ids=("evidence_signal",),
            chunk_id="source_chunk_agent_signal",
            text=str(signal_context["summary"]),
            source_ref=str(signal_context["source_url"]),
        )
    ]
    for chunk in chunks:
        observations.append(
            Observation(
                dossier_id=dossier_id,
                observation_id=f"observation_{chunk['chunk_id']}",
                evidence_ids=(str(chunk["evidence_id"]),),
                chunk_id=str(chunk["chunk_id"]),
                text=str(chunk["text"]),
                source_ref=str(chunk["source_url"]),
            )
        )
    evidence_ids = tuple(
        sorted({evidence_id for observation in observations for evidence_id in observation.evidence_ids})
    )
    task = TaskNode(
        task_id="task_operator_shared_context",
        dossier_id=dossier_id,
        objective="Select evidence-backed research operators for the dossier.",
        task_type="research_operator_selection",
        evidence_ids=evidence_ids,
        required_output_fields=("operator_selection", "contributions"),
    )
    return ContextAllocator().allocate(
        task=task,
        observations=observations,
        budget=ContextBudget(max_chars=100_000, max_chunks=100, max_tokens=30_000),
        sequence_no=7,
    )


def _ready_bundle() -> tuple[
    dict[str, object],
    list[dict[str, object]],
    tuple[operators.ResearchOperator, ...],
    operators.OperatorSelection,
    tuple[operators.OperatorTask, ...],
    ContextEnvelope,
]:
    fixture = _fixture()
    signal_context = fixture["signal_context"]
    chunks = fixture["chunks"]
    assert isinstance(signal_context, dict)
    assert isinstance(chunks, list)
    profiles = load_expert_lens_profiles("config/expert-lens-profiles.yaml")
    research_operators = operators.build_research_operators(
        profiles=profiles,
        expert_chunks=chunks,
        as_of=str(signal_context["as_of"]),
    )
    context = _governed_context(signal_context, chunks)
    selection = operators.select_research_operators(
        dossier_id=str(signal_context["dossier_id"]),
        signal_context=signal_context,
        research_operators=research_operators,
        context=context,
        min_operators=3,
        max_operators=6,
    )
    tasks = operators.build_operator_tasks(
        selection=selection,
        research_operators=research_operators,
        context=context,
        signal_context=signal_context,
    )
    return signal_context, chunks, research_operators, selection, tasks, context


def _contribution_payload(
    task: operators.OperatorTask,
    *,
    index: int,
    common_text: str | None = None,
) -> dict[str, object]:
    chunk_ids = list(task.operator_evidence_chunk_ids)
    claim_text = common_text or f"{task.research_object_kind} isolates a bounded mechanism for test {index}."
    mechanism = common_text or f"Mechanism {index} links {task.research_object_kind} to an observable failure trace."
    hypothesis = common_text or f"Changing variable {index} will improve metric {index} against the fixed baseline."
    return {
        "contribution_id": f"contribution_{index}",
        "operator_id": task.operator_id,
        "task_id": task.task_id,
        "research_object_kind": task.research_object_kind,
        "claims": [
            {
                "claim_id": f"claim_{index}",
                "text": claim_text,
                "evidence_chunk_ids": [chunk_ids[0]],
            }
        ],
        "mechanism": mechanism,
        "hypothesis": hypothesis,
        "experiment": {
            "variables": [f"variable_{index}"],
            "baselines": [f"baseline_{index}"],
            "metrics": [f"metric_{index}"],
            "falsifiers": [f"no improvement on metric_{index}"],
        },
        "evidence_chunk_ids": chunk_ids,
        "context_id": task.context_id,
        "context_receipt_sha256": task.context_receipt_sha256,
        "uncertainty": [f"uncertainty_{index}"],
        "conflicts": [f"conflict_{index}"],
        "next_questions": [f"Which boundary condition changes result {index}?"],
    }


def _validated_contributions(
    tasks: tuple[operators.OperatorTask, ...],
    research_operators: tuple[operators.ResearchOperator, ...],
    *,
    common_text: str | None = None,
) -> tuple[operators.OperatorContribution, ...]:
    operator_by_id = {operator.operator_id: operator for operator in research_operators}
    contributions = []
    for index, task in enumerate([item for item in tasks if not item.neutral_baseline][:3], start=1):
        contributions.append(
            operators.validate_operator_contribution(
                _contribution_payload(task, index=index, common_text=common_text),
                task=task,
                research_operator=operator_by_id[task.operator_id],
                execution_status="completed_validated",
                fallback_used=False,
            )
        )
    return tuple(contributions)


def _debate_payload(
    contributions: tuple[operators.OperatorContribution, ...],
    context: ContextEnvelope,
) -> dict[str, object]:
    operator_ids = [item.operator_id for item in contributions]
    contribution_ids = [item.contribution_id for item in contributions]
    chunk_ids = sorted({chunk_id for item in contributions for chunk_id in item.evidence_chunk_ids})
    return {
        "debate_id": "debate_agent_reliability",
        "context_id": context.context_id,
        "context_receipt_sha256": context.receipt.receipt_sha256,
        "consensus": [
            {
                "text": "The mechanism needs a controlled test with an inspectable failure trace.",
                "operator_ids": operator_ids,
                "evidence_chunk_ids": chunk_ids,
            }
        ],
        "disagreements": [
            {
                "issue": "Whether workflow instrumentation or representation change is causal.",
                "positions": ["instrument the existing loop", "change the learned representation"],
                "operator_ids": operator_ids,
                "evidence_chunk_ids": chunk_ids,
            }
        ],
        "rejected_claims": [
            {
                "text": "The signal proves general reliability without further evaluation.",
                "reason": "The cited chunks require controlled evaluation and expose known limits.",
                "operator_ids": operator_ids,
                "evidence_chunk_ids": chunk_ids,
            }
        ],
        "blind_spots": [
            {
                "text": "The corpus does not cover private production incident distributions.",
                "operator_ids": operator_ids,
                "evidence_chunk_ids": chunk_ids,
            }
        ],
        "combined_experiments": [
            {
                "experiment_id": "experiment_cross_operator_1",
                "title": "Mechanism-isolation trace and representation ablation",
                "operator_ids": operator_ids,
                "variables": ["memory representation", "reflection checkpoint"],
                "baselines": ["unmodified agent workflow"],
                "metrics": ["verified task success", "recovery after tool failure"],
                "falsifiers": ["no gain over baseline on either metric"],
                "evidence_chunk_ids": chunk_ids,
            },
            {
                "experiment_id": "experiment_cross_operator_2",
                "title": "Cross-domain transfer and falsification test",
                "operator_ids": operator_ids,
                "variables": ["task domain", "tool-failure distribution"],
                "baselines": ["single-domain tuned workflow"],
                "metrics": ["held-out transfer delta", "failure calibration error"],
                "falsifiers": ["the claimed mechanism fails to transfer beyond the tuning domain"],
                "evidence_chunk_ids": chunk_ids,
            },
        ],
        "operator_contribution_matrix": [
            {
                "contribution_id": contribution.contribution_id,
                "operator_id": contribution.operator_id,
                "added_beyond_baseline": contribution.mechanism,
                "evidence_chunk_ids": list(contribution.evidence_chunk_ids),
            }
            for contribution in contributions
        ],
        "winning_contribution_fragments": [
            {
                "contribution_id": contribution.contribution_id,
                "claim_id": contribution.claims[0].claim_id,
                "evidence_chunk_ids": list(contribution.claims[0].evidence_chunk_ids),
            }
            for contribution in contributions
        ],
        "next_questions": [
            {
                "question": "Which failure distribution reverses the combined experiment result?",
                "operator_ids": operator_ids,
                "evidence_chunk_ids": chunk_ids,
            }
        ],
        "critic": {
            "status": "pass",
            "context_receipt_sha256": context.receipt.receipt_sha256,
            "hat_swapping_detected": False,
            "scores": {
                "operator_distinctness": 0.91,
                "novelty": 0.82,
                "experiment_specificity": 0.94,
                "falsifiability": 0.9,
                "evidence_grounding": 0.96,
            },
            "findings": ["Each contribution supplies a distinct research object and exact evidence chunks."],
            "evidence_chunk_ids": chunk_ids,
        },
        "source_contribution_ids": contribution_ids,
    }


def test_core_profiles_build_immutable_verified_research_operators() -> None:
    fixture = _fixture()
    chunks = fixture["chunks"]
    assert isinstance(chunks, list)
    profiles = load_expert_lens_profiles("config/expert-lens-profiles.yaml")

    research_operators = operators.build_research_operators(
        profiles=profiles,
        expert_chunks=chunks,
        as_of="2026-07-11",
    )

    assert len(research_operators) == 8
    assert all(operator.production_ready for operator in research_operators)
    assert all(operator.status in {"probation", "active"} for operator in research_operators)
    assert all(any(evidence.primary_source for evidence in operator.evidence) for operator in research_operators)
    assert all(any(evidence.negative_evidence for evidence in operator.evidence) for operator in research_operators)
    assert all(evidence.confidence is not None for operator in research_operators for evidence in operator.evidence)
    assert all(
        evidence.chunk_id.startswith("expert_chunk_")
        for operator in research_operators
        for evidence in operator.evidence
    )
    with pytest.raises(FrozenInstanceError):
        research_operators[0].school_label = "persona"  # type: ignore[misc]


def test_unknown_evidence_confidence_cannot_make_operator_production_ready() -> None:
    fixture = _fixture()
    chunks = deepcopy(fixture["chunks"])
    assert isinstance(chunks, list)
    for chunk in chunks:
        if chunk["lens_id"] == "minimal_builder_systems_lens":
            chunk.pop("confidence", None)

    research_operators = operators.build_research_operators(
        profiles=load_expert_lens_profiles("config/expert-lens-profiles.yaml"),
        expert_chunks=chunks,
        as_of="2026-07-11",
    )

    assert "minimal_build_loop_operator" not in {item.operator_id for item in research_operators}


def test_profile_seed_text_cannot_make_operator_production_ready() -> None:
    profile = load_expert_lens_profiles("config/expert-lens-profiles.yaml")[0]
    source_id = str(profile["evidence_ids"][0])
    seed = build_expert_corpus_seed(
        profiles=[profile],
        sources_by_id={
            source_id: {
                "id": source_id,
                "name": "Official source handle",
                "type": "official_lab_profile",
                "url": "https://example.com/official",
                "source_role": "official_lab_profile",
                "fact_status": "official_lab_profile_source",
            }
        },
    )
    chunks = build_source_chunks_from_expert_corpus(seed["expert_corpus_documents"])

    assert chunks
    assert all(chunk["corpus_role"] == "profile_discovery_seed" for chunk in chunks)
    assert all(chunk["method_evidence_eligible"] is False for chunk in chunks)
    assert operators.build_research_operators(
        profiles=[profile],
        expert_chunks=chunks,
        as_of="2026-07-11",
    ) == ()


def test_selection_is_evidence_scored_diverse_and_excludes_irrelevant_operator() -> None:
    _signal, _chunks, _research_operators, selection, tasks, _context = _ready_bundle()

    assert selection.status == "ready"
    assert selection.neutral_baseline_required is True
    assert 3 <= len(selection.selected_operator_ids) <= 6
    assert all(score.total > 0 for score in selection.selection_scores)
    assert all(score.evidence_confidence >= 0.7 for score in selection.selection_scores)
    assert all(all(value is not None for value in receipt.confidences) for receipt in selection.evidence_receipts)
    assert all(0 < score.temporal_relevance < 1 for score in selection.selection_scores)
    assert len(selection.diversity_coverage) == len(selection.selected_operator_ids)
    assert "embodied_spatial_intelligence_operator" not in selection.selected_operator_ids
    spatial_exclusion = next(
        item for item in selection.exclusions if item.operator_id == "embodied_spatial_intelligence_operator"
    )
    assert spatial_exclusion.reason == "no_relevant_corpus_chunk"
    operator_tasks = [task for task in tasks if not task.neutral_baseline]
    assert len({task.research_object_kind for task in operator_tasks}) >= 3


def test_unknown_confidence_evidence_is_excluded_from_selection_and_receipts() -> None:
    fixture = _fixture()
    signal_context = fixture["signal_context"]
    chunks = deepcopy(fixture["chunks"])
    assert isinstance(signal_context, dict)
    assert isinstance(chunks, list)
    unknown = deepcopy(
        next(chunk for chunk in chunks if chunk["lens_id"] == "minimal_builder_systems_lens")
    )
    unknown.update(
        {
            "chunk_id": "expert_chunk_unknown_confidence_adversarial",
            "document_id": "expert_doc_unknown_confidence_adversarial",
            "evidence_id": "evidence_unknown_confidence_adversarial",
            "method_signal": "agent reliability build loop trace experiment ablation benchmark failure",
            "text": "agent reliability build loop trace experiment ablation benchmark failure",
            "confidence": None,
        }
    )
    chunks.append(unknown)
    research_operators = operators.build_research_operators(
        profiles=load_expert_lens_profiles("config/expert-lens-profiles.yaml"),
        expert_chunks=chunks,
        as_of=str(signal_context["as_of"]),
    )
    context = _governed_context(signal_context, chunks)

    selection = operators.select_research_operators(
        dossier_id=str(signal_context["dossier_id"]),
        signal_context=signal_context,
        research_operators=research_operators,
        context=context,
    )

    selected_chunks = {
        chunk_id for receipt in selection.evidence_receipts for chunk_id in receipt.chunk_ids
    }
    scored_chunks = {
        chunk_id for score in selection.selection_scores for chunk_id in score.evidence_chunk_ids
    }
    assert unknown["chunk_id"] not in selected_chunks
    assert unknown["chunk_id"] not in scored_chunks
    assert all(
        confidence is not None and confidence >= 0.7
        for receipt in selection.evidence_receipts
        for confidence in receipt.confidences
    )


def test_selection_blocks_with_typed_gap_instead_of_config_order_padding() -> None:
    fixture = _fixture()
    signal_context = fixture["signal_context"]
    chunks = fixture["chunks"]
    assert isinstance(signal_context, dict)
    assert isinstance(chunks, list)
    profiles = load_expert_lens_profiles("config/expert-lens-profiles.yaml")
    research_operators = operators.build_research_operators(
        profiles=profiles,
        expert_chunks=chunks,
        as_of="2026-07-11",
    )
    allowed_lenses = {"minimal_builder_systems_lens", "agent_trajectory_react_lens"}
    sparse_chunks = [chunk for chunk in chunks if chunk["lens_id"] in allowed_lenses]
    context = _governed_context(signal_context, sparse_chunks)

    selection = operators.select_research_operators(
        dossier_id=str(signal_context["dossier_id"]),
        signal_context=signal_context,
        research_operators=research_operators,
        context=context,
        min_operators=3,
        max_operators=6,
    )

    assert selection.status == "blocked_coverage_gap"
    assert selection.selected_operator_ids == ()
    assert selection.coverage_gap is not None
    assert len(selection.coverage_gap.eligible_operator_ids) == 2
    assert selection.coverage_gap.required_count == 3
    assert selection.coverage_gap.missing_count == 1
    tasks = operators.build_operator_tasks(
        selection=selection,
        research_operators=research_operators,
        context=context,
        signal_context=signal_context,
    )
    assert len(tasks) == 1
    assert tasks[0].neutral_baseline is True


def test_operator_tasks_share_governed_receipt_and_prompts_are_non_persona() -> None:
    signal, chunks, research_operators, selection, tasks, context = _ready_bundle()
    operator_by_id = {operator.operator_id: operator for operator in research_operators}

    assert tasks[0].neutral_baseline is True
    assert all(task.context_id == context.context_id for task in tasks)
    assert all(task.context_receipt_sha256 == context.receipt.receipt_sha256 for task in tasks)
    assert all(set(task.required_evidence_chunk_ids) <= set(context.receipt.chunk_ids) for task in tasks)
    prompts = [
        operators.build_operator_prompt(
            task=task,
            research_operator=None if task.neutral_baseline else operator_by_id[task.operator_id],
            expert_chunks=chunks,
            signal_context=signal,
        )
        for task in tasks
    ]
    joined = "\n".join(prompts)
    assert "Use the following verified research operators" in joined
    assert "You are" not in joined
    assert "Andrej Karpathy" not in joined
    assert "Yann LeCun" not in joined
    assert context.receipt.receipt_sha256 in joined
    assert all(
        chunk_id in joined
        for task in tasks[1:]
        for chunk_id in task.operator_evidence_chunk_ids
    )
    for task, prompt in zip(tasks[1:], prompts[1:], strict=True):
        assert "Top-level evidence_chunk_ids must equal this full array exactly" in prompt
        assert json.dumps(list(task.operator_evidence_chunk_ids), ensure_ascii=False) in prompt


def test_operator_prompts_include_receipt_backed_depth_loop_feedback() -> None:
    signal, chunks, research_operators, selection, _tasks, context = _ready_bundle()
    signal = {
        **signal,
        "depth_loop_feedback": {
            "completed_improvements": [
                {
                    "completed_tasks": ["depth_loop_expert_corpus_coverage"],
                    "new_evidence_ids": ["expert_doc_new_primary"],
                    "revision_requirements": [
                        {
                            "task_id": "depth_loop_neutral_baseline_quality",
                            "dimension": "neutral_baseline_quality",
                        }
                    ],
                }
            ],
            "instruction": "Use the newly added evidence and show what changed.",
        },
    }
    tasks = operators.build_operator_tasks(
        selection=selection,
        research_operators=research_operators,
        context=context,
        signal_context=signal,
    )
    operator_by_id = {operator.operator_id: operator for operator in research_operators}
    prompts = [
        operators.build_operator_prompt(
            task=task,
            research_operator=None if task.neutral_baseline else operator_by_id[task.operator_id],
            expert_chunks=chunks,
            signal_context=signal,
        )
        for task in tasks
    ]

    assert tasks[0].output_schema == (
        "answer_markdown",
        "key_claims",
        "research_hypotheses",
        "experiment_ideas",
        "missing_evidence",
        "source_urls",
        "uncertainty",
    )
    assert all("depth_loop_expert_corpus_coverage" in prompt for prompt in prompts)
    assert all("expert_doc_new_primary" in prompt for prompt in prompts)
    assert "at least 5 distinct key_claims" in prompts[0]
    assert "at least 3 research_hypotheses" in prompts[0]
    assert "at least 2 experiment_ideas" in prompts[0]


def test_contribution_requires_exact_operator_chunks_and_context_receipt() -> None:
    signal, _chunks, research_operators, _selection, tasks, _context = _ready_bundle()
    task = next(item for item in tasks if not item.neutral_baseline)
    research_operator = next(item for item in research_operators if item.operator_id == task.operator_id)
    payload = _contribution_payload(task, index=1)

    contribution = operators.validate_operator_contribution(
        payload,
        task=task,
        research_operator=research_operator,
        execution_status="completed_validated",
        fallback_used=False,
    )

    assert contribution.evidence_chunk_ids == task.operator_evidence_chunk_ids
    assert contribution.context_receipt_sha256 == task.context_receipt_sha256
    assert {citation.chunk_id for citation in contribution.corpus_citations} == set(
        task.operator_evidence_chunk_ids
    )
    assert str(signal["source_url"]) not in {citation.source_url for citation in contribution.corpus_citations}

    fabricated = deepcopy(payload)
    fabricated["evidence_chunk_ids"] = ["expert_chunk_fabricated"]
    fabricated["claims"][0]["evidence_chunk_ids"] = ["expert_chunk_fabricated"]  # type: ignore[index]
    with pytest.raises(ValueError, match="retrieved operator chunks"):
        operators.validate_operator_contribution(
            fabricated,
            task=task,
            research_operator=research_operator,
            execution_status="completed_validated",
            fallback_used=False,
        )

    wrong_receipt = deepcopy(payload)
    wrong_receipt["context_receipt_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="context receipt"):
        operators.validate_operator_contribution(
            wrong_receipt,
            task=task,
            research_operator=research_operator,
            execution_status="completed_validated",
            fallback_used=False,
        )


def test_contribution_accepts_grounded_statement_claims_and_structured_experiment_fields() -> None:
    _signal, _chunks, research_operators, _selection, tasks, _context = _ready_bundle()
    task = next(item for item in tasks if not item.neutral_baseline)
    research_operator = next(item for item in research_operators if item.operator_id == task.operator_id)
    payload = _contribution_payload(task, index=1)
    payload["claims"] = [
        {
            "claim_id": "claim_structured",
            "claim_type": "inference",
            "statement": "A trace-visible repair arm can be compared against a fixed terminal-only control.",
            "evidence_chunk_ids": [task.operator_evidence_chunk_ids[0]],
        }
    ]
    payload["experiment"] = {
        "variables": {
            "independent_variable": {
                "name": "feedback_visibility",
                "levels": ["terminal_only", "structured_trace"],
            },
            "controlled_variables": ["workload", "attempt_budget"],
        },
        "baselines": [
            {
                "baseline_id": "terminal_only_control",
                "description": "Second attempt receives only a terminal failure label.",
            }
        ],
        "metrics": [
            {
                "metric": "paired_rescue_count",
                "formula": "structured promotions absent from control",
            }
        ],
        "falsifiers": [
            {
                "condition": "paired_rescue_count equals zero",
                "consequence": "The trace did not demonstrate distinct repair value.",
            }
        ],
    }
    payload["uncertainty"] = {
        "overall_confidence": "Low until the paired experiment is executed.",
        "execution_limit": "No experiment was executed in this evidence-only stage.",
    }
    payload["conflicts"] = [
        {
            "issue": "scope tension",
            "handling": "Keep the conclusion local to the frozen workload.",
        }
    ]
    payload["next_questions"] = [
        {
            "question": "Does the repair effect survive a held-out workload?",
            "evidence_chunk_ids": [task.operator_evidence_chunk_ids[0]],
        }
    ]

    contribution = operators.validate_operator_contribution(
        payload,
        task=task,
        research_operator=research_operator,
        execution_status="completed_validated",
        fallback_used=False,
    )

    assert contribution.claims[0].text.startswith("A trace-visible repair arm")
    assert "feedback_visibility" in contribution.experiment.variables[0]
    assert "terminal_only_control" in contribution.experiment.baselines[0]
    assert "paired_rescue_count" in contribution.experiment.metrics[0]
    assert "paired_rescue_count equals zero" in contribution.experiment.falsifiers[0]
    assert "overall_confidence" in contribution.uncertainty[0]
    assert "scope tension" in contribution.conflicts[0]
    assert "held-out workload" in contribution.next_questions[0]


def test_contribution_rejects_signal_url_and_fallback_as_operator_evidence() -> None:
    signal, _chunks, research_operators, _selection, tasks, _context = _ready_bundle()
    task = next(item for item in tasks if not item.neutral_baseline)
    research_operator = next(item for item in research_operators if item.operator_id == task.operator_id)
    payload = _contribution_payload(task, index=1)
    payload["source_urls"] = [signal["source_url"]]

    with pytest.raises(ValueError, match="corpus citations"):
        operators.validate_operator_contribution(
            payload,
            task=task,
            research_operator=research_operator,
            execution_status="completed_validated",
            fallback_used=False,
        )
    with pytest.raises(ValueError, match="fallback"):
        operators.validate_operator_contribution(
            _contribution_payload(task, index=1),
            task=task,
            research_operator=research_operator,
            execution_status="completed_validated",
            fallback_used=True,
        )
    with pytest.raises(ValueError, match="blocked_model_unavailable"):
        operators.validate_operator_contribution(
            _contribution_payload(task, index=1),
            task=task,
            research_operator=research_operator,
            execution_status="blocked_model_unavailable",
            fallback_used=False,
        )


def test_debate_validation_requires_semantic_sections_and_evidence_backing() -> None:
    _signal, _chunks, research_operators, _selection, tasks, context = _ready_bundle()
    contributions = _validated_contributions(tasks, research_operators)
    payload = _debate_payload(contributions, context)

    debate = operators.validate_operator_debate(
        payload,
        contributions=contributions,
        context=context,
        debate_model_status="completed_validated",
        debate_fallback_used=False,
        critic_model_status="completed_validated",
        critic_fallback_used=False,
    )

    assert debate.status == "validated"
    assert debate.consensus
    assert debate.disagreements
    assert debate.rejected_claims
    assert debate.blind_spots
    assert debate.combined_experiments
    assert debate.operator_contribution_matrix
    assert debate.winning_contribution_fragments
    assert debate.next_questions
    assert len(debate.combined_experiments[0].operator_ids) >= 2

    missing = deepcopy(payload)
    missing["rejected_claims"] = []
    with pytest.raises(ValueError, match="rejected_claims"):
        operators.validate_operator_debate(
            missing,
            contributions=contributions,
            context=context,
            debate_model_status="completed_validated",
            debate_fallback_used=False,
            critic_model_status="completed_validated",
            critic_fallback_used=False,
        )

    missing_matrix = deepcopy(payload)
    missing_matrix.pop("operator_contribution_matrix")
    with pytest.raises(ValueError, match="operator_contribution_matrix"):
        operators.validate_operator_debate(
            missing_matrix,
            contributions=contributions,
            context=context,
            debate_model_status="completed_validated",
            debate_fallback_used=False,
            critic_model_status="completed_validated",
            critic_fallback_used=False,
        )


def test_debate_accepts_grounded_structured_experiment_and_finding_fields() -> None:
    _signal, _chunks, research_operators, _selection, tasks, context = _ready_bundle()
    contributions = _validated_contributions(tasks, research_operators)
    payload = _debate_payload(contributions, context)
    consensus = payload["consensus"][0]
    consensus["statement"] = consensus.pop("text")
    experiment = payload["combined_experiments"][0]
    experiment["variables"] = {
        "independent_variable": "trajectory_condition",
        "controlled_variables": ["task", "model", "budget"],
    }
    experiment["baselines"] = [
        {"baseline_id": "terminal_only", "description": "No structured trace is exposed."}
    ]
    experiment["metrics"] = [
        {"metric": "paired_recovery_delta", "formula": "treatment minus control"}
    ]
    experiment["falsifiers"] = [
        {"condition": "paired_recovery_delta is non-positive", "consequence": "Reject effect."}
    ]
    payload["critic"]["findings"] = [
        {"finding": "The operators contribute distinct bounded objects.", "severity": "info"}
    ]

    debate = operators.validate_operator_debate(
        payload,
        contributions=contributions,
        context=context,
        debate_model_status="completed_validated",
        debate_fallback_used=False,
        critic_model_status="completed_validated",
        critic_fallback_used=False,
    )

    assert debate.consensus[0].text.startswith("The mechanism needs")
    assert "trajectory_condition" in debate.combined_experiments[0].variables[0]
    assert "terminal_only" in debate.combined_experiments[0].baselines[0]
    assert "paired_recovery_delta" in debate.combined_experiments[0].metrics[0]
    assert "non-positive" in debate.combined_experiments[0].falsifiers[0]
    assert "distinct bounded objects" in debate.critic.findings[0]


def test_debate_rejects_post_hoc_or_misattributed_contribution_matrix() -> None:
    _signal, _chunks, research_operators, _selection, tasks, context = _ready_bundle()
    contributions = _validated_contributions(tasks, research_operators)
    payload = _debate_payload(contributions, context)
    first, second = contributions[:2]
    payload["operator_contribution_matrix"][0]["operator_id"] = second.operator_id
    payload["operator_contribution_matrix"][0]["evidence_chunk_ids"] = list(
        second.evidence_chunk_ids
    )

    with pytest.raises(ValueError, match="contribution matrix"):
        operators.validate_operator_debate(
            payload,
            contributions=contributions,
            context=context,
            debate_model_status="completed_validated",
            debate_fallback_used=False,
            critic_model_status="completed_validated",
            critic_fallback_used=False,
        )


def test_debate_blocks_fewer_than_three_distinct_evidence_backed_operators() -> None:
    _signal, _chunks, research_operators, _selection, tasks, context = _ready_bundle()
    contributions = _validated_contributions(tasks, research_operators)
    payload = _debate_payload(contributions, context)

    with pytest.raises(ValueError, match="three evidence-backed distinct operators"):
        operators.validate_operator_debate(
            payload,
            contributions=contributions[:2],
            context=context,
            debate_model_status="completed_validated",
            debate_fallback_used=False,
            critic_model_status="completed_validated",
            critic_fallback_used=False,
        )


def test_debate_rejects_cross_operator_evidence_misattribution() -> None:
    _signal, _chunks, research_operators, _selection, tasks, context = _ready_bundle()
    contributions = _validated_contributions(tasks, research_operators)
    payload = _debate_payload(contributions, context)
    first, second = contributions[:2]
    payload["consensus"][0]["operator_ids"] = [first.operator_id]
    payload["consensus"][0]["evidence_chunk_ids"] = [second.evidence_chunk_ids[0]]

    with pytest.raises(ValueError, match="does not belong"):
        operators.validate_operator_debate(
            payload,
            contributions=contributions,
            context=context,
            debate_model_status="completed_validated",
            debate_fallback_used=False,
            critic_model_status="completed_validated",
            critic_fallback_used=False,
        )


def test_same_model_hat_swapping_and_blocked_critic_cannot_validate_debate() -> None:
    _signal, _chunks, research_operators, _selection, tasks, context = _ready_bundle()
    contributions = _validated_contributions(
        tasks,
        research_operators,
        common_text="This signal is important and should be tested with a useful experiment.",
    )
    payload = _debate_payload(contributions, context)

    with pytest.raises(ValueError, match="hat-swapping"):
        operators.validate_operator_debate(
            payload,
            contributions=contributions,
            context=context,
            debate_model_status="completed_validated",
            debate_fallback_used=False,
            critic_model_status="completed_validated",
            critic_fallback_used=False,
        )

    distinct = _validated_contributions(tasks, research_operators)
    distinct_payload = _debate_payload(distinct, context)
    with pytest.raises(ValueError, match="critic.*blocked_model_unavailable"):
        operators.validate_operator_debate(
            distinct_payload,
            contributions=distinct,
            context=context,
            debate_model_status="completed_validated",
            debate_fallback_used=False,
            critic_model_status="blocked_model_unavailable",
            critic_fallback_used=False,
        )
    with pytest.raises(ValueError, match="fallback"):
        operators.validate_operator_debate(
            distinct_payload,
            contributions=distinct,
            context=context,
            debate_model_status="completed_validated",
            debate_fallback_used=True,
            critic_model_status="completed_validated",
            critic_fallback_used=False,
        )


def test_debate_prompt_requires_grounded_comparison_without_identity_role_play() -> None:
    signal, _chunks, research_operators, _selection, tasks, context = _ready_bundle()
    contributions = _validated_contributions(tasks, research_operators)

    prompt = operators.build_operator_debate_prompt(
        signal_context=signal,
        neutral_baseline={
            "claims": ["A neutral baseline requires a controlled reliability evaluation."],
            "context_receipt_sha256": context.receipt.receipt_sha256,
        },
        contributions=contributions,
        context=context,
    )

    assert "consensus" in prompt
    assert "disagreements" in prompt
    assert "rejected_claims" in prompt
    assert "blind_spots" in prompt
    assert "combined_experiments" in prompt
    assert "at least two complementary experiments" in prompt
    assert "mechanism-isolation" in prompt
    assert "transfer/generalization/falsification" in prompt
    assert "next_questions" in prompt
    assert "claim-by-claim evidence" in prompt
    assert "operator_contribution_matrix" in prompt
    assert "winning_contribution_fragments" in prompt
    assert "context_receipt_sha256" in prompt
    assert "operator_distinctness" in prompt
    assert all(contribution.contribution_id in prompt for contribution in contributions)
    assert all(
        claim.claim_id in prompt
        for contribution in contributions
        for claim in contribution.claims
    )
    assert "You are" not in prompt
    assert "survived_critique" not in prompt
