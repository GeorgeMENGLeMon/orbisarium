from __future__ import annotations

from pathlib import Path
from typing import Any

from getinfo.intelligence.agent_quality_loop import (
    build_agent_shared_context,
    run_agent_quality_loop,
)
from getinfo.intelligence.context_allocator import (
    allocate_context_pack,
    validate_context_receipt,
)


def test_context_allocator_selects_relevant_chunks_within_budget() -> None:
    shared_context = build_agent_shared_context(
        agent_id="critic_orchestrator_agent",
        task="Dispatch paper lineage worker.",
        run_id="context_allocator_test",
        evidence_pack={
            "topic": {"id": "topic_world_model", "title": "World model research"},
            "evidence_ids": ["ev_worldlabs", "ev_market"],
            "document_chunks": [
                {
                    "id": "chunk_worldlabs_1",
                    "document_id": "doc_worldlabs",
                    "text": "World Labs describes world models, spatial intelligence, video, 3D reconstruction, and interactive simulation.",
                    "source_type": "lab_blog",
                    "trust_score": 0.9,
                    "novelty": 0.8,
                },
                {
                    "id": "chunk_market_1",
                    "document_id": "doc_market",
                    "text": "Semiconductor equities moved with rates and cloud capex expectations.",
                    "source_type": "market",
                    "trust_score": 0.5,
                    "novelty": 0.4,
                },
                {
                    "id": "chunk_worldlabs_2",
                    "document_id": "doc_worldlabs",
                    "text": "The lab lineage connects spatial intelligence to embodied agents and robotics policy learning.",
                    "source_type": "paper",
                    "trust_score": 0.85,
                    "novelty": 0.7,
                },
            ],
        },
        output_contract={"paper_lineage": "object"},
    )
    task_packet = {
        "task_id": "task_paper_lineage",
        "worker_agent_id": "paper_research_agent",
        "model_tier": "high",
        "objective": "Build paper lineage for World Labs spatial intelligence and world models.",
        "input_refs": ["ev_worldlabs"],
        "required_output_fields": ["paper_lineage"],
        "scope_limits": ["Use shared evidence only."],
        "non_goals": ["Do not analyze market prices."],
        "success_criteria": ["Return lineage with cited chunks."],
    }

    pack = allocate_context_pack(
        shared_context=shared_context,
        task_packet=task_packet,
        policy={"max_chars": 320, "max_chunks": 2},
    )

    assert pack["context_pack_id"].startswith("cp_")
    assert pack["context_id"] == shared_context["context_id"]
    assert pack["task_id"] == "task_paper_lineage"
    assert {chunk["chunk_id"] for chunk in pack["included_chunks"]} == {
        "chunk_worldlabs_1",
        "chunk_worldlabs_2",
    }
    assert "chunk_market_1" in {item["chunk_id"] for item in pack["omitted_chunks"]}
    assert pack["budget"]["max_chars"] == 320


def test_context_allocator_reserves_latest_phase_and_prior_phase_outputs() -> None:
    shared_context = build_agent_shared_context(
        agent_id="critic_orchestrator_agent",
        task="Continue a cumulative multiphase investigation.",
        run_id="context_allocator_phase_continuity_test",
        evidence_pack={
            "topic": {"id": "topic_agent_runtime", "title": "Agent runtime research"},
            "evidence_ids": ["ev_signal"],
            "document_chunks": [
                {
                    "chunk_id": "chunk_primary",
                    "document_id": "doc_primary",
                    "text": "Primary evidence about an agent runtime.",
                    "source_type": "official_blog",
                    "evidence_ids": ["ev_signal"],
                }
            ],
        },
        output_contract={"paper_lineage": "object"},
    )
    shared_context["derived_worker_outputs"] = [
        {
            "chunk_id": "chunk_coverage",
            "document_id": "agent-worker-output:coverage",
            "text": "Coverage audit found a missing independent source.",
            "source_type": "derived_analysis",
            "phase_id": "phase_01_coverage",
            "worker_agent_id": "source_coverage_agent",
            "evidence_ids": ["ev_signal"],
        },
        {
            "chunk_id": "chunk_source_a",
            "document_id": "agent-worker-output:source-a",
            "text": "Source acquisition recovered implementation and benchmark evidence.",
            "source_type": "derived_analysis",
            "phase_id": "phase_02_sources",
            "worker_agent_id": "research_do_source_worker",
            "evidence_ids": ["ev_signal"],
        },
        {
            "chunk_id": "chunk_source_b",
            "document_id": "agent-worker-output:source-b",
            "text": "Source acquisition recovered a second independent evaluation.",
            "source_type": "derived_analysis",
            "phase_id": "phase_02_sources",
            "worker_agent_id": "research_do_source_worker",
            "evidence_ids": ["ev_signal"],
        },
    ]
    task_packet = {
        "task_id": "task_paper_lineage",
        "worker_agent_id": "research_do_paper_worker",
        "model_tier": "xhigh",
        "objective": "Build the paper lineage after source acquisition.",
        "input_refs": ["ev_signal"],
        "required_output_fields": ["paper_lineage"],
        "scope_limits": ["Use cumulative shared context."],
        "non_goals": [],
        "success_criteria": ["Use prior phase findings."],
    }

    pack = allocate_context_pack(
        shared_context=shared_context,
        task_packet=task_packet,
        policy={
            "max_chars": 2_000,
            "max_chunks": 8,
            "reserve_prior_phase_outputs": True,
            "max_reserved_derived_chunks": 8,
        },
    )

    derived_ids = {
        item["chunk_id"]
        for item in pack["included_chunks"]
        if item.get("source_type") == "derived_analysis"
    }
    assert derived_ids == {"chunk_coverage", "chunk_source_a", "chunk_source_b"}
    assert pack["budget"]["reserved_derived_chunk_count"] == 3


def test_context_receipt_rejects_citations_outside_allocated_pack() -> None:
    context_pack = {
        "context_pack_id": "cp_test",
        "context_id": "ctx_test",
        "included_evidence_ids": ["ev_a"],
        "included_chunks": [{"chunk_id": "chunk_a"}],
    }

    ok = validate_context_receipt(
        {
            "context_pack_id": "cp_test",
            "used_evidence_ids": ["ev_a"],
            "used_chunk_ids": ["chunk_a"],
            "missing_context": [],
        },
        context_pack=context_pack,
    )
    bad = validate_context_receipt(
        {
            "context_pack_id": "cp_test",
            "used_evidence_ids": ["ev_b"],
            "used_chunk_ids": ["chunk_missing"],
            "missing_context": [],
        },
        context_pack=context_pack,
    )

    assert ok["status"] == "pass"
    assert bad["status"] == "fail"
    assert "unknown_receipt_evidence_id:ev_b" in bad["blockers"]
    assert "unknown_receipt_chunk_id:chunk_missing" in bad["blockers"]


def test_quality_loop_allocates_context_pack_and_requires_worker_receipt(tmp_path: Path) -> None:
    shared_context = build_agent_shared_context(
        agent_id="research_problem_reframer_agent",
        task="Deepen signal with allocated context.",
        run_id="context_pack_quality_loop_test",
        evidence_pack={
            "evidence_ids": ["ev_signal"],
            "worker_registry": {
                "experiment_designer_agent": {
                    "model_tier": "high",
                    "allowed_tools": ["read"],
                }
            },
            "document_chunks": [
                {
                    "id": "chunk_signal",
                    "document_id": "doc_signal",
                    "text": "A formal reasoning signal describes proof search, verifier loops, and transfer to optimization.",
                    "source_type": "paper",
                    "trust_score": 0.9,
                }
            ],
            "workflow_policy": {
                "context_allocation": {"enabled": True, "require_receipt": True, "max_chars": 260},
                "max_dispatch_tasks": 2,
                "max_phases": 2,
            },
        },
        output_contract={"summary": "string", "invention_hypotheses": "list"},
    )
    seen_task_packets: list[dict[str, Any]] = []

    def fake_agent(*, task: str, feedback: dict[str, Any] | None, attempt: int) -> dict[str, Any]:
        return {
            "summary": "This deterministic-pass response should be deepened by one shared-context worker with an allocated context pack.",
            "invention_hypotheses": [{"title": "Verifier loops may transfer to optimization"}],
        }

    def fake_critic(*, payload: dict[str, Any], shared_context: dict[str, Any], deterministic_quality: dict[str, Any], attempt: int) -> dict[str, Any]:
        return {
            "status": "needs_dispatch",
            "semantic_score": 0.55,
            "critic_findings": ["Need experiment specificity from a worker."],
            "dispatch_tasks": [
                {
                    "task_id": "task_experiment",
                    "worker_agent_id": "experiment_designer_agent",
                    "model_tier": "high",
                    "objective": "Design a concrete verifier-loop transfer experiment.",
                    "input_refs": ["ev_signal"],
                    "required_output_fields": ["experiment_blueprint"],
                    "scope_limits": ["Use the allocated context pack only."],
                    "non_goals": ["Do not invent external papers."],
                    "success_criteria": ["Return cited experiment blueprint."],
                }
            ],
        }

    def fake_worker(*, task_packet: dict[str, Any], shared_context: dict[str, Any], attempt: int) -> dict[str, Any]:
        seen_task_packets.append(task_packet)
        context_pack = task_packet["context_pack"]
        return {
            "context_id": shared_context["context_id"],
            "task_id": task_packet["task_id"],
            "evidence_ids": ["ev_signal"],
            "claim_type": "analysis",
            "uncertainty": "medium",
            "context_receipt": {
                "context_pack_id": context_pack["context_pack_id"],
                "used_evidence_ids": ["ev_signal"],
                "used_chunk_ids": ["chunk_signal"],
                "missing_context": [],
            },
            "experiment_blueprint": {
                "dataset": "proof-search fixture",
                "code_plan": "compare baseline sampling with verifier-filtered candidates",
                "metric": "accepted-proof rate",
                "falsification": "no improvement over baseline at equal budget",
            },
        }

    result = run_agent_quality_loop(
        agent_id="research_problem_reframer_agent",
        task="Deepen signal with allocated context.",
        required_fields=["summary", "invention_hypotheses"],
        artifact_dir=tmp_path,
        run_id="context_pack_quality_loop_test",
        generate=fake_agent,
        shared_context=shared_context,
        semantic_critic=fake_critic,
        worker_generate=fake_worker,
        min_total_text_chars=80,
    )

    assert result["_quality"]["status"] == "pass"
    assert seen_task_packets[0]["context_pack_id"].startswith("cp_")
    assert seen_task_packets[0]["require_context_receipt"] is True
    assert result["_dispatch"]["worker_outputs"][0]["context_receipt"]["used_chunk_ids"] == [
        "chunk_signal"
    ]
