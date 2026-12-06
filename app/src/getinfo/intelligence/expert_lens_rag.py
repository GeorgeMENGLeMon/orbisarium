from __future__ import annotations

import json
import math
import re
from datetime import date
from typing import Any

from getinfo.harness.contracts import ContextEnvelope
from getinfo.harness.research_operators import (
    OperatorTask,
    ResearchOperator,
    build_operator_prompt,
    build_operator_tasks,
    build_research_operators,
    operator_contract_from_profile,
    select_research_operators,
)
from getinfo.intelligence.expert_corpus import build_source_chunks_from_expert_corpus


COGNITIVE_OPERATOR_LIBRARY: dict[str, dict[str, Any]] = {
    "minimal_builder_systems_lens": {
        "operator_id": "minimal_build_loop_operator",
        "research_object": "the smallest runnable system loop that can expose whether the signal is real",
        "must_generate": [
            "minimal_loop",
            "observable_trace",
            "failure_probe",
            "teaching_artifact",
        ],
        "experiment_shape": "1-day smoke test with one source pack, one harness loop, one metric, and one failure trace.",
        "transfer_question": "How can the signal become a reusable build/learning primitive in GetInformation or StudyOS?",
    },
    "world_model_causal_lens": {
        "operator_id": "predictive_state_causal_operator",
        "research_object": "the latent state, causal structure, and planning mechanism implied or missing in the signal",
        "must_generate": [
            "state_representation_hypothesis",
            "causal_failure_mode",
            "planning_or_interaction_test",
            "architecture_alternative",
        ],
        "experiment_shape": "Compare prompt/workflow scaffolding against a predictive-state or interaction-aware variant under environment perturbation.",
        "transfer_question": "Which part of the signal would still work if surface text, tool order, or environment dynamics changed?",
    },
    "representation_ablation_lens": {
        "operator_id": "representation_ablation_operator",
        "research_object": "the representation, bottleneck, benchmark slice, and ablation grid needed to isolate the mechanism",
        "must_generate": [
            "ablation_matrix",
            "representation_probe",
            "benchmark_slice",
            "scaling_or_transfer_test",
        ],
        "experiment_shape": "Run controlled ablations over representation, memory, retrieval, evaluator feedback, and scale.",
        "transfer_question": "Which variable explains the lift, and does the lift survive across data, model, and task shifts?",
    },
    "agent_trajectory_react_lens": {
        "operator_id": "agent_trajectory_operator",
        "research_object": "the observation-action-search-reflection trajectory required to investigate the signal reliably",
        "must_generate": [
            "trajectory_graph",
            "tool_boundary",
            "reflection_checkpoint",
            "trajectory_reliability_metric",
        ],
        "experiment_shape": "Trace and compare agent trajectories with and without tool use, reflection, memory, and critic feedback.",
        "transfer_question": "What sequence of observations and actions would a reliable research agent need to follow here?",
    },
    "spatial_intelligence_human_lens": {
        "operator_id": "embodied_spatial_intelligence_operator",
        "research_object": "the perception, spatial reasoning, interaction, and human-centered use case hidden in the signal",
        "must_generate": [
            "perception_action_loop",
            "spatial_or_interactive_benchmark",
            "human_feedback_path",
            "real_world_transfer_risk",
        ],
        "experiment_shape": "Convert the signal into an interactive or spatial task with human-evaluable outcomes and failure cases.",
        "transfer_question": "How would this idea change if it had to perceive, act, or help a person in a real environment?",
    },
    "rl_experience_search_lens": {
        "operator_id": "experience_search_reward_operator",
        "research_object": "the reward, experience, exploration, and credit-assignment loop needed for continual improvement",
        "must_generate": [
            "reward_model",
            "experience_buffer",
            "search_policy",
            "credit_assignment_test",
        ],
        "experiment_shape": "Compare one-shot reasoning against iterative experience/search with explicit reward and replay.",
        "transfer_question": "How could this system learn from its own attempts instead of only from prompt edits?",
    },
    "abstraction_generalization_lens": {
        "operator_id": "abstraction_generalization_operator",
        "research_object": "the abstraction, skill acquisition, and out-of-distribution generalization test implied by the signal",
        "must_generate": [
            "abstraction_gap",
            "skill_acquisition_path",
            "ood_generalization_eval",
            "anti-memorization_control",
        ],
        "experiment_shape": "Test whether the method acquires reusable abstractions under novel task distributions, not only familiar examples.",
        "transfer_question": "What would prove this is genuine abstraction rather than pattern matching or benchmark familiarity?",
    },
    "agent_system_survey_lens": {
        "operator_id": "systematic_agent_survey_operator",
        "research_object": "the system taxonomy, memory/planning/tool-use/safety tradeoffs, and missing survey context around the signal",
        "must_generate": [
            "taxonomy_position",
            "memory_planning_tool_map",
            "safety_or_reliability_risk",
            "survey_gap",
        ],
        "experiment_shape": "Place the signal into a system taxonomy, then test the missing component with a focused ablation.",
        "transfer_question": "Where does this fit in the broader agent systems map, and what category is still under-tested?",
    },
}


def build_cognitive_operator_contract(lens_profile: dict[str, Any]) -> dict[str, Any]:
    """Return the concrete research operator a lens must contribute.

    This is the guard against "hat swapping": each lens must produce a
    different research object and experiment shape, not merely a differently
    worded opinion about the same evidence.
    """

    lens_id = str(lens_profile.get("id") or "")
    if isinstance(lens_profile.get("operator"), dict):
        return dict(operator_contract_from_profile(lens_profile))
    if lens_id in COGNITIVE_OPERATOR_LIBRARY:
        return {**COGNITIVE_OPERATOR_LIBRARY[lens_id], "lens_id": lens_id}
    raise ValueError(f"profile {lens_id or '<missing>'} has no governed research operator contract")


def _tokenize(value: Any) -> set[str]:
    text = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
    return {token for token in re.findall(r"[a-zA-Z0-9_+-]{3,}", text.lower())}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def retrieve_expert_corpus_chunks(
    lens_profile: dict[str, Any],
    signal_context: dict[str, Any],
    expert_documents: list[dict[str, Any]],
    *,
    max_chunks: int = 4,
) -> list[dict[str, Any]]:
    """Retrieve exact eligible chunks; profile text alone never supplies relevance."""

    query_tokens = _tokenize(
        {
            "title": signal_context.get("title"),
            "summary": signal_context.get("summary") or signal_context.get("evidence_summary"),
            "topics": signal_context.get("topics"),
        }
    )
    method_tokens = _tokenize(
        {
            "research_school": lens_profile.get("research_school"),
            "method_priors": lens_profile.get("method_priors"),
            "keywords": lens_profile.get("keywords"),
            "task_rubric": lens_profile.get("task_rubric"),
        }
    )
    evidence_ids = set(lens_profile.get("evidence_ids") or [])
    lens_id = str(lens_profile.get("id") or "")
    scored: list[tuple[float, int, dict[str, Any]]] = []
    for index, chunk in enumerate(expert_documents):
        chunk_id = str(chunk.get("chunk_id") or "").strip()
        if not chunk_id:
            continue
        if chunk.get("method_evidence_eligible") is not True:
            continue
        if str(chunk.get("corpus_role") or "") == "profile_discovery_seed":
            continue
        chunk_lens_id = str(chunk.get("lens_id") or "").strip()
        if chunk_lens_id and chunk_lens_id != lens_id:
            continue
        chunk_tokens = _tokenize(
            {
                "title": chunk.get("title"),
                "text": chunk.get("text") or chunk.get("summary"),
                "method_signal": chunk.get("method_signal"),
                "tags": chunk.get("tags"),
            }
        )
        topic_overlap = len(query_tokens & chunk_tokens)
        if topic_overlap <= 0:
            continue
        method_overlap = len(method_tokens & chunk_tokens)
        trust = str(chunk.get("trust_tier") or "candidate").lower()
        trust_score = {"primary": 1.0, "official": 0.9, "direct": 0.8}.get(trust, 0.0)
        primary_score = 1.0 if chunk.get("primary_source") else 0.0
        specificity = min(1.0, len(str(chunk.get("method_signal") or "")) / 240.0)
        evidence_match = 1.0 if chunk.get("evidence_id") in evidence_ids else 0.0
        raw_confidence = chunk.get("confidence")
        confidence = (
            float(raw_confidence)
            if isinstance(raw_confidence, (int, float)) and not isinstance(raw_confidence, bool) and 0 <= float(raw_confidence) <= 1
            else None
        )
        score = (
            topic_overlap * 2.0
            + method_overlap * 0.5
            + trust_score
            + primary_score
            + specificity
            + evidence_match * 0.25
            + (confidence or 0.0) * 0.5
        )
        text = str(chunk.get("text") or chunk.get("summary") or "")
        scored.append(
            (
                score,
                index,
                {
                    **dict(chunk),
                    "chunk_id": chunk_id,
                    "document_id": chunk.get("document_id") or chunk.get("id") or f"doc_{index}",
                    "evidence_id": chunk.get("evidence_id"),
                    "title": chunk.get("title"),
                    "source_url": chunk.get("source_url") or chunk.get("url"),
                    "text_excerpt": text[:1600],
                    "retrieval_score": score,
                    "retrieval_vector": {
                        "topic_relevance": topic_overlap,
                        "method_relevance": method_overlap,
                        "source_trust": trust_score,
                        "primary_source": primary_score,
                        "evidence_specificity": round(specificity, 4),
                        "evidence_confidence": confidence,
                    },
                },
            )
        )
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [item for _, _, item in scored[:max_chunks]]


def build_neutral_baseline_task(source_pack: dict[str, Any]) -> str:
    return "\n".join(
        [
            "Produce a neutral frontier researcher baseline analysis.",
            "Do not use persona framing or named-researcher framing.",
            "Focus on what the evidence supports, what research problem is implied, and what experiment would test it.",
            "",
            "Source evidence pack:",
            json.dumps(source_pack, ensure_ascii=False, indent=2, sort_keys=True),
            "",
            "Return JSON with answer_markdown, key_claims, research_hypotheses, experiment_ideas, missing_evidence, source_urls, and uncertainty.",
        ]
    )


def _normalize_expert_chunks(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return build_source_chunks_from_expert_corpus(
        records,
        max_chunks=max(80, len(records) * 8),
    )


def _legacy_operator_prompt(
    *,
    lens_profile: dict[str, Any],
    cognitive_operator_contract: dict[str, Any],
    chunks: list[dict[str, Any]],
    source_pack: dict[str, Any],
) -> str:
    safe_contract = {
        "operator_id": cognitive_operator_contract.get("operator_id"),
        "school_label": cognitive_operator_contract.get("school_label")
        or lens_profile.get("research_school"),
        "research_object": cognitive_operator_contract.get("research_object"),
        "research_object_kinds": cognitive_operator_contract.get("research_object_kinds"),
        "must_generate": cognitive_operator_contract.get("must_generate"),
        "experiment_shape": cognitive_operator_contract.get("experiment_shape"),
        "transfer_question": cognitive_operator_contract.get("transfer_question"),
    }
    evidence = [
        {
            "chunk_id": chunk.get("chunk_id"),
            "evidence_id": chunk.get("evidence_id"),
            "source_kind": chunk.get("source_kind") or chunk.get("source_type"),
            "trust_tier": chunk.get("trust_tier"),
            "valid_from": chunk.get("valid_from"),
            "valid_to": chunk.get("valid_to"),
            "method_signal": chunk.get("method_signal") or chunk.get("text_excerpt"),
            "confidence": chunk.get("confidence"),
            "text_excerpt": chunk.get("text_excerpt") or str(chunk.get("text") or "")[:1600],
        }
        for chunk in chunks
    ]
    return "\n".join(
        [
            "Use the following verified research operators as evidence-backed method contracts.",
            "Do not imitate, speak as, or attribute generated claims to a public person.",
            "Do not fill missing method evidence with generic model knowledge.",
            "Configured operator contract:",
            json.dumps(safe_contract, ensure_ascii=False, indent=2, sort_keys=True),
            "Retrieved expert corpus chunks:",
            json.dumps(evidence, ensure_ascii=False, indent=2, sort_keys=True),
            "Dossier source pack:",
            json.dumps(source_pack, ensure_ascii=False, indent=2, sort_keys=True),
            "Produce a distinct research object with claims, mechanism, hypothesis, a falsifiable experiment, exact expert_chunk IDs, uncertainty, conflicts, and next questions.",
            "Experiments require variables, baselines, metrics, and falsifiers.",
            "Return exactly one JSON object.",
        ]
    )


def _lens_packet(
    *,
    lens_profile: dict[str, Any],
    signal_context: dict[str, Any],
    source_pack: dict[str, Any],
    expert_chunks: list[dict[str, Any]],
    operator_task: OperatorTask | None = None,
    research_operator: ResearchOperator | None = None,
) -> dict[str, Any]:
    if operator_task is None:
        chunks = retrieve_expert_corpus_chunks(lens_profile, signal_context, expert_chunks)
    else:
        required_ids = set(operator_task.operator_evidence_chunk_ids)
        chunks = [chunk for chunk in expert_chunks if str(chunk.get("chunk_id")) in required_ids]
    cognitive_operator_contract = build_cognitive_operator_contract(lens_profile)
    task = (
        build_operator_prompt(
            task=operator_task,
            research_operator=research_operator,
            expert_chunks=expert_chunks,
            signal_context=signal_context,
        )
        if operator_task is not None
        else _legacy_operator_prompt(
            lens_profile=lens_profile,
            cognitive_operator_contract=cognitive_operator_contract,
            chunks=chunks,
            source_pack=source_pack,
        )
    )
    return {
        "lens_id": lens_profile["id"],
        "operator_id": cognitive_operator_contract.get("operator_id"),
        "source_person_id": lens_profile.get("source_person_id"),
        "report_label": lens_profile.get("report_label"),
        "evidence_ids": lens_profile.get("evidence_ids", []),
        "cognitive_operator_contract": cognitive_operator_contract,
        "expert_corpus_chunks": chunks,
        "typed_contribution_contract": operator_task.to_dict() if operator_task else None,
        "task": task,
        "required_output_fields": (
            [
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
            if operator_task is not None
            else [
                "answer_markdown",
                "key_claims",
                "research_hypotheses",
                "experiment_ideas",
                "method_transfer",
                "cognitive_operator_output",
                "blind_spots",
                "source_urls",
                "uncertainty",
            ]
        ),
    }


def build_ai_cross_lens_debate_task(
    *,
    signal_context: dict[str, Any],
    neutral_output: dict[str, Any],
    lens_outputs: list[dict[str, Any]],
) -> str:
    return "\n".join(
        [
            "Run an evidence-backed cross-operator critic and research synthesis.",
            "Compare every operator contribution against the neutral baseline.",
            "Reward new research questions, mechanism discovery, method transfer, and executable experiments.",
            "Require each contribution to cite exact expert_chunk IDs and its governed context receipt.",
            "Penalize hat-swapping, unsupported expert attribution, empty expertise language, and outputs that only restate the source.",
            "Judge novelty / experiment specificity / falsifiability explicitly.",
            "Do not repair missing sections, invent contribution rows, or treat fallback output as success.",
            "",
            "Signal context:",
            json.dumps(signal_context, ensure_ascii=False, indent=2, sort_keys=True),
            "",
            "Neutral baseline:",
            json.dumps(neutral_output, ensure_ascii=False, indent=2, sort_keys=True),
            "",
            "Operator outputs:",
            json.dumps(lens_outputs, ensure_ascii=False, indent=2, sort_keys=True),
            "",
            "Return exactly one JSON object, not Markdown outside JSON.",
            "Required shape:",
            json.dumps(
                {
                    "consensus": "list of at least 3 evidence-grounded consensus points.",
                    "disagreement": "list of at least 2 real disagreements between lenses.",
                    "disagreements": "typed disagreements with incompatible assumptions, operator IDs, and evidence chunk IDs.",
                    "blind_spots": "list of at least 3 unresolved risks or missing evidence gaps.",
                    "hat_swapping_risks": "list of at least 2 places where a lens may be style-transfer rather than genuine research contribution.",
                    "combined_experiments": "list of at least 3 structured experiments; include title, dataset, baseline, metric, code_plan, model_or_system, compute_estimate, minimal_experiment, expected_result, and falsification when possible.",
                    "operator_contribution_matrix": "list mapping operator IDs to validated contribution IDs, distinct research objects, exact chunks, and additions beyond baseline; never infer validation status.",
                    "winning_lens_contributions": "legacy list of evidence-backed winning contribution fragments.",
                    "winning_contribution_fragments": "typed references to real contribution and claim IDs.",
                    "rejected_lens_claims": "list of at least 2 weak or unsupported claims with reasons.",
                    "rejected_claims": "typed rejected claims with reasons and exact evidence references.",
                    "critic_score": "object with novelty, experiment_specificity, falsifiability, method_transfer, evidence_grounding, and personal_research_fit.",
                    "next_exploration_tasks": "list of at least 3 executable follow-up tasks.",
                    "next_questions": "bounded investigation questions for unresolved disagreements.",
                },
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
            ),
        ]
    )


def build_expert_lens_rag_workflow(
    *,
    signal_context: dict[str, Any],
    profiles: list[dict[str, Any]],
    expert_documents: list[dict[str, Any]],
    context_envelope: ContextEnvelope | None = None,
    min_lenses: int = 3,
    max_lenses: int = 6,
) -> dict[str, Any]:
    source_pack = {
        "title": signal_context.get("title"),
        "source_url": signal_context.get("source_url"),
        "evidence_summary": signal_context.get("summary") or signal_context.get("evidence_summary"),
        "topics": signal_context.get("topics", []),
    }
    expert_chunks = _normalize_expert_chunks(expert_documents)
    operator_selection: dict[str, Any]
    operator_tasks: list[OperatorTask] = []
    lens_packets: list[dict[str, Any]] = []
    formal_debate_allowed = False
    neutral_task = build_neutral_baseline_task(source_pack)
    if context_envelope is not None:
        as_of = signal_context.get("as_of") or date.today().isoformat()
        research_operators = build_research_operators(
            profiles=profiles,
            expert_chunks=expert_chunks,
            as_of=str(as_of),
        )
        selection = select_research_operators(
            dossier_id=context_envelope.dossier_id,
            signal_context=signal_context,
            research_operators=research_operators,
            context=context_envelope,
            min_operators=min_lenses,
            max_operators=max_lenses,
        )
        typed_tasks = build_operator_tasks(
            selection=selection,
            research_operators=research_operators,
            context=context_envelope,
            signal_context=signal_context,
        )
        operator_tasks = list(typed_tasks)
        neutral_task = build_operator_prompt(
            task=typed_tasks[0],
            research_operator=None,
            expert_chunks=expert_chunks,
            signal_context=signal_context,
        )
        profile_by_id = {str(profile.get("id")): profile for profile in profiles}
        operator_by_id = {item.operator_id: item for item in research_operators}
        task_by_id = {item.operator_id: item for item in typed_tasks if not item.neutral_baseline}
        if selection.status == "ready":
            for operator_id in selection.selected_operator_ids:
                research_operator = operator_by_id[operator_id]
                profile = profile_by_id[research_operator.profile_id]
                lens_packets.append(
                    _lens_packet(
                        lens_profile=profile,
                        signal_context=signal_context,
                        source_pack=source_pack,
                        expert_chunks=expert_chunks,
                        operator_task=task_by_id[operator_id],
                        research_operator=research_operator,
                    )
                )
            formal_debate_allowed = True
        operator_selection = selection.to_dict()
    else:
        candidates: list[tuple[float, dict[str, Any], list[dict[str, Any]]]] = []
        exclusions: list[dict[str, str]] = []
        for profile in profiles:
            try:
                build_cognitive_operator_contract(profile)
            except ValueError as exc:
                exclusions.append(
                    {
                        "profile_id": str(profile.get("id") or ""),
                        "reason": "missing_operator_contract",
                        "detail": str(exc),
                    }
                )
                continue
            chunks = retrieve_expert_corpus_chunks(profile, signal_context, expert_chunks)
            if not chunks:
                exclusions.append(
                    {
                        "profile_id": str(profile.get("id") or ""),
                        "reason": "no_relevant_corpus_chunk",
                        "detail": "No eligible chunk overlaps the dossier.",
                    }
                )
                continue
            candidates.append((float(chunks[0]["retrieval_score"]), profile, chunks))
        candidates.sort(key=lambda item: (-item[0], str(item[1].get("id") or "")))
        operator_selection = {
            "status": "blocked_missing_governed_context",
            "neutral_baseline_required": True,
            "selected_operator_ids": [],
            "eligible_discovery_operator_ids": [
                build_cognitive_operator_contract(profile)["operator_id"]
                for _score, profile, _chunks in candidates[:max_lenses]
            ],
            "coverage_gap": {
                "required_count": min_lenses,
                "available_count": len(candidates[:max_lenses]),
                "reason": "Formal selection and debate require a Task 9 governed context receipt.",
            },
            "exclusions": exclusions,
        }
    return {
        "workflow_id": "expert_lens_rag_debate",
        "schema_version": 2,
        "signal_context": signal_context,
        "operator_selection": operator_selection,
        "operator_tasks": [task.to_dict() for task in operator_tasks],
        "discovery_operator_candidates": [
            {
                "operator_id": build_cognitive_operator_contract(profile)["operator_id"],
                "profile_id": profile.get("id"),
                "retrieval_score": score,
                "chunk_ids": [chunk.get("chunk_id") for chunk in chunks],
            }
            for score, profile, chunks in candidates[:max_lenses]
        ]
        if context_envelope is None
        else [],
        "contributions": [],
        "neutral_baseline": {
            "agent_id": "neutral_frontier_researcher_baseline",
            "task": neutral_task,
            "required_output_fields": [
                "answer_markdown",
                "key_claims",
                "research_hypotheses",
                "experiment_ideas",
                "missing_evidence",
                "source_urls",
                "uncertainty",
            ],
        },
        "lens_packets": lens_packets,
        "critic_contract": {
            "agent_id": "expert_lens_cross_debate_critic",
            "must_compare_against_neutral_baseline": True,
            "must_reject_hat_swapping": True,
            "formal_debate_allowed": formal_debate_allowed,
            "minimum_evidence_backed_distinct_operators": 3,
            "blocked_or_fallback_cannot_validate": True,
            "must_score": [
                "novelty",
                "experiment_specificity",
                "falsifiability",
                "method_transfer",
                "evidence_grounding",
                "personal_research_fit",
            ],
        },
        "artifact_contract": {
            "must_include": [
                "research_problem_reframe",
                "novelty_gap_map",
                "invention_hypotheses",
                "experiment_blueprints",
                "implementation_path",
                "next_exploration_tasks",
                "lens_trace",
                "operator_selection",
                "contributions",
            ]
        },
    }


def evaluate_lens_distinctiveness(lens_outputs: list[dict[str, Any]]) -> dict[str, Any]:
    texts = [str(output.get("answer_markdown") or "") for output in lens_outputs]
    token_sets = [_tokenize(text) for text in texts if text.strip()]
    if len(token_sets) < 2:
        return {"status": "insufficient_outputs", "mean_pairwise_jaccard": 1.0}
    scores: list[float] = []
    for left_index in range(len(token_sets)):
        for right_index in range(left_index + 1, len(token_sets)):
            scores.append(_jaccard(token_sets[left_index], token_sets[right_index]))
    mean_score = sum(scores) / len(scores) if scores else 1.0
    max_score = max(scores) if scores else 1.0
    status = "fail_hat_swapping" if mean_score >= 0.72 or max_score >= 0.88 else "pass"
    return {
        "status": status,
        "mean_pairwise_jaccard": round(mean_score, 4) if math.isfinite(mean_score) else 1.0,
        "max_pairwise_jaccard": round(max_score, 4) if math.isfinite(max_score) else 1.0,
    }
