from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from math import isfinite
from types import MappingProxyType
from typing import Any


class ProcessState(StrEnum):
    CANDIDATE = "candidate"
    QUEUED = "queued"
    RUNNING = "running"
    WAITING_FOR_EVIDENCE = "waiting_for_evidence"
    WAITING_FOR_CHILD = "waiting_for_child"
    WAITING_FOR_LEASE = "waiting_for_lease"
    COMPLETED_VALIDATED = "completed_validated"
    COMPLETED_WITH_GAPS = "completed_with_gaps"
    BLOCKED_MISSING_EVIDENCE = "blocked_missing_evidence"
    BLOCKED_MODEL_UNAVAILABLE = "blocked_model_unavailable"
    BLOCKED_TOOL_UNAVAILABLE = "blocked_tool_unavailable"
    BLOCKED_UNKNOWN_EXTERNAL_OUTCOME = "blocked_unknown_external_outcome"
    FAILED_RETRYABLE = "failed_retryable"
    FAILED_QUALITY_GATE = "failed_quality_gate"
    DEFERRED_BUDGET = "deferred_budget"
    CANCELLED = "cancelled"
    SUPERSEDED = "superseded"


ORCHESTRATION_STATUS_TO_PROCESS_STATE: Mapping[str, ProcessState] = MappingProxyType(
    {
        "completed_validated": ProcessState.COMPLETED_VALIDATED,
        "completed_with_gaps": ProcessState.COMPLETED_WITH_GAPS,
        "blocked_missing_evidence": ProcessState.BLOCKED_MISSING_EVIDENCE,
        "blocked_model_unavailable": ProcessState.BLOCKED_MODEL_UNAVAILABLE,
        "blocked_tool_unavailable": ProcessState.BLOCKED_TOOL_UNAVAILABLE,
        "blocked_unknown_external_outcome": ProcessState.BLOCKED_UNKNOWN_EXTERNAL_OUTCOME,
        "failed_quality_gate": ProcessState.FAILED_QUALITY_GATE,
        "deferred_budget": ProcessState.DEFERRED_BUDGET,
    }
)


class InterruptState(StrEnum):
    CANDIDATE = "candidate"
    QUEUED = "queued"
    CONSUMED = "consumed"
    IGNORED = "ignored"
    SUPERSEDED = "superseded"


class LeaseState(StrEnum):
    ACTIVE = "active"
    EXHAUSTED = "exhausted"
    EXPIRED = "expired"
    REVOKED = "revoked"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def freeze_json(value: Any) -> Any:
    if isinstance(value, StrEnum):
        return value.value
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not isfinite(value):
            raise ValueError("JSON numbers must be finite")
        return value
    if isinstance(value, Mapping):
        if not all(isinstance(key, str) for key in value):
            raise TypeError("JSON object keys must be strings")
        return MappingProxyType(
            {key: freeze_json(value[key]) for key in sorted(value)}
        )
    if isinstance(value, (list, tuple)):
        return tuple(freeze_json(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(freeze_json(item) for item in value)
    raise TypeError(f"unsupported JSON value: {type(value).__name__}")


def to_plain_json(value: Any) -> Any:
    if isinstance(value, StrEnum):
        return value.value
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not isfinite(value):
            raise ValueError("JSON numbers must be finite")
        return value
    if isinstance(value, Mapping):
        return {key: to_plain_json(value[key]) for key in sorted(value)}
    if isinstance(value, (list, tuple)):
        return [to_plain_json(item) for item in value]
    if isinstance(value, (set, frozenset)):
        plain_items = [to_plain_json(item) for item in value]
        return sorted(
            plain_items,
            key=lambda item: json.dumps(
                item,
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=True,
            ),
        )
    raise TypeError(f"unsupported frozen JSON value: {type(value).__name__}")


def _frozen_mapping(value: Mapping[str, Any]) -> Mapping[str, Any]:
    frozen = freeze_json(value)
    if not isinstance(frozen, Mapping):
        raise TypeError("expected a JSON object")
    return frozen


def _validate_nonempty_string(name: str, value: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")


def _validate_optional_string(name: str, value: str | None) -> None:
    if value is not None:
        _validate_nonempty_string(name, value)


def _validate_instance(name: str, value: Any, expected_type: type[Any]) -> None:
    if not isinstance(value, expected_type):
        raise TypeError(f"{name} must be {expected_type.__name__}")


def _validate_finite_number(name: str, value: float) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
        raise ValueError(f"{name} must be a finite number")


def _validate_nonnegative_number(name: str, value: float) -> None:
    _validate_finite_number(name, value)
    if value < 0.0:
        raise ValueError(f"{name} must be nonnegative")


def _validate_positive_integer(name: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")


def _validate_nonnegative_integer(name: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a nonnegative integer")


def _validated_string_tuple(
    name: str,
    value: tuple[str, ...],
    *,
    required: bool = False,
) -> tuple[str, ...]:
    if isinstance(value, str):
        raise ValueError(f"{name} must be a sequence of strings, not a string")
    if isinstance(value, (set, frozenset)):
        items = tuple(sorted(value))
    else:
        try:
            items = tuple(value)
        except TypeError as exc:
            raise ValueError(f"{name} must be a sequence of strings") from exc
    if required and not items:
        raise ValueError(f"{name} must not be empty")
    for item in items:
        _validate_nonempty_string(f"{name} item", item)
    return items


def _validate_timestamp(name: str, value: str) -> datetime:
    _validate_nonempty_string(name, value)
    normalized = f"{value[:-1]}+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(f"{name} must be a valid ISO 8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{name} must include a timezone")
    return parsed


def _validate_finite_unit_interval(name: str, value: float) -> None:
    _validate_finite_number(name, value)
    if not 0.0 <= value <= 1.0:
        raise ValueError(f"{name} must be finite and between 0 and 1")


@dataclass(frozen=True)
class ProcessBudget:
    max_model_cost_usd: float
    max_wall_seconds: int
    max_compute_cost_usd: float = 0.0

    def __post_init__(self) -> None:
        _validate_nonnegative_number("max_model_cost_usd", self.max_model_cost_usd)
        _validate_nonnegative_number("max_compute_cost_usd", self.max_compute_cost_usd)
        _validate_positive_integer("max_wall_seconds", self.max_wall_seconds)


@dataclass(frozen=True)
class PriorityVector:
    expected_information_gain: float
    personal_research_relevance: float
    scientific_or_strategic_impact: float
    urgency: float
    evidence_gap_value: float
    expected_cost_and_risk: float

    def __post_init__(self) -> None:
        for name in (
            "expected_information_gain",
            "personal_research_relevance",
            "scientific_or_strategic_impact",
            "urgency",
            "evidence_gap_value",
            "expected_cost_and_risk",
        ):
            _validate_finite_unit_interval(name, getattr(self, name))
        if self.expected_cost_and_risk <= 0.0:
            raise ValueError("expected_cost_and_risk must be greater than zero")

    @property
    def score(self) -> float:
        numerator = (
            self.expected_information_gain
            * self.personal_research_relevance
            * self.scientific_or_strategic_impact
            * self.urgency
            * self.evidence_gap_value
        )
        return round(
            min(
                100.0,
                100.0 * numerator / max(0.05, self.expected_cost_and_risk),
            ),
            2,
        )

    @property
    def tier(self) -> str:
        if self.score >= 75.0:
            return "p0"
        if self.score >= 50.0:
            return "p1"
        if self.score >= 25.0:
            return "p2"
        return "p3"

    @classmethod
    def unit(cls) -> PriorityVector:
        return cls(
            expected_information_gain=1.0,
            personal_research_relevance=1.0,
            scientific_or_strategic_impact=1.0,
            urgency=1.0,
            evidence_gap_value=1.0,
            expected_cost_and_risk=1.0,
        )


@dataclass(frozen=True)
class ResearchProcess:
    id: str
    dossier_id: str
    process_type: str
    objective: str
    priority: PriorityVector
    budget: ProcessBudget
    state: ProcessState = ProcessState.CANDIDATE
    parent_process_id: str | None = None
    autonomy_lease_id: str | None = None
    context_snapshot_id: str | None = None
    evidence_ids: tuple[str, ...] = ()
    dependencies: tuple[str, ...] = ()
    deadline: str | None = None
    checkpoint: Mapping[str, Any] = field(default_factory=dict)
    attempts: int = 0
    blockers: tuple[str, ...] = ()
    result_refs: tuple[str, ...] = ()
    version: int = 1
    created_at: str = field(default_factory=_utc_now)
    updated_at: str = field(default_factory=_utc_now)
    raw: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _validate_instance("state", self.state, ProcessState)
        _validate_instance("priority", self.priority, PriorityVector)
        _validate_instance("budget", self.budget, ProcessBudget)
        _validate_nonempty_string("id", self.id)
        _validate_nonempty_string("dossier_id", self.dossier_id)
        _validate_nonempty_string("process_type", self.process_type)
        _validate_nonempty_string("objective", self.objective)
        _validate_optional_string("parent_process_id", self.parent_process_id)
        _validate_optional_string("autonomy_lease_id", self.autonomy_lease_id)
        _validate_optional_string("context_snapshot_id", self.context_snapshot_id)
        object.__setattr__(
            self,
            "evidence_ids",
            _validated_string_tuple("evidence_ids", self.evidence_ids),
        )
        object.__setattr__(
            self,
            "dependencies",
            _validated_string_tuple("dependencies", self.dependencies),
        )
        object.__setattr__(
            self,
            "blockers",
            _validated_string_tuple("blockers", self.blockers),
        )
        object.__setattr__(
            self,
            "result_refs",
            _validated_string_tuple("result_refs", self.result_refs),
        )
        if self.result_refs and self.state not in {
            ProcessState.COMPLETED_VALIDATED,
            ProcessState.COMPLETED_WITH_GAPS,
        }:
            raise ValueError(
                "result_refs are allowed only for completed_validated or "
                "completed_with_gaps processes"
            )
        _validate_nonnegative_integer("attempts", self.attempts)
        _validate_positive_integer("version", self.version)
        if self.deadline is not None:
            _validate_timestamp("deadline", self.deadline)
        created_at = _validate_timestamp("created_at", self.created_at)
        updated_at = _validate_timestamp("updated_at", self.updated_at)
        if updated_at < created_at:
            raise ValueError("updated_at must be at or after created_at")
        object.__setattr__(self, "checkpoint", _frozen_mapping(self.checkpoint))
        object.__setattr__(self, "raw", _frozen_mapping(self.raw))

    @property
    def process_id(self) -> str:
        return self.id

    @classmethod
    def create(
        cls,
        *,
        process_id: str,
        dossier_id: str,
        process_type: str,
        objective: str,
        priority: PriorityVector,
        budget: ProcessBudget,
        state: ProcessState = ProcessState.CANDIDATE,
        parent_process_id: str | None = None,
        autonomy_lease_id: str | None = None,
        context_snapshot_id: str | None = None,
        evidence_ids: tuple[str, ...] = (),
        dependencies: tuple[str, ...] = (),
        deadline: str | None = None,
        checkpoint: Mapping[str, Any] | None = None,
        attempts: int = 0,
        blockers: tuple[str, ...] = (),
        result_refs: tuple[str, ...] = (),
        version: int = 1,
        created_at: str | None = None,
        updated_at: str | None = None,
        raw: Mapping[str, Any] | None = None,
    ) -> ResearchProcess:
        timestamp = _utc_now()
        return cls(
            id=process_id,
            dossier_id=dossier_id,
            process_type=process_type,
            objective=objective,
            priority=priority,
            budget=budget,
            state=state,
            parent_process_id=parent_process_id,
            autonomy_lease_id=autonomy_lease_id,
            context_snapshot_id=context_snapshot_id,
            evidence_ids=evidence_ids,
            dependencies=dependencies,
            deadline=deadline,
            checkpoint={} if checkpoint is None else checkpoint,
            attempts=attempts,
            blockers=blockers,
            result_refs=result_refs,
            version=version,
            created_at=created_at or timestamp,
            updated_at=updated_at or timestamp,
            raw={} if raw is None else raw,
        )


@dataclass(frozen=True)
class ResearchInterrupt:
    id: str
    dedupe_key: str
    dossier_id: str | None
    interrupt_type: str
    source_ref: str
    state: InterruptState
    priority: PriorityVector
    payload: Mapping[str, Any]
    first_seen_at: str
    last_seen_at: str
    occurrence_count: int = 1
    consumed_by_process_id: str | None = None

    def __post_init__(self) -> None:
        _validate_instance("state", self.state, InterruptState)
        _validate_instance("priority", self.priority, PriorityVector)
        _validate_nonempty_string("id", self.id)
        _validate_nonempty_string("dedupe_key", self.dedupe_key)
        _validate_optional_string("dossier_id", self.dossier_id)
        _validate_nonempty_string("interrupt_type", self.interrupt_type)
        _validate_nonempty_string("source_ref", self.source_ref)
        _validate_positive_integer("occurrence_count", self.occurrence_count)
        _validate_optional_string(
            "consumed_by_process_id",
            self.consumed_by_process_id,
        )
        first_seen_at = _validate_timestamp("first_seen_at", self.first_seen_at)
        last_seen_at = _validate_timestamp("last_seen_at", self.last_seen_at)
        if last_seen_at < first_seen_at:
            raise ValueError("last_seen_at must be at or after first_seen_at")
        object.__setattr__(self, "payload", _frozen_mapping(self.payload))

    @property
    def interrupt_id(self) -> str:
        return self.id


@dataclass(frozen=True)
class AutonomyLease:
    id: str
    principal: str
    purpose: str
    state: LeaseState
    dossier_ids: tuple[str, ...]
    allowed_capabilities: tuple[str, ...]
    allowed_paths: tuple[str, ...]
    allowed_services: tuple[str, ...]
    allowed_network_scopes: tuple[str, ...]
    privacy_scopes: tuple[str, ...]
    max_model_cost_usd: float
    max_compute_cost_usd: float
    max_wall_seconds: int
    rollback_anchor: str | None
    public_side_effects: bool
    issued_at: str
    expires_at: str
    parent_lease_id: str | None = None
    raw: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _validate_instance("state", self.state, LeaseState)
        _validate_nonempty_string("id", self.id)
        _validate_nonempty_string("principal", self.principal)
        _validate_nonempty_string("purpose", self.purpose)
        for name, required in (
            ("dossier_ids", True),
            ("allowed_capabilities", True),
            ("allowed_paths", False),
            ("allowed_services", False),
            ("allowed_network_scopes", False),
            ("privacy_scopes", True),
        ):
            object.__setattr__(
                self,
                name,
                _validated_string_tuple(name, getattr(self, name), required=required),
            )
        _validate_nonnegative_number("max_model_cost_usd", self.max_model_cost_usd)
        _validate_nonnegative_number("max_compute_cost_usd", self.max_compute_cost_usd)
        _validate_positive_integer("max_wall_seconds", self.max_wall_seconds)
        _validate_optional_string("rollback_anchor", self.rollback_anchor)
        if not isinstance(self.public_side_effects, bool):
            raise ValueError("public_side_effects must be a boolean")
        issued_at = _validate_timestamp("issued_at", self.issued_at)
        expires_at = _validate_timestamp("expires_at", self.expires_at)
        if expires_at <= issued_at:
            raise ValueError("expires_at must be after issued_at")
        _validate_optional_string("parent_lease_id", self.parent_lease_id)
        object.__setattr__(self, "raw", _frozen_mapping(self.raw))

    @property
    def lease_id(self) -> str:
        return self.id


@dataclass(frozen=True)
class CognitiveDecision:
    id: str
    process_id: str
    operation: str
    decision_summary: str
    evidence_ids: tuple[str, ...]
    uncertainty: float
    proposed_syscalls: tuple[Mapping[str, Any], ...]
    child_workflow_requests: tuple[Mapping[str, Any], ...]
    expected_information_gain: float
    stop_or_continue: str
    created_at: str
    raw: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _validate_nonempty_string("id", self.id)
        _validate_nonempty_string("process_id", self.process_id)
        _validate_nonempty_string("operation", self.operation)
        _validate_nonempty_string("decision_summary", self.decision_summary)
        object.__setattr__(
            self,
            "evidence_ids",
            _validated_string_tuple("evidence_ids", self.evidence_ids),
        )
        _validate_finite_unit_interval("uncertainty", self.uncertainty)
        _validate_finite_unit_interval(
            "expected_information_gain",
            self.expected_information_gain,
        )
        _validate_nonempty_string("stop_or_continue", self.stop_or_continue)
        _validate_timestamp("created_at", self.created_at)
        proposed_syscalls = freeze_json(self.proposed_syscalls)
        child_workflow_requests = freeze_json(self.child_workflow_requests)
        if not isinstance(proposed_syscalls, tuple) or not all(
            isinstance(request, Mapping) for request in proposed_syscalls
        ):
            raise TypeError("proposed_syscalls must contain JSON objects")
        if not isinstance(child_workflow_requests, tuple) or not all(
            isinstance(request, Mapping) for request in child_workflow_requests
        ):
            raise TypeError("child_workflow_requests must contain JSON objects")
        object.__setattr__(self, "proposed_syscalls", proposed_syscalls)
        object.__setattr__(self, "child_workflow_requests", child_workflow_requests)
        object.__setattr__(self, "raw", _frozen_mapping(self.raw))

    @property
    def decision_id(self) -> str:
        return self.id


@dataclass(frozen=True)
class ProcessEvent:
    id: str
    process_id: str
    sequence_no: int
    event_type: str
    actor_type: str
    actor_id: str | None
    payload: Mapping[str, Any]
    created_at: str

    def __post_init__(self) -> None:
        _validate_nonempty_string("id", self.id)
        _validate_nonempty_string("process_id", self.process_id)
        _validate_positive_integer("sequence_no", self.sequence_no)
        _validate_nonempty_string("event_type", self.event_type)
        _validate_nonempty_string("actor_type", self.actor_type)
        _validate_optional_string("actor_id", self.actor_id)
        _validate_timestamp("created_at", self.created_at)
        object.__setattr__(self, "payload", _frozen_mapping(self.payload))


@dataclass(frozen=True)
class TransitionDecision:
    allowed: bool
    source_state: ProcessState | InterruptState | LeaseState
    target_state: ProcessState | InterruptState | LeaseState
    reason: str

    def __post_init__(self) -> None:
        _validate_instance("allowed", self.allowed, bool)
        state_types = (ProcessState, InterruptState, LeaseState)
        if not isinstance(self.source_state, state_types):
            raise TypeError("source_state must be a microkernel state enum")
        if type(self.target_state) is not type(self.source_state):
            raise TypeError("source_state and target_state must use the same enum")
        _validate_nonempty_string("reason", self.reason)
