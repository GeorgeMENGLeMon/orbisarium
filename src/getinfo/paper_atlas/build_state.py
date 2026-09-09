from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter

from getinfo.paper_atlas.contracts import (
    PaperAtlasOperationName,
    PinnedModelRoute,
    digest,
)
from getinfo.paper_atlas.duration_ledger import (
    DurationLedger,
    DurationReservation,
    DurationSegment,
    reconstruct_runtime_deadline,
    remaining_wall_seconds,
    reserve_duration,
    settle_duration,
)


BuildLifecycle = Literal[
    "created",
    "running",
    "waiting_investigation",
    "retryable_blocked",
    "interrupted",
    "terminal_failed",
    "completed_validated",
]
RetryDisposition = Literal["same_build", "successor_required", "not_retryable"]
BuildPhase = Literal["prefix", "targeted", "suffix", "done"]
_PREFIX: tuple[PaperAtlasOperationName, ...] = (
    "paper_walkthrough",
    "nearest_neighbor_search",
    "ancestry_analysis",
    "competing_route_analysis",
    "missing_evidence_search",
    "novelty_analysis",
    "skeptical_critique",
)
_SUFFIX: tuple[PaperAtlasOperationName, ...] = (
    "opportunity_analysis",
    "experiment_compilation",
    "synthesis",
)


class StrictModel(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", protected_namespaces=()
    )


class BlackboardFrontier(StrictModel):
    sequence_no: int = Field(ge=0)
    snapshot_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class CanonicalGap(StrictModel):
    gap_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    severity: Literal["low", "medium", "high", "critical"]
    status: Literal["open", "resolved"] = "open"
    resolution_receipt_sha256s: tuple[str, ...] = ()


class GapResolution(StrictModel):
    gap_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    authority_receipt_sha256s: tuple[str, ...] = Field(min_length=1)


class ActiveOperation(StrictModel):
    operation_key: str
    operation_name: PaperAtlasOperationName
    round_no: int = Field(ge=1)
    attempt_no: int = Field(ge=1)
    request_manifest_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class AcceptedOperationRef(StrictModel):
    operation_key: str
    operation_name: PaperAtlasOperationName
    round_no: int = Field(ge=1)
    output_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    accepted_record_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class ConvergenceState(StrictModel):
    round_snapshot_sha256s: tuple[str, ...] = ()
    round_delta_sha256s: tuple[str, ...] = ()
    zero_gain_rounds: int = Field(default=0, ge=0)
    converged: bool = False


class PaperAtlasBuildState(StrictModel):
    schema_version: Literal[2] = 2
    revision: int = Field(ge=0)
    build_id: str
    predecessor_build_id: str | None = None
    request_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    dependency_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    policy_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    initial_frontier: BlackboardFrontier
    current_frontier: BlackboardFrontier
    lifecycle: BuildLifecycle
    phase: BuildPhase
    next_operation_index: int = Field(ge=0)
    targeted_round: int = Field(ge=0)
    active_operation: ActiveOperation | None
    accepted_operations: tuple[AcceptedOperationRef, ...]
    model_attempt_ids: tuple[str, ...]
    investigation_import_ids: tuple[str, ...]
    open_gaps: tuple[CanonicalGap, ...]
    convergence: ConvergenceState
    duration: DurationLedger
    charged_model_cost_usd: Decimal = Field(ge=Decimal("0"))
    pinned_route: PinnedModelRoute | None
    retry_disposition: RetryDisposition
    blocker_codes: tuple[str, ...]
    artifact_version_id: str | None
    projection_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


def new_build_state(
    *,
    build_id: str,
    request_sha256: str,
    dependency_sha256: str,
    policy_sha256: str,
    frontier: BlackboardFrontier,
    now_utc: datetime,
    predecessor_build_id: str | None = None,
) -> PaperAtlasBuildState:
    return PaperAtlasBuildState(
        revision=0,
        build_id=build_id,
        predecessor_build_id=predecessor_build_id,
        request_sha256=request_sha256,
        dependency_sha256=dependency_sha256,
        policy_sha256=policy_sha256,
        initial_frontier=frontier,
        current_frontier=frontier,
        lifecycle="created",
        phase="prefix",
        next_operation_index=0,
        targeted_round=0,
        active_operation=None,
        accepted_operations=(),
        model_attempt_ids=(),
        investigation_import_ids=(),
        open_gaps=(),
        convergence=ConvergenceState(),
        duration=DurationLedger(last_checkpoint_at_utc=now_utc),
        charged_model_cost_usd=Decimal("0"),
        pinned_route=None,
        retry_disposition="same_build",
        blocker_codes=(),
        artifact_version_id=None,
    )


class BuildEvent(StrictModel):
    event_type: str


class DependenciesResolved(BuildEvent):
    event_type: Literal["dependencies_resolved"] = "dependencies_resolved"


class RoutePinned(BuildEvent):
    event_type: Literal["route_pinned"] = "route_pinned"
    route: PinnedModelRoute


class OperationPrepared(BuildEvent):
    event_type: Literal["operation_prepared"] = "operation_prepared"
    active_operation: ActiveOperation


class ModelAttemptRecorded(BuildEvent):
    event_type: Literal["model_attempt_recorded"] = "model_attempt_recorded"
    attempt_id: str
    charged_cost_usd: Decimal = Field(ge=Decimal("0"))


class DurationReserved(BuildEvent):
    event_type: Literal["duration_reserved"] = "duration_reserved"
    reservation_id: str
    attempt_or_import_id: str
    reserved_seconds: Decimal = Field(gt=Decimal("0"))
    created_at_utc: AwareDatetime


class DurationSettled(BuildEvent):
    event_type: Literal["duration_settled"] = "duration_settled"
    reservation_id: str
    session_id: str
    started_at_utc: AwareDatetime
    ended_at_utc: AwareDatetime
    elapsed_seconds: Decimal = Field(ge=Decimal("0"))
    reason: str


class OperationAccepted(BuildEvent):
    event_type: Literal["operation_accepted"] = "operation_accepted"
    operation: AcceptedOperationRef
    opened_gaps: tuple[CanonicalGap, ...] = ()
    resolutions: tuple[GapResolution, ...] = ()
    critic_decision: Literal["accept", "research_required"] | None = None


class OperationNeedsResearch(BuildEvent):
    event_type: Literal["operation_needs_research"] = "operation_needs_research"
    operation_key: str
    output_status: Literal[
        "needs_more_context", "blocked_missing_evidence"
    ]
    gap_sha256s: tuple[str, ...]
    opened_gaps: tuple[CanonicalGap, ...] = ()
    resolutions: tuple[GapResolution, ...] = ()


class OperationRejected(BuildEvent):
    event_type: Literal["operation_rejected"] = "operation_rejected"
    operation_key: str
    blocker_code: str


class ImportApplied(BuildEvent):
    event_type: Literal["import_applied"] = "import_applied"
    import_id: str
    after_frontier: BlackboardFrontier
    resolutions: tuple[GapResolution, ...] = ()


class ConvergenceRecorded(BuildEvent):
    event_type: Literal["convergence_recorded"] = "convergence_recorded"
    snapshot_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    delta_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    gain_count: int = Field(ge=0)
    converged: bool


class BuildInterrupted(BuildEvent):
    event_type: Literal["build_interrupted"] = "build_interrupted"
    blocker_code: str
    successor_required: bool = True


class BuildRetryableBlocked(BuildEvent):
    event_type: Literal["build_retryable_blocked"] = "build_retryable_blocked"
    blocker_code: str


class BuildTerminalFailed(BuildEvent):
    event_type: Literal["build_terminal_failed"] = "build_terminal_failed"
    blocker_code: str


class ArtifactPersistPrepared(BuildEvent):
    event_type: Literal["artifact_persist_prepared"] = "artifact_persist_prepared"
    projection_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class ArtifactPersisted(BuildEvent):
    event_type: Literal["artifact_persisted"] = "artifact_persisted"
    artifact_version_id: str


class BuildCompleted(BuildEvent):
    event_type: Literal["build_completed"] = "build_completed"


Event = Annotated[
    DependenciesResolved
    | RoutePinned
    | OperationPrepared
    | ModelAttemptRecorded
    | DurationReserved
    | DurationSettled
    | OperationAccepted
    | OperationNeedsResearch
    | OperationRejected
    | ImportApplied
    | ConvergenceRecorded
    | BuildInterrupted
    | BuildRetryableBlocked
    | BuildTerminalFailed
    | ArtifactPersistPrepared
    | ArtifactPersisted
    | BuildCompleted,
    Field(discriminator="event_type"),
]
EVENT_ADAPTER = TypeAdapter(Event)


class InvalidBuildTransition(ValueError):
    pass


def _resolve_gaps(
    gaps: tuple[CanonicalGap, ...],
    resolutions: tuple[GapResolution, ...],
) -> tuple[CanonicalGap, ...]:
    by_hash = {item.gap_sha256: item for item in gaps}
    for resolution in resolutions:
        current = by_hash.get(resolution.gap_sha256)
        if current is None:
            raise InvalidBuildTransition("cannot resolve an unknown gap")
        by_hash[resolution.gap_sha256] = current.model_copy(
            update={
                "status": "resolved",
                "resolution_receipt_sha256s": tuple(
                    sorted(set(resolution.authority_receipt_sha256s))
                ),
            }
        )
    return tuple(sorted(by_hash.values(), key=lambda item: item.gap_sha256))


def reduce_build_event(
    state: PaperAtlasBuildState,
    event: Event,
) -> PaperAtlasBuildState:
    if state.lifecycle in {"terminal_failed", "completed_validated"}:
        raise InvalidBuildTransition("final build state is immutable")
    update: dict[str, object] = {"revision": state.revision + 1}
    if isinstance(event, DependenciesResolved):
        update |= {
            "lifecycle": "running",
            "retry_disposition": "same_build",
            "blocker_codes": (),
        }
    elif isinstance(event, RoutePinned):
        if state.pinned_route is not None and state.pinned_route != event.route:
            raise InvalidBuildTransition("pinned model route is immutable")
        update |= {"pinned_route": event.route, "lifecycle": "running"}
    elif isinstance(event, OperationPrepared):
        if state.active_operation is not None:
            raise InvalidBuildTransition("another operation is active")
        update |= {"active_operation": event.active_operation, "lifecycle": "running"}
    elif isinstance(event, ModelAttemptRecorded):
        if event.attempt_id in state.model_attempt_ids:
            raise InvalidBuildTransition("model attempt is already recorded")
        update |= {
            "model_attempt_ids": (*state.model_attempt_ids, event.attempt_id),
            "charged_model_cost_usd": (
                state.charged_model_cost_usd + event.charged_cost_usd
            ),
        }
    elif isinstance(event, DurationReserved):
        update["duration"] = reserve_duration(
            state.duration,
            reservation_id=event.reservation_id,
            attempt_or_import_id=event.attempt_or_import_id,
            reserved_seconds=event.reserved_seconds,
            now_utc=event.created_at_utc,
        )
    elif isinstance(event, DurationSettled):
        update["duration"] = settle_duration(
            state.duration,
            reservation_id=event.reservation_id,
            session_id=event.session_id,
            started_at_utc=event.started_at_utc,
            ended_at_utc=event.ended_at_utc,
            elapsed_seconds=event.elapsed_seconds,
            reason=event.reason,
        )
    elif isinstance(event, OperationNeedsResearch):
        gaps = {item.gap_sha256: item for item in state.open_gaps}
        gaps.update(
            {item.gap_sha256: item for item in event.opened_gaps}
        )
        update |= {
            "active_operation": None,
            "open_gaps": _resolve_gaps(
                tuple(gaps.values()), event.resolutions
            ),
            "lifecycle": (
                "waiting_investigation"
                if event.output_status == "needs_more_context"
                else "retryable_blocked"
            ),
            "retry_disposition": "same_build",
            "blocker_codes": (event.output_status,),
        }
    elif isinstance(event, OperationRejected):
        update |= {
            "active_operation": None,
            "lifecycle": "terminal_failed",
            "retry_disposition": "not_retryable",
            "blocker_codes": (event.blocker_code,),
        }
    elif isinstance(event, OperationAccepted):
        if event.critic_decision == "research_required" and not event.opened_gaps:
            raise InvalidBuildTransition("critic research request requires typed gaps")
        gaps = {
            item.gap_sha256: item for item in state.open_gaps
        }
        gaps.update({item.gap_sha256: item for item in event.opened_gaps})
        resolved = _resolve_gaps(tuple(gaps.values()), event.resolutions)
        accepted = (*state.accepted_operations, event.operation)
        phase = state.phase
        next_index = state.next_operation_index
        targeted_round = state.targeted_round
        if event.operation.operation_name in _PREFIX:
            next_index += 1
            if next_index == len(_PREFIX):
                phase, next_index = "targeted", 0
        elif event.operation.operation_name == "targeted_research":
            targeted_round = max(targeted_round, event.operation.round_no)
        elif event.operation.operation_name in _SUFFIX:
            next_index += 1
            if next_index == len(_SUFFIX):
                phase, next_index = "done", 0
        update |= {
            "accepted_operations": accepted,
            "open_gaps": resolved,
            "active_operation": None,
            "lifecycle": (
                "waiting_investigation"
                if event.critic_decision == "research_required"
                else "running"
            ),
            "phase": phase,
            "next_operation_index": next_index,
            "targeted_round": targeted_round,
            "blocker_codes": (),
        }
    elif isinstance(event, ImportApplied):
        update |= {
            "investigation_import_ids": (
                *state.investigation_import_ids,
                event.import_id,
            ),
            "current_frontier": event.after_frontier,
            "open_gaps": _resolve_gaps(state.open_gaps, event.resolutions),
            "lifecycle": "running",
            "blocker_codes": (),
        }
    elif isinstance(event, ConvergenceRecorded):
        zero = state.convergence.zero_gain_rounds + 1 if event.gain_count == 0 else 0
        convergence = state.convergence.model_copy(
            update={
                "round_snapshot_sha256s": (
                    *state.convergence.round_snapshot_sha256s,
                    event.snapshot_sha256,
                ),
                "round_delta_sha256s": (
                    *state.convergence.round_delta_sha256s,
                    event.delta_sha256,
                ),
                "zero_gain_rounds": zero,
                "converged": event.converged,
            }
        )
        update["convergence"] = convergence
        if event.converged:
            update |= {"phase": "suffix", "next_operation_index": 0}
    elif isinstance(event, BuildRetryableBlocked):
        update |= {
            "lifecycle": "retryable_blocked",
            "retry_disposition": "same_build",
            "blocker_codes": (event.blocker_code,),
            "active_operation": None,
        }
    elif isinstance(event, BuildInterrupted):
        update |= {
            "lifecycle": "interrupted",
            "retry_disposition": (
                "successor_required" if event.successor_required else "same_build"
            ),
            "blocker_codes": (event.blocker_code,),
        }
    elif isinstance(event, BuildTerminalFailed):
        update |= {
            "lifecycle": "terminal_failed",
            "retry_disposition": "not_retryable",
            "blocker_codes": (event.blocker_code,),
            "active_operation": None,
        }
    elif isinstance(event, ArtifactPersistPrepared):
        if state.phase != "done" or not state.convergence.converged:
            raise InvalidBuildTransition("artifact cannot persist before final gates")
        update["projection_sha256"] = event.projection_sha256
    elif isinstance(event, ArtifactPersisted):
        if state.projection_sha256 is None:
            raise InvalidBuildTransition("artifact persistence lacks intent")
        update["artifact_version_id"] = event.artifact_version_id
    elif isinstance(event, BuildCompleted):
        if state.artifact_version_id is None:
            raise InvalidBuildTransition("completed build requires persisted artifact")
        update |= {
            "lifecycle": "completed_validated",
            "retry_disposition": "not_retryable",
            "blocker_codes": (),
        }
    else:
        raise InvalidBuildTransition(f"unsupported build event: {event!r}")
    return state.model_copy(update=update)


def build_state_sha256(state: PaperAtlasBuildState) -> str:
    return digest(state)
