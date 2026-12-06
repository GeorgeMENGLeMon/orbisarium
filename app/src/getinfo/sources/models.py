from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class IdentityEvidence:
    id: str
    evidence_type: str
    source_url: str
    claim: str
    confidence: float
    verified: bool
    independent: bool


@dataclass(frozen=True)
class CaptureReceipt:
    id: str
    success: bool
    captured_at: str
    method: str
    content_sha256: str | None
    body_bytes: int
    status_code: int | None
    error_type: str | None
    privacy_scope: str


@dataclass(frozen=True)
class SourceQualityVector:
    identity_confidence: float
    authority: float
    originality: float
    information_density: float
    historical_value: float
    update_reliability: float
    capture_health: float
    uniqueness: float
    graph_support: float
    user_relevance: float
    noise_risk: float
    manipulation_risk: float


@dataclass(frozen=True)
class SourceCandidate:
    id: str
    display_name: str
    source_type: str
    canonical_url: str
    identity_evidence: tuple[IdentityEvidence, ...] = ()
    capture_receipts: tuple[CaptureReceipt, ...] = ()
    quality_overrides: dict[str, float] = field(default_factory=dict)
    popularity: dict[str, float] = field(default_factory=dict)
    parent_entity_id: str | None = None
    privacy_scope: str = "public"
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ReconciledIdentity:
    identity_key: str
    canonical_url: str
    verified: bool
    independent_evidence_count: int
    evidence_ids: tuple[str, ...]
    conflicts: tuple[str, ...] = ()


@dataclass(frozen=True)
class SourceAdmissionDecision:
    source_id: str
    target_status: str
    trust_ceiling: str
    quality: SourceQualityVector
    blockers: tuple[str, ...]
    reasons: tuple[str, ...]
    identity: ReconciledIdentity


@dataclass(frozen=True)
class Source:
    id: str
    display_name: str
    source_type: str
    canonical_url: str
    identity_key: str
    lifecycle_status: str
    trust_ceiling: str
    privacy_scope: str
    quality: SourceQualityVector
    admission: SourceAdmissionDecision
    parent_entity_id: str | None
    created_at: str
    updated_at: str
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Channel:
    id: str
    source_id: str
    channel_type: str
    canonical_url: str
    platform: str
    handle: str | None
    verification_status: str
    capture_method: str | None
    privacy_scope: str
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class CaptureSchedule:
    interval_minutes: int
    jitter_minutes: int
    requires_manual_review: bool
    reason: str


@dataclass(frozen=True)
class EntityRef:
    id: str
    entity_type: str
    display_name: str


@dataclass(frozen=True)
class EvidenceEdge:
    source_id: str
    target: EntityRef
    edge_type: str
    evidence_ids: tuple[str, ...]
    confidence: float
    source_url: str
    cost: int = 1


@dataclass(frozen=True)
class EvidenceGraph:
    edges: tuple[EvidenceEdge, ...]


@dataclass(frozen=True)
class DiscoveryBudget:
    max_candidates: int
    max_total_cost: int
    max_depth: int


@dataclass(frozen=True)
class DiscoveredCandidate:
    entity: EntityRef
    status: str
    discovery_path: tuple[str, ...]
    parent_entity_id: str
    edge_type: str
    evidence_ids: tuple[str, ...]
    source_url: str
    expected_information_gain: float
    source_gap_served: str
    cost: int
    trust_ceiling: str


@dataclass(frozen=True)
class ProfileChannel:
    id: str
    entity_id: str
    channel_type: str
    url: str
    handle: str | None
    verification_status: str
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class ProfileClaim:
    id: str
    entity_id: str
    claim_type: str
    claim_value: str
    valid_from: str | None
    valid_to: str | None
    confidence: float
    verification_status: str
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class EntityProfile:
    entity_id: str
    entity_type: str
    display_name: str
    canonical_url: str | None
    canonical_identity: bool
    why_tracked: str
    channels: tuple[ProfileChannel, ...]
    channel_types: tuple[str, ...]
    affiliation_timeline: tuple[ProfileClaim, ...]
    current_affiliation: str | None
    current_affiliation_from_unverified_social_bio: bool
    research_topics: tuple[str, ...]
    idea_signatures: tuple[str, ...]
    papers: tuple[str, ...]
    projects: tuple[str, ...]
    collaborators: tuple[str, ...]
    recent_changes: tuple[str, ...]
    unresolved_claims: tuple[ProfileClaim, ...]
    unresolved_gaps: tuple[str, ...]
    education: tuple[str, ...] = ()
    employment: tuple[str, ...] = ()
    citations: tuple[str, ...] = ()
    code_repositories: tuple[str, ...] = ()
    talks: tuple[str, ...] = ()
    courses: tuple[str, ...] = ()
    blogs: tuple[str, ...] = ()
    programs: tuple[str, ...] = ()
    people_movements: tuple[str, ...] = ()
    hiring_signals: tuple[str, ...] = ()
    benchmarks: tuple[str, ...] = ()
    releases: tuple[str, ...] = ()
    patents: tuple[str, ...] = ()
    grants: tuple[str, ...] = ()
    partnerships: tuple[str, ...] = ()
    capex_signals: tuple[str, ...] = ()
    filings: tuple[str, ...] = ()
    resource_allocation_signals: tuple[str, ...] = ()


@dataclass(frozen=True)
class CoverageGap:
    dimension: str
    key: str
    reason: str
    priority: str


@dataclass(frozen=True)
class CoverageReport:
    generated_at: str
    source_count: int
    active_count: int
    dimensions: dict[str, dict[str, int]]
    gaps: tuple[CoverageGap, ...]
    stale_source_ids: tuple[str, ...]
