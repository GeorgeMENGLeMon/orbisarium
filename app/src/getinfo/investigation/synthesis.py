from __future__ import annotations

from dataclasses import dataclass

from getinfo.investigation.evidence_gain import EvidenceClaim, EvidenceGain, EvidenceSet
from getinfo.sources.identity import canonicalize_url


def _unique(values: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    return tuple(sorted({str(value).strip() for value in values if str(value).strip()}))


@dataclass(frozen=True)
class GovernedStageReceipt:
    receipt_id: str
    stage: str
    status: str
    provider: str
    model: str
    external_call_ids: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    cost_usd: float
    fallback_used: bool = False
    error_type: str | None = None
    context_receipt_sha256: str | None = None

    def __post_init__(self) -> None:
        for value, name in (
            (self.receipt_id, "receipt_id"),
            (self.stage, "stage"),
            (self.status, "status"),
            (self.provider, "provider"),
            (self.model, "model"),
        ):
            if not str(value).strip():
                raise ValueError(f"{name} is required")
        if self.status not in {"completed", "blocked", "failed"}:
            raise ValueError("governed receipt status is invalid")
        if self.cost_usd < 0:
            raise ValueError("governed receipt cost cannot be negative")
        context_receipt = str(self.context_receipt_sha256 or "").strip() or None
        if context_receipt is not None and (
            len(context_receipt) != 64
            or any(character not in "0123456789abcdef" for character in context_receipt.lower())
        ):
            raise ValueError("governed receipt context digest is invalid")
        object.__setattr__(self, "external_call_ids", _unique(self.external_call_ids))
        object.__setattr__(self, "evidence_ids", _unique(self.evidence_ids))
        object.__setattr__(self, "context_receipt_sha256", context_receipt)

    @property
    def successful(self) -> bool:
        return self.status == "completed" and not self.fallback_used and not self.error_type

    def to_dict(self) -> dict[str, object]:
        return {
            "receipt_id": self.receipt_id,
            "stage": self.stage,
            "status": self.status,
            "provider": self.provider,
            "model": self.model,
            "external_call_ids": list(self.external_call_ids),
            "evidence_ids": list(self.evidence_ids),
            "cost_usd": self.cost_usd,
            "fallback_used": self.fallback_used,
            "error_type": self.error_type,
            "context_receipt_sha256": self.context_receipt_sha256,
        }

    @classmethod
    def from_dict(cls, value: dict[str, object]) -> "GovernedStageReceipt":
        return cls(
            receipt_id=str(value["receipt_id"]),
            stage=str(value["stage"]),
            status=str(value["status"]),
            provider=str(value["provider"]),
            model=str(value["model"]),
            external_call_ids=_unique(value.get("external_call_ids", ())),
            evidence_ids=_unique(value.get("evidence_ids", ())),
            cost_usd=float(value.get("cost_usd") or 0),
            fallback_used=bool(value.get("fallback_used")),
            error_type=str(value["error_type"]) if value.get("error_type") else None,
            context_receipt_sha256=(
                str(value["context_receipt_sha256"])
                if value.get("context_receipt_sha256")
                else None
            ),
        )


@dataclass(frozen=True)
class CompletionGateDecision:
    status: str
    reasons: tuple[str, ...]


def bounded_negative_covered_gaps(
    claims: tuple[EvidenceClaim, ...],
    evidence: EvidenceSet,
) -> tuple[str, ...]:
    """Return gaps covered by grounded, explicitly scoped negative findings."""

    grounded_ids = set(evidence.evidence_ids)
    verified_urls = {
        canonicalize_url(url)
        for source in evidence.sources
        if source.counts_as_independent
        for url in (source.canonical_url, *source.alias_urls)
        if url
    }
    covered: set[str] = set()
    for claim in claims:
        if claim.claim_type != "bounded_negative_finding":
            continue
        if not claim.supported or not claim.exhaustive_within_scope:
            continue
        if not set(claim.supporting_evidence_ids) <= grounded_ids:
            continue
        if not set(claim.checked_source_urls) <= verified_urls:
            continue
        covered.update(claim.bounded_gap_ids)
    return tuple(sorted(covered))


def stage_failure_status(receipt: GovernedStageReceipt | None) -> str:
    if receipt is None:
        return "blocked_model_unavailable"
    if receipt.fallback_used:
        return "failed_quality_gate"
    error = str(receipt.error_type or "").lower()
    if "budget" in error or "timeout_budget" in error:
        return "deferred_budget"
    if "tool" in error:
        return "blocked_tool_unavailable"
    if "unknown_external" in error:
        return "blocked_unknown_external_outcome"
    if receipt.status in {"blocked", "failed"}:
        return "blocked_model_unavailable"
    return "failed_quality_gate"


def evaluate_completion(
    *,
    evidence: EvidenceSet,
    cumulative_gain: EvidenceGain,
    critic_receipt: GovernedStageReceipt | None,
    synthesis_receipt: GovernedStageReceipt | None,
    minimum_independent_sources: int,
    minimum_verified_source_families: int,
    allow_noncritical_gaps: bool,
    allow_bounded_negative_findings: bool,
    synthesis_claim_evidence_ids: tuple[str, ...],
    final_claims: tuple[EvidenceClaim, ...],
) -> CompletionGateDecision:
    reasons: list[str] = []
    if critic_receipt is None or not critic_receipt.successful:
        return CompletionGateDecision(stage_failure_status(critic_receipt), ("critic_receipt",))
    if synthesis_receipt is None or not synthesis_receipt.successful:
        return CompletionGateDecision(
            stage_failure_status(synthesis_receipt), ("synthesis_receipt",)
        )
    # The critic is bound to the final round evidence and is validated by the
    # immutable round receipt. Synthesis may add grounded claims and therefore
    # produces a new signed context anchor for the final evidence set.
    if (
        synthesis_receipt.context_receipt_sha256 != evidence.context_anchor
        or synthesis_receipt.evidence_ids != evidence.evidence_ids
    ):
        reasons.append("synthesis_context_mismatch")
    if evidence.independent_source_count < minimum_independent_sources:
        reasons.append("minimum_independent_sources")
    if evidence.verified_source_family_count < minimum_verified_source_families:
        reasons.append("minimum_verified_source_families")
    if not cumulative_gain.has_progress:
        reasons.append("positive_evidence_gain")
    bounded_negative_gaps = (
        set(bounded_negative_covered_gaps(final_claims, evidence))
        if allow_bounded_negative_findings
        else set()
    )
    unbounded_critical_gaps = tuple(
        gap for gap in evidence.critical_gaps if gap not in bounded_negative_gaps
    )
    if unbounded_critical_gaps:
        reasons.extend(f"critical_gap:{gap}" for gap in unbounded_critical_gaps)
    unresolved_contradictions = tuple(
        item for item in evidence.contradictions if not item.resolved
    )
    if any(item.severity in {"high", "critical"} for item in unresolved_contradictions):
        reasons.extend(
            f"contradiction:{item.contradiction_id}"
            for item in unresolved_contradictions
            if item.severity in {"high", "critical"}
        )
    elif unresolved_contradictions and not allow_noncritical_gaps:
        reasons.extend(
            f"contradiction:{item.contradiction_id}" for item in unresolved_contradictions
        )
    grounded = set(evidence.evidence_ids)
    if not synthesis_claim_evidence_ids or not set(synthesis_claim_evidence_ids) <= grounded:
        reasons.append("ungrounded_final_claims")
    for claim in final_claims:
        if claim.unresolved_gaps:
            reasons.append(f"final_claim_gap:{claim.claim_id}")
        if claim.contradicting_evidence_ids:
            reasons.append(f"final_claim_contradicted:{claim.claim_id}")
        if not set(claim.supporting_evidence_ids) <= grounded:
            reasons.append(f"final_claim_ungrounded:{claim.claim_id}")
    if reasons:
        return CompletionGateDecision("blocked_missing_evidence", _unique(reasons))
    if (
        allow_noncritical_gaps and unresolved_contradictions
    ) or (allow_bounded_negative_findings and evidence.critical_gaps):
        return CompletionGateDecision(
            "completed_with_gaps",
            _unique(
                [
                    *(
                        f"contradiction:{item}"
                        for item in evidence.unresolved_contradiction_ids
                    ),
                    *(
                        f"bounded_negative:{gap}"
                        for gap in evidence.critical_gaps
                    ),
                ]
            ),
        )
    return CompletionGateDecision("completed_validated", ())
