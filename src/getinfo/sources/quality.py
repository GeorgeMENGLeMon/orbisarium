from __future__ import annotations

from dataclasses import dataclass, fields
from pathlib import Path

from getinfo.sources.identity import reconcile_source_identity
from getinfo.sources.models import (
    SourceAdmissionDecision,
    SourceCandidate,
    SourceQualityVector,
)
from getinfo.utils import load_data


@dataclass(frozen=True)
class QualityPolicy:
    policy_version: str
    official_types: frozenset[str]
    social_types: frozenset[str]
    finance_primary_types: frozenset[str]
    specialist_types: frozenset[str]
    high_trust_capture_successes: int
    high_trust_capture_health: float
    high_trust_identity_confidence: float
    specialist_capture_successes: int
    specialist_information_density: float
    specialist_historical_value: float
    specialist_noise_risk: float
    specialist_manipulation_risk: float
    specialist_required_evidence_types: frozenset[str]
    quarantine_noise_risk: float
    quarantine_manipulation_risk: float

    @classmethod
    def defaults(cls) -> "QualityPolicy":
        return cls(
            policy_version="source-quality-v2",
            official_types=frozenset(
                {
                    "official_research_blog",
                    "official_blog",
                    "official_docs",
                    "official_changelog",
                    "university_lab_news",
                    "paper_index",
                    "regulator",
                    "company_filing",
                    "central_bank_release",
                }
            ),
            social_types=frozenset(
                {
                    "x_account",
                    "personal_x",
                    "personal_x_private",
                    "zhihu_account",
                    "personal_collection",
                    "social_account",
                    "community_forum",
                    "anonymous_price_chatter",
                }
            ),
            finance_primary_types=frozenset(
                {
                    "company_filing",
                    "investor_relations",
                    "exchange_release",
                    "central_bank_release",
                    "policy_document",
                    "tax_document",
                    "investor_letter",
                }
            ),
            specialist_types=frozenset(
                {"financial_specialist", "specialist_analyst", "personal_research_blog"}
            ),
            high_trust_capture_successes=3,
            high_trust_capture_health=0.8,
            high_trust_identity_confidence=0.9,
            specialist_capture_successes=3,
            specialist_information_density=0.75,
            specialist_historical_value=0.7,
            specialist_noise_risk=0.3,
            specialist_manipulation_risk=0.25,
            specialist_required_evidence_types=frozenset(
                {
                    "primary_source_citation_history",
                    "historical_accuracy_record",
                    "reasoning_transparency",
                }
            ),
            quarantine_noise_risk=0.9,
            quarantine_manipulation_risk=0.8,
        )

    @classmethod
    def from_path(cls, path: str | Path) -> "QualityPolicy":
        config = load_data(path)
        defaults = cls.defaults()
        high = config.get("activation", {}).get("high_trust_active", {})
        specialist = config.get("activation", {}).get("specialist_active", {})
        quarantine = config.get("quarantine", {})
        return cls(
            policy_version=str(
                config.get("policy_version") or defaults.policy_version
            ),
            official_types=defaults.official_types,
            social_types=defaults.social_types,
            finance_primary_types=frozenset(
                config.get("finance_primary_tiers", defaults.finance_primary_types)
            ),
            specialist_types=defaults.specialist_types,
            high_trust_capture_successes=int(
                high.get(
                    "minimum_capture_successes",
                    defaults.high_trust_capture_successes,
                )
            ),
            high_trust_capture_health=float(
                high.get("minimum_capture_health", defaults.high_trust_capture_health)
            ),
            high_trust_identity_confidence=float(
                high.get(
                    "minimum_identity_confidence",
                    defaults.high_trust_identity_confidence,
                )
            ),
            specialist_capture_successes=int(
                specialist.get(
                    "minimum_capture_successes",
                    defaults.specialist_capture_successes,
                )
            ),
            specialist_information_density=float(
                specialist.get(
                    "minimum_information_density",
                    defaults.specialist_information_density,
                )
            ),
            specialist_historical_value=float(
                specialist.get(
                    "minimum_historical_value",
                    defaults.specialist_historical_value,
                )
            ),
            specialist_noise_risk=float(
                specialist.get("maximum_noise_risk", defaults.specialist_noise_risk)
            ),
            specialist_manipulation_risk=float(
                specialist.get(
                    "maximum_manipulation_risk",
                    defaults.specialist_manipulation_risk,
                )
            ),
            specialist_required_evidence_types=frozenset(
                str(item)
                for item in specialist.get(
                    "required_evidence_types",
                    defaults.specialist_required_evidence_types,
                )
            ),
            quarantine_noise_risk=float(
                quarantine.get("noise_risk", defaults.quarantine_noise_risk)
            ),
            quarantine_manipulation_risk=float(
                quarantine.get(
                    "manipulation_risk",
                    defaults.quarantine_manipulation_risk,
                )
            ),
        )


def _clamp(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def validate_capture_receipts(candidate: SourceCandidate) -> None:
    receipts_by_id = {}
    for receipt in candidate.capture_receipts:
        existing = receipts_by_id.get(receipt.id)
        if existing is not None and existing != receipt:
            raise ValueError(f"conflicting capture receipt id: {receipt.id}")
        receipts_by_id[receipt.id] = receipt


def _capture_health(candidate: SourceCandidate) -> tuple[float, int]:
    if not candidate.capture_receipts:
        return 0.0, 0
    unique_receipts = {receipt.id: receipt for receipt in candidate.capture_receipts}
    successes = sum(
        receipt.success
        and receipt.error_type is None
        and receipt.body_bytes > 0
        and receipt.content_sha256 is not None
        and len(receipt.content_sha256) == 64
        and all(character in "0123456789abcdefABCDEF" for character in receipt.content_sha256)
        and (
            receipt.status_code is None
            or 200 <= receipt.status_code < 400
        )
        for receipt in unique_receipts.values()
    )
    return successes / len(unique_receipts), successes


def _base_quality(
    candidate: SourceCandidate,
    policy: QualityPolicy,
) -> SourceQualityVector:
    identity = reconcile_source_identity(candidate)
    capture_health, _ = _capture_health(candidate)
    source_type = candidate.source_type
    official = source_type in policy.official_types
    finance_primary = source_type in policy.finance_primary_types
    specialist = source_type in policy.specialist_types
    social = source_type in policy.social_types
    anonymous_price_chatter = source_type == "anonymous_price_chatter"
    values = {
        "identity_confidence": (
            0.98
            if identity.verified
            else min(0.75, 0.25 + 0.22 * identity.independent_evidence_count)
        ),
        "authority": 0.94 if official or finance_primary else 0.72 if specialist else 0.35,
        "originality": 0.9 if official or specialist else 0.52 if social else 0.68,
        "information_density": 0.78 if official else 0.72 if specialist else 0.5,
        "historical_value": 0.82 if official or finance_primary else 0.62,
        "update_reliability": capture_health if candidate.capture_receipts else 0.45,
        "capture_health": capture_health,
        "uniqueness": 0.75 if official or specialist else 0.5,
        "graph_support": min(1.0, 0.25 * identity.independent_evidence_count),
        "user_relevance": 0.65,
        "noise_risk": 0.95 if anonymous_price_chatter else 0.55 if social else 0.18,
        "manipulation_risk": (
            0.9 if anonymous_price_chatter else 0.55 if social else 0.12
        ),
    }
    valid_names = {item.name for item in fields(SourceQualityVector)}
    for name, value in candidate.quality_overrides.items():
        if name in valid_names:
            values[name] = value
    return SourceQualityVector(**{name: _clamp(value) for name, value in values.items()})


def evaluate_source_candidate(
    candidate: SourceCandidate,
    policy: QualityPolicy,
) -> SourceAdmissionDecision:
    validate_capture_receipts(candidate)
    identity = reconcile_source_identity(candidate)
    quality = _base_quality(candidate, policy)
    _, capture_successes = _capture_health(candidate)
    blockers: list[str] = []
    reasons: list[str] = []
    source_type = candidate.source_type

    if (
        quality.manipulation_risk >= policy.quarantine_manipulation_risk
        or quality.noise_risk >= policy.quarantine_noise_risk
    ):
        target_status = "quarantined"
        trust_ceiling = "commentary"
        blockers.append("high_manipulation_or_noise_risk")
    elif source_type in policy.social_types and not identity.verified:
        target_status = "probation"
        trust_ceiling = "commentary"
        blockers.append("insufficient_identity_evidence")
    elif source_type in policy.official_types:
        if not identity.verified:
            target_status = "candidate"
            trust_ceiling = "unverified"
            blockers.append("canonical_identity_not_verified")
        elif (
            capture_successes >= policy.high_trust_capture_successes
            and quality.capture_health >= policy.high_trust_capture_health
            and quality.identity_confidence
            >= policy.high_trust_identity_confidence
        ):
            target_status = "high_trust_active"
            trust_ceiling = "primary"
            reasons.append("verified official identity and healthy repeated capture")
        else:
            target_status = "canonical_verified"
            trust_ceiling = "primary"
            blockers.append("capture_history_not_yet_sufficient")
    elif source_type in policy.finance_primary_types:
        if not identity.verified:
            target_status = "candidate"
            trust_ceiling = "unverified"
            blockers.append("canonical_identity_not_verified")
        elif (
            capture_successes >= policy.high_trust_capture_successes
            and quality.capture_health >= policy.high_trust_capture_health
            and quality.identity_confidence
            >= policy.high_trust_identity_confidence
        ):
            target_status = "high_trust_active"
            trust_ceiling = "primary"
            reasons.append(
                "verified primary financial identity and healthy repeated capture"
            )
        else:
            target_status = "canonical_verified"
            trust_ceiling = "primary"
            blockers.append("capture_history_not_yet_sufficient")
    elif source_type in policy.specialist_types:
        verified_evidence_types = {
            evidence.evidence_type
            for evidence in candidate.identity_evidence
            if evidence.verified and evidence.confidence >= 0.75
        }
        specialist_evidence_ready = (
            policy.specialist_required_evidence_types
            <= verified_evidence_types
        )
        specialist_ready = (
            identity.verified
            and specialist_evidence_ready
            and capture_successes >= policy.specialist_capture_successes
            and quality.information_density
            >= policy.specialist_information_density
            and quality.historical_value >= policy.specialist_historical_value
            and quality.noise_risk <= policy.specialist_noise_risk
            and quality.manipulation_risk <= policy.specialist_manipulation_risk
        )
        if specialist_ready:
            target_status = "specialist_active"
            trust_ceiling = "specialist"
            reasons.append("verified expertise with transparent high-density track record")
        else:
            target_status = "probation"
            trust_ceiling = "analysis"
            blockers.append(
                "specialist_track_record_not_sufficient"
                if specialist_evidence_ready
                else "specialist_evidence_not_sufficient"
            )
    else:
        target_status = "probation" if identity.verified else "candidate"
        trust_ceiling = "analysis" if identity.verified else "unverified"
        if not identity.verified:
            blockers.append("canonical_identity_not_verified")

    return SourceAdmissionDecision(
        source_id=candidate.id,
        target_status=target_status,
        trust_ceiling=trust_ceiling,
        quality=quality,
        blockers=tuple(blockers),
        reasons=tuple(reasons),
        identity=identity,
    )
