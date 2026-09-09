from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class DossierStatus(StrEnum):
    CANDIDATE = "candidate"
    GROUNDING = "grounding"
    INVESTIGATING = "investigating"
    RESEARCHED_WITH_GAPS = "researched_with_gaps"
    RESEARCHED_VALIDATED = "researched_validated"
    EXPERIMENTING = "experimenting"
    ACTIVE_PROGRAM = "active_program"
    BLOCKED_MISSING_EVIDENCE = "blocked_missing_evidence"
    BLOCKED_MODEL_UNAVAILABLE = "blocked_model_unavailable"
    FAILED_QUALITY_GATE = "failed_quality_gate"
    SUPERSEDED = "superseded"


@dataclass(frozen=True)
class ResearchDossier:
    id: str
    slug: str
    title: str
    thesis: str
    status: DossierStatus
    maturity: str
    priority: str
    privacy_scope: str
    primary_topic_id: str | None
    version: int
    created_at: str
    updated_at: str
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DossierEvidence:
    id: str
    dossier_id: str
    evidence_id: str
    evidence_type: str
    ref_type: str
    ref_id: str
    source_document_id: str | None
    document_chunk_id: str | None
    relation_type: str
    claim_type: str
    confidence: float
    privacy_scope: str
    position: int
    added_at: str
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DossierQuestion:
    id: str
    dossier_id: str
    parent_question_id: str | None
    question_text: str
    status: str
    priority: str
    depth: int
    answer_summary: str | None
    evidence_ids: tuple[str, ...]
    version: int
    created_at: str
    updated_at: str
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DossierClaim:
    id: str
    dossier_id: str
    question_id: str | None
    statement: str
    claim_type: str
    status: str
    confidence: float
    evidence_ids: tuple[str, ...]
    contradiction_ids: tuple[str, ...]
    version: int
    created_at: str
    updated_at: str
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DossierHypothesis:
    id: str
    dossier_id: str
    question_id: str | None
    title: str
    statement: str
    status: str
    confidence: float
    falsification_criteria: str
    evidence_ids: tuple[str, ...]
    version: int
    created_at: str
    updated_at: str
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DossierForecast:
    id: str
    dossier_id: str
    hypothesis_id: str | None
    title: str
    forecast_text: str
    horizon: str
    status: str
    confidence: float
    trigger_conditions: tuple[str, ...]
    disconfirming_conditions: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    version: int
    created_at: str
    updated_at: str
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DossierAction:
    id: str
    dossier_id: str
    action_type: str
    status: str
    priority: str
    objective: str
    target_ref_type: str | None
    target_ref_id: str | None
    assigned_agent_id: str | None
    privacy_scope: str
    success_criteria: tuple[str, ...]
    due_at: str | None
    version: int
    created_at: str
    updated_at: str
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class DossierEvent:
    id: str
    dossier_id: str
    sequence_no: int
    event_type: str
    actor_type: str
    actor_id: str | None
    payload: dict[str, Any]
    created_at: str


@dataclass(frozen=True)
class DossierSnapshot:
    id: str
    dossier_id: str
    dossier_version: int
    event_sequence_no: int
    snapshot: dict[str, Any]
    content_sha256: str
    created_at: str


@dataclass(frozen=True)
class ResearchReceipt:
    model_status: str
    independent_source_count: int
    evidence_gain: int = 0
    critical_grounding_gaps: tuple[str, ...] = ()
    synthesis_status: str = "not_run"
    critic_status: str = "not_run"


@dataclass(frozen=True)
class TransitionDecision:
    allowed: bool
    source_status: DossierStatus
    target_status: DossierStatus
    reason: str


@dataclass(frozen=True)
class CompletionDecision:
    allowed: bool
    target_status: DossierStatus
    reasons: tuple[str, ...]
