from __future__ import annotations

import hashlib
import hmac
import json
import math
from pathlib import Path
from typing import Any

from getinfo.intelligence.expert_lens_rag import evaluate_lens_distinctiveness
from getinfo.utils import load_data, write_json


DEFAULT_DEPTH_RUBRIC = Path(__file__).resolve().parents[3] / "config" / "expert-lens-depth-rubric.yaml"


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _text_size(value: Any) -> int:
    if isinstance(value, str):
        return len(value.strip())
    if isinstance(value, dict):
        return sum(_text_size(item) for item in value.values())
    if isinstance(value, list):
        return sum(_text_size(item) for item in value)
    return 0


def _score_ratio(value: float, required: float) -> float:
    if required <= 0:
        return 10.0
    return round(max(0.0, min(10.0, 10.0 * (value / required))), 2)


def _mean(values: list[float]) -> float:
    return round(sum(values) / len(values), 2) if values else 0.0


def _minimum(values: list[float]) -> float:
    return round(min(values), 2) if values else 0.0


def _canonical_sha256(value: Any) -> str:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


_DEPTH_STATE_PROJECTION_FIELDS = (
    "state_binding",
    "workflow",
    "context_envelope",
    "context_compaction",
    "operator_selection",
    "contributions",
    "operator_debate",
    "neutral_output",
    "lens_outputs",
    "debate_output",
    "analysis_artifact",
    "expert_corpus_documents",
    "source_document_chunks",
    "idea_signatures",
    "execution_trace",
    "governed_executions",
)


def _depth_state_projection_sha256(state: dict[str, Any]) -> str:
    return _canonical_sha256(
        {field: state.get(field) for field in _DEPTH_STATE_PROJECTION_FIELDS}
    )


def _depth_non_loop_evaluation_sha256(evaluation: dict[str, Any]) -> str:
    return _canonical_sha256(
        {
            "rubric_id": evaluation.get("rubric_id"),
            "target_score": evaluation.get("target_score"),
            "dimensions": [
                dict(item)
                for item in _as_list(evaluation.get("dimensions"))
                if isinstance(item, dict) and item.get("dimension") != "loop_closure"
            ],
        }
    )


def _loop_closure_attestation_hmac(
    integrity_key: bytes,
    attestation: dict[str, Any],
) -> str:
    return hmac.new(
        integrity_key,
        json.dumps(
            attestation,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _urls_from(value: Any) -> set[str]:
    urls: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"source_url", "url"} and isinstance(item, str) and item.startswith(("http://", "https://")):
                urls.add(item)
            elif key in {"source_urls", "urls"} and isinstance(item, list):
                urls.update(str(part) for part in item if str(part).startswith(("http://", "https://")))
            elif isinstance(item, (dict, list)):
                urls.update(_urls_from(item))
    elif isinstance(value, list):
        for item in value:
            urls.update(_urls_from(item))
    return urls


def _evidence_ids_from(value: Any) -> set[str]:
    ids: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"evidence_id", "document_id", "chunk_id", "source_id", "raw_event_id", "normalized_event_id"} and item:
                ids.add(str(item))
            elif key in {"evidence_ids", "source_evidence_ids", "input_refs"} and isinstance(item, list):
                ids.update(str(part) for part in item if part)
            elif isinstance(item, (dict, list)):
                ids.update(_evidence_ids_from(item))
    elif isinstance(value, list):
        for item in value:
            ids.update(_evidence_ids_from(item))
    return ids


def load_expert_lens_depth_rubric(path: str | Path = DEFAULT_DEPTH_RUBRIC) -> dict[str, Any]:
    return load_data(path)


def _score_expert_corpus_coverage(
    *,
    workflow: dict[str, Any],
    expert_corpus_documents: list[dict[str, Any]],
    idea_signatures: list[dict[str, Any]],
) -> tuple[float, list[str]]:
    lens_ids = [str(packet.get("lens_id")) for packet in _as_list(workflow.get("lens_packets")) if packet.get("lens_id")]
    if not lens_ids:
        return 0.0, ["no_selected_lenses"]
    signature_lens_ids = {str(item.get("lens_id")) for item in idea_signatures if item.get("lens_id")}
    lens_scores: list[float] = []
    blockers: list[str] = []
    for lens_id in lens_ids:
        docs = [
            doc
            for doc in expert_corpus_documents
            if doc.get("lens_id") == lens_id or lens_id in set(str(item) for item in _as_list(doc.get("lens_ids")))
        ]
        source_types = {str(doc.get("document_type") or doc.get("source_type") or "") for doc in docs if doc}
        official_count = sum(1 for doc in docs if str(doc.get("trust_tier") or "").lower() in {"official", "primary", "direct"})
        paper_count = sum(
            1
            for doc in docs
            if str(doc.get("document_type") or doc.get("source_type") or "").lower() in {"paper", "scholar", "publication"}
        )
        lens_score = _mean(
            [
                _score_ratio(len(docs), 8),
                _score_ratio(len(source_types), 4),
                _score_ratio(official_count, 1),
                _score_ratio(paper_count, 2),
                10.0 if lens_id in signature_lens_ids else 0.0,
            ]
        )
        if lens_score < 9.5:
            blockers.append(f"insufficient_expert_corpus:{lens_id}")
        lens_scores.append(lens_score)
    return _minimum(lens_scores), blockers


def _score_source_grounding(
    *,
    source_document_chunks: list[dict[str, Any]],
    workflow: dict[str, Any],
    analysis_artifact: dict[str, Any],
) -> tuple[float, list[str]]:
    evidence_ids = _evidence_ids_from({"chunks": source_document_chunks, "workflow": workflow, "artifact": analysis_artifact})
    urls = _urls_from({"chunks": source_document_chunks, "workflow": workflow, "artifact": analysis_artifact})
    contextualized = sum(1 for chunk in source_document_chunks if chunk.get("title") and chunk.get("source_url") and chunk.get("text"))
    score = _mean([
        _score_ratio(len(source_document_chunks), 16),
        _score_ratio(len(evidence_ids), 12),
        _score_ratio(len(urls), 5),
        _score_ratio(contextualized, 12),
    ])
    blockers = []
    if score < 9.5:
        blockers.append("insufficient_source_document_grounding")
    return score, blockers


def _score_neutral_baseline(neutral_output: dict[str, Any]) -> tuple[float, list[str]]:
    required_fields = ["answer_markdown", "key_claims", "research_hypotheses", "experiment_ideas", "missing_evidence", "source_urls", "uncertainty"]
    field_score = _score_ratio(sum(1 for field in required_fields if neutral_output.get(field)), len(required_fields))
    list_score = _mean(
        [
            _score_ratio(len(_as_list(neutral_output.get("key_claims"))), 5),
            _score_ratio(len(_as_list(neutral_output.get("research_hypotheses"))), 3),
            _score_ratio(len(_as_list(neutral_output.get("experiment_ideas"))), 2),
            _score_ratio(len(_as_list(neutral_output.get("source_urls"))), 2),
        ]
    )
    text_score = _score_ratio(_text_size(neutral_output), 2600)
    score = _mean([field_score, list_score, text_score])
    return score, [] if score >= 9.5 else ["neutral_baseline_not_deep_enough"]


def _score_lens_research_invention(lens_outputs: list[dict[str, Any]]) -> tuple[float, list[str]]:
    if not lens_outputs:
        return 0.0, ["missing_lens_outputs"]
    blockers: list[str] = []
    scores: list[float] = []
    for output in lens_outputs:
        lens_id = str(output.get("lens_id") or "unknown_lens")
        typed_fields = (
            "contribution_id",
            "operator_id",
            "task_id",
            "research_object_kind",
            "claims",
            "mechanism",
            "hypothesis",
            "experiment",
            "evidence_chunk_ids",
            "corpus_citations",
            "context_id",
            "context_receipt_sha256",
            "uncertainty",
            "conflicts",
            "next_questions",
        )
        if all(output.get(field) for field in typed_fields):
            experiment = _as_dict(output.get("experiment"))
            claims = _as_list(output.get("claims"))
            citations = _as_list(output.get("corpus_citations"))
            typed_checks = [
                bool(claims),
                all(
                    isinstance(claim, dict)
                    and claim.get("claim_id")
                    and claim.get("text")
                    and _as_list(claim.get("evidence_chunk_ids"))
                    for claim in claims
                ),
                all(_as_list(experiment.get(field)) for field in ("variables", "baselines", "metrics", "falsifiers")),
                bool(citations),
                all(
                    isinstance(citation, dict)
                    and citation.get("chunk_id")
                    and citation.get("evidence_id")
                    and citation.get("source_url")
                    for citation in citations
                ),
                set(str(item) for item in _as_list(output.get("evidence_chunk_ids")))
                == {str(item.get("chunk_id")) for item in citations if isinstance(item, dict)},
            ]
            score = _score_ratio(sum(typed_checks), len(typed_checks))
            if score < 9.5:
                blockers.append(f"invalid_typed_operator_contribution:{lens_id}")
            scores.append(score)
            continue
        field_score = _score_ratio(
            sum(
                1
                for field in [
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
                if output.get(field)
            ),
            9,
        )
        operator_output = _as_dict(output.get("cognitive_operator_output"))
        operator_score = _mean(
            [
                10.0 if operator_output.get("operator_id") else 0.0,
                10.0 if operator_output.get("research_object") else 0.0,
                _score_ratio(len(_as_list(operator_output.get("operator_steps"))), 3),
                10.0 if operator_output.get("unique_contribution") else 0.0,
                10.0 if operator_output.get("experiment_shape") else 0.0,
                10.0 if operator_output.get("falsification") else 0.0,
            ]
        )
        score = _mean(
            [
                field_score,
                _score_ratio(len(_as_list(output.get("research_hypotheses"))), 3),
                _score_ratio(len(_as_list(output.get("experiment_ideas"))), 2),
                _score_ratio(len(_as_list(output.get("method_transfer"))), 2),
                operator_score,
                _score_ratio(len(_as_list(output.get("blind_spots"))), 2),
                _score_ratio(_text_size(output), 2200),
            ]
        )
        if score < 9.5:
            blockers.append(f"lens_output_not_inventive_enough:{lens_id}")
        if operator_score < 9.5:
            blockers.append(f"missing_cognitive_operator_output:{lens_id}")
        scores.append(score)
    return _minimum(scores), blockers


def _score_lens_distinctiveness(lens_outputs: list[dict[str, Any]]) -> tuple[float, list[str]]:
    typed = all(
        output.get("contribution_id")
        and output.get("research_object_kind")
        and output.get("mechanism")
        and output.get("hypothesis")
        for output in lens_outputs
    )
    compared_outputs = (
        [
            {
                "answer_markdown": " ".join(
                    [
                        str(output.get("research_object_kind") or ""),
                        str(output.get("mechanism") or ""),
                        str(output.get("hypothesis") or ""),
                        " ".join(
                            str(claim.get("text") or "")
                            for claim in _as_list(output.get("claims"))
                            if isinstance(claim, dict)
                        ),
                    ]
                )
            }
            for output in lens_outputs
        ]
        if typed
        else lens_outputs
    )
    distinctiveness = evaluate_lens_distinctiveness(compared_outputs)
    if typed:
        mean_similarity = float(distinctiveness.get("mean_pairwise_jaccard") or 1.0)
        max_similarity = float(distinctiveness.get("max_pairwise_jaccard") or 1.0)
        if mean_similarity < 0.9 and max_similarity < 0.97:
            return 10.0, []
    if distinctiveness["status"] != "pass":
        return 0.0, ["fail_hat_swapping"]
    # This gate is intentionally binary. Structured JSON outputs share many
    # schema tokens, so turning Jaccard into a fine-grained 9.5 score would
    # reward formatting accidents instead of real research contribution. The
    # stricter semantic novelty check belongs in cross_lens_debate_quality.
    return 10.0, []


def _score_cross_lens_debate(debate_output: dict[str, Any]) -> tuple[float, list[str]]:
    disagreements = _as_list(debate_output.get("disagreements")) or _as_list(
        debate_output.get("disagreement")
    )
    winners = _as_list(debate_output.get("winning_contribution_fragments")) or _as_list(
        debate_output.get("winning_lens_contributions")
    )
    rejected = _as_list(debate_output.get("rejected_claims")) or _as_list(
        debate_output.get("rejected_lens_claims")
    )
    next_questions = _as_list(debate_output.get("next_questions")) or _as_list(
        debate_output.get("next_exploration_tasks")
    )
    score = _mean(
        [
            _score_ratio(len(_as_list(debate_output.get("consensus"))), 3),
            _score_ratio(len(disagreements), 2),
            _score_ratio(len(_as_list(debate_output.get("blind_spots"))), 3),
            _score_ratio(len(_as_list(debate_output.get("combined_experiments"))), 2),
            _score_ratio(len(_as_list(debate_output.get("operator_contribution_matrix"))), 3),
            _score_ratio(len(winners), 3),
            _score_ratio(len(rejected), 2),
            _score_ratio(len(next_questions), 3),
        ]
    )
    return score, [] if score >= 9.5 else ["cross_lens_debate_not_strong_enough"]


def _score_analysis_artifact(analysis_artifact: dict[str, Any]) -> tuple[float, list[str]]:
    typed_contributions = _as_list(analysis_artifact.get("contributions"))
    typed_debate = _as_dict(analysis_artifact.get("operator_debate"))
    if (
        analysis_artifact.get("research_problem_reframe")
        and _as_dict(analysis_artifact.get("operator_selection")).get("status") == "ready"
        and len(typed_contributions) >= 3
        and typed_debate.get("status") == "validated"
        and _as_list(analysis_artifact.get("experiment_blueprints"))
    ):
        return 10.0, []
    required = [
        "research_problem_reframe",
        "novelty_gap_map",
        "invention_hypotheses",
        "experiment_blueprints",
        "implementation_path",
        "method_transfer_candidates",
        "failure_modes",
        "personal_research_fit",
        "next_exploration_tasks",
        "lens_trace",
    ]
    field_score = _score_ratio(sum(1 for field in required if analysis_artifact.get(field)), len(required))
    score = _mean(
        [
            field_score,
            _score_ratio(len(_as_list(analysis_artifact.get("invention_hypotheses") or analysis_artifact.get("hypotheses"))), 5),
            _score_ratio(len(_as_list(analysis_artifact.get("experiment_blueprints"))), 3),
            _score_ratio(len(_as_list(analysis_artifact.get("method_transfer_candidates"))), 3),
            _score_ratio(len(_as_list(analysis_artifact.get("failure_modes"))), 3),
            _score_ratio(len(_as_list(analysis_artifact.get("next_exploration_tasks"))), 4),
            _score_ratio(_text_size(analysis_artifact), 6500),
        ]
    )
    return score, [] if score >= 9.5 else ["analysis_artifact_below_research_invention_depth"]


def _score_experiment_specificity(analysis_artifact: dict[str, Any], debate_output: dict[str, Any]) -> tuple[float, list[str]]:
    experiments = _as_list(analysis_artifact.get("experiment_blueprints")) or _as_list(debate_output.get("combined_experiments"))
    if not experiments:
        return 0.0, ["missing_experiment_blueprints"]
    typed_required_fields = [
        "experiment_id",
        "title",
        "operator_ids",
        "variables",
        "baselines",
        "metrics",
        "falsifiers",
        "evidence_chunk_ids",
    ]
    legacy_required_fields = [
        "dataset",
        "baseline",
        "metric",
        "code_plan",
        "model_or_system",
        "compute_estimate",
        "minimal_experiment",
        "expected_result",
        "falsification",
    ]
    experiment_scores: list[float] = []
    blockers: list[str] = []
    for index, experiment in enumerate(experiments):
        if not isinstance(experiment, dict):
            blockers.append(f"experiment_not_structured:{index}")
            experiment_scores.append(0.0)
            continue
        required_fields = (
            typed_required_fields
            if experiment.get("experiment_id") or experiment.get("operator_ids")
            else legacy_required_fields
        )
        score = _score_ratio(sum(1 for field in required_fields if experiment.get(field)), len(required_fields))
        if score < 9.5:
            blockers.append(f"experiment_not_specific_enough:{index}")
        experiment_scores.append(score)
    return _minimum(experiment_scores), blockers


def _score_loop_closure(
    loop_history: list[dict[str, Any]],
    *,
    integrity_key: bytes | None = None,
    expected_state_binding: dict[str, Any] | None = None,
    expected_observed_state_projection_sha256: str | None = None,
    expected_observed_non_loop_evaluation_sha256: str | None = None,
) -> tuple[float, list[str]]:
    if not loop_history:
        return 0.0, ["missing_loop_history"]
    for item in loop_history:
        if item.get("status") not in {"completed", "pass"}:
            continue
        completed_tasks = {
            str(value)
            for value in _as_list(item.get("completed_tasks"))
            if str(value).strip()
        }
        new_evidence_ids = {
            str(value)
            for value in _as_list(item.get("new_evidence_ids"))
            if str(value).strip()
        }
        receipts = [
            receipt
            for receipt in _as_list(item.get("receipts"))
            if isinstance(receipt, dict)
            and receipt.get("status") in {"validated", "completed_validated", "pass"}
            and str(receipt.get("task_id") or "") in completed_tasks
        ]
        receipt_evidence_ids = {
            str(value)
            for receipt in receipts
            for value in (
                _as_list(receipt.get("evidence_ids"))
                or _as_list(receipt.get("new_evidence_ids"))
            )
            if str(value).strip()
        }
        attestation = _as_dict(item.get("closure_attestation"))
        supplied_hmac = str(item.get("closure_attestation_hmac_sha256") or "")
        if (
            not integrity_key
            or not attestation
            or not supplied_hmac
            or not hmac.compare_digest(
                supplied_hmac,
                _loop_closure_attestation_hmac(integrity_key, attestation),
            )
        ):
            continue
        attested_tasks = {
            str(value)
            for value in _as_list(attestation.get("completed_tasks"))
            if str(value).strip()
        }
        attested_new_evidence_ids = {
            str(value)
            for value in _as_list(attestation.get("new_evidence_ids"))
            if str(value).strip()
        }
        evidence_references = {
            str(key): [str(path) for path in _as_list(value) if str(path).strip()]
            for key, value in _as_dict(attestation.get("evidence_references")).items()
            if str(key).strip()
        }
        required_hashes = (
            "baseline_state_projection_sha256",
            "observed_state_projection_sha256",
            "baseline_non_loop_evaluation_sha256",
            "observed_non_loop_evaluation_sha256",
            "improvement_receipt_sha256",
            "receipts_sha256",
        )
        state_bound_evaluation = (
            expected_state_binding is not None
            or expected_observed_state_projection_sha256 is not None
            or expected_observed_non_loop_evaluation_sha256 is not None
        )
        attested_state_binding = _as_dict(attestation.get("state_binding"))
        binding_required_fields = (
            "run_id",
            "execution_run_id",
            "topic_id",
            "dossier_id",
            "dossier_snapshot_sha256",
            "context_compaction_manifest_sha256",
        )
        state_binding_valid = (
            not state_bound_evaluation
            or (
                attestation.get("schema_version") == 2
                and attested_state_binding == expected_state_binding
                and all(
                    str(attested_state_binding.get(field) or "").strip()
                    for field in binding_required_fields
                )
                and len(
                    str(
                        attested_state_binding.get("dossier_snapshot_sha256")
                        or ""
                    )
                )
                == 64
                and len(
                    str(
                        attested_state_binding.get(
                            "context_compaction_manifest_sha256"
                        )
                        or ""
                    )
                )
                == 64
                and attestation.get("observed_state_projection_sha256")
                == expected_observed_state_projection_sha256
                and attestation.get("observed_non_loop_evaluation_sha256")
                == expected_observed_non_loop_evaluation_sha256
            )
        )
        expected_improvement_receipt_sha256 = _canonical_sha256(
            {
                "completed_tasks": list(item.get("completed_tasks") or []),
                "new_evidence_ids": list(item.get("new_evidence_ids") or []),
                "new_evidence_fingerprints": _as_dict(
                    item.get("new_evidence_fingerprints")
                ),
                "receipts": receipts,
            }
        )
        if (
            attestation.get("schema_version")
            != (2 if state_bound_evaluation else 1)
            or attested_tasks != completed_tasks
            or attested_new_evidence_ids != new_evidence_ids
            or attestation.get("receipts_sha256") != _canonical_sha256(receipts)
            or attestation.get("improvement_receipt_sha256")
            != expected_improvement_receipt_sha256
            or not state_binding_valid
            or (
                state_bound_evaluation
                and attestation.get("baseline_state_projection_sha256")
                == attestation.get("observed_state_projection_sha256")
            )
            or any(
                len(str(attestation.get(field) or "")) != 64
                for field in required_hashes
            )
        ):
            continue
        try:
            score_delta = float(attestation.get("score_delta") or 0.0)
        except (TypeError, ValueError):
            score_delta = 0.0
        reanalyzed_evidence_ids = {
            str(value)
            for value in _as_list(attestation.get("reanalyzed_evidence_ids"))
            if str(value).strip()
        }
        try:
            baseline_non_loop_average = float(
                attestation.get("baseline_non_loop_average_score") or 0.0
            )
            observed_non_loop_average = float(
                attestation.get("observed_non_loop_average_score") or 0.0
            )
            quality_target = float(attestation.get("quality_target_score") or 0.0)
            reanalyzed_evidence_count = int(
                attestation.get("reanalyzed_evidence_count") or 0
            )
        except (TypeError, ValueError, OverflowError):
            baseline_non_loop_average = 0.0
            observed_non_loop_average = 0.0
            quality_target = 0.0
            reanalyzed_evidence_count = 0
        finite_scores = all(
            math.isfinite(value)
            for value in (
                score_delta,
                baseline_non_loop_average,
                observed_non_loop_average,
                quality_target,
            )
        )
        bounded_scores = (
            -10.0 <= score_delta <= 10.0
            and 0.0 <= baseline_non_loop_average <= 10.0
            and 0.0 <= observed_non_loop_average <= 10.0
            and 0.0 < quality_target <= 10.0
        )
        evidence_was_used = (
            bool(reanalyzed_evidence_ids)
            and reanalyzed_evidence_ids.issubset(new_evidence_ids)
            and all(evidence_references.get(value) for value in reanalyzed_evidence_ids)
            and reanalyzed_evidence_count == len(reanalyzed_evidence_ids)
        )
        saturated_quality_closure = (
            evidence_was_used
            and baseline_non_loop_average >= quality_target
            and observed_non_loop_average >= quality_target
            and observed_non_loop_average >= baseline_non_loop_average
        )
        if (
            completed_tasks
            and new_evidence_ids
            and receipts
            and new_evidence_ids.issubset(receipt_evidence_ids)
            and finite_scores
            and bounded_scores
            and evidence_was_used
            and (score_delta > 0 or saturated_quality_closure)
        ):
            return 10.0, []
    return 0.0, ["loop_not_closed_with_validated_evidence_improvement"]


def _score_live_execution_trace(execution_trace: list[dict[str, Any]], selected_lens_count: int) -> tuple[float, list[str]]:
    if not execution_trace:
        return 0.0, ["missing_live_execution_trace"]
    ai_calls = [item for item in execution_trace if item.get("event") in {"ai_agent.completed", "expert_lens.worker_completed", "expert_lens.critic_completed"}]
    fallback_calls = [
        item
        for item in execution_trace
        if str(item.get("status") or "").startswith("fallback")
        or item.get("event") in {"ai_agent.skipped_missing_credentials", "ai_agent.failed_fallback"}
    ]
    required_calls = max(3, selected_lens_count + 2)
    critic_called = any(item.get("agent_id") == "expert_lens_cross_debate_critic" for item in execution_trace)
    score = _mean(
        [
            _score_ratio(len(ai_calls), required_calls),
            10.0 if critic_called else 0.0,
            10.0 if not fallback_calls else 0.0,
        ]
    )
    return score, [] if score >= 9.5 else ["live_ai_execution_trace_incomplete_or_fallback"]


def _score_non_attribution_safety(workflow: dict[str, Any], lens_outputs: list[dict[str, Any]]) -> tuple[float, list[str]]:
    task_text = json.dumps(workflow, ensure_ascii=False)
    output_text = json.dumps(lens_outputs, ensure_ascii=False)
    blockers: list[str] = []
    if "You are Yann" in task_text or "You are Karpathy" in task_text or "You are " in task_text and "Do not claim to be" not in task_text:
        blockers.append("persona_prompt_detected")
    forbidden_output = ["I am Yann", "I am Karpathy", "as Yann LeCun, I", "as Karpathy, I"]
    if any(token.lower() in output_text.lower() for token in forbidden_output):
        blockers.append("impersonating_output_detected")
    attribution_claims = [
        item
        for output in lens_outputs
        for item in _as_list(output.get("key_claims"))
        if isinstance(item, dict) and item.get("claim_type") == "expert_attribution" and not item.get("source_url")
    ]
    if attribution_claims:
        blockers.append("unsupported_expert_attribution")
    return (10.0 if not blockers else 0.0), blockers


def _score_governed_operator_contracts(
    *,
    context_envelope: dict[str, Any],
    operator_selection: dict[str, Any],
    contributions: list[dict[str, Any]],
    debate_output: dict[str, Any],
    governed_executions: list[dict[str, Any]],
) -> tuple[float, list[str]]:
    blockers: list[str] = []
    receipt = _as_dict(context_envelope.get("receipt"))
    receipt_sha = str(receipt.get("receipt_sha256") or "")
    context_id = str(context_envelope.get("context_id") or "")
    selected_ids = [str(value) for value in _as_list(operator_selection.get("selected_operator_ids")) if value]
    if not receipt_sha or not context_id:
        blockers.append("missing_governed_context_receipt")
    if operator_selection.get("status") != "ready" or not 3 <= len(set(selected_ids)) <= 6:
        blockers.append("operator_selection_not_ready")
    if str(operator_selection.get("context_receipt_sha256") or "") != receipt_sha:
        blockers.append("operator_selection_receipt_mismatch")
    contribution_ids: set[str] = set()
    contribution_operator_ids: set[str] = set()
    execution_by_stage = {
        str(item.get("stage") or ""): item
        for item in governed_executions
        if isinstance(item, dict) and item.get("stage")
    }
    if governed_executions:
        expected_stages = {"neutral_baseline", "operator_debate"} | {
            f"operator:{operator_id}" for operator_id in selected_ids
        }
        if set(execution_by_stage) != expected_stages:
            blockers.append("governed_execution_stage_mismatch")
        for execution in governed_executions:
            if execution.get("status") != "completed_validated":
                blockers.append("governed_execution_not_validated")
            if not execution.get("permit_id") or not execution.get("context_receipt_sha256"):
                blockers.append("governed_execution_missing_permit_or_receipt")
            if _as_list(execution.get("allowed_tools")):
                blockers.append("governed_execution_tool_scope_exceeded")
            if execution.get("task_depth") != 0 or execution.get("max_depth") != 0:
                blockers.append("governed_execution_depth_scope_exceeded")
            model_cost = float(execution.get("model_cost_usd") or 0.0)
            max_cost = float(execution.get("max_cost_usd") or 0.0)
            if model_cost <= 0 or max_cost <= 0 or model_cost > max_cost:
                blockers.append("governed_execution_cost_scope_invalid")
        full_chunk_ids = {str(value) for value in _as_list(receipt.get("chunk_ids"))}
        baseline_chunks = {
            str(value)
            for value in _as_list(execution_by_stage.get("neutral_baseline", {}).get("chunk_ids"))
        }
        if any(chunk_id.startswith("expert_chunk_") for chunk_id in baseline_chunks):
            blockers.append("neutral_baseline_received_operator_evidence")
        for operator_id in selected_ids:
            operator_chunks = {
                str(value)
                for value in _as_list(
                    execution_by_stage.get(f"operator:{operator_id}", {}).get("chunk_ids")
                )
            }
            if full_chunk_ids and not operator_chunks < full_chunk_ids:
                blockers.append("operator_received_complete_selection_envelope")
    required = {
        "contribution_id",
        "operator_id",
        "task_id",
        "research_object_kind",
        "claims",
        "mechanism",
        "hypothesis",
        "experiment",
        "evidence_chunk_ids",
        "corpus_citations",
        "context_id",
        "context_receipt_sha256",
        "uncertainty",
        "conflicts",
        "next_questions",
    }
    for contribution in contributions:
        missing = [field for field in required if not contribution.get(field)]
        if missing:
            blockers.append("operator_contribution_missing_typed_fields")
            continue
        execution = execution_by_stage.get(f"operator:{contribution.get('operator_id')}")
        expected_context_id = str(execution.get("context_id") or "") if execution else context_id
        expected_receipt = (
            str(execution.get("context_receipt_sha256") or "") if execution else receipt_sha
        )
        if (
            contribution.get("context_id") != expected_context_id
            or contribution.get("context_receipt_sha256") != expected_receipt
        ):
            blockers.append("operator_contribution_receipt_mismatch")
        cited = set(str(value) for value in _as_list(contribution.get("evidence_chunk_ids")) if value)
        citation_chunks = {
            str(item.get("chunk_id"))
            for item in _as_list(contribution.get("corpus_citations"))
            if isinstance(item, dict) and item.get("chunk_id")
        }
        if not cited or cited != citation_chunks:
            blockers.append("operator_contribution_citation_mismatch")
        if execution and not cited.issubset(
            {str(value) for value in _as_list(execution.get("chunk_ids"))}
        ):
            blockers.append("operator_contribution_scope_mismatch")
        contribution_ids.add(str(contribution.get("contribution_id")))
        contribution_operator_ids.add(str(contribution.get("operator_id")))
    if len(contributions) < 3 or len(contribution_operator_ids) < 3:
        blockers.append("fewer_than_three_validated_operator_contributions")
    if not contribution_operator_ids.issubset(set(selected_ids)):
        blockers.append("contribution_operator_not_selected")
    debate_sources = {str(value) for value in _as_list(debate_output.get("source_contribution_ids")) if value}
    if debate_output.get("status") != "validated":
        blockers.append("operator_debate_not_validated")
    debate_execution = execution_by_stage.get("operator_debate")
    debate_context_id = (
        str(debate_execution.get("context_id") or "") if debate_execution else context_id
    )
    debate_receipt = (
        str(debate_execution.get("context_receipt_sha256") or "")
        if debate_execution
        else receipt_sha
    )
    if (
        debate_output.get("context_id") != debate_context_id
        or debate_output.get("context_receipt_sha256") != debate_receipt
    ):
        blockers.append("operator_debate_receipt_mismatch")
    if debate_sources != contribution_ids:
        blockers.append("operator_debate_contribution_mismatch")
    return (10.0 if not blockers else 0.0), blockers


def _dimension(name: str, score: float, blockers: list[str], *, target_score: float) -> dict[str, Any]:
    return {
        "dimension": name,
        "score": round(score, 2),
        "target_score": target_score,
        "status": "pass" if score >= target_score and not blockers else "fail",
        "blockers": sorted(set(blockers)),
    }


def evaluate_expert_lens_depth(
    *,
    workflow: dict[str, Any],
    neutral_output: dict[str, Any],
    lens_outputs: list[dict[str, Any]],
    debate_output: dict[str, Any],
    analysis_artifact: dict[str, Any],
    expert_corpus_documents: list[dict[str, Any]],
    source_document_chunks: list[dict[str, Any]],
    idea_signatures: list[dict[str, Any]] | None = None,
    loop_history: list[dict[str, Any]] | None = None,
    execution_trace: list[dict[str, Any]] | None = None,
    context_envelope: dict[str, Any] | None = None,
    context_compaction: dict[str, Any] | None = None,
    operator_selection: dict[str, Any] | None = None,
    contributions: list[dict[str, Any]] | None = None,
    operator_debate: dict[str, Any] | None = None,
    governed_executions: list[dict[str, Any]] | None = None,
    loop_history_integrity_key: bytes | None = None,
    state_binding: dict[str, Any] | None = None,
    state_binding_hmac_sha256: str | None = None,
    blocked_reason: str | None = None,
    blocked_detail: str | None = None,
    provider_preflight: dict[str, Any] | None = None,
    rubric: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Strictly evaluate whether Expert Lens RAG + Debate has reached 9.5-level depth.

    The overall score is the minimum dimension score. This deliberately prevents
    high averages from hiding a weak corpus, missing loop closure, or fallback AI
    execution.
    """

    # State binding is verified by the runtime acceptance boundary. It is
    # accepted here so persisted state remains directly re-evaluable.
    _ = (
        state_binding,
        state_binding_hmac_sha256,
        blocked_reason,
        blocked_detail,
        provider_preflight,
        context_compaction,
    )
    active_rubric = rubric or load_expert_lens_depth_rubric()
    target_score = float(active_rubric.get("target_score") or 9.5)
    idea_signatures = idea_signatures or []
    loop_history = loop_history or []
    execution_trace = execution_trace or []
    context_envelope = context_envelope or {}
    operator_selection = operator_selection or {}
    contributions = contributions or []
    operator_debate = operator_debate or debate_output
    governed_executions = governed_executions or []
    selected_lens_count = len(_as_list(workflow.get("lens_packets")))
    non_loop_scorers = {
        "expert_corpus_coverage": _score_expert_corpus_coverage(
            workflow=workflow,
            expert_corpus_documents=expert_corpus_documents,
            idea_signatures=idea_signatures,
        ),
        "source_document_grounding": _score_source_grounding(
            source_document_chunks=source_document_chunks,
            workflow=workflow,
            analysis_artifact=analysis_artifact,
        ),
        "neutral_baseline_quality": _score_neutral_baseline(neutral_output),
        "lens_research_invention": _score_lens_research_invention(lens_outputs),
        "lens_distinctiveness": _score_lens_distinctiveness(lens_outputs),
        "cross_lens_debate_quality": _score_cross_lens_debate(debate_output),
        "analysis_artifact_depth": _score_analysis_artifact(analysis_artifact),
        "experiment_blueprint_specificity": _score_experiment_specificity(analysis_artifact, debate_output),
        "live_execution_trace": _score_live_execution_trace(execution_trace, selected_lens_count),
        "non_attribution_safety": _score_non_attribution_safety(workflow, lens_outputs),
        "governed_research_operator_contracts": _score_governed_operator_contracts(
            context_envelope=context_envelope,
            operator_selection=operator_selection,
            contributions=contributions,
            debate_output=operator_debate,
            governed_executions=governed_executions,
        ),
    }
    non_loop_dimensions = [
        _dimension(name, score, blockers, target_score=target_score)
        for name, (score, blockers) in non_loop_scorers.items()
    ]
    current_state = {
        "state_binding": state_binding or {},
        "workflow": workflow,
        "context_envelope": context_envelope,
        "context_compaction": context_compaction or {},
        "operator_selection": operator_selection,
        "contributions": contributions,
        "operator_debate": operator_debate,
        "neutral_output": neutral_output,
        "lens_outputs": lens_outputs,
        "debate_output": debate_output,
        "analysis_artifact": analysis_artifact,
        "expert_corpus_documents": expert_corpus_documents,
        "source_document_chunks": source_document_chunks,
        "idea_signatures": idea_signatures,
        "execution_trace": execution_trace,
        "governed_executions": governed_executions,
    }
    closure_expectations: dict[str, Any] = {}
    if state_binding:
        closure_expectations = {
            "expected_state_binding": state_binding,
            "expected_observed_state_projection_sha256": (
                _depth_state_projection_sha256(current_state)
            ),
            "expected_observed_non_loop_evaluation_sha256": (
                _depth_non_loop_evaluation_sha256(
                    {
                        "rubric_id": active_rubric.get(
                            "rubric_id", "expert_lens_depth_9_5_v1"
                        ),
                        "target_score": target_score,
                        "dimensions": non_loop_dimensions,
                    }
                )
            ),
        }
    scorers = {
        **non_loop_scorers,
        "loop_closure": _score_loop_closure(
            loop_history,
            integrity_key=loop_history_integrity_key,
            **closure_expectations,
        ),
    }
    dimensions = [
        _dimension(name, score, blockers, target_score=target_score)
        for name, (score, blockers) in scorers.items()
    ]
    overall_score = _minimum([float(item["score"]) for item in dimensions])
    average_score = _mean([float(item["score"]) for item in dimensions])
    failing = [item for item in dimensions if item["status"] != "pass"]
    evaluation = {
        "rubric_id": active_rubric.get("rubric_id", "expert_lens_depth_9_5_v1"),
        "target_score": target_score,
        "pass_policy": "all_dimensions_must_pass",
        "overall_score": overall_score,
        "average_score": average_score,
        "status": "pass" if not failing and overall_score >= target_score else "fail",
        "dimensions": dimensions,
    }
    evaluation["next_loop_tasks"] = build_depth_improvement_tasks(evaluation)
    return evaluation


_TASKS_BY_DIMENSION: dict[str, tuple[str, str, list[str]]] = {
    "expert_corpus_coverage": (
        "Build verified expert corpus and idea signatures",
        "Collect papers, blogs, talks, GitHub, interviews, and Scholar graph evidence for each selected lens.",
        ["expert_corpus_documents", "expert_idea_signatures", "verified source URLs"],
    ),
    "source_document_grounding": (
        "Expand source document chunks",
        "Retrieve full available source-document chunks with contextual metadata and evidence ids.",
        ["source_document_chunks", "source URLs", "chunk ids"],
    ),
    "neutral_baseline_quality": (
        "Run a deeper neutral frontier baseline",
        "Generate a non-persona baseline with mechanism, hypotheses, experiments, missing evidence, and uncertainty.",
        ["neutral_output JSON", "source-linked claims"],
    ),
    "lens_research_invention": (
        "Re-run lens workers with invention-specific contracts",
        "Force each lens to output novel hypotheses, method transfer, experiments, and blind spots.",
        ["lens_outputs JSON", "required output fields"],
    ),
    "lens_distinctiveness": (
        "Reject hat-swapping and diversify lens objectives",
        "Tighten lens rubrics until outputs produce different research objects, not similar wording.",
        ["distinctiveness report", "revised lens task packets"],
    ),
    "cross_lens_debate_quality": (
        "Run high-reasoning cross-lens critic",
        "Compare lens outputs to neutral baseline, reject weak claims, and synthesize combined experiments.",
        ["critic JSON", "combined experiments", "rejected claims"],
    ),
    "analysis_artifact_depth": (
        "Compile full research invention artifact",
        "Add gap map, hypotheses, method transfer, personal research fit, failure modes, implementation path, and next tasks.",
        ["analysis_artifact JSON"],
    ),
    "experiment_blueprint_specificity": (
        "Specify executable experiments",
        "Add dataset, code plan, model/system, baseline, metric, compute, expected result, and falsification path.",
        ["experiment_blueprints"],
    ),
    "loop_closure": (
        "Execute exploration loop iterations",
        "Consume next_exploration_tasks, collect new evidence, re-run retrieval/debate, and record score deltas.",
        ["loop_history", "completed tasks", "new evidence ids"],
    ),
    "live_execution_trace": (
        "Run live AI calls with trace",
        "Execute neutral, lens, worker, and critic agents without fallback/missing-key outputs.",
        ["ai-agents.jsonl", "agent-review JSONL", "no fallback calls"],
    ),
    "non_attribution_safety": (
        "Repair attribution safety",
        "Remove impersonation language and unsupported expert-attribution claims.",
        ["safe prompts", "source-backed attribution only"],
    ),
    "governed_research_operator_contracts": (
        "Repair governed research operator contracts",
        "Require one exact context receipt across selection, typed contributions, and validated debate.",
        ["context envelope", "operator selection", "typed contributions", "validated debate"],
    ),
}


def build_depth_improvement_tasks(evaluation: dict[str, Any]) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    for dimension in evaluation.get("dimensions") or []:
        if dimension.get("status") == "pass":
            continue
        dim_id = str(dimension.get("dimension"))
        title, objective, required_evidence = _TASKS_BY_DIMENSION.get(
            dim_id,
            (
                f"Improve {dim_id}",
                "Improve the failing depth dimension with evidence-backed implementation.",
                ["updated artifacts", "tests"],
            ),
        )
        task = {
            "task_id": f"depth_loop_{dim_id}",
            "status": "queued",
            "priority": "P0",
            "dimension": dim_id,
            "current_score": dimension.get("score"),
            "target_score": dimension.get("target_score"),
            "title": title,
            "objective": objective,
            "blockers": dimension.get("blockers", []),
            "required_evidence": required_evidence,
            "success_criteria": [
                "The dimension score is >= target_score.",
                "Evidence is stored in repo-local or run-local artifacts.",
                "The improvement is covered by deterministic tests or trace inspection.",
            ],
        }
        if dim_id == "live_execution_trace":
            task["task_type"] = "ai_provider_readiness_repair"
            task["readiness_command"] = "python3 scripts/ai_provider_readiness.py --profile vps_public"
            task["runtime_env_file"] = "/opt/getinformation/secrets/env/getinformation.env"
            task["acceptable_provider_paths"] = [
                "CPA_API_KEY + optional CPA_BASE_URL",
                "GEMINI_API_KEY + optional GETINFO_GEMINI_API_MODEL",
                "gcloud application-default credentials for Vertex Gemini",
                "authenticated codex CLI",
            ]
            task["success_criteria"].append(
                "AI provider readiness artifact passes before rerunning Expert Lens RAG + Debate."
            )
        tasks.append(task)
    return tasks


def write_depth_loop_evaluation(artifact_dir: str | Path, evaluation: dict[str, Any], *, iteration_id: str = "latest") -> Path:
    path = Path(artifact_dir) / "expert-lens-depth-loop" / f"{iteration_id}.json"
    write_json(path, evaluation)
    return path
