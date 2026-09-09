from __future__ import annotations

import json
import stat
import threading
import time
from pathlib import Path
from typing import Any

from getinfo.intelligence.agent_quality_loop import (
    _record_dossier_v2_quality_gaps,
    _semantic_quality_result,
    _strict_research_quality_gaps,
    build_agent_shared_context,
    compile_agent_workflow,
    evaluate_agent_output_quality,
    run_agent_quality_loop,
    validate_task_packet,
    validate_worker_output,
)


def test_record_dossier_v2_quality_gate_rejects_untraceable_graph_and_missing_source_metadata() -> None:
    gaps = _record_dossier_v2_quality_gaps(
        {
            "record_insight_contract_version": 2,
            "source_provenance": {
                "publisher": "OpenAI",
                "artifact_type": "report",
                "published_at": "",
                "primary_source_url": "",
                "source_status": "verified_primary",
                "evidence_ids": [],
            },
            "evidence_quotes": [
                {
                    "quote": "Advanced science and mathematics usage increased.",
                    "source_url": "",
                    "locator": "",
                    "supports": "usage growth",
                    "evidence_ids": [],
                }
            ],
            "source_figures": {"status": "available", "items": [], "reason": ""},
            "people_institution_lineage": {
                "entities": [],
                "relations": [
                    {
                        "source_entity": "person_alex",
                        "target_entity": "paper_hidden_symmetry",
                        "relation_type": "authored",
                        "claim": "Alex authored the paper.",
                        "evidence_ids": [],
                        "confidence": 0.9,
                    }
                ],
                "unresolved_relations": [],
            },
            "field_map": {
                "field_question": "Where does this work sit?",
                "nodes": [],
                "edges": [
                    {
                        "source": "ai_collaboration",
                        "target": "black_hole_physics",
                        "relation": "enables",
                        "evidence_ids": [],
                    }
                ],
                "frontier_gaps": [],
            },
        }
    )

    assert "source_provenance:missing_published_at" in gaps["blockers"]
    assert "source_provenance:missing_primary_source_url" in gaps["blockers"]
    assert "evidence_quotes[0]:missing_locator" in gaps["blockers"]
    assert "people_institution_lineage.relations[0]:missing_evidence_ids" in gaps["blockers"]
    assert "field_map.edges[0]:missing_evidence_ids" in gaps["blockers"]
    assert "source_figures:available_without_items" in gaps["blockers"]


def test_record_dossier_v2_quality_gate_accepts_bounded_primary_source_evidence() -> None:
    gaps = _record_dossier_v2_quality_gaps(
        {
            "record_insight_contract_version": 2,
            "source_provenance": {
                "publisher": "OpenAI",
                "issuing_organization": "OpenAI",
                "artifact_type": "report",
                "title": "AI as a Scientific Collaborator",
                "published_at": "2026-01",
                "primary_source_url": "https://cdn.openai.com/report.pdf",
                "source_status": "verified_primary",
                "evidence_ids": ["doc_openai_report"],
            },
            "evidence_quotes": [
                {
                    "quote": "weekly messages increased",
                    "source_url": "https://cdn.openai.com/report.pdf",
                    "locator": "page 2",
                    "supports": "reported usage growth",
                    "evidence_ids": ["chunk_report_page_2"],
                }
            ],
            "source_figures": {
                "status": "available",
                "items": [
                    {
                        "title": "Scale of AI for science",
                        "asset_url": "assets/scale.png",
                        "source_url": "https://cdn.openai.com/report.pdf#page=2",
                        "locator": "page 2",
                        "caption": "Usage scale, not a causal productivity estimate.",
                        "evidence_ids": ["chunk_report_page_2"],
                    }
                ],
                "reason": "",
            },
            "people_institution_lineage": {
                "entities": [
                    {
                        "entity_id": "person_alex",
                        "name": "Alex Lupsasca",
                        "entity_type": "person",
                        "role_in_event": "profiled scientist",
                        "official_url": "https://lupsasca.com/",
                        "evidence_ids": ["doc_openai_report"],
                    }
                ],
                "relations": [],
                "unresolved_relations": [],
            },
            "field_map": {
                "field_question": "Where does this report sit in AI for science?",
                "nodes": [
                    {
                        "node_id": "ai_science",
                        "label": "AI for science",
                        "node_type": "field",
                        "evidence_ids": ["doc_openai_report"],
                    }
                ],
                "edges": [],
                "frontier_gaps": ["Controlled productivity evidence remains unresolved."],
            },
        }
    )

    assert gaps == {"blockers": [], "detail_requests": []}


def test_record_dossier_v2_quality_gate_rejects_lineage_self_relations() -> None:
    gaps = _record_dossier_v2_quality_gaps(
        {
            "source_provenance": {
                "publisher": "Lab",
                "artifact_type": "report",
                "title": "Report",
                "published_at": "2026-08-14",
                "primary_source_url": "https://example.org/report",
                "source_status": "verified_primary",
                "evidence_ids": ["chunk_report"],
            },
            "evidence_quotes": [
                {
                    "quote": "A bounded claim.",
                    "source_url": "https://example.org/report",
                    "locator": "section 1",
                    "supports": "the bounded claim",
                    "evidence_ids": ["chunk_report"],
                }
            ],
            "source_figures": {"status": "not_available", "items": [], "reason": "No figure in source."},
            "people_institution_lineage": {
                "entities": [],
                "relations": [
                    {
                        "source_entity": "lab_a",
                        "target_entity": "lab_a",
                        "relation_type": "published_by",
                        "claim": "The lab published itself.",
                        "evidence_ids": ["chunk_report"],
                        "confidence": 0.9,
                    }
                ],
                "unresolved_relations": [],
            },
            "field_map": {"field_question": "Where does this sit?", "nodes": [], "edges": [], "frontier_gaps": []},
        }
    )

    assert "people_institution_lineage.relations[0]:self_relation" in gaps["blockers"]


def test_record_dossier_v2_quality_gate_preserves_explicitly_unresolved_entity_profiles() -> None:
    gaps = _record_dossier_v2_quality_gaps(
        {
            "source_provenance": {
                "publisher": "Lab",
                "artifact_type": "paper",
                "title": "Paper",
                "published_at": "2026-08-14",
                "primary_source_url": "https://example.org/paper",
                "source_status": "verified_primary",
                "evidence_ids": ["chunk_paper"],
            },
            "evidence_quotes": [
                {
                    "quote": "Author A contributed to the work.",
                    "source_url": "https://example.org/paper",
                    "locator": "author list",
                    "supports": "the author identity",
                    "evidence_ids": ["chunk_paper"],
                }
            ],
            "source_figures": {"status": "not_available", "items": [], "reason": "No figure in source."},
            "people_institution_lineage": {
                "entities": [
                    {
                        "entity_id": "person_a",
                        "name": "Author A",
                        "entity_type": "person",
                        "role_in_event": "paper author",
                        "official_url": "",
                        "identity_status": "unresolved_official_url",
                        "resolution_query": "Author A official university profile ORCID",
                        "evidence_ids": ["chunk_paper"],
                    }
                ],
                "relations": [],
                "unresolved_relations": [],
            },
            "field_map": {"field_question": "Where does this sit?", "nodes": [], "edges": [], "frontier_gaps": []},
        }
    )

    assert "people_institution_lineage.entities[0]:missing_official_url" not in gaps["blockers"]
    assert gaps["blockers"] == []


def test_strict_research_quality_rejects_hypotheses_without_bound_experiments() -> None:
    gaps = _strict_research_quality_gaps(
        {
            "invention_hypotheses": [
                {"hypothesis_id": "hyp_bound", "title": "Bound", "claim": "Bound claim", "evidence_ids": ["ev"], "confidence": 0.7},
                {"hypothesis_id": "hyp_orphan", "title": "Orphan", "claim": "Orphan claim", "evidence_ids": ["ev"], "confidence": 0.6},
            ],
            "experiment_blueprints": [
                {
                    "title": "Bound experiment",
                    "dataset": "fixture",
                    "evaluation_metric": "accuracy",
                    "minimal_experiment": "Run baseline and candidate.",
                    "falsification_criteria": "No improvement.",
                    "target_hypothesis_ids": ["hyp_bound"],
                    "research_question_alignment": "Tests the bound claim.",
                }
            ],
        }
    )

    assert "invention_hypotheses[1]:missing_bound_experiment" in gaps["blockers"]


def test_quality_evaluator_blocks_empty_template_output() -> None:
    result = evaluate_agent_output_quality(
        {
            "summary": "This is important.",
            "hypotheses": [],
            "experiment_blueprints": [],
        },
        required_fields=["summary", "hypotheses", "experiment_blueprints"],
        min_total_text_chars=240,
    )

    assert result["status"] == "fail"
    assert "too_little_detail" in result["blockers"]
    assert "empty_list:hypotheses" in result["blockers"]
    assert "empty_list:experiment_blueprints" in result["blockers"]


def test_quality_evaluator_allows_only_explicitly_declared_empty_fields() -> None:
    payload = {
        "execution_summary": (
            "The bounded action completed its evidence-backed objective and reached a measured stop condition."
        ),
        "outputs": [{"artifact_type": "evidence_ledger", "evidence_ids": ["chunk_signal"]}],
        "new_questions": ["Which independent source could falsify the result?"],
        "next_actions": [],
        "uncertainties": ["Independent replication remains unavailable."],
        "stop_or_continue": "stop",
        "evidence_ids": ["chunk_signal"],
    }
    required_fields = [
        "execution_summary",
        "outputs",
        "new_questions",
        "next_actions",
        "uncertainties",
        "stop_or_continue",
        "evidence_ids",
    ]

    rejected = evaluate_agent_output_quality(
        payload,
        required_fields=required_fields,
        min_total_text_chars=80,
    )
    accepted = evaluate_agent_output_quality(
        payload,
        required_fields=required_fields,
        allow_empty_fields=["next_actions"],
        min_total_text_chars=80,
    )

    assert "empty_list:next_actions" in rejected["blockers"]
    assert accepted["status"] == "pass"
    assert accepted["blockers"] == []


def test_semantic_blockers_are_bounded_codes_not_freeform_trace_content() -> None:
    result = _semantic_quality_result(
        {
            "status": "semantic_fail",
            "semantic_score": 0.4,
            "blockers": ["The prompt included a private source excerpt that must never enter a JSONL trace."],
        }
    )

    assert len(result["blockers"]) == 1
    assert result["blockers"][0].startswith("semantic_blocker_")
    assert "private source excerpt" not in result["blockers"][0]


def test_quality_evaluator_rejects_detailed_fallback_when_live_ai_is_required() -> None:
    result = evaluate_agent_output_quality(
        {
            "summary": (
                "This deterministic fallback contains enough concrete-looking detail to pass a length gate, "
                "but it was not produced by a completed research model invocation and therefore cannot be "
                "promoted as formal analysis."
            ),
            "source_urls": ["https://example.com/source"],
            "_ai": {"status": "fallback", "provider": "dynamic"},
        },
        required_fields=["summary", "source_urls"],
        min_total_text_chars=100,
        require_live_ai=True,
    )

    assert result["status"] == "fail"
    assert result["score"] <= 0.49
    assert "ai_execution_not_completed:fallback" in result["blockers"]


def test_quality_loop_does_not_call_semantic_critic_for_unexecuted_ai_payload(
    tmp_path: Path,
) -> None:
    critic_calls: list[int] = []

    def fallback_agent(*, task: str, feedback: dict[str, Any] | None, attempt: int) -> dict[str, Any]:
        return {
            "summary": (
                "A structurally complete fallback must remain diagnostic material and must never reach the "
                "semantic promotion stage as though the primary research model had completed."
            ),
            "source_urls": ["https://example.com/source"],
            "_ai": {"status": "skipped_missing_credentials", "provider": "cpa_chatgpt"},
        }

    def critic(**_: Any) -> dict[str, Any]:
        critic_calls.append(1)
        return {
            "status": "pass",
            "semantic_score": 1.0,
            "blockers": [],
            "_ai": {"status": "pass", "provider": "fixture"},
        }

    result = run_agent_quality_loop(
        agent_id="paper_research_agent",
        task="Analyze the source.",
        required_fields=["summary", "source_urls"],
        artifact_dir=tmp_path,
        run_id="fallback_integrity_test",
        generate=fallback_agent,
        shared_context={"context_id": "ctx_fallback", "evidence_ids": []},
        semantic_critic=critic,
        max_attempts=1,
        min_total_text_chars=80,
        require_live_ai=True,
    )

    assert result["_quality"]["status"] == "fail"
    assert "ai_execution_not_completed:skipped_missing_credentials" in result["_quality"]["blockers"]
    assert critic_calls == []


def test_quality_loop_rejects_semantic_critic_fallback_receipt(tmp_path: Path) -> None:
    critic_calls: list[int] = []

    def completed_agent(*, task: str, feedback: dict[str, Any] | None, attempt: int) -> dict[str, Any]:
        return {
            "summary": (
                "The primary model completed a grounded candidate with a concrete mechanism, a bounded research "
                "question, and an evidence-linked experiment that still requires semantic review."
            ),
            "source_urls": ["https://example.com/source"],
            "_ai": {"status": "pass", "provider": "fixture"},
        }

    def fallback_critic(**_: Any) -> dict[str, Any]:
        critic_calls.append(1)
        return {
            "status": "pass",
            "semantic_score": 1.0,
            "critic_findings": ["This text must not authorize promotion."],
            "blockers": [],
            "dispatch_tasks": [],
            "_ai": {"status": "fallback", "provider": "dynamic"},
        }

    result = run_agent_quality_loop(
        agent_id="paper_research_agent",
        task="Analyze the source.",
        required_fields=["summary", "source_urls"],
        artifact_dir=tmp_path,
        run_id="critic_fallback_integrity_test",
        generate=completed_agent,
        shared_context={"context_id": "ctx_critic_fallback", "evidence_ids": []},
        semantic_critic=fallback_critic,
        max_attempts=1,
        min_total_text_chars=80,
        require_live_ai=True,
    )

    assert result["_quality"]["status"] == "fail"
    assert result["_quality"]["semantic_status"] == "semantic_fail"
    assert "semantic_critic_ai_not_completed:fallback" in result["_quality"]["blockers"]

    second = run_agent_quality_loop(
        agent_id="paper_research_agent",
        task="Analyze the source.",
        required_fields=["summary", "source_urls"],
        artifact_dir=tmp_path,
        run_id="critic_fallback_integrity_test",
        generate=completed_agent,
        shared_context={"context_id": "ctx_critic_fallback", "evidence_ids": []},
        semantic_critic=fallback_critic,
        max_attempts=1,
        min_total_text_chars=80,
        require_live_ai=True,
    )

    assert second["_quality"]["status"] == "fail"
    assert critic_calls == [1, 1]
    assert not (
        tmp_path
        / "agent-critic-results"
        / "ctx_critic_fallback"
        / "initial-attempt-1.json"
    ).exists()


def test_quality_loop_does_not_regenerate_worker_when_semantic_critic_is_unavailable(
    tmp_path: Path,
) -> None:
    worker_attempts: list[int] = []

    def completed_agent(*, task: str, feedback: dict[str, Any] | None, attempt: int) -> dict[str, Any]:
        worker_attempts.append(attempt)
        return {
            "summary": (
                "The worker completed a detailed, evidence-grounded analysis. A critic transport failure should "
                "block promotion, but it cannot be repaired by asking this same worker to rewrite identical content."
            ),
            "source_urls": ["https://example.com/source"],
            "_ai": {"status": "pass", "provider": "fixture"},
        }

    def unavailable_critic(**_: Any) -> dict[str, Any]:
        return {
            "status": "fallback",
            "semantic_score": 0.0,
            "blockers": [],
            "_ai": {"status": "fallback", "provider": "dynamic", "error_type": "timeout"},
        }

    result = run_agent_quality_loop(
        agent_id="paper_research_agent",
        task="Analyze the source.",
        required_fields=["summary", "source_urls"],
        artifact_dir=tmp_path,
        run_id="critic_unavailable_fail_fast",
        generate=completed_agent,
        shared_context={"context_id": "ctx_critic_unavailable", "evidence_ids": []},
        semantic_critic=unavailable_critic,
        max_attempts=3,
        min_total_text_chars=80,
        require_live_ai=True,
    )

    assert worker_attempts == [1]
    assert result["_quality"]["status"] == "fail"
    assert result["_quality"]["attempt_count"] == 1
    assert "semantic_critic_ai_not_completed:fallback" in result["_quality"]["blockers"]
    trace_events = [
        json.loads(line)["event"]
        for line in (tmp_path / "agent-quality-loop.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert "agent_quality_loop.retry" not in trace_events


def test_dispatch_requires_post_dispatch_semantic_review_before_promotion(
    tmp_path: Path,
) -> None:
    shared_context = build_agent_shared_context(
        agent_id="research_problem_reframer_agent",
        task="Turn the signal into a grounded research program.",
        run_id="post_dispatch_review_test",
        evidence_pack={
            "evidence_ids": ["ev_signal"],
            "worker_registry": {
                "method_transfer_agent": {
                    "model_tier": "high",
                    "allowed_tools": ["read"],
                }
            },
        },
        output_contract={"summary": "string"},
    )
    critic_calls: list[str] = []

    def completed_agent(*, task: str, feedback: dict[str, Any] | None, attempt: int) -> dict[str, Any]:
        return {
            "summary": (
                "The initial analysis is concrete enough for deterministic checks, but it still needs a "
                "method-transfer worker before it can become formal research output."
            ),
            "source_urls": ["https://example.com/signal"],
            "_ai": {"status": "pass", "provider": "fixture"},
        }

    def staged_critic(
        *,
        payload: dict[str, Any],
        shared_context: dict[str, Any],
        deterministic_quality: dict[str, Any],
        attempt: int,
    ) -> dict[str, Any]:
        if payload.get("_dispatch"):
            critic_calls.append("post_dispatch")
            return {
                "status": "semantic_fail",
                "semantic_score": 0.61,
                "critic_findings": ["The worker restated the objective without a falsifiable transfer experiment."],
                "blockers": ["worker_output_not_evidence_grounded"],
                "detail_requests": ["Require a source method, target domain, baseline, metric, and falsifier."],
                "dispatch_tasks": [],
                "_ai": {"status": "pass", "provider": "fixture"},
            }
        critic_calls.append("initial")
        return {
            "status": "needs_dispatch",
            "semantic_score": 0.52,
            "critic_findings": ["A method-transfer worker is required."],
            "blockers": ["missing_method_transfer"],
            "dispatch_tasks": [
                {
                    "task_id": "task_method_transfer",
                    "worker_agent_id": "method_transfer_agent",
                    "model_tier": "high",
                    "objective": "Find a grounded method-transfer experiment.",
                    "input_refs": ["ev_signal"],
                    "required_output_fields": ["method_transfer"],
                    "scope_limits": ["Use shared context only."],
                    "non_goals": ["Do not invent sources."],
                    "success_criteria": ["Return a falsifiable transfer experiment."],
                    "allowed_tools": ["read"],
                }
            ],
            "_ai": {"status": "pass", "provider": "fixture"},
        }

    def shallow_worker(
        *,
        task_packet: dict[str, Any],
        shared_context: dict[str, Any],
        attempt: int,
    ) -> dict[str, Any]:
        return {
            "context_id": shared_context["context_id"],
            "task_id": task_packet["task_id"],
            "evidence_ids": task_packet["input_refs"],
            "claim_type": "inference",
            "uncertainty": "The idea still needs validation.",
            "method_transfer": "Apply the method to another domain and measure whether it works.",
            "_ai": {"status": "pass", "provider": "fixture"},
        }

    result = run_agent_quality_loop(
        agent_id="research_problem_reframer_agent",
        task="Turn the signal into a grounded research program.",
        required_fields=["summary", "source_urls"],
        artifact_dir=tmp_path,
        run_id="post_dispatch_review_test",
        generate=completed_agent,
        shared_context=shared_context,
        semantic_critic=staged_critic,
        worker_generate=shallow_worker,
        max_attempts=1,
        min_total_text_chars=80,
        require_live_ai=True,
        require_post_dispatch_review=True,
    )

    assert critic_calls == ["initial", "post_dispatch"]
    assert result["_quality"]["status"] == "fail"
    assert result["_quality"]["semantic_status"] == "semantic_fail"
    assert "worker_output_not_evidence_grounded" in result["_quality"]["blockers"]
    review_trace = (
        tmp_path / "agent-review" / f"{shared_context['context_id']}.jsonl"
    ).read_text(encoding="utf-8")
    assert "agent_semantic_critic.post_dispatch_completed" in review_trace


def test_quality_loop_retries_until_agent_output_has_enough_substance(tmp_path: Path) -> None:
    attempts: list[str] = []

    def fake_agent(*, task: str, feedback: dict[str, Any] | None, attempt: int) -> dict[str, Any]:
        attempts.append(task)
        if attempt == 1:
            return {"summary": "Looks useful.", "hypotheses": [], "experiment_blueprints": []}
        return {
            "summary": (
                "The signal can be converted into a research program by isolating the mechanism, "
                "constructing a minimal benchmark, comparing against a baseline, and using failure "
                "cases to decide whether the idea transfers beyond the original domain."
            ),
            "hypotheses": [
                {"title": "Verifier quality is the hidden bottleneck", "test": "ablate verifier strength"},
                {"title": "Search budget interacts with domain transfer", "test": "vary search budget"},
            ],
            "experiment_blueprints": [
                {
                    "title": "One-day verifier smoke test",
                    "dataset": "fixture proof tasks",
                    "code_plan": "run baseline and verifier loop",
                    "compute_estimate": "local CPU",
                    "evaluation_metric": "pass-rate delta",
                    "minimal_experiment": "compare ten tasks",
                }
            ],
        }

    result = run_agent_quality_loop(
        agent_id="experiment_designer_agent",
        task="Design experiments.",
        required_fields=["summary", "hypotheses", "experiment_blueprints"],
        artifact_dir=tmp_path,
        run_id="quality_loop_test",
        generate=fake_agent,
        max_attempts=3,
        min_total_text_chars=180,
    )

    assert result["summary"].startswith("The signal can be converted")
    assert result["_quality"]["status"] == "pass"
    assert result["_quality"]["attempt_count"] == 2
    assert len(attempts) == 2
    trace = (tmp_path / "agent-quality-loop.jsonl").read_text(encoding="utf-8")
    assert "agent_quality_loop.retry" in trace
    assert "agent_quality_loop.completed" in trace


def test_quality_loop_returns_best_failed_payload_after_attempt_limit(tmp_path: Path) -> None:
    def fake_agent(*, task: str, feedback: dict[str, Any] | None, attempt: int) -> dict[str, Any]:
        return {"summary": "Still shallow.", "hypotheses": [], "experiment_blueprints": []}

    result = run_agent_quality_loop(
        agent_id="experiment_designer_agent",
        task="Design experiments.",
        required_fields=["summary", "hypotheses", "experiment_blueprints"],
        artifact_dir=tmp_path,
        run_id="quality_loop_failed_test",
        generate=fake_agent,
        max_attempts=2,
        min_total_text_chars=220,
    )

    assert result["_quality"]["status"] == "fail"
    assert result["_quality"]["attempt_count"] == 2
    assert "too_little_detail" in result["_quality"]["blockers"]
    trace_events = [
        json.loads(line)["event"]
        for line in (tmp_path / "agent-quality-loop.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert trace_events.count("agent_quality_loop.retry") == 1


def test_shared_context_worker_output_requires_same_context_and_known_evidence() -> None:
    shared_context = build_agent_shared_context(
        agent_id="experiment_designer_agent",
        task="Design experiments.",
        run_id="shared_context_test",
        evidence_pack={
            "topic": {"id": "topic_formal_reasoning", "title": "Formal reasoning"},
            "evidence_ids": ["ev_proof_signal", "ev_paper_lineage"],
            "document_chunks": [{"id": "chunk_1", "text": "proof search evidence"}],
        },
        output_contract={"summary": "string"},
    )
    task_packet = {
        "task_id": "task_gap_mining",
        "worker_agent_id": "method_transfer_agent",
        "model_tier": "high",
        "objective": "Find transferable method patterns.",
        "input_refs": ["ev_proof_signal"],
        "required_output_fields": ["summary"],
        "scope_limits": ["Use shared context only."],
        "non_goals": ["Do not invent new sources."],
        "success_criteria": ["Return evidence-linked method transfer."],
    }

    ok = validate_worker_output(
        {
            "context_id": shared_context["context_id"],
            "task_id": "task_gap_mining",
            "evidence_ids": ["ev_proof_signal"],
            "claim_type": "inference",
            "uncertainty": "medium",
            "summary": "Verifier loops may transfer to optimizer search.",
        },
        shared_context=shared_context,
        task_packet=task_packet,
    )
    bad = validate_worker_output(
        {
            "context_id": "wrong_context",
            "task_id": "task_gap_mining",
            "evidence_ids": ["unknown_ev"],
            "claim_type": "inference",
            "uncertainty": "medium",
            "summary": "Looks useful.",
        },
        shared_context=shared_context,
        task_packet=task_packet,
    )

    assert ok["status"] == "pass"
    assert bad["status"] == "fail"
    assert "context_id_mismatch" in bad["blockers"]
    assert "unknown_evidence_id:unknown_ev" in bad["blockers"]


def test_worker_output_allows_configured_empty_collection_fields() -> None:
    shared_context = build_agent_shared_context(
        agent_id="research_do_source_worker",
        task="Acquire missing sources without inventing candidate records.",
        run_id="allow_empty_worker_fields_test",
        evidence_pack={
            "evidence_ids": ["ev_signal"],
            "worker_registry": {
                "research_do_source_worker": {
                    "model_tier": "high",
                    "allowed_tools": ["read", "search"],
                    "allow_empty_output_fields": [
                        "candidate_only_sources",
                        "negative_results",
                        "remaining_gaps",
                    ],
                }
            },
        },
        output_contract={"summary": "string"},
    )
    task_packet = {
        "task_id": "task_source_acquisition",
        "worker_agent_id": "research_do_source_worker",
        "model_tier": "high",
        "objective": "Return a complete source-acquisition ledger.",
        "input_refs": ["ev_signal"],
        "required_output_fields": [
            "search_log",
            "source_acquisition_table",
            "candidate_only_sources",
            "negative_results",
            "remaining_gaps",
        ],
        "scope_limits": ["Use public sources only."],
        "non_goals": ["Do not invent candidate sources."],
        "success_criteria": ["Represent valid empty collections explicitly."],
    }

    result = validate_worker_output(
        {
            "context_id": shared_context["context_id"],
            "task_id": task_packet["task_id"],
            "evidence_ids": ["ev_signal"],
            "claim_type": "analysis",
            "uncertainty": "No candidate-only source was found in the bounded search.",
            "search_log": [{"query": "official implementation", "status": "searched"}],
            "source_acquisition_table": [
                {"url": "https://example.com/official", "status": "verified"}
            ],
            "candidate_only_sources": [],
            "negative_results": [],
            "remaining_gaps": [],
        },
        shared_context=shared_context,
        task_packet=task_packet,
    )

    assert result == {"status": "pass", "blockers": []}


def test_worker_that_needs_more_context_is_accepted_for_central_orchestrator_replan() -> None:
    shared_context = build_agent_shared_context(
        agent_id="experiment_designer_agent",
        task="Design experiments.",
        run_id="needs_more_context_test",
        evidence_pack={"evidence_ids": ["ev_signal"]},
        output_contract={"summary": "string"},
    )
    task_packet = {
        "task_id": "task_experiment_design",
        "worker_agent_id": "experiment_designer_agent",
        "model_tier": "high",
        "objective": "Design experiments from available evidence.",
        "input_refs": ["ev_signal"],
        "required_output_fields": ["summary"],
        "scope_limits": ["Use shared context only."],
        "non_goals": ["Do not create follow-up tasks."],
        "success_criteria": ["Return concrete experiments or request missing context."],
    }

    result = validate_worker_output(
        {
            "context_id": shared_context["context_id"],
            "task_id": "task_experiment_design",
            "evidence_ids": ["ev_signal"],
            "claim_type": "analysis",
            "uncertainty": "high because the paper source is missing",
            "summary": "Cannot design the experiment without the paper method section.",
            "needs_more_context": True,
            "context_request": {
                "missing": ["paper method section", "code availability"],
                "reason": "Experiment design would otherwise be speculative.",
            },
        },
        shared_context=shared_context,
        task_packet=task_packet,
    )

    assert result["status"] == "pass"
    assert "worker_needs_more_context" not in result["blockers"]


def test_task_packet_respects_worker_registry_and_tool_allowlist() -> None:
    shared_context = build_agent_shared_context(
        agent_id="critic_orchestrator_agent",
        task="Dispatch scoped workers.",
        run_id="worker_registry_test",
        evidence_pack={
            "evidence_ids": ["ev_signal"],
            "worker_registry": {
                "paper_research_agent": {
                    "model_tier": "high",
                    "allowed_tools": ["read", "search", "paper_index"],
                }
            },
        },
        output_contract={"summary": "string"},
    )
    ok_packet = {
        "task_id": "task_paper_context",
        "worker_agent_id": "paper_research_agent",
        "model_tier": "high",
        "objective": "Extract paper lineage.",
        "input_refs": ["ev_signal"],
        "required_output_fields": ["paper_lineage"],
        "scope_limits": ["Use shared context only."],
        "non_goals": ["Do not browse private sources."],
        "success_criteria": ["Return evidence-linked lineage."],
        "allowed_tools": ["read", "paper_index"],
    }
    bad_packet = {
        **ok_packet,
        "worker_agent_id": "unknown_worker",
        "allowed_tools": ["read", "bash"],
    }

    ok = validate_task_packet(ok_packet, shared_context=shared_context)
    bad = validate_task_packet(bad_packet, shared_context=shared_context)

    assert ok["status"] == "pass"
    assert bad["status"] == "fail"
    assert "unknown_worker_agent:unknown_worker" in bad["blockers"]
    assert "disallowed_tool:bash" in bad["blockers"]


def test_task_packet_fails_closed_without_registry_or_with_empty_tool_allowlist() -> None:
    packet = {
        "task_id": "task_untrusted",
        "worker_agent_id": "unregistered_worker",
        "model_tier": "high",
        "objective": "Run an unregistered worker.",
        "input_refs": ["ev_signal"],
        "required_output_fields": ["findings"],
        "scope_limits": ["Use shared context only."],
        "non_goals": ["Do not mutate the repository."],
        "success_criteria": ["Return findings."],
        "allowed_tools": ["bash"],
    }

    missing_registry = validate_task_packet(
        packet,
        shared_context={"context_id": "ctx_missing_registry", "evidence_ids": ["ev_signal"], "worker_registry": {}},
    )
    empty_allowlist = validate_task_packet(
        {**packet, "worker_agent_id": "read_only_worker"},
        shared_context={
            "context_id": "ctx_empty_allowlist",
            "evidence_ids": ["ev_signal"],
            "worker_registry": {"read_only_worker": {"model_tier": "high", "allowed_tools": []}},
        },
    )

    assert "worker_registry_missing" in missing_registry["blockers"]
    assert "disallowed_tool:bash" in empty_allowlist["blockers"]


def test_workflow_compiler_hydrates_production_shaped_task() -> None:
    shared_context = {
        "context_id": "ctx_compile_production",
        "evidence_ids": ["ev_signal", "ev_paper"],
        "worker_registry": {
            "source_coverage_agent": {
                "model_tier": "high",
                "allowed_tools": ["read", "search"],
                "task_patterns": ["source coverage", "canonical source inventory"],
                "output_fields": ["canonical_source_inventory", "coverage_gaps"],
            },
            "research_do_source_worker": {
                "model_tier": "mid",
                "allowed_tools": ["read", "search"],
                "task_patterns": ["source acquisition", "bounded evidence gap"],
                "output_fields": ["source_acquisition_table", "remaining_gaps"],
            },
        },
    }
    workflow = {
        "workflow_id": "wf_agent_runtime_research",
        "context_id": shared_context["context_id"],
        "description": "Audit source coverage before deeper research.",
        "phases": [
            {
                "phase_id": "phase_1_source_coverage",
                "description": "Reconcile the evidence corpus.",
                "tasks": [
                    {
                        "model_tier": "high",
                        "objective": (
                            "Audit the source coverage, canonicalize duplicate records, and produce a canonical "
                            "source inventory with concrete coverage gaps."
                        ),
                        "input_refs": ["ev_signal", "ev_paper"],
                        "required_output_fields": ["canonical_source_inventory", "coverage_gaps"],
                        "scope_limits": ["Use the allocated shared context only."],
                        "non_goals": ["Do not synthesize the final report."],
                        "success_criteria": ["Reconcile unique works and independent sources."],
                        "allowed_tools": ["read", "search"],
                    }
                ],
            }
        ],
        "phase_count": 1,
        "task_count": 1,
    }

    compiled = compile_agent_workflow(workflow, shared_context=shared_context)
    task = compiled["phases"][0]["tasks"][0]

    assert task["task_id"].startswith("task_")
    assert task["worker_agent_id"] == "source_coverage_agent"
    assert compiled["compilation"]["status"] == "pass"
    assert compiled["compilation"]["events"][0]["hydrated_fields"] == ["task_id", "worker_agent_id"]
    assert validate_task_packet(task, shared_context=shared_context)["status"] == "pass"


def test_workflow_compiler_routes_capability_signatures_with_task_specific_outputs() -> None:
    shared_context = {
        "context_id": "ctx_compile_capability_signature",
        "evidence_ids": ["ev_signal"],
        "worker_registry": {
            "source_coverage_agent": {
                "model_tier": "high",
                "allowed_tools": ["read", "search"],
                "task_patterns": ["source coverage", "source inventory", "duplicate records"],
                "output_fields": [
                    "canonical_source_inventory",
                    "duplicate_clusters",
                    "source_family_coverage",
                    "coverage_gaps",
                ],
            },
            "experiment_designer_agent": {
                "model_tier": "high",
                "allowed_tools": ["read"],
                "task_patterns": ["experiment", "ablation", "minimum viable reproduction"],
                "output_fields": [
                    "experiment_blueprint",
                    "minimum_viable_reproduction",
                    "ablations",
                    "metrics",
                ],
            },
        },
    }
    workflow = {
        "workflow_id": "wf_capability_signature",
        "phases": [
            {
                "phase_id": "coverage",
                "tasks": [
                    {
                        "model_tier": "high",
                        "objective": "Inventory source coverage, duplicate records, and claim-level gaps.",
                        "input_refs": ["ev_signal"],
                        "required_output_fields": [
                            "context_receipt",
                            "canonical_source_inventory",
                            "duplicate_clusters",
                            "source_family_coverage",
                            "coverage_gaps",
                            "unique_source_count",
                            "record_to_source_map",
                            "evidence_ids",
                            "uncertainty",
                        ],
                        "scope_limits": ["Use shared context only."],
                        "non_goals": ["Do not synthesize significance."],
                        "success_criteria": ["Distinguish unique sources from duplicate records."],
                    }
                ],
            },
            {
                "phase_id": "experiment",
                "tasks": [
                    {
                        "model_tier": "high",
                        "objective": "Design a minimum viable reproduction and staged ablation experiment.",
                        "input_refs": ["ev_signal"],
                        "required_output_fields": [
                            "context_receipt",
                            "experiment_blueprint",
                            "minimum_viable_reproduction",
                            "factorial_experiment",
                            "ablations",
                            "metrics",
                            "statistical_analysis",
                            "falsification_thresholds",
                            "evidence_ids",
                            "uncertainty",
                        ],
                        "scope_limits": ["Use shared context only."],
                        "non_goals": ["Do not invent datasets."],
                        "success_criteria": ["Specify baselines, metrics, and falsifiers."],
                    }
                ],
            },
        ],
    }

    compiled = compile_agent_workflow(workflow, shared_context=shared_context)
    tasks = {
        phase["phase_id"]: phase["tasks"][0]
        for phase in compiled["phases"]
    }

    assert tasks["coverage"]["worker_agent_id"] == "source_coverage_agent"
    assert tasks["experiment"]["worker_agent_id"] == "experiment_designer_agent"
    assert compiled["compilation"]["status"] == "pass"


def test_workflow_compiler_generates_stable_task_ids() -> None:
    shared_context = {
        "context_id": "ctx_compile_stable",
        "evidence_ids": ["ev_signal"],
        "worker_registry": {
            "experiment_designer_agent": {
                "model_tier": "high",
                "allowed_tools": ["read"],
                "task_patterns": ["experiment"],
                "output_fields": ["experiment_blueprint"],
            }
        },
    }
    workflow = {
        "workflow_id": "wf_stable",
        "context_id": shared_context["context_id"],
        "description": "Compile a stable experiment task.",
        "phases": [
            {
                "phase_id": "experiment",
                "tasks": [
                    {
                        "model_tier": "high",
                        "objective": "Design one falsifiable experiment.",
                        "input_refs": ["ev_signal"],
                        "required_output_fields": ["experiment_blueprint"],
                        "scope_limits": ["Use shared context only."],
                        "non_goals": ["Do not invent datasets."],
                        "success_criteria": ["Specify baseline, metric, and falsifier."],
                    }
                ],
            }
        ],
        "phase_count": 1,
        "task_count": 1,
    }

    first = compile_agent_workflow(workflow, shared_context=shared_context)
    second = compile_agent_workflow(workflow, shared_context=shared_context)

    assert first["phases"][0]["tasks"][0]["task_id"] == second["phases"][0]["tasks"][0]["task_id"]


def test_workflow_compiler_task_ids_survive_unrelated_reordering() -> None:
    shared_context = {
        "context_id": "ctx_compile_reorder",
        "evidence_ids": ["ev_signal"],
        "worker_registry": {
            "paper_research_agent": {
                "model_tier": "high",
                "allowed_tools": ["read"],
                "output_fields": ["paper_lineage"],
            },
            "experiment_designer_agent": {
                "model_tier": "high",
                "allowed_tools": ["read"],
                "output_fields": ["experiment_blueprint"],
            },
        },
    }

    def task(objective: str, field: str, worker: str) -> dict[str, Any]:
        return {
            "worker_agent_id": worker,
            "model_tier": "high",
            "objective": objective,
            "input_refs": ["ev_signal"],
            "required_output_fields": [field],
            "scope_limits": ["Use shared context only."],
            "non_goals": ["Do not invent evidence."],
            "success_criteria": [f"Return {field}."],
            "allowed_tools": ["read"],
        }

    paper = task("Build the paper lineage.", "paper_lineage", "paper_research_agent")
    experiment = task("Design a falsifiable experiment.", "experiment_blueprint", "experiment_designer_agent")

    def compile_tasks(tasks: list[dict[str, Any]]) -> dict[str, str]:
        compiled = compile_agent_workflow(
            {
                "workflow_id": "wf_reorder",
                "phases": [{"phase_id": "research", "tasks": tasks}],
            },
            shared_context=shared_context,
        )
        return {
            item["objective"]: item["task_id"]
            for item in compiled["phases"][0]["tasks"]
        }

    assert compile_tasks([paper, experiment]) == compile_tasks([experiment, paper])


def test_workflow_compiler_rejects_partial_output_capability_match() -> None:
    shared_context = {
        "context_id": "ctx_compile_full_outputs",
        "evidence_ids": ["ev_signal"],
        "worker_registry": {
            "partial_worker": {
                "model_tier": "high",
                "allowed_tools": ["read"],
                "output_fields": ["mechanism"],
                "task_patterns": ["mechanism experiment"],
            },
            "complete_worker": {
                "model_tier": "high",
                "allowed_tools": ["read"],
                "output_fields": ["mechanism", "experiment", "falsifier"],
            },
        },
    }
    compiled = compile_agent_workflow(
        {
            "workflow_id": "wf_full_outputs",
            "phases": [
                {
                    "phase_id": "research",
                    "tasks": [
                        {
                            "model_tier": "high",
                            "objective": "Explain the mechanism and design an experiment with a falsifier.",
                            "input_refs": ["ev_signal"],
                            "required_output_fields": ["mechanism", "experiment", "falsifier"],
                            "scope_limits": ["Use shared context only."],
                            "non_goals": ["Do not invent evidence."],
                            "success_criteria": ["Return every required output."],
                            "allowed_tools": ["read"],
                        }
                    ],
                }
            ],
        },
        shared_context=shared_context,
    )

    assert compiled["phases"][0]["tasks"][0]["worker_agent_id"] == "complete_worker"


def test_workflow_compiler_blocks_malformed_tasks_instead_of_dropping_them() -> None:
    shared_context = {
        "context_id": "ctx_compile_malformed",
        "evidence_ids": ["ev_signal"],
        "worker_registry": {
            "source_coverage_agent": {
                "model_tier": "high",
                "allowed_tools": ["read"],
                "output_fields": ["coverage_gaps"],
            }
        },
    }
    compiled = compile_agent_workflow(
        {
            "workflow_id": "wf_malformed",
            "phases": [{"phase_id": "coverage", "tasks": ["not-a-task-packet"]}],
        },
        shared_context=shared_context,
    )

    assert compiled["task_count"] == 1
    assert compiled["compilation"]["status"] == "blocked"
    assert "malformed_task_packet" in compiled["compilation"]["blockers"]


def test_workflow_compiler_clears_stale_compile_blockers_after_repair() -> None:
    shared_context = {
        "context_id": "ctx_compile_repaired",
        "evidence_ids": ["ev_signal"],
        "worker_registry": {
            "paper_research_agent": {
                "model_tier": "high",
                "allowed_tools": ["read"],
                "output_fields": ["paper_lineage"],
            }
        },
    }
    task = {
        "task_id": "task_repaired",
        "worker_agent_id": "paper_research_agent",
        "model_tier": "high",
        "objective": "Build paper lineage.",
        "input_refs": ["ev_signal"],
        "required_output_fields": ["paper_lineage"],
        "scope_limits": ["Use shared context only."],
        "non_goals": ["Do not invent citations."],
        "success_criteria": ["Return paper lineage."],
        "allowed_tools": ["read"],
        "_compile_blockers": ["worker_assignment_no_match"],
    }
    compiled = compile_agent_workflow(
        {"workflow_id": "wf_repaired", "phases": [{"phase_id": "paper", "tasks": [task]}]},
        shared_context=shared_context,
    )

    repaired = compiled["phases"][0]["tasks"][0]
    assert "_compile_blockers" not in repaired
    assert validate_task_packet(repaired, shared_context=shared_context)["status"] == "pass"


def test_workflow_compiler_fails_closed_when_worker_assignment_is_ambiguous() -> None:
    shared_context = {
        "context_id": "ctx_compile_ambiguous",
        "evidence_ids": ["ev_signal"],
        "worker_registry": {
            "worker_alpha": {
                "model_tier": "high",
                "allowed_tools": ["read"],
                "task_patterns": ["lineage"],
                "output_fields": ["lineage_edges"],
            },
            "worker_beta": {
                "model_tier": "high",
                "allowed_tools": ["read"],
                "task_patterns": ["lineage"],
                "output_fields": ["lineage_edges"],
            },
        },
    }
    workflow = {
        "workflow_id": "wf_ambiguous",
        "context_id": shared_context["context_id"],
        "description": "Ambiguous worker assignment must stop safely.",
        "phases": [
            {
                "phase_id": "lineage",
                "tasks": [
                    {
                        "model_tier": "high",
                        "objective": "Build a lineage map.",
                        "input_refs": ["ev_signal"],
                        "required_output_fields": ["lineage_edges"],
                        "scope_limits": ["Use shared context only."],
                        "non_goals": ["Do not invent citations."],
                        "success_criteria": ["Return typed lineage edges."],
                    }
                ],
            }
        ],
        "phase_count": 1,
        "task_count": 1,
    }

    compiled = compile_agent_workflow(workflow, shared_context=shared_context)
    task = compiled["phases"][0]["tasks"][0]

    assert "worker_agent_id" not in task
    assert "worker_assignment_ambiguous" in task["_compile_blockers"]
    assert compiled["compilation"]["status"] == "blocked"


def test_workflow_compiler_preserves_fully_specified_task() -> None:
    shared_context = {
        "context_id": "ctx_compile_preserve",
        "evidence_ids": ["ev_signal"],
        "worker_registry": {
            "paper_research_agent": {
                "model_tier": "high",
                "allowed_tools": ["read", "search"],
                "task_patterns": ["paper lineage"],
                "output_fields": ["paper_lineage"],
            }
        },
    }
    task = {
        "task_id": "task_explicit",
        "worker_agent_id": "paper_research_agent",
        "model_tier": "high",
        "objective": "Build a paper lineage.",
        "input_refs": ["ev_signal"],
        "required_output_fields": ["paper_lineage"],
        "scope_limits": ["Use shared context only."],
        "non_goals": ["Do not invent citations."],
        "success_criteria": ["Return typed lineage edges."],
        "allowed_tools": ["read", "search"],
    }
    workflow = {
        "workflow_id": "wf_preserve",
        "context_id": shared_context["context_id"],
        "description": "Keep explicit packets intact.",
        "phases": [{"phase_id": "paper", "tasks": [task]}],
        "phase_count": 1,
        "task_count": 1,
    }

    compiled = compile_agent_workflow(workflow, shared_context=shared_context)

    assert compiled["phases"][0]["tasks"][0] == task
    assert compiled["compilation"]["events"] == []


def test_workflow_compiler_reassigns_explicit_worker_that_conflicts_with_capability_signature() -> None:
    shared_context = {
        "context_id": "ctx_compile_reassign",
        "evidence_ids": ["ev_signal"],
        "worker_registry": {
            "trace_debug_agent": {
                "model_tier": "mid",
                "allowed_tools": ["read"],
                "task_patterns": ["execution trace", "runtime failure"],
                "output_fields": ["trace_findings"],
            },
            "mid_extraction_worker": {
                "model_tier": "mid",
                "allowed_tools": ["read"],
                "task_patterns": ["terminology crosswalk", "mechanism extraction"],
                "output_fields": [
                    "source_record_map",
                    "mechanism_claims",
                    "evaluation_claims",
                    "terminology_crosswalk",
                    "mechanism_comparison",
                ],
            },
        },
    }
    workflow = {
        "workflow_id": "wf_reassign",
        "phases": [
            {
                "phase_id": "mechanism",
                "tasks": [
                    {
                        "worker_agent_id": "trace_debug_agent",
                        "model_tier": "mid",
                        "objective": "Build a claim-level terminology and mechanism crosswalk.",
                        "input_refs": ["ev_signal"],
                        "required_output_fields": [
                            "context_receipt",
                            "source_record_map",
                            "mechanism_claims",
                            "evaluation_claims",
                            "terminology_crosswalk",
                            "mechanism_comparison",
                            "evidence_ids",
                            "uncertainty",
                        ],
                        "scope_limits": ["Use shared context only."],
                        "non_goals": ["Do not debug runtime failures."],
                        "success_criteria": ["Separate mechanism claims from evaluation claims."],
                        "allowed_tools": ["read"],
                    }
                ],
            }
        ],
    }

    compiled = compile_agent_workflow(workflow, shared_context=shared_context)
    task = compiled["phases"][0]["tasks"][0]

    assert task["worker_agent_id"] == "mid_extraction_worker"
    assert compiled["compilation"]["status"] == "pass"
    assert compiled["compilation"]["events"][0]["worker_assignment_status"] == "reassigned"
    assert compiled["compilation"]["events"][0]["original_worker_agent_id"] == "trace_debug_agent"


def test_workflow_compiler_keeps_build_worker_for_prototype_blueprint_repair() -> None:
    config = json.loads(Path("config/research-agents.yaml").read_text(encoding="utf-8"))
    input_refs = [
        "research_action_20727b5244478385b24a",
        "chunk_4fc60a2a01bdc5b3",
        "chunk_fd695469f2e5f2f9",
        "chunk_0e68a65fe4324396",
        "research_hypothesis_721fb6e46b982fe1",
        "method_pattern_7fbfbb81a6951ba5",
    ]
    task = {
        "task_id": "repair_av_aivat_blueprint_grounding_v1",
        "worker_agent_id": "research_do_build_worker",
        "model_tier": "high",
        "objective": (
            "Revise the existing proposal-only AV-AIVAT claim-boundary prototype blueprint "
            "so its context provenance, full-text claim support, identifiers, artifact "
            "accounting, and validator guarantees are internally auditable while preserving "
            "the bounded lane contract and exact prototype_build_blueprint artifact type."
        ),
        "input_refs": input_refs,
        "required_output_fields": [
            "context_receipt",
            "action_id",
            "execution_summary",
            "outputs",
            "new_questions",
            "next_actions",
            "uncertainties",
            "stop_or_continue",
            "evidence_ids",
        ],
        "scope_limits": [
            "Use only the same shared context and explicitly allocated input references.",
            "Remain in proposal_only mode; no code execution or active configuration changes.",
            "Preserve exactly one output artifact with artifact_type prototype_build_blueprint.",
            "Retain the three-anchor v1 semantic smoke-test objective and registered action ID.",
        ],
        "non_goals": [
            "Do not perform or claim empirical AIVAT, confidence-sequence, coverage, cost, or novelty validation.",
            "Do not acquire or invent additional sources.",
            "Do not add full-analysis dimensions such as cross-lane synthesis, method transfer, or personal research fit.",
            "Do not broaden the classifier beyond evidence-supported classes merely to make the blueprint appear more comprehensive.",
        ],
        "success_criteria": [
            "The output includes a context_receipt that records whether each allocated chunk was actually available and consulted.",
            "Every retained full-text-specific claim has an exact evidence anchor from an available chunk; unsupported claims are removed or explicitly downgraded.",
            "All undefined aliases and unsupported license metadata are removed or replaced by registered identifiers and bounded uncertainties.",
            "The artifact count is internally consistent across the manifest, build sequence, and run_outputs.",
            "The validator either independently pins contract and promotion-scope invariants or the surrounding claims are narrowed to the guarantees the validator actually implements.",
            "All original required fields, exact artifact type, proposal-only status, interfaces, runnable slice, validation command, stop conditions, evidence IDs, and non-production scope remain intact.",
        ],
    }
    shared_context = {
        "context_id": "ctx_build_repair",
        "evidence_ids": input_refs,
        "worker_registry": config["worker_registry"],
    }

    compiled = compile_agent_workflow(
        {"workflow_id": "wf_build_repair", "phases": [{"phase_id": "repair", "tasks": [task]}]},
        shared_context=shared_context,
    )

    compiled_task = compiled["phases"][0]["tasks"][0]
    assert compiled_task["worker_agent_id"] == "research_do_build_worker"
    assert compiled["compilation"]["status"] == "pass"
    assert compiled["compilation"]["events"] == []


def test_semantic_critic_dispatches_shared_context_workers_and_merges_results(tmp_path: Path) -> None:
    shared_context = build_agent_shared_context(
        agent_id="research_problem_reframer_agent",
        task="Reframe signal.",
        run_id="semantic_dispatch_test",
        evidence_pack={
            "topic": {"id": "topic_proof_search", "title": "Proof search"},
            "evidence_ids": ["ev_signal", "ev_paper"],
            "allowed_scope": ["formal reasoning", "optimizer transfer"],
            "non_goals": ["Do not summarize media reaction."],
            "worker_registry": {
                "method_transfer_agent": {
                    "model_tier": "high",
                    "allowed_tools": ["read"],
                }
            },
        },
        output_contract={"summary": "string", "invention_hypotheses": "list"},
    )
    calls: list[dict[str, Any]] = []

    def fake_agent(*, task: str, feedback: dict[str, Any] | None, attempt: int) -> dict[str, Any]:
        return {
            "summary": "This output has enough length and structure to pass the deterministic gate, but it still needs semantic review and worker expansion into mechanisms and experiments.",
            "invention_hypotheses": [{"title": "Verifier quality controls transfer", "test": "ablate verifier"}],
        }

    def fake_critic(*, payload: dict[str, Any], shared_context: dict[str, Any], deterministic_quality: dict[str, Any], attempt: int) -> dict[str, Any]:
        return {
            "status": "needs_dispatch",
            "semantic_score": 0.52,
            "critic_findings": ["Needs method-transfer worker detail."],
            "dispatch_tasks": [
                {
                    "task_id": "task_method_transfer",
                    "worker_agent_id": "method_transfer_agent",
                    "model_tier": "high",
                    "objective": "Add concrete method-transfer mechanisms.",
                    "input_refs": ["ev_signal", "ev_paper"],
                    "required_output_fields": ["summary", "method_transfers"],
                    "scope_limits": ["Use shared evidence only."],
                    "non_goals": ["Do not create new tasks."],
                    "success_criteria": ["Return at least one evidence-linked transfer."],
                }
            ],
        }

    def fake_worker(*, task_packet: dict[str, Any], shared_context: dict[str, Any], attempt: int) -> dict[str, Any]:
        calls.append(task_packet)
        return {
            "context_id": shared_context["context_id"],
            "task_id": task_packet["task_id"],
            "evidence_ids": ["ev_signal"],
            "claim_type": "inference",
            "uncertainty": "medium",
            "summary": "Proof verifier loops can transfer to optimizer candidate filtering.",
            "method_transfers": [{"source": "proof verifier", "target": "optimizer candidate filter"}],
        }

    result = run_agent_quality_loop(
        agent_id="research_problem_reframer_agent",
        task="Reframe signal.",
        required_fields=["summary", "invention_hypotheses"],
        artifact_dir=tmp_path,
        run_id="semantic_dispatch_test",
        generate=fake_agent,
        shared_context=shared_context,
        semantic_critic=fake_critic,
        worker_generate=fake_worker,
        min_total_text_chars=120,
    )

    assert result["_quality"]["status"] == "pass"
    assert result["_quality"]["semantic_score"] >= 0.7
    assert result["_quality"]["semantic_status"] == "pass_after_dispatch"
    assert calls[0]["worker_agent_id"] == "method_transfer_agent"
    assert result["_dispatch"]["worker_outputs"][0]["context_id"] == shared_context["context_id"]
    trace = (tmp_path / "agent-dispatch" / f"{shared_context['context_id']}.jsonl").read_text(encoding="utf-8")
    assert "agent_dispatch.worker_completed" in trace


def test_semantic_critic_can_run_workflow_plan_phases_and_record_plan(tmp_path: Path) -> None:
    shared_context = build_agent_shared_context(
        agent_id="research_problem_reframer_agent",
        task="Deepen analysis.",
        run_id="workflow_plan_test",
        evidence_pack={
            "evidence_ids": ["ev_signal", "ev_paper"],
            "workflow_policy": {"max_dispatch_tasks": 4, "max_phases": 3},
            "worker_registry": {
                "source_coverage_agent": {"model_tier": "mid", "allowed_tools": ["read", "search"]},
                "experiment_designer_agent": {"model_tier": "high", "allowed_tools": ["read"]},
            },
        },
        output_contract={"summary": "string", "invention_hypotheses": "list"},
    )
    executed: list[tuple[str, str]] = []

    def fake_agent(*, task: str, feedback: dict[str, Any] | None, attempt: int) -> dict[str, Any]:
        return {
            "summary": "This deterministic-pass answer is a placeholder that should be deepened by a scripted workflow plan with source coverage and experiment design phases.",
            "invention_hypotheses": [{"title": "Workflow repair improves depth"}],
        }

    def fake_critic(*, payload: dict[str, Any], shared_context: dict[str, Any], deterministic_quality: dict[str, Any], attempt: int) -> dict[str, Any]:
        return {
            "status": "needs_dispatch",
            "semantic_score": 0.55,
            "critic_findings": ["Use a Claude Code style workflow plan: phase tasks, scoped tools, then merge."],
            "workflow_plan": {
                "workflow_id": "wf_deepen_signal",
                "description": "Cross-check source coverage, then design an experiment.",
                "phases": [
                    {
                        "phase_id": "coverage",
                        "tasks": [
                            {
                                "task_id": "task_source_coverage",
                                "worker_agent_id": "source_coverage_agent",
                                "model_tier": "mid",
                                "objective": "Find missing source angles.",
                                "input_refs": ["ev_signal"],
                                "required_output_fields": ["coverage_gaps"],
                                "scope_limits": ["Use public evidence only."],
                                "non_goals": ["Do not synthesize final report."],
                                "success_criteria": ["List concrete missing evidence."],
                                "allowed_tools": ["read", "search"],
                            }
                        ],
                    },
                    {
                        "phase_id": "experiment",
                        "tasks": [
                            {
                                "task_id": "task_experiment_design",
                                "worker_agent_id": "experiment_designer_agent",
                                "model_tier": "high",
                                "objective": "Turn the idea into a smoke-test experiment.",
                                "input_refs": ["ev_paper"],
                                "required_output_fields": ["experiment_blueprint"],
                                "scope_limits": ["Use shared context only."],
                                "non_goals": ["Do not invent datasets."],
                                "success_criteria": ["Specify data, code, metric, and failure mode."],
                                "allowed_tools": ["read"],
                            }
                        ],
                    },
                ],
            },
        }

    def fake_worker(*, task_packet: dict[str, Any], shared_context: dict[str, Any], attempt: int) -> dict[str, Any]:
        executed.append((task_packet["phase_id"], task_packet["task_id"]))
        output = {
            "context_id": shared_context["context_id"],
            "task_id": task_packet["task_id"],
            "evidence_ids": task_packet["input_refs"],
            "claim_type": "analysis",
            "uncertainty": "medium",
        }
        if task_packet["task_id"] == "task_source_coverage":
            output["coverage_gaps"] = ["Need one lab source and one paper-index source."]
        else:
            output["experiment_blueprint"] = {
                "data": "fixture dataset",
                "code": "minimal runner",
                "metric": "pass-rate delta",
                "failure_mode": "verifier false positives",
            }
        return output

    result = run_agent_quality_loop(
        agent_id="research_problem_reframer_agent",
        task="Deepen analysis.",
        required_fields=["summary", "invention_hypotheses"],
        artifact_dir=tmp_path,
        run_id="workflow_plan_test",
        generate=fake_agent,
        shared_context=shared_context,
        semantic_critic=fake_critic,
        worker_generate=fake_worker,
        min_total_text_chars=120,
    )

    workflow_path = tmp_path / "agent-workflow" / f"{shared_context['context_id']}.json"
    workflow = json.loads(workflow_path.read_text(encoding="utf-8"))
    assert result["_quality"]["status"] == "pass"
    assert result["_quality"]["semantic_status"] == "pass_after_dispatch"
    assert executed == [("coverage", "task_source_coverage"), ("experiment", "task_experiment_design")]
    assert workflow["workflow_id"] == "wf_deepen_signal"
    assert workflow["task_count"] == 2
    assert result["_dispatch"]["worker_outputs"][1]["task_id"] == "task_experiment_design"


def test_multiphase_dispatch_admits_prior_worker_output_into_later_context_pack(tmp_path: Path) -> None:
    shared_context = build_agent_shared_context(
        agent_id="research_problem_reframer_agent",
        task="Deepen one topic through source audit and synthesis.",
        run_id="phase_context_admission_test",
        evidence_pack={
            "evidence_ids": ["ev_signal"],
            "document_chunks": [
                {
                    "chunk_id": "chunk_signal",
                    "document_id": "doc_signal",
                    "text": "The original source describes an autoresearch workflow.",
                    "source_type": "official_blog",
                    "evidence_ids": ["ev_signal"],
                }
            ],
            "workflow_policy": {
                "max_dispatch_tasks": 4,
                "max_phases": 3,
                "context_allocation": {
                    "enabled": True,
                    "require_receipt": False,
                    "max_chars": 12_000,
                    "max_chunks": 12,
                },
            },
            "worker_registry": {
                "source_coverage_agent": {"model_tier": "high", "allowed_tools": ["read"]},
                "neutral_frontier_researcher_baseline": {"model_tier": "high", "allowed_tools": ["read"]},
            },
        },
        output_contract={"summary": "string", "invention_hypotheses": "list"},
    )
    synthesis_context_packs: list[dict[str, Any]] = []

    def fake_agent(*, task: str, feedback: dict[str, Any] | None, attempt: int) -> dict[str, Any]:
        return {
            "summary": "The initial candidate needs a source audit before a neutral synthesis can be trusted.",
            "invention_hypotheses": [{"title": "Central phase admission prevents disconnected workers."}],
        }

    def fake_critic(*, payload: dict[str, Any], **_: Any) -> dict[str, Any]:
        return {
            "status": "needs_dispatch",
            "semantic_score": 0.55,
            "critic_findings": ["Audit sources, then synthesize from the admitted audit."],
            "workflow_plan": {
                "workflow_id": "wf_phase_context_admission",
                "phases": [
                    {
                        "phase_id": "source_audit",
                        "tasks": [
                            {
                                "task_id": "task_source_audit",
                                "worker_agent_id": "source_coverage_agent",
                                "model_tier": "high",
                                "objective": "Audit source coverage.",
                                "input_refs": ["ev_signal"],
                                "required_output_fields": ["coverage_gaps"],
                                "scope_limits": ["Use shared evidence."],
                                "non_goals": ["Do not synthesize."],
                                "success_criteria": ["Return concrete gaps."],
                                "allowed_tools": ["read"],
                            }
                        ],
                    },
                    {
                        "phase_id": "synthesis",
                        "tasks": [
                            {
                                "task_id": "task_synthesis",
                                "worker_agent_id": "neutral_frontier_researcher_baseline",
                                "model_tier": "high",
                                "objective": "Synthesize after reading the accepted source audit.",
                                "input_refs": ["ev_signal"],
                                "required_output_fields": ["synthesis"],
                                "scope_limits": ["Use shared evidence and admitted prior phase outputs."],
                                "non_goals": ["Do not treat derived analysis as a primary source."],
                                "success_criteria": ["Cite what the source audit changed."],
                                "allowed_tools": ["read"],
                            }
                        ],
                    },
                ],
            },
        }

    def fake_worker(*, task_packet: dict[str, Any], shared_context: dict[str, Any], attempt: int) -> dict[str, Any]:
        output = {
            "context_id": shared_context["context_id"],
            "task_id": task_packet["task_id"],
            "evidence_ids": ["ev_signal"],
            "claim_type": "analysis",
            "uncertainty": "medium",
        }
        if task_packet["task_id"] == "task_source_audit":
            output["coverage_gaps"] = ["Missing an independent reproduction source."]
        else:
            synthesis_context_packs.append(task_packet["context_pack"])
            output["synthesis"] = "The admitted audit shows that replication evidence is still missing."
        return output

    result = run_agent_quality_loop(
        agent_id="research_problem_reframer_agent",
        task="Deepen one topic through source audit and synthesis.",
        required_fields=["summary", "invention_hypotheses"],
        artifact_dir=tmp_path,
        run_id="phase_context_admission_test",
        generate=fake_agent,
        shared_context=shared_context,
        semantic_critic=fake_critic,
        worker_generate=fake_worker,
        min_total_text_chars=100,
    )

    assert result["_quality"]["status"] == "pass"
    assert len(synthesis_context_packs) == 1
    derived = [
        chunk
        for chunk in synthesis_context_packs[0]["included_chunks"]
        if chunk.get("source_type") == "derived_analysis"
    ]
    assert len(derived) == 1
    assert derived[0]["document_id"] == "agent-worker-output:task_source_audit"
    assert "Missing an independent reproduction source" in derived[0]["text"]
    assert derived[0]["evidence_ids"] == ["ev_signal"]


def test_semantic_dispatch_runs_same_phase_workers_in_parallel_when_enabled(tmp_path: Path) -> None:
    shared_context = build_agent_shared_context(
        agent_id="research_problem_reframer_agent",
        task="Deepen analysis in parallel.",
        run_id="parallel_workflow_test",
        evidence_pack={
            "evidence_ids": ["ev_signal", "ev_paper", "ev_repo"],
            "workflow_policy": {"execution": "phase_parallel", "max_concurrent_workers": 3, "max_dispatch_tasks": 6, "max_phases": 2},
            "worker_registry": {
                "source_coverage_agent": {"model_tier": "mid", "allowed_tools": ["read"]},
                "method_transfer_agent": {"model_tier": "high", "allowed_tools": ["read"]},
                "experiment_designer_agent": {"model_tier": "high", "allowed_tools": ["read"]},
            },
        },
        output_contract={"summary": "string", "invention_hypotheses": "list"},
    )
    active = 0
    max_active = 0
    lock = threading.Lock()

    def fake_agent(*, task: str, feedback: dict[str, Any] | None, attempt: int) -> dict[str, Any]:
        return {
            "summary": "This answer passes the deterministic gate but requires parallel source, method, and experiment workers to add research depth.",
            "invention_hypotheses": [{"title": "Parallel shared-context workers can improve depth without context drift."}],
        }

    def fake_critic(*, payload: dict[str, Any], shared_context: dict[str, Any], deterministic_quality: dict[str, Any], attempt: int) -> dict[str, Any]:
        tasks = []
        for task_id, worker_id, field, ref in [
            ("task_source", "source_coverage_agent", "coverage_gaps", "ev_signal"),
            ("task_method", "method_transfer_agent", "method_transfers", "ev_paper"),
            ("task_experiment", "experiment_designer_agent", "experiment_blueprint", "ev_repo"),
        ]:
            tasks.append(
                {
                    "task_id": task_id,
                    "worker_agent_id": worker_id,
                    "model_tier": "high" if worker_id != "source_coverage_agent" else "mid",
                    "objective": f"Fill {field}.",
                    "input_refs": [ref],
                    "required_output_fields": [field],
                    "scope_limits": ["Use shared context only."],
                    "non_goals": ["Do not create new tasks."],
                    "success_criteria": [f"Return {field} with evidence ids."],
                    "allowed_tools": ["read"],
                }
            )
        return {
            "status": "needs_dispatch",
            "semantic_score": 0.54,
            "critic_findings": ["Run same-phase workers in parallel."],
            "workflow_plan": {"workflow_id": "wf_parallel_repair", "phases": [{"phase_id": "repair", "tasks": tasks}]},
        }

    def fake_worker(*, task_packet: dict[str, Any], shared_context: dict[str, Any], attempt: int) -> dict[str, Any]:
        nonlocal active, max_active
        with lock:
            active += 1
            max_active = max(max_active, active)
        time.sleep(0.05)
        with lock:
            active -= 1
        field = task_packet["required_output_fields"][0]
        return {
            "context_id": shared_context["context_id"],
            "task_id": task_packet["task_id"],
            "evidence_ids": task_packet["input_refs"],
            "claim_type": "analysis",
            "uncertainty": "medium",
            field: {"detail": f"{field} output"},
        }

    result = run_agent_quality_loop(
        agent_id="research_problem_reframer_agent",
        task="Deepen analysis in parallel.",
        required_fields=["summary", "invention_hypotheses"],
        artifact_dir=tmp_path,
        run_id="parallel_workflow_test",
        generate=fake_agent,
        shared_context=shared_context,
        semantic_critic=fake_critic,
        worker_generate=fake_worker,
        min_total_text_chars=100,
    )

    assert result["_quality"]["status"] == "pass"
    assert result["_dispatch"]["execution"] == "phase_parallel"
    assert result["_dispatch"]["max_concurrent_workers"] == 3
    assert max_active >= 2
    trace = (tmp_path / "agent-dispatch" / f"{shared_context['context_id']}.jsonl").read_text(encoding="utf-8")
    assert '"execution": "phase_parallel"' in trace


def test_semantic_dispatch_respects_provider_capacity_pools(tmp_path: Path) -> None:
    shared_context = build_agent_shared_context(
        agent_id="research_problem_reframer_agent",
        task="Deepen analysis while respecting provider capacity.",
        run_id="provider_capacity_test",
        evidence_pack={
            "evidence_ids": ["ev_signal", "ev_paper", "ev_repo", "ev_review"],
            "workflow_policy": {
                "execution": "phase_parallel",
                "max_concurrent_workers": 4,
                "provider_concurrency": {
                    "cpa_chatgpt": 1,
                    "vertex_gemini": 2,
                },
                "max_dispatch_tasks": 8,
                "max_phases": 2,
            },
            "worker_registry": {
                "paper_research_agent": {
                    "model_tier": "high",
                    "allowed_tools": ["read"],
                    "capacity_pool": "cpa_chatgpt",
                },
                "method_transfer_agent": {
                    "model_tier": "high",
                    "allowed_tools": ["read"],
                    "capacity_pool": "cpa_chatgpt",
                },
                "gemini_external_research_reviewer": {
                    "model_tier": "gemini",
                    "allowed_tools": ["read"],
                    "capacity_pool": "vertex_gemini",
                },
                "gemini_cheap_scan_reviewer": {
                    "model_tier": "gemini",
                    "allowed_tools": ["read"],
                    "capacity_pool": "vertex_gemini",
                },
            },
        },
        output_contract={"summary": "string", "invention_hypotheses": "list"},
    )
    active_by_pool = {"cpa_chatgpt": 0, "vertex_gemini": 0}
    max_active_by_pool = {"cpa_chatgpt": 0, "vertex_gemini": 0}
    total_active = 0
    max_total_active = 0
    lock = threading.Lock()

    def fake_agent(*, task: str, feedback: dict[str, Any] | None, attempt: int) -> dict[str, Any]:
        return {
            "summary": (
                "This deterministic candidate is deliberately sent to four shared-context workers so the "
                "dispatcher can prove that provider capacity is enforced without disabling useful parallelism."
            ),
            "invention_hypotheses": [{"title": "Capacity pools prevent avoidable provider fallback failures."}],
        }

    task_specs = [
        ("task_paper", "paper_research_agent", "paper_findings", "ev_paper"),
        ("task_transfer", "method_transfer_agent", "method_transfers", "ev_signal"),
        ("task_review", "gemini_external_research_reviewer", "external_review", "ev_review"),
        ("task_scan", "gemini_cheap_scan_reviewer", "scan_findings", "ev_repo"),
    ]

    def fake_critic(*, payload: dict[str, Any], **_: Any) -> dict[str, Any]:
        if payload.get("_dispatch"):
            return {
                "status": "pass",
                "semantic_score": 0.93,
                "critic_findings": ["Provider-bounded workers completed with valid shared-context outputs."],
                "dispatch_tasks": [],
            }
        return {
            "status": "needs_dispatch",
            "semantic_score": 0.55,
            "critic_findings": ["Run bounded workers."],
            "workflow_plan": {
                "workflow_id": "wf_provider_capacity",
                "phases": [
                    {
                        "phase_id": "research",
                        "tasks": [
                            {
                                "task_id": task_id,
                                "worker_agent_id": worker_id,
                                "model_tier": "gemini" if worker_id.startswith("gemini_") else "high",
                                "objective": f"Produce {field}.",
                                "input_refs": [ref],
                                "required_output_fields": [field],
                                "scope_limits": ["Use shared context only."],
                                "non_goals": ["Do not create new tasks."],
                                "success_criteria": [f"Return {field} with evidence IDs."],
                                "allowed_tools": ["read"],
                            }
                            for task_id, worker_id, field, ref in task_specs
                        ],
                    }
                ],
            },
        }

    def fake_worker(*, task_packet: dict[str, Any], shared_context: dict[str, Any], attempt: int) -> dict[str, Any]:
        nonlocal total_active, max_total_active
        worker = shared_context["worker_registry"][task_packet["worker_agent_id"]]
        pool = worker["capacity_pool"]
        with lock:
            active_by_pool[pool] += 1
            max_active_by_pool[pool] = max(max_active_by_pool[pool], active_by_pool[pool])
            total_active += 1
            max_total_active = max(max_total_active, total_active)
        time.sleep(0.06)
        with lock:
            active_by_pool[pool] -= 1
            total_active -= 1
        field = task_packet["required_output_fields"][0]
        return {
            "context_id": shared_context["context_id"],
            "task_id": task_packet["task_id"],
            "evidence_ids": task_packet["input_refs"],
            "claim_type": "analysis",
            "uncertainty": "medium",
            field: {"detail": f"{field} output"},
        }

    result = run_agent_quality_loop(
        agent_id="research_problem_reframer_agent",
        task="Deepen analysis while respecting provider capacity.",
        required_fields=["summary", "invention_hypotheses"],
        artifact_dir=tmp_path,
        run_id="provider_capacity_test",
        generate=fake_agent,
        shared_context=shared_context,
        semantic_critic=fake_critic,
        worker_generate=fake_worker,
        min_total_text_chars=100,
    )

    assert result["_quality"]["status"] == "pass"
    assert max_active_by_pool["cpa_chatgpt"] == 1
    assert max_active_by_pool["vertex_gemini"] == 2
    assert max_total_active >= 2
    assert result["_dispatch"]["provider_concurrency"] == {
        "cpa_chatgpt": 1,
        "vertex_gemini": 2,
    }
    trace = (tmp_path / "agent-dispatch" / f"{shared_context['context_id']}.jsonl").read_text(encoding="utf-8")
    assert '"event": "agent_dispatch.capacity_acquired"' in trace
    assert '"capacity_pool": "cpa_chatgpt"' in trace


def test_semantic_dispatch_retries_only_failed_worker_with_revision_requirements(tmp_path: Path) -> None:
    shared_context = build_agent_shared_context(
        agent_id="research_problem_reframer_agent",
        task="Deepen analysis without repeating successful workers.",
        run_id="targeted_worker_retry_test",
        evidence_pack={
            "evidence_ids": ["ev_signal", "ev_person"],
            "workflow_policy": {
                "execution": "phase_parallel",
                "max_concurrent_workers": 2,
                "max_dispatch_tasks": 4,
                "max_phases": 2,
                "max_worker_attempts": 2,
            },
            "worker_registry": {
                "source_coverage_agent": {"model_tier": "high", "allowed_tools": ["read"]},
                "people_graph_agent": {"model_tier": "high", "allowed_tools": ["read"]},
            },
        },
        output_contract={"summary": "string", "invention_hypotheses": "list"},
    )
    calls: list[tuple[str, int, list[str]]] = []

    def fake_agent(*, task: str, feedback: dict[str, Any] | None, attempt: int) -> dict[str, Any]:
        return {
            "summary": (
                "This grounded analysis contains enough deterministic detail to reach semantic review, while "
                "the critic still needs two scoped workers to complete source coverage and the people graph."
            ),
            "invention_hypotheses": [{"title": "Targeted retries preserve successful worker results."}],
        }

    def fake_critic(**_: Any) -> dict[str, Any]:
        def packet(task_id: str, worker_id: str, field: str, ref: str) -> dict[str, Any]:
            return {
                "task_id": task_id,
                "worker_agent_id": worker_id,
                "model_tier": "high",
                "objective": f"Produce {field}.",
                "input_refs": [ref],
                "required_output_fields": [field],
                "scope_limits": ["Use shared evidence only."],
                "non_goals": ["Do not synthesize the final report."],
                "success_criteria": [f"Return {field} with evidence IDs."],
                "allowed_tools": ["read"],
            }

        return {
            "status": "needs_dispatch",
            "semantic_score": 0.5,
            "critic_findings": ["Complete coverage and people/lab graph fields."],
            "workflow_plan": {
                "workflow_id": "wf_targeted_retry",
                "phases": [
                    {
                        "phase_id": "research",
                        "tasks": [
                            packet("task_coverage", "source_coverage_agent", "coverage_gaps", "ev_signal"),
                            packet("task_people", "people_graph_agent", "lab_and_affiliation_nodes", "ev_person"),
                        ],
                    }
                ],
            },
        }

    def fake_worker(*, task_packet: dict[str, Any], shared_context: dict[str, Any], attempt: int) -> dict[str, Any]:
        worker_attempt = int(task_packet.get("worker_attempt") or 1)
        requirements = list(task_packet.get("revision_requirements") or [])
        calls.append((task_packet["task_id"], worker_attempt, requirements))
        output = {
            "context_id": shared_context["context_id"],
            "task_id": task_packet["task_id"],
            "evidence_ids": task_packet["input_refs"],
            "claim_type": "analysis",
            "uncertainty": "medium",
        }
        if task_packet["task_id"] == "task_coverage":
            output["coverage_gaps"] = ["Add one first-party implementation source."]
        elif worker_attempt >= 2:
            output["lab_and_affiliation_nodes"] = [
                {"person": "researcher", "affiliation": "verified lab", "evidence_id": "ev_person"}
            ]
        return output

    result = run_agent_quality_loop(
        agent_id="research_problem_reframer_agent",
        task="Deepen analysis without repeating successful workers.",
        required_fields=["summary", "invention_hypotheses"],
        artifact_dir=tmp_path,
        run_id="targeted_worker_retry_test",
        generate=fake_agent,
        shared_context=shared_context,
        semantic_critic=fake_critic,
        worker_generate=fake_worker,
        max_attempts=1,
        min_total_text_chars=100,
    )

    assert result["_quality"]["status"] == "pass"
    assert [call[0] for call in calls].count("task_coverage") == 1
    assert [call[0] for call in calls].count("task_people") == 2
    retry_call = next(call for call in calls if call[0] == "task_people" and call[1] == 2)
    assert "missing_worker_field:lab_and_affiliation_nodes" in retry_call[2]
    trace = (tmp_path / "agent-dispatch" / f"{shared_context['context_id']}.jsonl").read_text(encoding="utf-8")
    assert "agent_dispatch.worker_retry_scheduled" in trace


def test_worker_output_aliases_are_normalized_without_a_second_model_call(tmp_path: Path) -> None:
    shared_context = build_agent_shared_context(
        agent_id="research_problem_reframer_agent",
        task="Acquire missing primary sources.",
        run_id="worker_output_alias_test",
        evidence_pack={
            "evidence_ids": ["ev_signal"],
            "workflow_policy": {
                "max_dispatch_tasks": 2,
                "max_phases": 1,
                "max_worker_attempts": 2,
            },
            "worker_registry": {
                "research_do_source_worker": {
                    "model_tier": "high",
                    "allowed_tools": ["read", "search"],
                    "output_aliases": {
                        "search_log": ["query_log"],
                        "source_acquisition_table": ["acquisition_manifest"],
                        "candidate_only_sources": ["primary_source_candidates"],
                        "negative_results": ["not_found_items"],
                        "remaining_gaps": ["context_request"],
                    },
                }
            },
        },
        output_contract={"summary": "string"},
    )
    worker_calls: list[int] = []

    def fake_agent(*, task: str, feedback: dict[str, Any] | None, attempt: int) -> dict[str, Any]:
        return {"summary": "The initial analysis needs one bounded source-acquisition worker."}

    def fake_critic(**_: Any) -> dict[str, Any]:
        return {
            "status": "needs_dispatch",
            "semantic_score": 0.5,
            "critic_findings": ["Acquire primary evidence."],
            "dispatch_tasks": [
                {
                    "task_id": "task_acquire_sources",
                    "worker_agent_id": "research_do_source_worker",
                    "model_tier": "high",
                    "objective": "Acquire sources and retain unadmitted URLs as candidates.",
                    "input_refs": ["ev_signal"],
                    "required_output_fields": [
                        "search_log",
                        "source_acquisition_table",
                        "candidate_only_sources",
                        "negative_results",
                        "remaining_gaps",
                    ],
                    "scope_limits": ["Use public sources."],
                    "non_goals": ["Do not invent evidence IDs."],
                    "success_criteria": ["Return a traceable acquisition ledger."],
                    "allowed_tools": ["read", "search"],
                }
            ],
        }

    def fake_worker(*, task_packet: dict[str, Any], shared_context: dict[str, Any], attempt: int) -> dict[str, Any]:
        worker_calls.append(int(task_packet["worker_attempt"]))
        return {
            "context_id": shared_context["context_id"],
            "task_id": task_packet["task_id"],
            "evidence_ids": ["ev_signal"],
            "claim_type": "analysis",
            "uncertainty": "Independent reproduction remains missing.",
            "query_log": [{"query": "official source", "status": "searched"}],
            "acquisition_manifest": [{"url": "https://example.com/official", "status": "candidate"}],
            "primary_source_candidates": [{"url": "https://example.com/official"}],
            "not_found_items": ["independent reproduction"],
            "needs_more_context": True,
            "context_request": {"missing_evidence": ["independent reproduction"]},
        }

    result = run_agent_quality_loop(
        agent_id="research_problem_reframer_agent",
        task="Acquire missing primary sources.",
        required_fields=["summary"],
        artifact_dir=tmp_path,
        run_id="worker_output_alias_test",
        generate=fake_agent,
        shared_context=shared_context,
        semantic_critic=fake_critic,
        worker_generate=fake_worker,
        min_total_text_chars=40,
    )

    assert result["_quality"]["status"] == "pass"
    assert worker_calls == [1]
    output = result["_dispatch"]["worker_outputs"][0]
    assert output["search_log"] == output["query_log"]
    assert output["source_acquisition_table"] == output["acquisition_manifest"]
    assert output["candidate_only_sources"] == output["primary_source_candidates"]
    assert output["negative_results"] == output["not_found_items"]
    assert output["remaining_gaps"] == output["context_request"]
    assert result["_dispatch"]["context_requests"] == [
        {
            "task_id": "task_acquire_sources",
            "workflow_id": result["_dispatch"]["workflow_id"],
            "context_request": {"missing_evidence": ["independent reproduction"]},
        }
    ]
    assert {item["target"] for item in output["_normalized_worker_fields"]} == {
        "search_log",
        "source_acquisition_table",
        "candidate_only_sources",
        "negative_results",
        "remaining_gaps",
    }


def test_semantic_dispatch_resumes_verified_worker_output_across_process_runs(tmp_path: Path) -> None:
    shared_context = build_agent_shared_context(
        agent_id="research_problem_reframer_agent",
        task="Resume an identical evidence-bound worker task.",
        run_id="worker_receipt_resume_test",
        evidence_pack={
            "evidence_ids": ["ev_paper"],
            "workflow_policy": {"resume_worker_outputs": True, "max_dispatch_tasks": 2, "max_phases": 1},
            "worker_registry": {
                "paper_research_agent": {"model_tier": "high", "allowed_tools": ["read"]},
            },
        },
        output_contract={"summary": "string", "invention_hypotheses": "list"},
    )
    worker_calls: list[int] = []

    def fake_agent(*, task: str, feedback: dict[str, Any] | None, attempt: int) -> dict[str, Any]:
        return {
            "summary": (
                "This evidence-bound analysis reaches semantic review and delegates one stable paper-lineage "
                "task whose verified result should survive a contract process restart."
            ),
            "invention_hypotheses": [{"title": "Verified worker receipts prevent duplicate model calls."}],
        }

    def fake_critic(**_: Any) -> dict[str, Any]:
        return {
            "status": "needs_dispatch",
            "semantic_score": 0.5,
            "critic_findings": ["Add paper lineage."],
            "dispatch_tasks": [
                {
                    "task_id": "task_lineage",
                    "worker_agent_id": "paper_research_agent",
                    "model_tier": "high",
                    "objective": "Resolve the paper lineage.",
                    "input_refs": ["ev_paper"],
                    "required_output_fields": ["paper_lineage"],
                    "scope_limits": ["Use the frozen evidence context."],
                    "non_goals": ["Do not create unrelated tasks."],
                    "success_criteria": ["Return evidence-linked prior and follow-up work."],
                    "allowed_tools": ["read"],
                }
            ],
        }

    def fake_worker(*, task_packet: dict[str, Any], shared_context: dict[str, Any], attempt: int) -> dict[str, Any]:
        worker_calls.append(1)
        return {
            "context_id": shared_context["context_id"],
            "task_id": task_packet["task_id"],
            "evidence_ids": ["ev_paper"],
            "claim_type": "analysis",
            "uncertainty": "medium",
            "paper_lineage": [{"relation": "extends", "evidence_id": "ev_paper"}],
        }

    kwargs = {
        "agent_id": "research_problem_reframer_agent",
        "task": "Resume an identical evidence-bound worker task.",
        "required_fields": ["summary", "invention_hypotheses"],
        "artifact_dir": tmp_path,
        "run_id": "worker_receipt_resume_test",
        "generate": fake_agent,
        "shared_context": shared_context,
        "semantic_critic": fake_critic,
        "worker_generate": fake_worker,
        "max_attempts": 1,
        "min_total_text_chars": 100,
    }
    first = run_agent_quality_loop(**kwargs)
    second = run_agent_quality_loop(**kwargs)

    assert first["_quality"]["status"] == "pass"
    assert second["_quality"]["status"] == "pass"
    assert len(worker_calls) == 1
    receipt_dir = tmp_path / "agent-worker-results" / shared_context["context_id"]
    assert len(list(receipt_dir.glob("*.json"))) == 1
    trace = (tmp_path / "agent-dispatch" / f"{shared_context['context_id']}.jsonl").read_text(encoding="utf-8")
    assert "agent_dispatch.worker_resumed" in trace


def test_quality_loop_resumes_semantic_critic_receipt_for_identical_input(
    tmp_path: Path,
) -> None:
    shared_context = build_agent_shared_context(
        agent_id="receipt_test_agent",
        task="Evaluate the same grounded research artifact.",
        run_id="semantic_critic_receipt_test",
        evidence_pack={
            "topic": {"id": "topic_receipt_test"},
            "document_chunks": [
                {
                    "chunk_id": "chunk_receipt_test",
                    "text": "Grounded evidence for a stable critic decision.",
                }
            ],
        },
        output_contract={"summary": "string"},
    )
    generate_calls: list[int] = []
    critic_calls: list[int] = []

    def generate(**kwargs: object) -> dict[str, object]:
        generate_calls.append(int(kwargs["attempt"]))
        return {
            "summary": (
                "A mechanism-grounded analysis with a falsifiable experiment, "
                "explicit evidence, and concrete next steps. " * 12
            ),
            "_ai": {
                "status": "pass",
                "provider": "test_provider",
                "model": "test-model",
            },
        }

    def semantic_critic(**kwargs: object) -> dict[str, object]:
        critic_calls.append(int(kwargs["attempt"]))
        return {
            "status": "pass",
            "semantic_score": 0.91,
            "critic_findings": ["The artifact is specific and falsifiable."],
            "dispatch_tasks": [],
            "_ai": {"status": "pass", "provider": "test_provider"},
        }

    kwargs = {
        "agent_id": "receipt_test_agent",
        "task": "Evaluate the same grounded research artifact.",
        "required_fields": ["summary"],
        "artifact_dir": tmp_path,
        "run_id": "semantic_critic_receipt_test",
        "generate": generate,
        "max_attempts": 1,
        "shared_context": shared_context,
        "semantic_critic": semantic_critic,
        "semantic_threshold": 0.8,
    }

    first = run_agent_quality_loop(**kwargs)
    second = run_agent_quality_loop(**kwargs)

    assert first["_quality"]["semantic_status"] == "pass"
    assert second["_quality"]["semantic_status"] == "pass"
    assert generate_calls == [1]
    assert critic_calls == [1]
    review_trace = (
        tmp_path / "agent-review" / f"{shared_context['context_id']}.jsonl"
    ).read_text(encoding="utf-8")
    assert "agent_semantic_critic.receipt_written" in review_trace
    assert "agent_semantic_critic.resumed" in review_trace
    quality_trace = (tmp_path / "agent-quality-loop.jsonl").read_text(encoding="utf-8")
    assert "agent_quality_loop.generator_receipt_written" in quality_trace
    assert "agent_quality_loop.generator_resumed" in quality_trace


def test_primary_receipt_requires_explicit_success_metadata(tmp_path: Path) -> None:
    generate_calls: list[int] = []
    shared_context = build_agent_shared_context(
        agent_id="receipt_test_agent",
        task="Do not cache an unclassified payload.",
        run_id="unclassified_receipt_test",
        evidence_pack={"privacy_scope": "public"},
        output_contract={"summary": "string"},
    )

    def generate(**kwargs: object) -> dict[str, object]:
        generate_calls.append(int(kwargs["attempt"]))
        return {"summary": "A complete-looking deterministic payload. " * 20}

    kwargs = {
        "agent_id": "receipt_test_agent",
        "task": "Do not cache an unclassified payload.",
        "required_fields": ["summary"],
        "artifact_dir": tmp_path,
        "run_id": "unclassified_receipt_test",
        "generate": generate,
        "max_attempts": 1,
        "shared_context": shared_context,
    }

    run_agent_quality_loop(**kwargs)
    run_agent_quality_loop(**kwargs)

    assert generate_calls == [1, 1]
    assert not (
        tmp_path
        / "agent-primary-results"
        / shared_context["context_id"]
        / "attempt-1.json"
    ).exists()


def test_receipt_execution_signature_invalidates_model_prompt_schema_and_code_changes(
    tmp_path: Path,
) -> None:
    generate_calls: list[int] = []

    def generate(**kwargs: object) -> dict[str, object]:
        generate_calls.append(int(kwargs["attempt"]))
        return {
            "summary": "A grounded result that is safe to resume only under an identical execution signature. " * 12,
            "_ai": {"status": "pass", "provider": "fixture", "model": "model-a"},
        }

    base_signature = {
        "schema_version": 1,
        "resolved_route": {"provider": "fixture", "model": "model-a"},
        "primary_prompt_sha256": "prompt-a",
        "output_schema_sha256": "schema-a",
        "code_revision": "code-a",
    }
    contexts: list[dict[str, Any]] = []
    for changed in (
        {},
        {"resolved_route": {"provider": "fixture", "model": "model-b"}},
        {"primary_prompt_sha256": "prompt-b"},
        {"output_schema_sha256": "schema-b"},
        {"code_revision": "code-b"},
    ):
        signature = {**base_signature, **changed}
        context = build_agent_shared_context(
            agent_id="receipt_test_agent",
            task="Evaluate a grounded artifact.",
            run_id="signature_invalidation_test",
            evidence_pack={
                "privacy_scope": "public",
                "execution_signature": signature,
            },
            output_contract={"summary": "string"},
        )
        contexts.append(context)
        run_agent_quality_loop(
            agent_id="receipt_test_agent",
            task="Evaluate a grounded artifact.",
            required_fields=["summary"],
            artifact_dir=tmp_path,
            run_id="signature_invalidation_test",
            generate=generate,
            max_attempts=1,
            shared_context=context,
        )

    assert len({context["context_id"] for context in contexts}) == len(contexts)
    assert generate_calls == [1, 1, 1, 1, 1]


def test_private_receipts_are_non_exportable_and_owner_only(tmp_path: Path) -> None:
    shared_context = build_agent_shared_context(
        agent_id="receipt_test_agent",
        task="Analyze private evidence without exporting the model receipt.",
        run_id="private_receipt_test",
        evidence_pack={
            "privacy_scope": "private_personalized",
            "document_chunks": [
                {
                    "chunk_id": "private_chunk",
                    "privacy_scope": "private_personalized",
                    "text": "Private source excerpt.",
                }
            ],
        },
        output_contract={"summary": "string"},
    )

    def generate(**_: object) -> dict[str, object]:
        return {
            "summary": "A private grounded analysis that remains local to the protected runtime. " * 12,
            "_ai": {"status": "pass", "provider": "fixture", "model": "model-private"},
        }

    run_agent_quality_loop(
        agent_id="receipt_test_agent",
        task="Analyze private evidence without exporting the model receipt.",
        required_fields=["summary"],
        artifact_dir=tmp_path,
        run_id="private_receipt_test",
        generate=generate,
        max_attempts=1,
        shared_context=shared_context,
    )

    receipt_path = (
        tmp_path
        / "agent-primary-results"
        / shared_context["context_id"]
        / "attempt-1.json"
    )
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["privacy_scope"] == "private_personalized"
    assert receipt["export_policy"] == "non_exportable"
    assert stat.S_IMODE(receipt_path.stat().st_mode) == 0o600
    assert stat.S_IMODE(receipt_path.parent.stat().st_mode) == 0o700


def test_semantic_fail_receipt_is_not_replayed(tmp_path: Path) -> None:
    critic_calls: list[int] = []
    shared_context = build_agent_shared_context(
        agent_id="receipt_test_agent",
        task="Reject a shallow research result.",
        run_id="semantic_fail_receipt_test",
        evidence_pack={"privacy_scope": "public"},
        output_contract={"summary": "string"},
    )

    def generate(**_: object) -> dict[str, object]:
        return {
            "summary": "A detailed candidate that still lacks the required research depth. " * 12,
            "_ai": {"status": "pass", "provider": "fixture", "model": "model-a"},
        }

    def critic(**kwargs: object) -> dict[str, object]:
        critic_calls.append(int(kwargs["attempt"]))
        return {
            "status": "semantic_fail",
            "semantic_score": 0.4,
            "critic_findings": ["The mechanism and experiment are insufficient."],
            "blockers": ["insufficient_depth"],
            "dispatch_tasks": [],
            "_ai": {"status": "pass", "provider": "fixture", "model": "critic-a"},
        }

    kwargs = {
        "agent_id": "receipt_test_agent",
        "task": "Reject a shallow research result.",
        "required_fields": ["summary"],
        "artifact_dir": tmp_path,
        "run_id": "semantic_fail_receipt_test",
        "generate": generate,
        "max_attempts": 1,
        "shared_context": shared_context,
        "semantic_critic": critic,
    }
    run_agent_quality_loop(**kwargs)
    run_agent_quality_loop(**kwargs)

    assert critic_calls == [1, 1]
    assert not (
        tmp_path
        / "agent-critic-results"
        / shared_context["context_id"]
        / "initial-attempt-1.json"
    ).exists()


def test_semantic_critic_blocks_worker_that_creates_new_tasks_or_drifts_context(tmp_path: Path) -> None:
    shared_context = build_agent_shared_context(
        agent_id="research_problem_reframer_agent",
        task="Reframe signal.",
        run_id="semantic_block_test",
        evidence_pack={
            "evidence_ids": ["ev_signal"],
            "worker_registry": {
                "mid_extraction_worker": {
                    "model_tier": "mid",
                    "allowed_tools": ["read"],
                }
            },
        },
        output_contract={"summary": "string"},
    )

    def fake_agent(*, task: str, feedback: dict[str, Any] | None, attempt: int) -> dict[str, Any]:
        return {"summary": "This answer is long enough to trigger semantic critic review and dispatch."}

    def fake_critic(*, payload: dict[str, Any], shared_context: dict[str, Any], deterministic_quality: dict[str, Any], attempt: int) -> dict[str, Any]:
        return {
            "status": "needs_dispatch",
            "semantic_score": 0.5,
            "critic_findings": ["Needs worker."],
            "dispatch_tasks": [
                {
                    "task_id": "task_bad_worker",
                    "worker_agent_id": "mid_extraction_worker",
                    "model_tier": "mid",
                    "objective": "Extract detail.",
                    "input_refs": ["ev_signal"],
                    "required_output_fields": ["summary"],
                    "scope_limits": ["Use shared context only."],
                    "non_goals": ["Do not create tasks."],
                    "success_criteria": ["Stay in context."],
                }
            ],
        }

    def drifting_worker(*, task_packet: dict[str, Any], shared_context: dict[str, Any], attempt: int) -> dict[str, Any]:
        return {
            "context_id": shared_context["context_id"],
            "task_id": task_packet["task_id"],
            "evidence_ids": ["ev_signal"],
            "claim_type": "inference",
            "uncertainty": "low",
            "summary": "I will create my own follow-up task.",
            "dispatch_tasks": [{"task_id": "forbidden"}],
        }

    result = run_agent_quality_loop(
        agent_id="research_problem_reframer_agent",
        task="Reframe signal.",
        required_fields=["summary"],
        artifact_dir=tmp_path,
        run_id="semantic_block_test",
        generate=fake_agent,
        shared_context=shared_context,
        semantic_critic=fake_critic,
        worker_generate=drifting_worker,
        max_attempts=1,
        min_total_text_chars=40,
    )

    assert result["_quality"]["status"] == "fail"
    assert "worker_validation_failed" in result["_quality"]["blockers"]
    assert "worker_may_not_create_direct_dispatch_tasks" in result["_quality"]["blockers"]


def test_worker_can_request_bounded_child_workflow_inside_shared_context(tmp_path: Path) -> None:
    shared_context = build_agent_shared_context(
        agent_id="research_problem_reframer_agent",
        task="Deepen signal.",
        run_id="child_workflow_test",
        evidence_pack={
            "evidence_ids": ["ev_signal", "ev_paper", "ev_repo"],
            "workflow_policy": {
                "execution": "sequential",
                "max_dispatch_tasks": 5,
                "max_phases": 4,
                "max_child_depth": 2,
                "max_child_tasks_per_worker": 2,
                "allow_worker_child_workflows": True,
            },
            "worker_registry": {
                "paper_research_agent": {"model_tier": "high", "allowed_tools": ["read"]},
                "experiment_designer_agent": {"model_tier": "high", "allowed_tools": ["read"]},
            },
        },
        output_contract={"summary": "string", "invention_hypotheses": "list"},
    )
    executed: list[str] = []

    def fake_agent(*, task: str, feedback: dict[str, Any] | None, attempt: int) -> dict[str, Any]:
        return {
            "summary": "This output is enough for deterministic checks, but a paper worker should continue into a child experiment-design workflow for deeper research.",
            "invention_hypotheses": [{"title": "Child workflows keep deep research moving inside one context."}],
        }

    def fake_critic(*, payload: dict[str, Any], shared_context: dict[str, Any], deterministic_quality: dict[str, Any], attempt: int) -> dict[str, Any]:
        return {
            "status": "needs_dispatch",
            "semantic_score": 0.55,
            "critic_findings": ["Let the paper worker decide whether an experiment child task is needed."],
            "workflow_plan": {
                "workflow_id": "wf_parent_research",
                "phases": [
                    {
                        "phase_id": "paper",
                        "tasks": [
                            {
                                "task_id": "task_paper",
                                "worker_agent_id": "paper_research_agent",
                                "model_tier": "high",
                                "objective": "Read paper evidence and identify missing experiment work.",
                                "input_refs": ["ev_paper"],
                                "required_output_fields": ["paper_findings"],
                                "scope_limits": ["Use shared context only."],
                                "non_goals": ["Do not create independent context."],
                                "success_criteria": ["Return paper_findings and any bounded child workflow."],
                                "allowed_tools": ["read"],
                            }
                        ],
                    }
                ],
            },
        }

    def fake_worker(*, task_packet: dict[str, Any], shared_context: dict[str, Any], attempt: int) -> dict[str, Any]:
        executed.append(task_packet["task_id"])
        base = {
            "context_id": shared_context["context_id"],
            "task_id": task_packet["task_id"],
            "evidence_ids": task_packet["input_refs"],
            "claim_type": "analysis",
            "uncertainty": "medium",
        }
        if task_packet["task_id"] == "task_paper":
            return {
                **base,
                "paper_findings": {"mechanism": "The paper evidence implies an ablation is needed."},
                "child_workflow_request": {
                    "workflow_id": "wf_child_experiment",
                    "description": "Design the ablation implied by paper findings.",
                    "phases": [
                        {
                            "phase_id": "experiment",
                            "tasks": [
                                {
                                    "task_id": "task_child_experiment",
                                    "worker_agent_id": "experiment_designer_agent",
                                    "model_tier": "high",
                                    "objective": "Create the ablation blueprint.",
                                    "input_refs": ["ev_repo"],
                                    "required_output_fields": ["experiment_blueprint"],
                                    "scope_limits": ["Use shared context only."],
                                    "non_goals": ["Do not invent datasets."],
                                    "success_criteria": ["Specify data, code, metric, and falsification."],
                                    "allowed_tools": ["read"],
                                }
                            ],
                        }
                    ],
                },
            }
        return {
            **base,
            "experiment_blueprint": {
                "dataset": "repo fixture",
                "code_plan": "run parent method and one ablation",
                "metric": "pass-rate delta",
                "falsification": "no improvement over baseline",
            },
        }

    def fake_child_orchestrator(
        *,
        child_workflow: dict[str, Any],
        worker_output: dict[str, Any],
        shared_context: dict[str, Any],
        task_packet: dict[str, Any],
        attempt: int,
    ) -> dict[str, Any]:
        return {
            "status": "approved",
            "reason": "The child workflow stays inside the same context and deepens the assigned paper slice.",
            "workflow_plan": child_workflow,
            "blockers": [],
        }

    result = run_agent_quality_loop(
        agent_id="research_problem_reframer_agent",
        task="Deepen signal.",
        required_fields=["summary", "invention_hypotheses"],
        artifact_dir=tmp_path,
        run_id="child_workflow_test",
        generate=fake_agent,
        shared_context=shared_context,
        semantic_critic=fake_critic,
        worker_generate=fake_worker,
        child_workflow_orchestrator=fake_child_orchestrator,
        min_total_text_chars=100,
    )

    assert result["_quality"]["status"] == "pass"
    assert result["_quality"]["semantic_status"] == "pass_after_dispatch"
    assert executed == ["task_paper", "task_child_experiment"]
    assert result["_dispatch"]["child_workflow_count"] == 1
    assert result["_dispatch"]["child_orchestration_count"] == 1
    assert result["_dispatch"]["executed_task_count"] == 2
    assert {item["task_id"] for item in result["_dispatch"]["worker_outputs"]} == {"task_paper", "task_child_experiment"}
    trace = (tmp_path / "agent-dispatch" / f"{shared_context['context_id']}.jsonl").read_text(encoding="utf-8")
    assert "agent_dispatch.child_workflow_started" in trace


def test_worker_child_workflow_can_be_rewritten_by_orchestrator_before_execution(tmp_path: Path) -> None:
    shared_context = build_agent_shared_context(
        agent_id="research_problem_reframer_agent",
        task="Deepen signal with approved child workflow.",
        run_id="child_orchestrator_test",
        evidence_pack={
            "evidence_ids": ["ev_signal", "ev_paper", "ev_repo"],
            "workflow_policy": {
                "execution": "sequential",
                "max_dispatch_tasks": 5,
                "max_phases": 4,
                "max_child_depth": 2,
                "max_child_tasks_per_worker": 2,
                "allow_worker_child_workflows": True,
                "require_child_workflow_orchestrator": True,
            },
            "worker_registry": {
                "paper_research_agent": {"model_tier": "high", "allowed_tools": ["read"]},
                "experiment_designer_agent": {"model_tier": "high", "allowed_tools": ["read"]},
            },
        },
        output_contract={"summary": "string", "invention_hypotheses": "list"},
    )
    executed: list[dict[str, Any]] = []

    def fake_agent(*, task: str, feedback: dict[str, Any] | None, attempt: int) -> dict[str, Any]:
        return {
            "summary": "This deterministic answer needs a paper worker, then a centrally approved child experiment workflow to continue the research slice.",
            "invention_hypotheses": [{"title": "Orchestrated child workflow preserves shared context."}],
        }

    def fake_critic(*, payload: dict[str, Any], shared_context: dict[str, Any], deterministic_quality: dict[str, Any], attempt: int) -> dict[str, Any]:
        return {
            "status": "needs_dispatch",
            "semantic_score": 0.55,
            "critic_findings": ["Paper worker may request one follow-up experiment task."],
            "workflow_plan": {
                "workflow_id": "wf_parent_approved",
                "phases": [
                    {
                        "phase_id": "paper",
                        "tasks": [
                            {
                                "task_id": "task_paper",
                                "worker_agent_id": "paper_research_agent",
                                "model_tier": "high",
                                "objective": "Identify the missing experiment.",
                                "input_refs": ["ev_paper"],
                                "required_output_fields": ["paper_findings"],
                                "scope_limits": ["Use shared context only."],
                                "non_goals": ["Do not create independent context."],
                                "success_criteria": ["Return paper_findings and bounded child workflow request."],
                                "allowed_tools": ["read"],
                            }
                        ],
                    }
                ],
            },
        }

    def child_orchestrator(
        *,
        child_workflow: dict[str, Any],
        worker_output: dict[str, Any],
        shared_context: dict[str, Any],
        task_packet: dict[str, Any],
        attempt: int,
    ) -> dict[str, Any]:
        assert child_workflow["workflow_id"] == "wf_worker_unapproved"
        assert worker_output["task_id"] == "task_paper"
        return {
            "status": "approved_rewritten",
            "reason": "Replace the worker's underspecified child task with an evidence-scoped experiment task.",
            "workflow_plan": {
                "workflow_id": "wf_orchestrator_child",
                "description": "Approved child workflow from central orchestrator.",
                "phases": [
                    {
                        "phase_id": "experiment",
                        "tasks": [
                            {
                                "task_id": "task_child_experiment",
                                "worker_agent_id": "experiment_designer_agent",
                                "model_tier": "high",
                                "objective": "Create the approved ablation blueprint.",
                                "input_refs": ["ev_repo"],
                                "required_output_fields": ["experiment_blueprint"],
                                "scope_limits": ["Use shared context only."],
                                "non_goals": ["Do not invent datasets."],
                                "success_criteria": ["Specify data, code, metric, and falsification."],
                                "allowed_tools": ["read"],
                            }
                        ],
                    }
                ],
            },
        }

    def fake_worker(*, task_packet: dict[str, Any], shared_context: dict[str, Any], attempt: int) -> dict[str, Any]:
        executed.append(task_packet)
        base = {
            "context_id": shared_context["context_id"],
            "task_id": task_packet["task_id"],
            "evidence_ids": task_packet["input_refs"],
            "claim_type": "analysis",
            "uncertainty": "medium",
        }
        if task_packet["task_id"] == "task_paper":
            return {
                **base,
                "paper_findings": {"mechanism": "The paper implies an ablation is required."},
                "child_workflow_request": {
                    "workflow_id": "wf_worker_unapproved",
                    "phases": [
                        {
                            "phase_id": "bad_child",
                            "tasks": [
                                {
                                    "task_id": "bad_child_task",
                                    "worker_agent_id": "experiment_designer_agent",
                                    "model_tier": "high",
                                    "objective": "Too vague.",
                                    "input_refs": ["ev_paper"],
                                    "required_output_fields": ["experiment_blueprint"],
                                    "scope_limits": ["Use shared context only."],
                                    "non_goals": ["Do not invent datasets."],
                                    "success_criteria": ["Too vague."],
                                    "allowed_tools": ["read"],
                                }
                            ],
                        }
                    ],
                },
            }
        return {
            **base,
            "experiment_blueprint": {
                "dataset": "repo fixture",
                "code_plan": "run parent method and one ablation",
                "metric": "pass-rate delta",
                "falsification": "no improvement over baseline",
            },
        }

    result = run_agent_quality_loop(
        agent_id="research_problem_reframer_agent",
        task="Deepen signal with approved child workflow.",
        required_fields=["summary", "invention_hypotheses"],
        artifact_dir=tmp_path,
        run_id="child_orchestrator_test",
        generate=fake_agent,
        shared_context=shared_context,
        semantic_critic=fake_critic,
        worker_generate=fake_worker,
        child_workflow_orchestrator=child_orchestrator,
        min_total_text_chars=100,
    )

    assert result["_quality"]["status"] == "pass"
    assert [task["task_id"] for task in executed] == ["task_paper", "task_child_experiment"]
    assert result["_dispatch"]["child_workflow_count"] == 1
    assert result["_dispatch"]["child_orchestration_count"] == 1
    assert result["_dispatch"]["child_orchestrations"][0]["status"] == "approved_rewritten"
    assert result["_dispatch"]["worker_outputs"][1]["_workflow"]["workflow_id"] == "wf_orchestrator_child"
    trace = (tmp_path / "agent-dispatch" / f"{shared_context['context_id']}.jsonl").read_text(encoding="utf-8")
    assert "agent_dispatch.child_workflow_orchestrated" in trace


def test_required_child_workflow_orchestrator_blocks_unapproved_child_workflow(tmp_path: Path) -> None:
    shared_context = build_agent_shared_context(
        agent_id="research_problem_reframer_agent",
        task="Block unapproved child workflow.",
        run_id="child_orchestrator_required_test",
        evidence_pack={
            "evidence_ids": ["ev_signal", "ev_paper"],
            "workflow_policy": {
                "max_dispatch_tasks": 4,
                "max_phases": 4,
                "max_child_depth": 2,
                "max_child_tasks_per_worker": 2,
                "allow_worker_child_workflows": True,
                "require_child_workflow_orchestrator": True,
            },
            "worker_registry": {
                "paper_research_agent": {"model_tier": "high", "allowed_tools": ["read"]},
                "experiment_designer_agent": {"model_tier": "high", "allowed_tools": ["read"]},
            },
        },
        output_contract={"summary": "string", "invention_hypotheses": "list"},
    )

    def fake_agent(*, task: str, feedback: dict[str, Any] | None, attempt: int) -> dict[str, Any]:
        return {
            "summary": "This output passes deterministic checks but must fail because a worker child workflow cannot run without central approval.",
            "invention_hypotheses": [{"title": "Unapproved child workflow should be blocked."}],
        }

    def fake_critic(*, payload: dict[str, Any], shared_context: dict[str, Any], deterministic_quality: dict[str, Any], attempt: int) -> dict[str, Any]:
        return {
            "status": "needs_dispatch",
            "semantic_score": 0.55,
            "dispatch_tasks": [
                {
                    "task_id": "task_paper",
                    "worker_agent_id": "paper_research_agent",
                    "model_tier": "high",
                    "objective": "Request an experiment child task.",
                    "input_refs": ["ev_paper"],
                    "required_output_fields": ["paper_findings"],
                    "scope_limits": ["Use shared context only."],
                    "non_goals": ["Do not create independent context."],
                    "success_criteria": ["Return paper findings."],
                    "allowed_tools": ["read"],
                }
            ],
        }

    def fake_worker(*, task_packet: dict[str, Any], shared_context: dict[str, Any], attempt: int) -> dict[str, Any]:
        return {
            "context_id": shared_context["context_id"],
            "task_id": task_packet["task_id"],
            "evidence_ids": task_packet["input_refs"],
            "claim_type": "analysis",
            "uncertainty": "medium",
            "paper_findings": {"mechanism": "needs ablation"},
            "proposed_child_tasks": [
                {
                    "task_id": "task_child",
                    "worker_agent_id": "experiment_designer_agent",
                    "model_tier": "high",
                    "objective": "Design ablation.",
                    "input_refs": ["ev_signal"],
                    "required_output_fields": ["experiment_blueprint"],
                    "scope_limits": ["Use shared context only."],
                    "non_goals": ["Do not invent datasets."],
                    "success_criteria": ["Return blueprint."],
                    "allowed_tools": ["read"],
                }
            ],
        }

    result = run_agent_quality_loop(
        agent_id="research_problem_reframer_agent",
        task="Block unapproved child workflow.",
        required_fields=["summary", "invention_hypotheses"],
        artifact_dir=tmp_path,
        run_id="child_orchestrator_required_test",
        generate=fake_agent,
        shared_context=shared_context,
        semantic_critic=fake_critic,
        worker_generate=fake_worker,
        max_attempts=1,
        min_total_text_chars=100,
    )

    assert result["_quality"]["status"] == "fail"
    assert "missing_child_workflow_orchestrator" in result["_quality"]["blockers"]
