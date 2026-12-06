from __future__ import annotations

import pytest

from getinfo.harness.context import ContextAllocator
from getinfo.harness.contracts import (
    ChildWorkflowRequest,
    ContextBudget,
    Observation,
    TaskNode,
    WorkerOutput,
    WorkerResult,
)


def _task() -> TaskNode:
    return TaskNode(
        task_id="task_lineage",
        dossier_id="dossier_world_models",
        objective="Trace the paper lineage for world models.",
        evidence_ids=("ev_paper",),
        required_output_fields=("lineage",),
    )


def _observations() -> tuple[Observation, ...]:
    return (
        Observation(
            dossier_id="dossier_world_models",
            observation_id="obs_paper",
            evidence_ids=("ev_paper",),
            chunk_id="chunk_paper",
            text="World models connect simulation to planning.",
            source_ref="doc_paper",
        ),
        Observation(
            dossier_id="dossier_world_models",
            observation_id="obs_market",
            evidence_ids=("ev_market",),
            chunk_id="chunk_market",
            text="Market movements followed cloud capex estimates.",
            source_ref="doc_market",
        ),
    )


def test_allocator_is_deterministic_evidence_scoped_and_budget_limited() -> None:
    allocator = ContextAllocator()
    budget = ContextBudget(max_chars=80, max_chunks=1)

    first = allocator.allocate(
        task=_task(),
        observations=_observations(),
        budget=budget,
        sequence_no=7,
    )
    second = allocator.allocate(
        task=_task(),
        observations=tuple(reversed(_observations())),
        budget=budget,
        sequence_no=7,
    )

    assert first == second
    assert first.sequence_no == 7
    assert first.evidence_ids == ("ev_paper",)
    assert tuple(chunk.chunk_id for chunk in first.chunks) == ("chunk_paper",)
    assert first.receipt.chunk_ids == ("chunk_paper",)
    assert first.receipt.content_sha256
    assert first.receipt.rules_sha256


def test_allocator_rejects_observations_outside_task_evidence_scope() -> None:
    allocator = ContextAllocator()

    with pytest.raises(ValueError, match="no observations match task evidence scope"):
        allocator.allocate(
            task=_task(),
            observations=(_observations()[1],),
            budget=ContextBudget(max_chars=100, max_chunks=2),
            sequence_no=1,
        )


def test_allocator_rejects_mixed_evidence_observation() -> None:
    mixed = Observation(
        dossier_id="dossier_world_models",
        observation_id="obs_mixed",
        evidence_ids=("ev_paper", "ev_market"),
        chunk_id="chunk_mixed",
        text="Mixed evidence must never cross a task boundary.",
        source_ref="doc_mixed",
    )

    with pytest.raises(ValueError, match="no observations match task evidence scope"):
        ContextAllocator().allocate(
            task=_task(),
            observations=(mixed,),
            budget=ContextBudget(max_chars=100, max_chunks=1),
            sequence_no=1,
        )


def test_evidence_id_permutations_and_duplicates_have_identical_context_hashes() -> None:
    first_task = TaskNode(
        task_id="task_canonical",
        dossier_id="dossier_world_models",
        objective="Read canonical evidence.",
        evidence_ids=("ev_b", "ev_a", "ev_b"),
    )
    second_task = first_task.model_copy(update={"evidence_ids": ("ev_a", "ev_b")})
    first_observation = Observation(
        dossier_id="dossier_world_models",
        observation_id="obs_canonical",
        evidence_ids=("ev_b", "ev_a", "ev_b"),
        chunk_id="chunk_canonical",
        text="Canonical evidence identity must not depend on input order.",
        source_ref="doc_canonical",
    )
    second_observation = first_observation.model_copy(update={"evidence_ids": ("ev_a", "ev_b")})

    first = ContextAllocator().allocate(
        task=first_task,
        observations=(first_observation,),
        budget=ContextBudget(max_chars=100, max_chunks=1),
        sequence_no=1,
    )
    second = ContextAllocator().allocate(
        task=second_task,
        observations=(second_observation,),
        budget=ContextBudget(max_chars=100, max_chunks=1),
        sequence_no=1,
    )

    assert first_task.evidence_ids == ("ev_a", "ev_b")
    assert first_observation.evidence_ids == ("ev_a", "ev_b")
    assert first.chunks[0].content_sha256 == second.chunks[0].content_sha256
    assert first.context_id == second.context_id
    assert first.receipt.receipt_sha256 == second.receipt.receipt_sha256


def test_receipt_binds_exact_chunk_content_provenance_and_observation_identity() -> None:
    first = ContextAllocator().allocate(
        task=_task(),
        observations=_observations()[:1],
        budget=ContextBudget(max_chars=100, max_chunks=1),
        sequence_no=3,
    )
    changed = Observation(
        dossier_id="dossier_world_models",
        observation_id="obs_paper_revised",
        evidence_ids=("ev_paper",),
        chunk_id="chunk_paper",
        text="World models connect simulation to planning with revised evidence.",
        source_ref="doc_revised",
    )
    second = ContextAllocator().allocate(
        task=_task(),
        observations=(changed,),
        budget=ContextBudget(max_chars=100, max_chunks=1),
        sequence_no=3,
    )

    assert first.context_id != second.context_id
    assert first.receipt.receipt_sha256 != second.receipt.receipt_sha256
    assert first.receipt.chunk_content_sha256s != second.receipt.chunk_content_sha256s
    assert first.receipt.source_refs == ("doc_paper",)
    assert first.receipt.observation_ids == ("obs_paper",)


def test_allocator_enforces_one_token_budget_with_documented_estimator() -> None:
    observation = Observation(
        dossier_id="dossier_world_models",
        observation_id="obs_token",
        evidence_ids=("ev_paper",),
        chunk_id="chunk_token",
        text="abcd",
        source_ref="doc_token",
    )
    selected = ContextAllocator().allocate(
        task=_task(),
        observations=(observation,),
        budget=ContextBudget(max_chars=100, max_chunks=1, max_tokens=1),
        sequence_no=1,
    )

    assert selected.receipt.max_tokens == 1
    assert selected.receipt.token_estimator == "ceil_chars_div_4"
    assert "token_estimator=ceil_chars_div_4" in selected.allocation_rules
    with pytest.raises(ValueError, match="context budget"):
        ContextAllocator().allocate(
            task=_task(),
            observations=(observation.model_copy(update={"text": "abcde"}),),
            budget=ContextBudget(max_chars=100, max_chunks=1, max_tokens=1),
            sequence_no=1,
        )


def test_worker_output_enforces_typed_results_and_status_transitions() -> None:
    base = {
        "task_id": "task_1",
        "dossier_id": "dossier_1",
        "context_id": "ctx_1",
        "context_receipt_sha256": "receipt_1",
    }
    result = WorkerResult(result_id="result_1", result_type="lineage", payload={"node": "paper"})

    completed = WorkerOutput(
        **base,
        status="completed_validated",
        results=(result,),
    )
    assert completed.results == (result,)
    with pytest.raises(ValueError, match="missing_context"):
        WorkerOutput(**base, status="needs_more_context")
    with pytest.raises(ValueError, match="requires typed results"):
        WorkerOutput(**base, status="completed_validated")
    with pytest.raises(ValueError, match="fallback"):
        WorkerOutput(**base, status="completed_validated", results=(result,), fallback_used=True)
    with pytest.raises(ValueError, match="child workflow request"):
        WorkerOutput(
            **base,
            status="completed_with_gaps",
            results=(result,),
            child_workflow_request=ChildWorkflowRequest(
                request_id="child_1",
                dossier_id="dossier_1",
                requesting_task_id="task_1",
                objective="Inspect a bounded source gap.",
                evidence_ids=("ev_1",),
                reason="Need source coverage.",
            ),
        )


def test_worker_result_payload_is_deeply_immutable_and_json_serializable() -> None:
    result = WorkerResult(
        result_id="result_immutable",
        result_type="lineage",
        payload={
            "outer": {"items": [{"kind": "paper"}], "tags": {"world", "model"}},
        },
    )

    with pytest.raises(TypeError):
        result.payload["new"] = "value"  # type: ignore[index]
    with pytest.raises(TypeError):
        result.payload["outer"]["items"][0]["kind"] = "changed"  # type: ignore[index]
    with pytest.raises(AttributeError):
        result.payload["outer"]["items"].append({"kind": "new"})  # type: ignore[union-attr]
    with pytest.raises(AttributeError):
        result.payload["outer"]["tags"].add("new")  # type: ignore[union-attr]

    assert result.to_json_dict() == {
        "result_id": "result_immutable",
        "result_type": "lineage",
        "payload": {"outer": {"items": [{"kind": "paper"}], "tags": ["model", "world"]}},
    }


def test_context_budget_rejects_non_positive_limits() -> None:
    with pytest.raises(ValueError, match="max_chars"):
        ContextBudget(max_chars=0, max_chunks=1)
