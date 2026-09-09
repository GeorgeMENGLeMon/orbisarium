from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from getinfo.harness.contracts import WorkerExecution
from getinfo.paper_atlas.contracts import PaperAtlasOperationName
from getinfo.paper_atlas.dependencies import AuthoritativeDependencySnapshot
from getinfo.paper_atlas.integrity import EvidenceAuthorityPort
from getinfo.paper_atlas.operation_models import OperationEnvelope
from getinfo.paper_atlas.operation_registry import OperationSpec
from getinfo.paper_atlas.projection_records import AcceptedOperation
from getinfo.paper_atlas.semantic_validation import validate_operation_semantics


AttemptDisposition = Literal[
    "accepted",
    "waiting_investigation",
    "retryable_blocked",
    "terminal_quality_failure",
    "budget_blocked",
]
ParseStatus = Literal[
    "not_parseable",
    "schema_invalid",
    "semantic_invalid",
    "accepted",
    "provider_blocked",
]


@dataclass(frozen=True)
class InterpretedOperation:
    parse_status: ParseStatus
    disposition: AttemptDisposition
    blocker_code: str | None
    envelope: OperationEnvelope[object] | None


def interpret_operation(
    *,
    execution: WorkerExecution,
    identity_mismatch: bool,
    operation: PaperAtlasOperationName,
    spec: OperationSpec[object],
    prior_operations: tuple[AcceptedOperation, ...],
    dependencies: AuthoritativeDependencySnapshot,
    context_evidence_ids: tuple[str, ...],
    authority: EvidenceAuthorityPort,
) -> InterpretedOperation:
    if identity_mismatch:
        return InterpretedOperation(
            parse_status="provider_blocked",
            disposition="terminal_quality_failure",
            blocker_code="pinned_model_identity_mismatch",
            envelope=None,
        )
    if execution.output.status not in {"completed", "completed_with_gaps"}:
        return InterpretedOperation(
            parse_status="provider_blocked",
            disposition="retryable_blocked",
            blocker_code=(
                execution.failure_kind or execution.output.status
            ),
            envelope=None,
        )
    if not execution.output.results:
        return InterpretedOperation(
            parse_status="not_parseable",
            disposition="terminal_quality_failure",
            blocker_code="missing_operation_result",
            envelope=None,
        )
    raw = execution.output.results[0].payload.get("payload")
    try:
        envelope = spec.envelope_model.model_validate(raw)
    except (TypeError, ValueError):
        return InterpretedOperation(
            parse_status="schema_invalid",
            disposition="terminal_quality_failure",
            blocker_code="malformed_operation_output",
            envelope=None,
        )
    try:
        validate_operation_semantics(
            operation_name=operation,
            envelope=envelope,
            prior_operations=prior_operations,
            dependencies=dependencies,
            context_evidence_ids=context_evidence_ids,
            authority=authority,
        )
    except ValueError as exc:
        return InterpretedOperation(
            parse_status="semantic_invalid",
            disposition="terminal_quality_failure",
            blocker_code=str(exc),
            envelope=envelope,
        )
    disposition: AttemptDisposition = "accepted"
    blocker: str | None = None
    if (
        envelope.child_workflow_requests
        and spec.allows_investigation
    ):
        disposition = "waiting_investigation"
    elif envelope.status in {
        "needs_more_context",
        "blocked_missing_evidence",
    }:
        disposition = (
            "waiting_investigation"
            if spec.allows_investigation
            and envelope.child_workflow_requests
            else "retryable_blocked"
        )
        blocker = envelope.status
    elif operation == "skeptical_critique":
        decision = envelope.payload.gate_decision
        if decision == "reject":
            disposition = "terminal_quality_failure"
            blocker = "critic_rejected"
        elif decision == "research_required":
            disposition = "waiting_investigation"
    return InterpretedOperation(
        parse_status="accepted",
        disposition=disposition,
        blocker_code=blocker,
        envelope=envelope,
    )


__all__ = [
    "AttemptDisposition",
    "InterpretedOperation",
    "interpret_operation",
]
