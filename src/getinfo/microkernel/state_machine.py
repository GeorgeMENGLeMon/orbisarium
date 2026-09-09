from __future__ import annotations

from getinfo.microkernel.models import (
    InterruptState,
    LeaseState,
    ProcessState,
    TransitionDecision,
)


ALLOWED_PROCESS_TRANSITIONS: dict[ProcessState, frozenset[ProcessState]] = {
    ProcessState.CANDIDATE: frozenset(
        {
            ProcessState.QUEUED,
            ProcessState.CANCELLED,
            ProcessState.SUPERSEDED,
        }
    ),
    ProcessState.QUEUED: frozenset(
        {
            ProcessState.RUNNING,
            ProcessState.WAITING_FOR_LEASE,
            ProcessState.DEFERRED_BUDGET,
            ProcessState.CANCELLED,
            ProcessState.SUPERSEDED,
        }
    ),
    ProcessState.RUNNING: frozenset(
        {
            ProcessState.QUEUED,
            ProcessState.WAITING_FOR_EVIDENCE,
            ProcessState.WAITING_FOR_CHILD,
            ProcessState.WAITING_FOR_LEASE,
            ProcessState.COMPLETED_VALIDATED,
            ProcessState.COMPLETED_WITH_GAPS,
            ProcessState.BLOCKED_MISSING_EVIDENCE,
            ProcessState.BLOCKED_MODEL_UNAVAILABLE,
            ProcessState.BLOCKED_TOOL_UNAVAILABLE,
            ProcessState.BLOCKED_UNKNOWN_EXTERNAL_OUTCOME,
            ProcessState.FAILED_RETRYABLE,
            ProcessState.FAILED_QUALITY_GATE,
            ProcessState.DEFERRED_BUDGET,
            ProcessState.CANCELLED,
            ProcessState.SUPERSEDED,
        }
    ),
    ProcessState.WAITING_FOR_EVIDENCE: frozenset(
        {
            ProcessState.QUEUED,
            ProcessState.RUNNING,
            ProcessState.BLOCKED_MISSING_EVIDENCE,
            ProcessState.CANCELLED,
            ProcessState.SUPERSEDED,
        }
    ),
    ProcessState.WAITING_FOR_CHILD: frozenset(
        {
            ProcessState.QUEUED,
            ProcessState.RUNNING,
            ProcessState.FAILED_RETRYABLE,
            ProcessState.CANCELLED,
            ProcessState.SUPERSEDED,
        }
    ),
    ProcessState.WAITING_FOR_LEASE: frozenset(
        {
            ProcessState.QUEUED,
            ProcessState.RUNNING,
            ProcessState.DEFERRED_BUDGET,
            ProcessState.CANCELLED,
            ProcessState.SUPERSEDED,
        }
    ),
    ProcessState.COMPLETED_VALIDATED: frozenset({ProcessState.SUPERSEDED}),
    ProcessState.COMPLETED_WITH_GAPS: frozenset(
        {ProcessState.QUEUED, ProcessState.SUPERSEDED}
    ),
    ProcessState.BLOCKED_MISSING_EVIDENCE: frozenset(
        {
            ProcessState.QUEUED,
            ProcessState.CANCELLED,
            ProcessState.SUPERSEDED,
        }
    ),
    ProcessState.BLOCKED_MODEL_UNAVAILABLE: frozenset(
        {
            ProcessState.QUEUED,
            ProcessState.CANCELLED,
            ProcessState.SUPERSEDED,
        }
    ),
    ProcessState.BLOCKED_TOOL_UNAVAILABLE: frozenset(
        {
            ProcessState.QUEUED,
            ProcessState.CANCELLED,
            ProcessState.SUPERSEDED,
        }
    ),
    ProcessState.BLOCKED_UNKNOWN_EXTERNAL_OUTCOME: frozenset(
        {
            ProcessState.QUEUED,
            ProcessState.CANCELLED,
            ProcessState.SUPERSEDED,
        }
    ),
    ProcessState.FAILED_RETRYABLE: frozenset(
        {
            ProcessState.QUEUED,
            ProcessState.CANCELLED,
            ProcessState.SUPERSEDED,
        }
    ),
    ProcessState.FAILED_QUALITY_GATE: frozenset(
        {
            ProcessState.QUEUED,
            ProcessState.CANCELLED,
            ProcessState.SUPERSEDED,
        }
    ),
    ProcessState.DEFERRED_BUDGET: frozenset(
        {
            ProcessState.QUEUED,
            ProcessState.CANCELLED,
            ProcessState.SUPERSEDED,
        }
    ),
    ProcessState.CANCELLED: frozenset({ProcessState.SUPERSEDED}),
    ProcessState.SUPERSEDED: frozenset(),
}


ALLOWED_INTERRUPT_TRANSITIONS: dict[InterruptState, frozenset[InterruptState]] = {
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


ALLOWED_LEASE_TRANSITIONS: dict[LeaseState, frozenset[LeaseState]] = {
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


BLOCKED_PROCESS_STATES = frozenset(
    {
        ProcessState.BLOCKED_MISSING_EVIDENCE,
        ProcessState.BLOCKED_MODEL_UNAVAILABLE,
        ProcessState.BLOCKED_TOOL_UNAVAILABLE,
        ProcessState.BLOCKED_UNKNOWN_EXTERNAL_OUTCOME,
    }
)


def _decision(
    source: ProcessState | InterruptState | LeaseState,
    target: ProcessState | InterruptState | LeaseState,
    allowed: bool,
) -> TransitionDecision:
    reason = (
        "allowed transition"
        if allowed
        else f"transition from {source.value} to {target.value} is not allowed"
    )
    return TransitionDecision(
        allowed=allowed,
        source_state=source,
        target_state=target,
        reason=reason,
    )


def validate_process_transition(
    source: str | ProcessState,
    target: str | ProcessState,
    *,
    blocker_cleared: bool = False,
) -> TransitionDecision:
    if not isinstance(blocker_cleared, bool):
        raise TypeError("blocker_cleared must be a boolean")
    source_state = source if isinstance(source, ProcessState) else ProcessState(source)
    target_state = target if isinstance(target, ProcessState) else ProcessState(target)
    if (
        source_state in BLOCKED_PROCESS_STATES
        and target_state is ProcessState.QUEUED
        and not blocker_cleared
    ):
        return TransitionDecision(
            allowed=False,
            source_state=source_state,
            target_state=target_state,
            reason="blocked process requires blocker_cleared=True before requeue",
        )
    return _decision(
        source_state,
        target_state,
        target_state in ALLOWED_PROCESS_TRANSITIONS[source_state],
    )


def validate_interrupt_transition(
    source: str | InterruptState,
    target: str | InterruptState,
) -> TransitionDecision:
    source_state = source if isinstance(source, InterruptState) else InterruptState(source)
    target_state = target if isinstance(target, InterruptState) else InterruptState(target)
    return _decision(
        source_state,
        target_state,
        target_state in ALLOWED_INTERRUPT_TRANSITIONS[source_state],
    )


def validate_lease_transition(
    source: str | LeaseState,
    target: str | LeaseState,
) -> TransitionDecision:
    source_state = source if isinstance(source, LeaseState) else LeaseState(source)
    target_state = target if isinstance(target, LeaseState) else LeaseState(target)
    return _decision(
        source_state,
        target_state,
        target_state in ALLOWED_LEASE_TRANSITIONS[source_state],
    )
