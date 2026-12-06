import json
from dataclasses import FrozenInstanceError
from typing import Any, Mapping

import pytest

from getinfo.microkernel.models import (
    AutonomyLease,
    CognitiveDecision,
    InterruptState,
    LeaseState,
    PriorityVector,
    ProcessBudget,
    ProcessEvent,
    ProcessState,
    ResearchInterrupt,
    ResearchProcess,
    TransitionDecision,
    freeze_json,
    to_plain_json,
)
from getinfo.microkernel.state_machine import (
    validate_interrupt_transition,
    validate_lease_transition,
    validate_process_transition,
)


NOW = "2026-07-18T08:00:00Z"
LATER = "2026-07-18T09:00:00Z"

EXPECTED_INTERRUPT_TRANSITIONS = {
    InterruptState.CANDIDATE: frozenset(
        {
            InterruptState.QUEUED,
            InterruptState.IGNORED,
            InterruptState.SUPERSEDED,
        }
    ),
    InterruptState.QUEUED: frozenset(
        {
            InterruptState.CONSUMED,
            InterruptState.IGNORED,
            InterruptState.SUPERSEDED,
        }
    ),
    InterruptState.CONSUMED: frozenset({InterruptState.SUPERSEDED}),
    InterruptState.IGNORED: frozenset({InterruptState.SUPERSEDED}),
    InterruptState.SUPERSEDED: frozenset(),
}

EXPECTED_LEASE_TRANSITIONS = {
    LeaseState.ACTIVE: frozenset(
        {
            LeaseState.EXHAUSTED,
            LeaseState.EXPIRED,
            LeaseState.REVOKED,
        }
    ),
    LeaseState.EXHAUSTED: frozenset(),
    LeaseState.EXPIRED: frozenset(),
    LeaseState.REVOKED: frozenset(),
}


def _valid_lease(**overrides: Any) -> AutonomyLease:
    values: dict[str, Any] = {
        "id": "lease_1",
        "principal": "research_director",
        "purpose": "investigate dossier",
        "state": LeaseState.ACTIVE,
        "dossier_ids": ("dossier_1",),
        "allowed_capabilities": ("search_public",),
        "allowed_paths": ("/workspace",),
        "allowed_services": ("search",),
        "allowed_network_scopes": ("public",),
        "privacy_scopes": ("public",),
        "max_model_cost_usd": 2.0,
        "max_compute_cost_usd": 1.0,
        "max_wall_seconds": 3600,
        "rollback_anchor": "git:abc123",
        "public_side_effects": False,
        "issued_at": NOW,
        "expires_at": LATER,
        "raw": {"nested": {"value": 1}},
    }
    values.update(overrides)
    return AutonomyLease(**values)


def _valid_process(**overrides: Any) -> ResearchProcess:
    values: dict[str, Any] = {
        "process_id": "process_1",
        "dossier_id": "dossier_1",
        "process_type": "investigation",
        "objective": "Resolve the evidence gap.",
        "priority": PriorityVector.unit(),
        "budget": ProcessBudget(max_model_cost_usd=2.0, max_wall_seconds=3600),
        "created_at": NOW,
        "updated_at": NOW,
    }
    values.update(overrides)
    return ResearchProcess.create(**values)


def _valid_interrupt(**overrides: Any) -> ResearchInterrupt:
    values: dict[str, Any] = {
        "id": "interrupt_1",
        "dedupe_key": "dedupe_1",
        "dossier_id": "dossier_1",
        "interrupt_type": "high_value_signal",
        "source_ref": "signal_1",
        "state": InterruptState.CANDIDATE,
        "priority": PriorityVector.unit(),
        "payload": {},
        "first_seen_at": NOW,
        "last_seen_at": NOW,
    }
    values.update(overrides)
    return ResearchInterrupt(**values)


def _valid_decision(**overrides: Any) -> CognitiveDecision:
    values: dict[str, Any] = {
        "id": "decision_1",
        "process_id": "process_1",
        "operation": "search",
        "decision_summary": "Search the strongest evidence gap.",
        "evidence_ids": ("evidence_1",),
        "uncertainty": 0.2,
        "proposed_syscalls": (),
        "child_workflow_requests": (),
        "expected_information_gain": 0.8,
        "stop_or_continue": "continue",
        "created_at": NOW,
    }
    values.update(overrides)
    return CognitiveDecision(**values)


def _valid_event(**overrides: Any) -> ProcessEvent:
    values: dict[str, Any] = {
        "id": "event_1",
        "process_id": "process_1",
        "sequence_no": 1,
        "event_type": "process_created",
        "actor_type": "system",
        "actor_id": None,
        "payload": {},
        "created_at": NOW,
    }
    values.update(overrides)
    return ProcessEvent(**values)


def _mutate_nested(mapping: Mapping[str, Any]) -> None:
    mapping["nested"]["value"] = 2


def test_priority_vector_calculates_stable_score_and_tier() -> None:
    vector = PriorityVector(
        expected_information_gain=0.9,
        personal_research_relevance=0.9,
        scientific_or_strategic_impact=0.8,
        urgency=0.8,
        evidence_gap_value=0.7,
        expected_cost_and_risk=0.4,
    )
    assert vector.score == 90.72
    assert vector.tier == "p0"


def test_research_process_is_immutable() -> None:
    process = ResearchProcess.create(
        process_id="process_1",
        dossier_id="dossier_1",
        process_type="investigation",
        objective="Resolve the evidence gap.",
        priority=PriorityVector.unit(),
        budget=ProcessBudget(max_model_cost_usd=2.0, max_wall_seconds=3600),
    )
    with pytest.raises(FrozenInstanceError):
        process.state = ProcessState.RUNNING  # type: ignore[misc]


def test_process_cannot_claim_completion_from_model_block() -> None:
    decision = validate_process_transition(
        ProcessState.BLOCKED_MODEL_UNAVAILABLE,
        ProcessState.COMPLETED_VALIDATED,
    )
    assert decision.allowed is False


def test_retryable_process_can_return_to_queue() -> None:
    decision = validate_process_transition(
        ProcessState.FAILED_RETRYABLE,
        ProcessState.QUEUED,
    )
    assert decision.allowed is True


@pytest.mark.parametrize(
    "blocked_state",
    [
        ProcessState.BLOCKED_MISSING_EVIDENCE,
        ProcessState.BLOCKED_MODEL_UNAVAILABLE,
        ProcessState.BLOCKED_TOOL_UNAVAILABLE,
    ],
)
def test_blocked_process_cannot_requeue_without_clearance(
    blocked_state: ProcessState,
) -> None:
    decision = validate_process_transition(blocked_state, ProcessState.QUEUED)

    assert decision.allowed is False
    assert "blocker" in decision.reason


@pytest.mark.parametrize(
    "blocked_state",
    [
        ProcessState.BLOCKED_MISSING_EVIDENCE,
        ProcessState.BLOCKED_MODEL_UNAVAILABLE,
        ProcessState.BLOCKED_TOOL_UNAVAILABLE,
    ],
)
def test_blocked_process_can_requeue_after_clearance(
    blocked_state: ProcessState,
) -> None:
    decision = validate_process_transition(
        blocked_state,
        ProcessState.QUEUED,
        blocker_cleared=True,
    )

    assert decision.allowed is True


def test_blocker_clearance_requires_boolean_proof() -> None:
    with pytest.raises(TypeError):
        validate_process_transition(
            ProcessState.BLOCKED_MODEL_UNAVAILABLE,
            ProcessState.QUEUED,
            blocker_cleared=1,
        )


def test_json_like_record_fields_are_deeply_immutable() -> None:
    process = ResearchProcess.create(
        process_id="process_1",
        dossier_id="dossier_1",
        process_type="investigation",
        objective="Resolve the evidence gap.",
        priority=PriorityVector.unit(),
        budget=ProcessBudget(max_model_cost_usd=2.0, max_wall_seconds=3600),
        checkpoint={"nested": {"value": 1}, "items": [{"value": 1}]},
        raw={"nested": {"value": 1}},
        created_at=NOW,
        updated_at=NOW,
    )
    interrupt = ResearchInterrupt(
        id="interrupt_1",
        dedupe_key="dedupe_1",
        dossier_id="dossier_1",
        interrupt_type="high_value_signal",
        source_ref="signal_1",
        state=InterruptState.CANDIDATE,
        priority=PriorityVector.unit(),
        payload={"nested": {"value": 1}},
        first_seen_at=NOW,
        last_seen_at=NOW,
    )
    lease = _valid_lease()
    decision = CognitiveDecision(
        id="decision_1",
        process_id="process_1",
        operation="search",
        decision_summary="Search the strongest evidence gap.",
        evidence_ids=("evidence_1",),
        uncertainty=0.2,
        proposed_syscalls=({"nested": {"value": 1}},),
        child_workflow_requests=({"nested": {"value": 1}},),
        expected_information_gain=0.8,
        stop_or_continue="continue",
        created_at=NOW,
        raw={"nested": {"value": 1}},
    )
    event = ProcessEvent(
        id="event_1",
        process_id="process_1",
        sequence_no=1,
        event_type="process_created",
        actor_type="system",
        actor_id=None,
        payload={"nested": {"value": 1}},
        created_at=NOW,
    )

    immutable_mappings = (
        process.checkpoint,
        process.raw,
        interrupt.payload,
        lease.raw,
        decision.proposed_syscalls[0],
        decision.child_workflow_requests[0],
        decision.raw,
        event.payload,
    )
    for mapping in immutable_mappings:
        with pytest.raises(TypeError):
            _mutate_nested(mapping)
    assert isinstance(process.checkpoint["items"], tuple)


def test_frozen_json_has_stable_plain_conversion() -> None:
    frozen = freeze_json(
        {
            "z": [{"b": 2, "a": 1}],
            "a": {"values": {3, 1, 2}},
        }
    )

    plain = to_plain_json(frozen)

    assert json.dumps(plain, separators=(",", ":")) == (
        '{"a":{"values":[1,2,3]},"z":[{"a":1,"b":2}]}'
    )


def test_process_budget_rejects_invalid_limits() -> None:
    invalid_budgets = (
        {
            "max_model_cost_usd": -0.01,
            "max_compute_cost_usd": 1.0,
            "max_wall_seconds": 3600,
        },
        {
            "max_model_cost_usd": float("nan"),
            "max_compute_cost_usd": 1.0,
            "max_wall_seconds": 3600,
        },
        {
            "max_model_cost_usd": 1.0,
            "max_compute_cost_usd": -0.01,
            "max_wall_seconds": 3600,
        },
        {
            "max_model_cost_usd": 1.0,
            "max_compute_cost_usd": float("inf"),
            "max_wall_seconds": 3600,
        },
        {
            "max_model_cost_usd": 1.0,
            "max_compute_cost_usd": 1.0,
            "max_wall_seconds": 0,
        },
        {
            "max_model_cost_usd": 1.0,
            "max_compute_cost_usd": 1.0,
            "max_wall_seconds": float("inf"),
        },
    )
    for values in invalid_budgets:
        with pytest.raises(ValueError):
            ProcessBudget(**values)


def test_autonomy_lease_rejects_invalid_identity_scope_limits_and_time() -> None:
    invalid_overrides = (
        {"id": ""},
        {"principal": "   "},
        {"purpose": ""},
        {"dossier_ids": ()},
        {"dossier_ids": "dossier_1"},
        {"allowed_capabilities": ()},
        {"privacy_scopes": ()},
        {"allowed_paths": ("",)},
        {"allowed_services": ("",)},
        {"allowed_network_scopes": ("",)},
        {"max_model_cost_usd": -0.01},
        {"max_compute_cost_usd": float("inf")},
        {"max_wall_seconds": 0},
        {"issued_at": "not-a-timestamp"},
        {"expires_at": "2026-07-18T09:00:00"},
    )
    for overrides in invalid_overrides:
        with pytest.raises(ValueError):
            _valid_lease(**overrides)


def test_parent_lease_reference_does_not_claim_attenuation() -> None:
    lease = _valid_lease(
        parent_lease_id="parent_lease",
        allowed_capabilities=("search_public", "run_sandbox"),
    )

    assert lease.parent_lease_id == "parent_lease"


def test_research_process_rejects_invalid_identity_counts_and_time() -> None:
    invalid_overrides = (
        {"process_id": ""},
        {"dossier_id": "   "},
        {"process_type": ""},
        {"objective": ""},
        {"version": 0},
        {"attempts": -1},
        {"deadline": "tomorrow"},
        {"created_at": "2026-07-18T08:00:00"},
        {"updated_at": "invalid"},
    )
    for overrides in invalid_overrides:
        with pytest.raises(ValueError):
            _valid_process(**overrides)


def test_research_interrupt_rejects_invalid_identity_count_and_time() -> None:
    invalid_overrides = (
        {"id": ""},
        {"dedupe_key": "   "},
        {"interrupt_type": ""},
        {"source_ref": ""},
        {"dossier_id": ""},
        {"occurrence_count": 0},
        {"first_seen_at": "invalid"},
        {"last_seen_at": "2026-07-18T08:00:00"},
    )
    for overrides in invalid_overrides:
        with pytest.raises(ValueError):
            _valid_interrupt(**overrides)


def test_cognitive_decision_rejects_invalid_bounds_identity_and_time() -> None:
    invalid_overrides = (
        {"id": ""},
        {"process_id": ""},
        {"operation": "   "},
        {"decision_summary": ""},
        {"stop_or_continue": ""},
        {"uncertainty": -0.01},
        {"uncertainty": float("inf")},
        {"expected_information_gain": 1.01},
        {"created_at": "invalid"},
    )
    for overrides in invalid_overrides:
        with pytest.raises(ValueError):
            _valid_decision(**overrides)


def test_process_event_rejects_invalid_identity_sequence_and_time() -> None:
    invalid_overrides = (
        {"id": ""},
        {"process_id": ""},
        {"sequence_no": 0},
        {"event_type": ""},
        {"actor_type": ""},
        {"actor_id": ""},
        {"created_at": "invalid"},
    )
    for overrides in invalid_overrides:
        with pytest.raises(ValueError):
            _valid_event(**overrides)


@pytest.mark.parametrize(
    ("source", "target"),
    [
        (source, target)
        for source in InterruptState
        for target in InterruptState
    ],
)
def test_interrupt_transition_map_matches_published_policy(
    source: InterruptState,
    target: InterruptState,
) -> None:
    decision = validate_interrupt_transition(source, target)

    assert decision.allowed is (target in EXPECTED_INTERRUPT_TRANSITIONS[source])


@pytest.mark.parametrize(
    ("source", "target"),
    [
        (source, target)
        for source in LeaseState
        for target in LeaseState
    ],
)
def test_lease_transition_map_matches_published_policy(
    source: LeaseState,
    target: LeaseState,
) -> None:
    decision = validate_lease_transition(source, target)

    assert decision.allowed is (target in EXPECTED_LEASE_TRANSITIONS[source])


@pytest.mark.parametrize("state", list(InterruptState))
def test_interrupt_self_transitions_are_rejected(state: InterruptState) -> None:
    assert validate_interrupt_transition(state, state).allowed is False


@pytest.mark.parametrize("state", list(LeaseState))
def test_lease_self_transitions_are_rejected(state: LeaseState) -> None:
    assert validate_lease_transition(state, state).allowed is False


@pytest.mark.parametrize(
    "factory",
    [
        lambda: _valid_process(state=InterruptState.CANDIDATE),
        lambda: _valid_interrupt(state=ProcessState.CANDIDATE),
        lambda: _valid_lease(state="active"),
    ],
)
def test_records_require_their_exact_state_enum(factory: Any) -> None:
    with pytest.raises(TypeError):
        factory()


@pytest.mark.parametrize("wall_seconds", [True, 1.5])
def test_process_budget_requires_integer_wall_seconds(wall_seconds: Any) -> None:
    with pytest.raises(ValueError):
        ProcessBudget(max_model_cost_usd=1.0, max_wall_seconds=wall_seconds)


@pytest.mark.parametrize("wall_seconds", [False, 1.5])
def test_autonomy_lease_requires_integer_wall_seconds(wall_seconds: Any) -> None:
    with pytest.raises(ValueError):
        _valid_lease(max_wall_seconds=wall_seconds)


@pytest.mark.parametrize(
    "factory",
    [
        lambda: _valid_process(priority="p0"),
        lambda: _valid_process(budget={"max_model_cost_usd": 1.0}),
        lambda: _valid_interrupt(priority="p0"),
    ],
)
def test_records_reject_invalid_typed_dependencies(factory: Any) -> None:
    with pytest.raises(TypeError):
        factory()


@pytest.mark.parametrize(
    "values",
    [
        {
            "allowed": 1,
            "source_state": ProcessState.CANDIDATE,
            "target_state": ProcessState.QUEUED,
            "reason": "allowed transition",
        },
        {
            "allowed": True,
            "source_state": ProcessState.CANDIDATE,
            "target_state": InterruptState.QUEUED,
            "reason": "allowed transition",
        },
    ],
)
def test_transition_decision_enforces_runtime_types(values: dict[str, Any]) -> None:
    with pytest.raises(TypeError):
        TransitionDecision(**values)


def test_process_rejects_updated_at_before_created_at_in_absolute_time() -> None:
    with pytest.raises(ValueError, match="updated_at"):
        _valid_process(
            created_at="2026-07-18T08:00:00Z",
            updated_at="2026-07-18T09:00:00+02:00",
        )


def test_process_time_order_uses_offsets_without_constraining_deadline() -> None:
    process = _valid_process(
        created_at="2026-07-18T10:00:00+02:00",
        updated_at="2026-07-18T08:30:00Z",
        deadline="2026-07-17T00:00:00Z",
    )

    assert process.updated_at == "2026-07-18T08:30:00Z"


def test_interrupt_rejects_last_seen_before_first_seen_in_absolute_time() -> None:
    with pytest.raises(ValueError, match="last_seen_at"):
        _valid_interrupt(
            first_seen_at="2026-07-18T08:00:00Z",
            last_seen_at="2026-07-18T09:00:00+02:00",
        )


def test_interrupt_time_order_uses_offsets() -> None:
    interrupt = _valid_interrupt(
        first_seen_at="2026-07-18T10:00:00+02:00",
        last_seen_at="2026-07-18T08:30:00Z",
    )

    assert interrupt.last_seen_at == "2026-07-18T08:30:00Z"


@pytest.mark.parametrize(
    "expires_at",
    [
        "2026-07-18T08:00:00Z",
        "2026-07-18T09:00:00+02:00",
    ],
)
def test_lease_requires_expiry_after_issue_in_absolute_time(expires_at: str) -> None:
    with pytest.raises(ValueError, match="expires_at"):
        _valid_lease(issued_at="2026-07-18T08:00:00Z", expires_at=expires_at)


def test_lease_time_order_uses_offsets() -> None:
    lease = _valid_lease(
        issued_at="2026-07-18T10:00:00+02:00",
        expires_at="2026-07-18T08:30:00Z",
    )

    assert lease.expires_at == "2026-07-18T08:30:00Z"
