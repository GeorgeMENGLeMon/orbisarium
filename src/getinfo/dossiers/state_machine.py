from __future__ import annotations

from getinfo.dossiers.models import (
    CompletionDecision,
    DossierStatus,
    ResearchReceipt,
    TransitionDecision,
)


class InvalidDossierTransition(ValueError):
    pass


ALLOWED_TRANSITIONS: dict[DossierStatus, frozenset[DossierStatus]] = {
    DossierStatus.CANDIDATE: frozenset(
        {DossierStatus.GROUNDING, DossierStatus.SUPERSEDED}
    ),
    DossierStatus.GROUNDING: frozenset(
        {
            DossierStatus.INVESTIGATING,
            DossierStatus.BLOCKED_MISSING_EVIDENCE,
            DossierStatus.BLOCKED_MODEL_UNAVAILABLE,
            DossierStatus.FAILED_QUALITY_GATE,
            DossierStatus.SUPERSEDED,
        }
    ),
    DossierStatus.INVESTIGATING: frozenset(
        {
            DossierStatus.RESEARCHED_WITH_GAPS,
            DossierStatus.RESEARCHED_VALIDATED,
            DossierStatus.BLOCKED_MISSING_EVIDENCE,
            DossierStatus.BLOCKED_MODEL_UNAVAILABLE,
            DossierStatus.FAILED_QUALITY_GATE,
            DossierStatus.SUPERSEDED,
        }
    ),
    DossierStatus.RESEARCHED_WITH_GAPS: frozenset(
        {
            DossierStatus.GROUNDING,
            DossierStatus.INVESTIGATING,
            DossierStatus.SUPERSEDED,
        }
    ),
    DossierStatus.RESEARCHED_VALIDATED: frozenset(
        {
            DossierStatus.EXPERIMENTING,
            DossierStatus.ACTIVE_PROGRAM,
            DossierStatus.INVESTIGATING,
            DossierStatus.SUPERSEDED,
        }
    ),
    DossierStatus.EXPERIMENTING: frozenset(
        {
            DossierStatus.ACTIVE_PROGRAM,
            DossierStatus.RESEARCHED_WITH_GAPS,
            DossierStatus.FAILED_QUALITY_GATE,
            DossierStatus.BLOCKED_MISSING_EVIDENCE,
            DossierStatus.BLOCKED_MODEL_UNAVAILABLE,
            DossierStatus.SUPERSEDED,
        }
    ),
    DossierStatus.ACTIVE_PROGRAM: frozenset(
        {DossierStatus.INVESTIGATING, DossierStatus.SUPERSEDED}
    ),
    DossierStatus.BLOCKED_MISSING_EVIDENCE: frozenset(
        {
            DossierStatus.GROUNDING,
            DossierStatus.INVESTIGATING,
            DossierStatus.SUPERSEDED,
        }
    ),
    DossierStatus.BLOCKED_MODEL_UNAVAILABLE: frozenset(
        {DossierStatus.INVESTIGATING, DossierStatus.SUPERSEDED}
    ),
    DossierStatus.FAILED_QUALITY_GATE: frozenset(
        {
            DossierStatus.INVESTIGATING,
            DossierStatus.RESEARCHED_WITH_GAPS,
            DossierStatus.SUPERSEDED,
        }
    ),
    DossierStatus.SUPERSEDED: frozenset(),
}


def _status(value: str | DossierStatus) -> DossierStatus:
    return value if isinstance(value, DossierStatus) else DossierStatus(value)


def validate_transition(
    source: str | DossierStatus,
    target: str | DossierStatus,
) -> TransitionDecision:
    source_status = _status(source)
    target_status = _status(target)
    allowed = target_status in ALLOWED_TRANSITIONS[source_status]
    reason = (
        "allowed transition"
        if allowed
        else f"transition from {source_status.value} to {target_status.value} is not allowed"
    )
    return TransitionDecision(
        allowed=allowed,
        source_status=source_status,
        target_status=target_status,
        reason=reason,
    )


def validate_completion(receipt: ResearchReceipt) -> CompletionDecision:
    if receipt.model_status not in {"pass", "completed", "completed_validated"}:
        return CompletionDecision(
            allowed=False,
            target_status=DossierStatus.BLOCKED_MODEL_UNAVAILABLE,
            reasons=("model_status",),
        )
    if receipt.critical_grounding_gaps:
        return CompletionDecision(
            allowed=False,
            target_status=DossierStatus.BLOCKED_MISSING_EVIDENCE,
            reasons=tuple(receipt.critical_grounding_gaps),
        )
    quality_failures = tuple(
        name
        for name, value in (
            ("synthesis_status", receipt.synthesis_status),
            ("critic_status", receipt.critic_status),
        )
        if value != "pass"
    )
    if quality_failures:
        return CompletionDecision(
            allowed=False,
            target_status=DossierStatus.FAILED_QUALITY_GATE,
            reasons=quality_failures,
        )
    research_gaps: list[str] = []
    if receipt.independent_source_count < 3:
        research_gaps.append("independent_source_count")
    if receipt.evidence_gain <= 0:
        research_gaps.append("evidence_gain")
    if research_gaps:
        return CompletionDecision(
            allowed=False,
            target_status=DossierStatus.RESEARCHED_WITH_GAPS,
            reasons=tuple(research_gaps),
        )
    return CompletionDecision(
        allowed=True,
        target_status=DossierStatus.RESEARCHED_VALIDATED,
        reasons=(),
    )
