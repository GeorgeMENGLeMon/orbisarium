"""Evidence-backed research operator selection and validation.

This module deliberately separates operator provenance from generated research. Public
work can define a method contract, but generated claims remain model output and must be
bound to exact corpus chunks and a Task 9 governed-context receipt.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, fields, is_dataclass
from datetime import date, datetime
from types import MappingProxyType
from typing import Any, Mapping, Sequence

from getinfo.harness.contracts import ContextEnvelope


_OPERATOR_STATUSES = {"candidate", "probation", "active"}
_FORMAL_OPERATOR_STATUSES = {"probation", "active"}
_EVIDENCE_TRUST = {"primary", "official", "direct"}
_SUCCESS_STATUS = "completed_validated"
_PRODUCTION_CONFIDENCE_MIN = 0.7
_FORBIDDEN_PERSON_NAMES = (
    "Andrej Karpathy",
    "Yann LeCun",
    "Kaiming He",
    "Shunyu Yao",
    "Fei-Fei Li",
    "Richard Sutton",
    "Francois Chollet",
    "Lilian Weng",
)
_GENERIC_TOKENS = {
    "about",
    "against",
    "also",
    "analysis",
    "and",
    "are",
    "data",
    "evaluation",
    "evidence",
    "for",
    "from",
    "into",
    "method",
    "model",
    "research",
    "should",
    "signal",
    "system",
    "test",
    "that",
    "the",
    "this",
    "use",
    "with",
}


def _required(value: object, name: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{name} is required")
    return text


def _strings(value: object, name: str, *, allow_empty: bool = False) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple, set, frozenset)):
        raise ValueError(f"{name} must be a list")
    result = tuple(str(item).strip() for item in value if str(item).strip())
    if not allow_empty and not result:
        raise ValueError(f"{name} is required")
    if len(set(result)) != len(result):
        raise ValueError(f"{name} must not contain duplicates")
    return result


def _structured_strings(value: object, name: str) -> tuple[str, ...]:
    """Preserve substantive structured model output without inventing missing fields."""

    if isinstance(value, Mapping):
        if not value:
            raise ValueError(f"{name} is required")
        value = [value]
    if not isinstance(value, (list, tuple, set, frozenset)):
        raise ValueError(f"{name} must be a list or object")
    normalized: list[str] = []
    for item in value:
        if isinstance(item, Mapping):
            if not item:
                raise ValueError(f"{name} must not contain empty objects")
            rendered = json.dumps(dict(item), ensure_ascii=False, sort_keys=True, default=str)
        elif isinstance(item, (list, tuple, set, frozenset)):
            if not item:
                raise ValueError(f"{name} must not contain empty lists")
            rendered = json.dumps(list(item), ensure_ascii=False, sort_keys=True, default=str)
        else:
            rendered = str(item).strip()
        if not rendered:
            raise ValueError(f"{name} must not contain empty values")
        normalized.append(rendered)
    return _strings(normalized, name)


def _parse_date(value: object, name: str, *, required: bool) -> date | None:
    text = str(value or "").strip()
    if not text:
        if required:
            raise ValueError(f"{name} is required")
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError as exc:
        raise ValueError(f"{name} must be an ISO date") from exc


def _tokens(value: object) -> set[str]:
    if isinstance(value, str):
        text = value
    else:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return {
        token
        for token in re.findall(r"[a-zA-Z0-9_+-]{3,}", text.lower())
        if token not in _GENERIC_TOKENS
    }


def _jaccard(left: set[str], right: set[str]) -> float:
    if not left and not right:
        return 1.0
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _digest(value: object, *, size: int = 20) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:size]


def _plain(value: object) -> object:
    if is_dataclass(value):
        return {field.name: _plain(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_plain(item) for item in value]
    return value


def _mapping(value: object, name: str) -> Mapping[str, str]:
    if not isinstance(value, Mapping) or not value:
        raise ValueError(f"{name} is required")
    normalized: dict[str, str] = {}
    for key, item in value.items():
        normalized_key = _required(key, f"{name} key")
        if item is None or not str(item).strip():
            raise ValueError(f"{name}[{key}] is required")
        normalized[normalized_key] = str(item)
    return MappingProxyType(normalized)


def _ensure_non_persona(texts: Sequence[str]) -> None:
    joined = "\n".join(texts)
    lowered = joined.lower()
    if "you are " in lowered or "speak as " in lowered or "impersonate " in lowered:
        raise ValueError("identity or persona framing is not allowed")
    for name in _FORBIDDEN_PERSON_NAMES:
        name_lower = name.lower()
        if name_lower not in lowered:
            continue
        attribution_patterns = (
            f"{name_lower} says",
            f"{name_lower} argues",
            f"{name_lower} believes",
            f"according to {name_lower}",
            f"as {name_lower}",
        )
        if any(pattern in lowered for pattern in attribution_patterns):
            raise ValueError("generated expert-attribution language is not allowed")


class _Serializable:
    def to_dict(self) -> dict[str, object]:
        result = _plain(self)
        if not isinstance(result, dict):
            raise TypeError("typed contract did not serialize to an object")
        return result


@dataclass(frozen=True)
class OperatorEvidence(_Serializable):
    corpus_id: str
    document_id: str
    chunk_id: str
    evidence_id: str
    profile_id: str
    source_kind: str
    trust: str
    valid_from: str
    valid_to: str | None
    method_signal: str
    extract: str
    source_url: str
    provenance: Mapping[str, str]
    primary_source: bool
    negative_evidence: bool
    confidence: float | None

    def __post_init__(self) -> None:
        for value, name in (
            (self.corpus_id, "corpus_id"),
            (self.document_id, "document_id"),
            (self.chunk_id, "chunk_id"),
            (self.evidence_id, "evidence_id"),
            (self.profile_id, "profile_id"),
            (self.source_kind, "source_kind"),
            (self.trust, "trust"),
            (self.method_signal, "method_signal"),
            (self.extract, "extract"),
            (self.source_url, "source_url"),
        ):
            _required(value, name)
        if not self.chunk_id.startswith("expert_chunk_"):
            raise ValueError("operator evidence requires an exact expert_chunk ID")
        if self.trust not in _EVIDENCE_TRUST:
            raise ValueError("operator evidence trust must be primary, official, or direct")
        start = _parse_date(self.valid_from, "valid_from", required=True)
        end = _parse_date(self.valid_to, "valid_to", required=False)
        if start and end and end < start:
            raise ValueError("operator evidence valid_to cannot precede valid_from")
        if not self.source_url.startswith(("http://", "https://")):
            raise ValueError("operator evidence source_url must be public HTTP(S)")
        if self.confidence is not None:
            if isinstance(self.confidence, bool) or not isinstance(self.confidence, (int, float)):
                raise ValueError("operator evidence confidence must be numeric or unknown")
            if not 0 <= float(self.confidence) <= 1:
                raise ValueError("operator evidence confidence must be between zero and one")
            object.__setattr__(self, "confidence", float(self.confidence))
        object.__setattr__(self, "provenance", _mapping(self.provenance, "provenance"))

    def valid_on(self, as_of: date) -> bool:
        start = _parse_date(self.valid_from, "valid_from", required=True)
        end = _parse_date(self.valid_to, "valid_to", required=False)
        return bool(start and start <= as_of and (end is None or as_of <= end))


@dataclass(frozen=True)
class ResearchOperator(_Serializable):
    operator_id: str
    profile_id: str
    school_label: str
    status: str
    verified_profile: bool
    long_term_questions: tuple[str, ...]
    method_patterns: tuple[str, ...]
    objections: tuple[str, ...]
    evaluation_standards: tuple[str, ...]
    experiment_habits: tuple[str, ...]
    failure_checks: tuple[str, ...]
    supported_research_object_kinds: tuple[str, ...]
    evidence: tuple[OperatorEvidence, ...]

    def __post_init__(self) -> None:
        for value, name in (
            (self.operator_id, "operator_id"),
            (self.profile_id, "profile_id"),
            (self.school_label, "school_label"),
            (self.status, "status"),
        ):
            _required(value, name)
        if self.status not in _OPERATOR_STATUSES:
            raise ValueError("operator status must be candidate, probation, or active")
        for name in (
            "long_term_questions",
            "method_patterns",
            "objections",
            "evaluation_standards",
            "experiment_habits",
            "failure_checks",
            "supported_research_object_kinds",
        ):
            object.__setattr__(self, name, _strings(getattr(self, name), name))
        evidence = tuple(self.evidence)
        if not evidence or any(not isinstance(item, OperatorEvidence) for item in evidence):
            raise ValueError("research operator requires typed evidence")
        if len({item.chunk_id for item in evidence}) != len(evidence):
            raise ValueError("research operator evidence chunk IDs must be unique")
        if any(item.profile_id != self.profile_id for item in evidence):
            raise ValueError("operator evidence must match its profile")
        object.__setattr__(self, "evidence", evidence)

    @property
    def production_ready(self) -> bool:
        confident = tuple(
            item
            for item in self.evidence
            if item.confidence is not None and item.confidence >= _PRODUCTION_CONFIDENCE_MIN
        )
        return (
            self.verified_profile
            and self.status in _FORMAL_OPERATOR_STATUSES
            and any(item.primary_source for item in confident)
            and any(item.negative_evidence for item in confident)
        )

    def evidence_by_chunk(self) -> dict[str, OperatorEvidence]:
        return {item.chunk_id: item for item in self.evidence}


@dataclass(frozen=True)
class OperatorScore(_Serializable):
    operator_id: str
    research_object_kind: str
    evidence_chunk_ids: tuple[str, ...]
    topic_relevance: float
    method_relevance: float
    source_trust: float
    temporal_relevance: float
    evidence_specificity: float
    evidence_confidence: float
    contribution_diversity: float
    total: float

    def __post_init__(self) -> None:
        _required(self.operator_id, "operator_id")
        _required(self.research_object_kind, "research_object_kind")
        object.__setattr__(
            self,
            "evidence_chunk_ids",
            _strings(self.evidence_chunk_ids, "evidence_chunk_ids"),
        )
        for name in (
            "topic_relevance",
            "method_relevance",
            "source_trust",
            "temporal_relevance",
            "evidence_specificity",
            "evidence_confidence",
            "contribution_diversity",
            "total",
        ):
            value = float(getattr(self, name))
            if value < 0:
                raise ValueError(f"{name} cannot be negative")
        if self.total <= 0:
            raise ValueError("operator score total must be positive")


@dataclass(frozen=True)
class SelectionEvidenceReceipt(_Serializable):
    operator_id: str
    chunk_ids: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    confidences: tuple[float | None, ...]
    context_id: str
    context_receipt_sha256: str

    def __post_init__(self) -> None:
        _required(self.operator_id, "operator_id")
        _required(self.context_id, "context_id")
        _required(self.context_receipt_sha256, "context_receipt_sha256")
        object.__setattr__(self, "chunk_ids", _strings(self.chunk_ids, "chunk_ids"))
        object.__setattr__(self, "evidence_ids", _strings(self.evidence_ids, "evidence_ids"))
        confidences = tuple(self.confidences)
        if len(confidences) != len(self.chunk_ids):
            raise ValueError("selection confidence values must align with chunk IDs")
        for value in confidences:
            if (
                value is None
                or isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not _PRODUCTION_CONFIDENCE_MIN <= float(value) <= 1
            ):
                raise ValueError("selection confidence must satisfy production readiness")
        object.__setattr__(self, "confidences", tuple(float(value) for value in confidences))


@dataclass(frozen=True)
class OperatorExclusion(_Serializable):
    operator_id: str
    reason: str
    detail: str

    def __post_init__(self) -> None:
        _required(self.operator_id, "operator_id")
        _required(self.reason, "reason")
        _required(self.detail, "detail")


@dataclass(frozen=True)
class OperatorCoverageGap(_Serializable):
    required_count: int
    available_count: int
    missing_count: int
    eligible_operator_ids: tuple[str, ...]
    reason: str

    def __post_init__(self) -> None:
        if self.required_count < 3 or self.required_count > 6:
            raise ValueError("operator coverage requires between three and six operators")
        if self.available_count < 0 or self.missing_count < 1:
            raise ValueError("operator coverage gap counts are invalid")
        if self.missing_count != self.required_count - self.available_count:
            raise ValueError("operator coverage gap count does not reconcile")
        object.__setattr__(
            self,
            "eligible_operator_ids",
            _strings(self.eligible_operator_ids, "eligible_operator_ids", allow_empty=True),
        )
        _required(self.reason, "reason")


@dataclass(frozen=True)
class OperatorSelection(_Serializable):
    dossier_id: str
    context_id: str
    context_receipt_sha256: str
    neutral_baseline_required: bool
    selected_operator_ids: tuple[str, ...]
    evidence_receipts: tuple[SelectionEvidenceReceipt, ...]
    selection_scores: tuple[OperatorScore, ...]
    diversity_coverage: tuple[str, ...]
    exclusions: tuple[OperatorExclusion, ...]
    status: str
    coverage_gap: OperatorCoverageGap | None = None

    def __post_init__(self) -> None:
        _required(self.dossier_id, "dossier_id")
        _required(self.context_id, "context_id")
        _required(self.context_receipt_sha256, "context_receipt_sha256")
        if not self.neutral_baseline_required:
            raise ValueError("neutral frontier baseline is mandatory")
        selected = _strings(
            self.selected_operator_ids,
            "selected_operator_ids",
            allow_empty=True,
        )
        receipts = tuple(self.evidence_receipts)
        scores = tuple(self.selection_scores)
        exclusions = tuple(self.exclusions)
        if any(not isinstance(item, SelectionEvidenceReceipt) for item in receipts):
            raise ValueError("selection evidence receipts must be typed")
        if any(not isinstance(item, OperatorScore) for item in scores):
            raise ValueError("selection scores must be typed")
        if any(not isinstance(item, OperatorExclusion) for item in exclusions):
            raise ValueError("selection exclusions must be typed")
        if self.status == "ready":
            if not 3 <= len(selected) <= 6:
                raise ValueError("ready selection requires three to six operators")
            if self.coverage_gap is not None:
                raise ValueError("ready selection cannot carry a coverage gap")
            receipt_ids = {item.operator_id for item in receipts}
            if not set(selected).issubset(receipt_ids):
                raise ValueError("selected operators require evidence receipts")
        elif self.status == "blocked_coverage_gap":
            if selected:
                raise ValueError("blocked selection cannot expose formal selected operators")
            if self.coverage_gap is None:
                raise ValueError("blocked selection requires a typed coverage gap")
        else:
            raise ValueError("operator selection status is invalid")
        object.__setattr__(self, "selected_operator_ids", selected)
        object.__setattr__(self, "evidence_receipts", receipts)
        object.__setattr__(self, "selection_scores", scores)
        object.__setattr__(
            self,
            "diversity_coverage",
            _strings(self.diversity_coverage, "diversity_coverage", allow_empty=True),
        )
        object.__setattr__(self, "exclusions", exclusions)


@dataclass(frozen=True)
class OperatorTask(_Serializable):
    task_id: str
    dossier_id: str
    operator_id: str
    school_label: str
    research_object_kind: str
    objective: str
    required_evidence_chunk_ids: tuple[str, ...]
    operator_evidence_chunk_ids: tuple[str, ...]
    output_schema: tuple[str, ...]
    falsifiability_requirements: tuple[str, ...]
    context_id: str
    context_receipt_sha256: str
    neutral_baseline: bool = False

    def __post_init__(self) -> None:
        for value, name in (
            (self.task_id, "task_id"),
            (self.dossier_id, "dossier_id"),
            (self.operator_id, "operator_id"),
            (self.school_label, "school_label"),
            (self.research_object_kind, "research_object_kind"),
            (self.objective, "objective"),
            (self.context_id, "context_id"),
            (self.context_receipt_sha256, "context_receipt_sha256"),
        ):
            _required(value, name)
        required = _strings(self.required_evidence_chunk_ids, "required_evidence_chunk_ids")
        operator_chunks = _strings(
            self.operator_evidence_chunk_ids,
            "operator_evidence_chunk_ids",
            allow_empty=self.neutral_baseline,
        )
        if not set(operator_chunks).issubset(required):
            raise ValueError("operator evidence must be inside the task evidence scope")
        if self.neutral_baseline and operator_chunks:
            raise ValueError("neutral baseline cannot claim operator evidence")
        object.__setattr__(self, "required_evidence_chunk_ids", required)
        object.__setattr__(self, "operator_evidence_chunk_ids", operator_chunks)
        object.__setattr__(self, "output_schema", _strings(self.output_schema, "output_schema"))
        object.__setattr__(
            self,
            "falsifiability_requirements",
            _strings(self.falsifiability_requirements, "falsifiability_requirements"),
        )


@dataclass(frozen=True)
class EvidenceBackedClaim(_Serializable):
    claim_id: str
    text: str
    evidence_chunk_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        _required(self.claim_id, "claim_id")
        _required(self.text, "claim text")
        object.__setattr__(
            self,
            "evidence_chunk_ids",
            _strings(self.evidence_chunk_ids, "claim evidence_chunk_ids"),
        )
        _ensure_non_persona((self.text,))


@dataclass(frozen=True)
class OperatorExperiment(_Serializable):
    variables: tuple[str, ...]
    baselines: tuple[str, ...]
    metrics: tuple[str, ...]
    falsifiers: tuple[str, ...]

    def __post_init__(self) -> None:
        for name in ("variables", "baselines", "metrics", "falsifiers"):
            object.__setattr__(self, name, _strings(getattr(self, name), f"experiment {name}"))


@dataclass(frozen=True)
class CorpusCitation(_Serializable):
    chunk_id: str
    document_id: str
    evidence_id: str
    source_url: str

    def __post_init__(self) -> None:
        for value, name in (
            (self.chunk_id, "chunk_id"),
            (self.document_id, "document_id"),
            (self.evidence_id, "evidence_id"),
            (self.source_url, "source_url"),
        ):
            _required(value, name)


@dataclass(frozen=True)
class OperatorContribution(_Serializable):
    contribution_id: str
    operator_id: str
    task_id: str
    research_object_kind: str
    claims: tuple[EvidenceBackedClaim, ...]
    mechanism: str
    hypothesis: str
    experiment: OperatorExperiment
    evidence_chunk_ids: tuple[str, ...]
    corpus_citations: tuple[CorpusCitation, ...]
    context_id: str
    context_receipt_sha256: str
    uncertainty: tuple[str, ...]
    conflicts: tuple[str, ...]
    next_questions: tuple[str, ...]

    def __post_init__(self) -> None:
        for value, name in (
            (self.contribution_id, "contribution_id"),
            (self.operator_id, "operator_id"),
            (self.task_id, "task_id"),
            (self.research_object_kind, "research_object_kind"),
            (self.mechanism, "mechanism"),
            (self.hypothesis, "hypothesis"),
            (self.context_id, "context_id"),
            (self.context_receipt_sha256, "context_receipt_sha256"),
        ):
            _required(value, name)
        claims = tuple(self.claims)
        citations = tuple(self.corpus_citations)
        if not claims or any(not isinstance(item, EvidenceBackedClaim) for item in claims):
            raise ValueError("operator contribution requires typed claims")
        if not isinstance(self.experiment, OperatorExperiment):
            raise ValueError("operator contribution requires a typed experiment")
        if not citations or any(not isinstance(item, CorpusCitation) for item in citations):
            raise ValueError("operator contribution requires typed corpus citations")
        object.__setattr__(self, "claims", claims)
        object.__setattr__(self, "corpus_citations", citations)
        object.__setattr__(
            self,
            "evidence_chunk_ids",
            _strings(self.evidence_chunk_ids, "evidence_chunk_ids"),
        )
        for name in ("uncertainty", "conflicts", "next_questions"):
            object.__setattr__(self, name, _strings(getattr(self, name), name))
        _ensure_non_persona(
            (
                self.mechanism,
                self.hypothesis,
                *self.uncertainty,
                *self.conflicts,
                *self.next_questions,
            )
        )


@dataclass(frozen=True)
class DebatePoint(_Serializable):
    text: str
    operator_ids: tuple[str, ...]
    evidence_chunk_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        _required(self.text, "debate point text")
        object.__setattr__(self, "operator_ids", _strings(self.operator_ids, "operator_ids"))
        object.__setattr__(
            self,
            "evidence_chunk_ids",
            _strings(self.evidence_chunk_ids, "evidence_chunk_ids"),
        )
        _ensure_non_persona((self.text,))


@dataclass(frozen=True)
class DebateDisagreement(_Serializable):
    issue: str
    positions: tuple[str, ...]
    operator_ids: tuple[str, ...]
    evidence_chunk_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        _required(self.issue, "disagreement issue")
        object.__setattr__(self, "positions", _strings(self.positions, "positions"))
        if len(self.positions) < 2:
            raise ValueError("disagreement requires at least two incompatible positions")
        object.__setattr__(self, "operator_ids", _strings(self.operator_ids, "operator_ids"))
        object.__setattr__(
            self,
            "evidence_chunk_ids",
            _strings(self.evidence_chunk_ids, "evidence_chunk_ids"),
        )
        _ensure_non_persona((self.issue, *self.positions))


@dataclass(frozen=True)
class RejectedClaim(_Serializable):
    text: str
    reason: str
    operator_ids: tuple[str, ...]
    evidence_chunk_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        _required(self.text, "rejected claim text")
        _required(self.reason, "rejected claim reason")
        object.__setattr__(self, "operator_ids", _strings(self.operator_ids, "operator_ids"))
        object.__setattr__(
            self,
            "evidence_chunk_ids",
            _strings(self.evidence_chunk_ids, "evidence_chunk_ids"),
        )
        _ensure_non_persona((self.text, self.reason))


@dataclass(frozen=True)
class CombinedExperiment(_Serializable):
    experiment_id: str
    title: str
    operator_ids: tuple[str, ...]
    variables: tuple[str, ...]
    baselines: tuple[str, ...]
    metrics: tuple[str, ...]
    falsifiers: tuple[str, ...]
    evidence_chunk_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        _required(self.experiment_id, "experiment_id")
        _required(self.title, "combined experiment title")
        object.__setattr__(self, "operator_ids", _strings(self.operator_ids, "operator_ids"))
        if len(self.operator_ids) < 2:
            raise ValueError("combined experiment requires at least two operators")
        for name in ("variables", "baselines", "metrics", "falsifiers"):
            object.__setattr__(self, name, _strings(getattr(self, name), name))
        object.__setattr__(
            self,
            "evidence_chunk_ids",
            _strings(self.evidence_chunk_ids, "evidence_chunk_ids"),
        )


@dataclass(frozen=True)
class WinningContributionFragment(_Serializable):
    contribution_id: str
    claim_id: str
    evidence_chunk_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        _required(self.contribution_id, "contribution_id")
        _required(self.claim_id, "claim_id")
        object.__setattr__(
            self,
            "evidence_chunk_ids",
            _strings(self.evidence_chunk_ids, "evidence_chunk_ids"),
        )


@dataclass(frozen=True)
class OperatorContributionMatrixEntry(_Serializable):
    contribution_id: str
    operator_id: str
    added_beyond_baseline: str
    evidence_chunk_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        _required(self.contribution_id, "contribution matrix contribution_id")
        _required(self.operator_id, "contribution matrix operator_id")
        _required(self.added_beyond_baseline, "contribution matrix added_beyond_baseline")
        object.__setattr__(
            self,
            "evidence_chunk_ids",
            _strings(self.evidence_chunk_ids, "contribution matrix evidence_chunk_ids"),
        )
        _ensure_non_persona((self.added_beyond_baseline,))


@dataclass(frozen=True)
class CriticAssessment(_Serializable):
    status: str
    context_receipt_sha256: str
    hat_swapping_detected: bool
    operator_distinctness: float
    novelty: float
    experiment_specificity: float
    falsifiability: float
    evidence_grounding: float
    findings: tuple[str, ...]
    evidence_chunk_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.status != "pass":
            raise ValueError("critic must pass before debate validation")
        _required(self.context_receipt_sha256, "critic context_receipt_sha256")
        if self.hat_swapping_detected:
            raise ValueError("critic detected same-model hat-swapping")
        for name in (
            "operator_distinctness",
            "novelty",
            "experiment_specificity",
            "falsifiability",
            "evidence_grounding",
        ):
            score = float(getattr(self, name))
            if not 0 <= score <= 1:
                raise ValueError(f"critic {name} score must be between zero and one")
        if self.operator_distinctness < 0.7 or self.evidence_grounding < 0.7:
            raise ValueError("critic scores do not support a validated debate")
        object.__setattr__(self, "findings", _strings(self.findings, "critic findings"))
        object.__setattr__(
            self,
            "evidence_chunk_ids",
            _strings(self.evidence_chunk_ids, "critic evidence_chunk_ids"),
        )


@dataclass(frozen=True)
class OperatorDebate(_Serializable):
    debate_id: str
    status: str
    context_id: str
    context_receipt_sha256: str
    source_contribution_ids: tuple[str, ...]
    consensus: tuple[DebatePoint, ...]
    disagreements: tuple[DebateDisagreement, ...]
    rejected_claims: tuple[RejectedClaim, ...]
    blind_spots: tuple[DebatePoint, ...]
    combined_experiments: tuple[CombinedExperiment, ...]
    operator_contribution_matrix: tuple[OperatorContributionMatrixEntry, ...]
    winning_contribution_fragments: tuple[WinningContributionFragment, ...]
    next_questions: tuple[DebatePoint, ...]
    critic: CriticAssessment

    def __post_init__(self) -> None:
        _required(self.debate_id, "debate_id")
        if self.status != "validated":
            raise ValueError("operator debate status must be validated")
        _required(self.context_id, "context_id")
        _required(self.context_receipt_sha256, "context_receipt_sha256")
        object.__setattr__(
            self,
            "source_contribution_ids",
            _strings(self.source_contribution_ids, "source_contribution_ids"),
        )
        typed_sections = {
            "consensus": DebatePoint,
            "disagreements": DebateDisagreement,
            "rejected_claims": RejectedClaim,
            "blind_spots": DebatePoint,
            "combined_experiments": CombinedExperiment,
            "operator_contribution_matrix": OperatorContributionMatrixEntry,
            "winning_contribution_fragments": WinningContributionFragment,
            "next_questions": DebatePoint,
        }
        for name, expected in typed_sections.items():
            values = tuple(getattr(self, name))
            if not values:
                raise ValueError(f"operator debate requires {name}")
            if any(not isinstance(item, expected) for item in values):
                raise ValueError(f"operator debate {name} must be typed")
            object.__setattr__(self, name, values)
        if not isinstance(self.critic, CriticAssessment):
            raise ValueError("operator debate requires a typed critic")


def operator_contract_from_profile(profile: Mapping[str, object]) -> dict[str, object]:
    """Return the configured method contract; unknown profiles never get a generic operator."""

    profile_id = _required(profile.get("id"), "profile id")
    raw = profile.get("operator")
    if not isinstance(raw, Mapping):
        raise ValueError(f"profile {profile_id} has no governed research operator contract")
    task_rubric = profile.get("task_rubric")
    rubric = task_rubric if isinstance(task_rubric, Mapping) else {}
    kinds = _strings(
        raw.get("supported_research_object_kinds"),
        "supported_research_object_kinds",
    )
    habits = _strings(raw.get("experiment_habits"), "experiment_habits")
    questions = _strings(profile.get("long_horizon_questions"), "long_horizon_questions")
    must_include = rubric.get("must_include")
    outputs = _strings(must_include, "task_rubric.must_include")
    return {
        "lens_id": profile_id,
        "operator_id": _required(raw.get("id"), "operator id"),
        "school_label": _required(raw.get("school_label"), "school_label"),
        "research_object": str(rubric.get("primary") or kinds[0]),
        "research_object_kinds": list(kinds),
        "must_generate": list(outputs),
        "experiment_shape": "; ".join(habits),
        "transfer_question": questions[0],
    }


def _evidence_from_chunk(
    chunk: Mapping[str, object],
    *,
    profile_id: str,
    as_of: date,
) -> OperatorEvidence | None:
    if str(chunk.get("lens_id") or "") != profile_id:
        return None
    if chunk.get("method_evidence_eligible") is not True:
        return None
    if str(chunk.get("corpus_role") or "") == "profile_discovery_seed":
        return None
    trust = str(chunk.get("trust_tier") or chunk.get("trust") or "").lower()
    if trust not in _EVIDENCE_TRUST:
        return None
    valid_from = str(chunk.get("valid_from") or "").strip()
    valid_to = str(chunk.get("valid_to") or "").strip() or None
    try:
        evidence = OperatorEvidence(
            corpus_id=str(chunk.get("corpus_id") or "expert_public_corpus"),
            document_id=str(chunk.get("document_id") or ""),
            chunk_id=str(chunk.get("chunk_id") or ""),
            evidence_id=str(chunk.get("evidence_id") or ""),
            profile_id=profile_id,
            source_kind=str(chunk.get("source_kind") or chunk.get("source_type") or ""),
            trust=trust,
            valid_from=valid_from,
            valid_to=valid_to,
            method_signal=str(chunk.get("method_signal") or chunk.get("text") or ""),
            extract=str(chunk.get("text") or chunk.get("method_signal") or ""),
            source_url=str(chunk.get("source_url") or ""),
            provenance=chunk.get("provenance") if isinstance(chunk.get("provenance"), Mapping) else {},
            primary_source=bool(chunk.get("primary_source", False)),
            negative_evidence=bool(chunk.get("negative_evidence", False)),
            confidence=(
                float(chunk["confidence"])
                if chunk.get("confidence") is not None
                else None
            ),
        )
    except (TypeError, ValueError, OverflowError):
        return None
    return evidence if evidence.valid_on(as_of) else None


def build_research_operators(
    *,
    profiles: Sequence[Mapping[str, object]],
    expert_chunks: Sequence[Mapping[str, object]],
    as_of: str | date | datetime,
) -> tuple[ResearchOperator, ...]:
    """Build only production-ready operators from exact eligible corpus chunks."""

    if isinstance(as_of, datetime):
        as_of_date = as_of.date()
    elif isinstance(as_of, date):
        as_of_date = as_of
    else:
        parsed = _parse_date(as_of, "as_of", required=True)
        if parsed is None:
            raise ValueError("as_of is required")
        as_of_date = parsed
    built: list[ResearchOperator] = []
    seen_ids: set[str] = set()
    for profile in profiles:
        profile_id = str(profile.get("id") or "").strip()
        raw = profile.get("operator")
        if not profile_id or not isinstance(raw, Mapping) or raw.get("enabled", True) is False:
            continue
        status = str(raw.get("status") or "candidate")
        verified = raw.get("verified") is True
        if status not in _FORMAL_OPERATOR_STATUSES or not verified:
            continue
        evidence = tuple(
            item
            for chunk in expert_chunks
            if (item := _evidence_from_chunk(chunk, profile_id=profile_id, as_of=as_of_date))
            is not None
        )
        evidence = tuple(sorted({item.chunk_id: item for item in evidence}.values(), key=lambda item: item.chunk_id))
        requirements = raw.get("evidence_requirements")
        requirement_map = requirements if isinstance(requirements, Mapping) else {}
        primary_min = int(requirement_map.get("primary_or_official_min") or 1)
        negative_min = int(requirement_map.get("negative_or_contrasting_min") or 1)
        confident_evidence = tuple(
            item
            for item in evidence
            if item.confidence is not None and item.confidence >= _PRODUCTION_CONFIDENCE_MIN
        )
        if sum(1 for item in confident_evidence if item.primary_source) < primary_min:
            continue
        if sum(1 for item in confident_evidence if item.negative_evidence) < negative_min:
            continue
        operator = ResearchOperator(
            operator_id=_required(raw.get("id"), "operator id"),
            profile_id=profile_id,
            school_label=_required(raw.get("school_label"), "school_label"),
            status=status,
            verified_profile=verified,
            long_term_questions=_strings(
                profile.get("long_horizon_questions"),
                "long_horizon_questions",
            ),
            method_patterns=_strings(profile.get("method_priors"), "method_priors"),
            objections=_strings(raw.get("objections"), "objections"),
            evaluation_standards=_strings(
                raw.get("evaluation_standards"),
                "evaluation_standards",
            ),
            experiment_habits=_strings(raw.get("experiment_habits"), "experiment_habits"),
            failure_checks=_strings(raw.get("failure_checks"), "failure_checks"),
            supported_research_object_kinds=_strings(
                raw.get("supported_research_object_kinds"),
                "supported_research_object_kinds",
            ),
            evidence=evidence,
        )
        if operator.operator_id in seen_ids:
            raise ValueError(f"duplicate research operator ID: {operator.operator_id}")
        if operator.production_ready:
            built.append(operator)
            seen_ids.add(operator.operator_id)
    return tuple(built)


def _evidence_rank(
    evidence: OperatorEvidence,
    *,
    query_tokens: set[str],
    method_tokens: set[str],
    as_of: date,
) -> tuple[float, float, float, float, float, float]:
    evidence_tokens = _tokens((evidence.method_signal, evidence.extract))
    topic_overlap = len(query_tokens & evidence_tokens)
    topic = min(1.0, topic_overlap / 4.0)
    method = min(1.0, len(method_tokens & evidence_tokens) / 5.0)
    trust = {"primary": 1.0, "official": 0.9, "direct": 0.8}[evidence.trust]
    valid_from = _parse_date(evidence.valid_from, "valid_from", required=True)
    age_days = max(0, (as_of - valid_from).days) if valid_from else 0
    temporal = max(0.2, 1.0 / (1.0 + age_days / (365.25 * 8.0)))
    specificity = min(1.0, len(_tokens(evidence.method_signal)) / 12.0)
    confidence = evidence.confidence if evidence.confidence is not None else 0.0
    return topic, method, trust, temporal, specificity, confidence


def select_research_operators(
    *,
    dossier_id: str,
    signal_context: Mapping[str, object],
    research_operators: Sequence[ResearchOperator],
    context: ContextEnvelope,
    min_operators: int = 3,
    max_operators: int = 6,
) -> OperatorSelection:
    """Select 3-6 relevant operators without zero-score or config-order padding."""

    _required(dossier_id, "dossier_id")
    if context.dossier_id != dossier_id:
        raise ValueError("operator selection dossier must match governed context")
    if not 3 <= min_operators <= max_operators <= 6:
        raise ValueError("operator selection bounds must stay within three to six")
    query_tokens = _tokens(
        {
            "title": signal_context.get("title"),
            "summary": signal_context.get("summary") or signal_context.get("evidence_summary"),
            "topics": signal_context.get("topics"),
        }
    )
    selection_as_of = _parse_date(
        signal_context.get("as_of") or date.today().isoformat(),
        "signal_context.as_of",
        required=True,
    )
    if selection_as_of is None:
        raise ValueError("signal_context.as_of is required")
    governed_chunk_ids = set(context.receipt.chunk_ids)
    candidates: list[dict[str, object]] = []
    exclusions: list[OperatorExclusion] = []
    for operator in research_operators:
        in_context = [
            item
            for item in operator.evidence
            if item.chunk_id in governed_chunk_ids
            and item.confidence is not None
            and item.confidence >= _PRODUCTION_CONFIDENCE_MIN
        ]
        if not in_context:
            exclusions.append(
                OperatorExclusion(
                    operator_id=operator.operator_id,
                    reason="missing_governed_context_chunks",
                    detail="No operator evidence chunk is bound to the shared context receipt.",
                )
            )
            continue
        method_tokens = _tokens(operator.method_patterns)
        ranked: list[tuple[float, OperatorEvidence, tuple[float, float, float, float, float, float]]] = []
        for evidence in in_context:
            vector = _evidence_rank(
                evidence,
                query_tokens=query_tokens,
                method_tokens=method_tokens,
                as_of=selection_as_of,
            )
            topic, method, trust, temporal, specificity, confidence = vector
            if topic <= 0:
                continue
            score = (
                topic * 0.38
                + method * 0.16
                + trust * 0.14
                + temporal * 0.08
                + specificity * 0.12
                + confidence * 0.12
            )
            ranked.append((score, evidence, vector))
        if not ranked:
            exclusions.append(
                OperatorExclusion(
                    operator_id=operator.operator_id,
                    reason="no_relevant_corpus_chunk",
                    detail="Eligible evidence exists, but no exact chunk is relevant to the dossier.",
                )
            )
            continue
        ranked.sort(key=lambda item: (-item[0], item[1].chunk_id))
        selected_evidence = [item[1] for item in ranked[:4]]
        if not any(item.negative_evidence for item in selected_evidence):
            negative = next((item for item in in_context if item.negative_evidence), None)
            if negative is not None:
                selected_evidence = [*selected_evidence[:3], negative]
        vector_by_chunk = {item[1].chunk_id: item[2] for item in ranked}
        vectors = [
            vector_by_chunk.get(
                item.chunk_id,
                _evidence_rank(item, query_tokens=query_tokens, method_tokens=method_tokens, as_of=selection_as_of),
            )
            for item in selected_evidence
        ]
        averages = tuple(sum(vector[index] for vector in vectors) / len(vectors) for index in range(6))
        base = (
            averages[0] * 0.38
            + averages[1] * 0.16
            + averages[2] * 0.14
            + averages[3] * 0.08
            + averages[4] * 0.12
            + averages[5] * 0.12
        )
        candidates.append(
            {
                "operator": operator,
                "evidence": tuple(
                    {item.chunk_id: item for item in selected_evidence}.values()
                ),
                "averages": averages,
                "base": base,
            }
        )
    candidates.sort(
        key=lambda item: (
            -float(item["base"]),
            str(getattr(item["operator"], "operator_id")),
        )
    )
    chosen: list[dict[str, object]] = []
    used_kinds: set[str] = set()
    used_school_tokens: list[set[str]] = []
    for candidate in candidates:
        operator = candidate["operator"]
        if not isinstance(operator, ResearchOperator):
            continue
        available_kind = next(
            (kind for kind in operator.supported_research_object_kinds if kind not in used_kinds),
            None,
        )
        if available_kind is None:
            exclusions.append(
                OperatorExclusion(
                    operator_id=operator.operator_id,
                    reason="duplicate_research_object_kind",
                    detail="The operator did not add a distinct bounded research object.",
                )
            )
            continue
        school_tokens = _tokens(operator.school_label)
        school_distance = (
            1.0 - max(_jaccard(school_tokens, existing) for existing in used_school_tokens)
            if used_school_tokens
            else 1.0
        )
        diversity = min(1.0, 0.7 + 0.3 * school_distance)
        candidate["kind"] = available_kind
        candidate["diversity"] = diversity
        candidate["total"] = float(candidate["base"]) * 0.9 + diversity * 0.1
        chosen.append(candidate)
        used_kinds.add(available_kind)
        used_school_tokens.append(school_tokens)
        if len(chosen) >= max_operators:
            break
    chosen_ids = {
        candidate["operator"].operator_id
        for candidate in chosen
        if isinstance(candidate["operator"], ResearchOperator)
    }
    for candidate in candidates:
        operator = candidate["operator"]
        if isinstance(operator, ResearchOperator) and operator.operator_id not in chosen_ids:
            if any(item.operator_id == operator.operator_id for item in exclusions):
                continue
            exclusions.append(
                OperatorExclusion(
                    operator_id=operator.operator_id,
                    reason="max_operator_limit",
                    detail="A higher-scoring diverse set already reached the configured maximum.",
                )
            )
    scores: list[OperatorScore] = []
    receipts: list[SelectionEvidenceReceipt] = []
    for candidate in chosen:
        operator = candidate["operator"]
        evidence = candidate["evidence"]
        averages = candidate["averages"]
        if not isinstance(operator, ResearchOperator) or not isinstance(evidence, tuple):
            continue
        if not isinstance(averages, tuple) or len(averages) != 6:
            continue
        scores.append(
            OperatorScore(
                operator_id=operator.operator_id,
                research_object_kind=str(candidate["kind"]),
                evidence_chunk_ids=tuple(item.chunk_id for item in evidence),
                topic_relevance=round(float(averages[0]), 4),
                method_relevance=round(float(averages[1]), 4),
                source_trust=round(float(averages[2]), 4),
                temporal_relevance=round(float(averages[3]), 4),
                evidence_specificity=round(float(averages[4]), 4),
                evidence_confidence=round(float(averages[5]), 4),
                contribution_diversity=round(float(candidate["diversity"]), 4),
                total=round(float(candidate["total"]), 4),
            )
        )
        receipts.append(
            SelectionEvidenceReceipt(
                operator_id=operator.operator_id,
                chunk_ids=tuple(item.chunk_id for item in evidence),
                evidence_ids=tuple(dict.fromkeys(item.evidence_id for item in evidence)),
                confidences=tuple(item.confidence for item in evidence),
                context_id=context.context_id,
                context_receipt_sha256=context.receipt.receipt_sha256,
            )
        )
    if len(chosen) < min_operators:
        gap = OperatorCoverageGap(
            required_count=min_operators,
            available_count=len(chosen),
            missing_count=min_operators - len(chosen),
            eligible_operator_ids=tuple(
                candidate["operator"].operator_id
                for candidate in chosen
                if isinstance(candidate["operator"], ResearchOperator)
            ),
            reason="Fewer than three relevant, distinct, evidence-backed operators are in the governed context.",
        )
        return OperatorSelection(
            dossier_id=dossier_id,
            context_id=context.context_id,
            context_receipt_sha256=context.receipt.receipt_sha256,
            neutral_baseline_required=True,
            selected_operator_ids=(),
            evidence_receipts=tuple(receipts),
            selection_scores=tuple(scores),
            diversity_coverage=tuple(str(candidate["kind"]) for candidate in chosen),
            exclusions=tuple(exclusions),
            status="blocked_coverage_gap",
            coverage_gap=gap,
        )
    return OperatorSelection(
        dossier_id=dossier_id,
        context_id=context.context_id,
        context_receipt_sha256=context.receipt.receipt_sha256,
        neutral_baseline_required=True,
        selected_operator_ids=tuple(
            candidate["operator"].operator_id
            for candidate in chosen
            if isinstance(candidate["operator"], ResearchOperator)
        ),
        evidence_receipts=tuple(receipts),
        selection_scores=tuple(scores),
        diversity_coverage=tuple(str(candidate["kind"]) for candidate in chosen),
        exclusions=tuple(exclusions),
        status="ready",
    )


def build_operator_tasks(
    *,
    selection: OperatorSelection,
    research_operators: Sequence[ResearchOperator],
    context: ContextEnvelope,
    signal_context: Mapping[str, object],
) -> tuple[OperatorTask, ...]:
    """Build one neutral task plus governed, bounded tasks for a ready selection."""

    if selection.context_receipt_sha256 != context.receipt.receipt_sha256:
        raise ValueError("operator selection does not match the governed context receipt")
    source_chunk_ids_raw = signal_context.get("source_chunk_ids")
    source_chunk_ids = (
        _strings(source_chunk_ids_raw, "source_chunk_ids")
        if isinstance(source_chunk_ids_raw, (list, tuple, set, frozenset))
        else tuple(chunk_id for chunk_id in context.receipt.chunk_ids if not chunk_id.startswith("expert_chunk_"))
    )
    if not source_chunk_ids or not set(source_chunk_ids).issubset(context.receipt.chunk_ids):
        raise ValueError("neutral baseline requires governed dossier source chunks")
    baseline = OperatorTask(
        task_id="operator_task_" + _digest((selection.dossier_id, "neutral_frontier_baseline")),
        dossier_id=selection.dossier_id,
        operator_id="neutral_frontier_baseline",
        school_label="Neutral frontier-research baseline",
        research_object_kind="neutral_frontier_baseline",
        objective="Establish the evidence-supported frontier baseline before operator-specific analysis.",
        required_evidence_chunk_ids=source_chunk_ids,
        operator_evidence_chunk_ids=(),
        output_schema=(
            "answer_markdown",
            "key_claims",
            "research_hypotheses",
            "experiment_ideas",
            "missing_evidence",
            "source_urls",
            "uncertainty",
        ),
        falsifiability_requirements=("variables", "baselines", "metrics", "falsifiers"),
        context_id=context.context_id,
        context_receipt_sha256=context.receipt.receipt_sha256,
        neutral_baseline=True,
    )
    if selection.status != "ready":
        return (baseline,)
    operator_by_id = {item.operator_id: item for item in research_operators}
    score_by_id = {item.operator_id: item for item in selection.selection_scores}
    receipt_by_id = {item.operator_id: item for item in selection.evidence_receipts}
    tasks: list[OperatorTask] = [baseline]
    for operator_id in selection.selected_operator_ids:
        operator = operator_by_id.get(operator_id)
        score = score_by_id.get(operator_id)
        receipt = receipt_by_id.get(operator_id)
        if operator is None or score is None or receipt is None:
            raise ValueError("selected operator is missing its typed contract or evidence receipt")
        required = tuple(dict.fromkeys((*source_chunk_ids, *receipt.chunk_ids)))
        tasks.append(
            OperatorTask(
                task_id="operator_task_" + _digest((selection.dossier_id, operator_id, score.research_object_kind)),
                dossier_id=selection.dossier_id,
                operator_id=operator_id,
                school_label=operator.school_label,
                research_object_kind=score.research_object_kind,
                objective=(
                    f"Produce one bounded {score.research_object_kind} that adds a distinct, "
                    "falsifiable object beyond the neutral baseline."
                ),
                required_evidence_chunk_ids=required,
                operator_evidence_chunk_ids=receipt.chunk_ids,
                output_schema=(
                    "contribution_id",
                    "operator_id",
                    "task_id",
                    "research_object_kind",
                    "claims",
                    "mechanism",
                    "hypothesis",
                    "experiment",
                    "evidence_chunk_ids",
                    "context_id",
                    "context_receipt_sha256",
                    "uncertainty",
                    "conflicts",
                    "next_questions",
                ),
                falsifiability_requirements=("variables", "baselines", "metrics", "falsifiers"),
                context_id=context.context_id,
                context_receipt_sha256=context.receipt.receipt_sha256,
            )
        )
    return tuple(tasks)


def build_operator_prompt(
    *,
    task: OperatorTask,
    research_operator: ResearchOperator | None,
    expert_chunks: Sequence[Mapping[str, object]],
    signal_context: Mapping[str, object],
) -> str:
    """Build a non-persona prompt bound to exact chunks and a context receipt."""

    raw_feedback = signal_context.get("depth_loop_feedback")
    feedback: dict[str, object] = {}
    if isinstance(raw_feedback, Mapping):
        raw_improvements = raw_feedback.get("completed_improvements")
        improvements: list[dict[str, object]] = []
        if isinstance(raw_improvements, Sequence) and not isinstance(raw_improvements, (str, bytes)):
            for raw_item in raw_improvements[-3:]:
                if not isinstance(raw_item, Mapping):
                    continue
                improvements.append(
                    {
                        key: raw_item.get(key)
                        for key in (
                            "iteration_id",
                            "completed_tasks",
                            "new_evidence_ids",
                            "revision_requirements",
                            "score_delta",
                        )
                        if raw_item.get(key) is not None
                    }
                )
        feedback = {
            "instruction": str(raw_feedback.get("instruction") or ""),
            "completed_improvements": improvements,
        }
    feedback_lines = (
        [
            "Receipt-backed depth-loop feedback (revision context only; it does not authorize claims outside the governed chunks):",
            json.dumps(feedback, ensure_ascii=False, indent=2, sort_keys=True),
        ]
        if feedback.get("completed_improvements")
        else []
    )

    if task.neutral_baseline:
        if research_operator is not None:
            raise ValueError("neutral baseline cannot receive a research operator")
        return "\n".join(
            [
                "Produce the neutral frontier-research baseline from the governed dossier evidence.",
                "Do not use a persona, named-researcher stance, or unsupported model knowledge.",
                f"Governed context ID: {task.context_id}",
                f"Context receipt SHA-256: {task.context_receipt_sha256}",
                "Required dossier chunk IDs: " + json.dumps(task.required_evidence_chunk_ids),
                "Dossier anchors:",
                json.dumps(
                    {
                        "dossier_id": task.dossier_id,
                        "title": signal_context.get("title"),
                        "summary": signal_context.get("summary") or signal_context.get("evidence_summary"),
                        "topics": signal_context.get("topics"),
                    },
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                ),
                *feedback_lines,
                "Depth requirements: answer_markdown must contain at least 2600 informative characters; return at least 5 distinct key_claims, at least 3 research_hypotheses, at least 2 experiment_ideas, and at least 2 exact source_urls.",
                "Keep claims, hypotheses, experiments, missing evidence, and uncertainty as separate objects or list items rather than one combined paragraph.",
                "Return only the governed output schema: " + json.dumps(task.output_schema),
            ]
        )
    if research_operator is None or research_operator.operator_id != task.operator_id:
        raise ValueError("operator prompt requires the selected research operator")
    raw_by_id = {
        str(item.get("chunk_id")): item
        for item in expert_chunks
        if isinstance(item, Mapping) and item.get("chunk_id")
    }
    evidence_packets: list[dict[str, object]] = []
    evidence_by_id = research_operator.evidence_by_chunk()
    for chunk_id in task.operator_evidence_chunk_ids:
        evidence = evidence_by_id.get(chunk_id)
        raw = raw_by_id.get(chunk_id)
        if evidence is None or raw is None:
            raise ValueError("operator prompt is missing a retrieved expert chunk")
        evidence_packets.append(
            {
                "chunk_id": evidence.chunk_id,
                "evidence_id": evidence.evidence_id,
                "source_kind": evidence.source_kind,
                "trust": evidence.trust,
                "valid_from": evidence.valid_from,
                "valid_to": evidence.valid_to,
                "method_signal": evidence.method_signal,
                "extract": str(raw.get("text") or evidence.extract),
                "negative_evidence": evidence.negative_evidence,
            }
        )
    return "\n".join(
        [
            "Use the following verified research operators as evidence-backed method contracts.",
            "Apply the selected research school without imitating, speaking as, or attributing generated claims to any person.",
            "Do not use generic model knowledge to fill missing operator evidence.",
            f"Selected operator ID: {research_operator.operator_id}",
            f"Research school: {research_operator.school_label}",
            f"Bounded research object kind: {task.research_object_kind}",
            f"Governed context ID: {task.context_id}",
            f"Context receipt SHA-256: {task.context_receipt_sha256}",
            "Long-term questions: " + json.dumps(research_operator.long_term_questions),
            "Method patterns: " + json.dumps(research_operator.method_patterns),
            "Objections: " + json.dumps(research_operator.objections),
            "Evaluation standards: " + json.dumps(research_operator.evaluation_standards),
            "Experiment habits: " + json.dumps(research_operator.experiment_habits),
            "Characteristic failure checks: " + json.dumps(research_operator.failure_checks),
            "Retrieved operator corpus chunks:",
            json.dumps(evidence_packets, ensure_ascii=False, indent=2, sort_keys=True),
            *feedback_lines,
            "Task objective: " + task.objective,
            (
                "Top-level evidence_chunk_ids must equal this full array exactly, in the same "
                "order, with no additions or omissions: "
                + json.dumps(list(task.operator_evidence_chunk_ids), ensure_ascii=False)
            ),
            (
                "Copy these governed identity fields exactly: "
                + json.dumps(
                    {
                        "operator_id": task.operator_id,
                        "task_id": task.task_id,
                        "research_object_kind": task.research_object_kind,
                        "context_id": task.context_id,
                        "context_receipt_sha256": task.context_receipt_sha256,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                )
            ),
            (
                "Every claim must cite one or more exact retrieved expert_chunk IDs. Claim-level "
                "evidence_chunk_ids may be a relevant subset of the full top-level array, but may "
                "not cite any other chunk."
            ),
            (
                "claims must be a non-empty array of objects with exactly substantive claim_id, "
                "text, and evidence_chunk_ids fields. Use text for the claim prose."
            ),
            (
                "experiment must be an object with non-empty variables, baselines, metrics, and "
                "falsifiers. Each may be a list of substantive strings or structured objects."
            ),
            (
                "uncertainty, conflicts, and next_questions must each be substantive. They may "
                "be non-empty arrays of strings or structured objects; uncertainty may also be "
                "one non-empty object."
            ),
            "Return exactly one JSON object with fields: " + json.dumps(task.output_schema),
        ]
    )


def _payload_strings(payload: Mapping[str, object]) -> tuple[str, ...]:
    return tuple(
        str(value)
        for value in payload.values()
        if isinstance(value, (str, int, float))
    )


def validate_operator_contribution(
    payload: Mapping[str, object],
    *,
    task: OperatorTask,
    research_operator: ResearchOperator,
    execution_status: str,
    fallback_used: bool,
) -> OperatorContribution:
    """Validate model output without repairing missing evidence or structure."""

    if fallback_used:
        raise ValueError("fallback cannot produce a validated operator contribution")
    if execution_status != _SUCCESS_STATUS:
        raise ValueError(f"{execution_status} cannot produce a validated operator contribution")
    if task.neutral_baseline:
        raise ValueError("neutral baseline is not an operator contribution")
    if research_operator.operator_id != task.operator_id:
        raise ValueError("contribution operator does not match its task")
    if str(payload.get("operator_id") or "") != task.operator_id:
        raise ValueError("contribution operator_id does not match its task")
    if str(payload.get("task_id") or "") != task.task_id:
        raise ValueError("contribution task_id does not match its task")
    if str(payload.get("research_object_kind") or "") != task.research_object_kind:
        raise ValueError("contribution research_object_kind does not match its task")
    if str(payload.get("context_id") or "") != task.context_id:
        raise ValueError("contribution context ID does not match its governed context")
    if str(payload.get("context_receipt_sha256") or "") != task.context_receipt_sha256:
        raise ValueError("contribution context receipt does not match its governed context")
    cited_chunks = _strings(payload.get("evidence_chunk_ids"), "evidence_chunk_ids")
    if set(cited_chunks) != set(task.operator_evidence_chunk_ids):
        raise ValueError("contribution evidence must equal the retrieved operator chunks")
    raw_claims = payload.get("claims")
    if not isinstance(raw_claims, list) or not raw_claims:
        raise ValueError("operator contribution requires claims")
    claims: list[EvidenceBackedClaim] = []
    for raw_claim in raw_claims:
        if not isinstance(raw_claim, Mapping):
            raise ValueError("operator claim must be an object")
        claim = EvidenceBackedClaim(
            claim_id=str(raw_claim.get("claim_id") or ""),
            text=str(
                raw_claim.get("text")
                or raw_claim.get("statement")
                or raw_claim.get("claim")
                or ""
            ),
            evidence_chunk_ids=_strings(
                raw_claim.get("evidence_chunk_ids"),
                "claim evidence_chunk_ids",
            ),
        )
        if not set(claim.evidence_chunk_ids).issubset(task.operator_evidence_chunk_ids):
            raise ValueError("claim cites chunks outside retrieved operator chunks")
        claims.append(claim)
    raw_experiment = payload.get("experiment")
    if not isinstance(raw_experiment, Mapping):
        raise ValueError("operator contribution requires experiment")
    experiment = OperatorExperiment(
        variables=_structured_strings(raw_experiment.get("variables"), "experiment variables"),
        baselines=_structured_strings(raw_experiment.get("baselines"), "experiment baselines"),
        metrics=_structured_strings(raw_experiment.get("metrics"), "experiment metrics"),
        falsifiers=_structured_strings(raw_experiment.get("falsifiers"), "experiment falsifiers"),
    )
    evidence_by_id = research_operator.evidence_by_chunk()
    citations = tuple(
        CorpusCitation(
            chunk_id=evidence_by_id[chunk_id].chunk_id,
            document_id=evidence_by_id[chunk_id].document_id,
            evidence_id=evidence_by_id[chunk_id].evidence_id,
            source_url=evidence_by_id[chunk_id].source_url,
        )
        for chunk_id in cited_chunks
        if chunk_id in evidence_by_id
    )
    if len(citations) != len(cited_chunks):
        raise ValueError("contribution cites a fabricated or unavailable expert chunk")
    raw_urls = payload.get("source_urls")
    if raw_urls is not None:
        urls = _strings(raw_urls, "source_urls", allow_empty=True)
        corpus_urls = {item.source_url for item in citations}
        if not urls or not set(urls).issubset(corpus_urls):
            raise ValueError("source_urls must be exact operator corpus citations")
    contribution = OperatorContribution(
        contribution_id=str(payload.get("contribution_id") or ""),
        operator_id=task.operator_id,
        task_id=task.task_id,
        research_object_kind=task.research_object_kind,
        claims=tuple(claims),
        mechanism=str(payload.get("mechanism") or ""),
        hypothesis=str(payload.get("hypothesis") or ""),
        experiment=experiment,
        evidence_chunk_ids=cited_chunks,
        corpus_citations=citations,
        context_id=task.context_id,
        context_receipt_sha256=task.context_receipt_sha256,
        uncertainty=_structured_strings(payload.get("uncertainty"), "uncertainty"),
        conflicts=_structured_strings(payload.get("conflicts"), "conflicts"),
        next_questions=_structured_strings(payload.get("next_questions"), "next_questions"),
    )
    _ensure_non_persona(_payload_strings(payload))
    return contribution


def _contribution_tokens(contribution: OperatorContribution) -> set[str]:
    return _tokens(
        {
            "claims": [item.text for item in contribution.claims],
            "mechanism": contribution.mechanism,
            "hypothesis": contribution.hypothesis,
        }
    )


def _validate_debate_scope(
    operator_ids: tuple[str, ...],
    evidence_chunk_ids: tuple[str, ...],
    *,
    known_operator_ids: set[str],
    known_chunk_ids: set[str],
    allowed_chunks_by_operator: Mapping[str, set[str]],
) -> None:
    if not set(operator_ids).issubset(known_operator_ids):
        raise ValueError("debate section references an unknown operator")
    if not set(evidence_chunk_ids).issubset(known_chunk_ids):
        raise ValueError("debate section references an unknown evidence chunk")
    named = set(operator_ids)
    cited = set(evidence_chunk_ids)
    for operator_id in named:
        owned = allowed_chunks_by_operator.get(operator_id, set())
        if not cited.intersection(owned):
            raise ValueError(f"debate evidence does not belong to named operator {operator_id}")
    allowed_for_named = set().union(*(allowed_chunks_by_operator.get(operator_id, set()) for operator_id in named))
    if not cited.issubset(allowed_for_named):
        raise ValueError("debate evidence does not belong to the named operators")


def validate_operator_debate(
    payload: Mapping[str, object],
    *,
    contributions: Sequence[OperatorContribution],
    context: ContextEnvelope,
    debate_model_status: str,
    debate_fallback_used: bool,
    critic_model_status: str,
    critic_fallback_used: bool,
) -> OperatorDebate:
    """Validate AI debate and critic outputs; no deterministic repair is performed."""

    if debate_fallback_used or critic_fallback_used:
        raise ValueError("fallback cannot produce a validated operator debate")
    if debate_model_status != _SUCCESS_STATUS:
        raise ValueError(f"debate model {debate_model_status} cannot validate debate")
    if critic_model_status != _SUCCESS_STATUS:
        raise ValueError(f"critic model {critic_model_status} cannot validate debate")
    typed_contributions = tuple(contributions)
    operator_ids = {item.operator_id for item in typed_contributions}
    object_kinds = {item.research_object_kind for item in typed_contributions}
    if len(typed_contributions) < 3 or len(operator_ids) < 3 or len(object_kinds) < 3:
        raise ValueError("debate requires three evidence-backed distinct operators")
    if any(not item.evidence_chunk_ids for item in typed_contributions):
        raise ValueError("debate contribution is missing operator evidence")
    token_sets = [_contribution_tokens(item) for item in typed_contributions]
    similarities = [
        _jaccard(token_sets[left], token_sets[right])
        for left in range(len(token_sets))
        for right in range(left + 1, len(token_sets))
    ]
    if similarities and (sum(similarities) / len(similarities) >= 0.9 or max(similarities) >= 0.97):
        raise ValueError("same-model hat-swapping failed the distinctness gate")
    if "survived_critique" in json.dumps(payload, ensure_ascii=False, sort_keys=True):
        raise ValueError("survived_critique rows cannot be auto-generated")
    if str(payload.get("context_id") or "") != context.context_id:
        raise ValueError("debate context ID does not match governed context")
    if str(payload.get("context_receipt_sha256") or "") != context.receipt.receipt_sha256:
        raise ValueError("debate context receipt does not match governed context")
    known_operator_ids = set(operator_ids)
    known_chunk_ids = {
        chunk_id for contribution in typed_contributions for chunk_id in contribution.evidence_chunk_ids
    }
    allowed_chunks_by_operator: dict[str, set[str]] = {}
    for contribution in typed_contributions:
        allowed_chunks_by_operator.setdefault(contribution.operator_id, set()).update(
            contribution.evidence_chunk_ids
        )

    def points(name: str) -> tuple[DebatePoint, ...]:
        raw_values = payload.get(name)
        if not isinstance(raw_values, list) or not raw_values:
            raise ValueError(f"operator debate requires {name}")
        values = tuple(
            DebatePoint(
                text=str(
                    raw.get("text")
                    or raw.get("statement")
                    or raw.get("question")
                    or ""
                ),
                operator_ids=_strings(raw.get("operator_ids"), f"{name} operator_ids"),
                evidence_chunk_ids=_strings(
                    raw.get("evidence_chunk_ids"),
                    f"{name} evidence_chunk_ids",
                ),
            )
            for raw in raw_values
            if isinstance(raw, Mapping)
        )
        if len(values) != len(raw_values):
            raise ValueError(f"operator debate {name} entries must be objects")
        for value in values:
            _validate_debate_scope(
                value.operator_ids,
                value.evidence_chunk_ids,
                known_operator_ids=known_operator_ids,
                known_chunk_ids=known_chunk_ids,
                allowed_chunks_by_operator=allowed_chunks_by_operator,
            )
        return values

    raw_disagreements = payload.get("disagreements")
    if not isinstance(raw_disagreements, list) or not raw_disagreements:
        raise ValueError("operator debate requires disagreements")
    disagreements = tuple(
        DebateDisagreement(
            issue=str(raw.get("issue") or ""),
            positions=_strings(raw.get("positions"), "disagreement positions"),
            operator_ids=_strings(raw.get("operator_ids"), "disagreement operator_ids"),
            evidence_chunk_ids=_strings(
                raw.get("evidence_chunk_ids"),
                "disagreement evidence_chunk_ids",
            ),
        )
        for raw in raw_disagreements
        if isinstance(raw, Mapping)
    )
    if len(disagreements) != len(raw_disagreements):
        raise ValueError("operator debate disagreement entries must be objects")
    for item in disagreements:
        _validate_debate_scope(
            item.operator_ids,
            item.evidence_chunk_ids,
            known_operator_ids=known_operator_ids,
            known_chunk_ids=known_chunk_ids,
            allowed_chunks_by_operator=allowed_chunks_by_operator,
        )

    raw_rejected = payload.get("rejected_claims")
    if not isinstance(raw_rejected, list) or not raw_rejected:
        raise ValueError("operator debate requires rejected_claims")
    rejected = tuple(
        RejectedClaim(
            text=str(raw.get("text") or ""),
            reason=str(raw.get("reason") or ""),
            operator_ids=_strings(raw.get("operator_ids"), "rejected claim operator_ids"),
            evidence_chunk_ids=_strings(
                raw.get("evidence_chunk_ids"),
                "rejected claim evidence_chunk_ids",
            ),
        )
        for raw in raw_rejected
        if isinstance(raw, Mapping)
    )
    if len(rejected) != len(raw_rejected):
        raise ValueError("operator debate rejected_claims entries must be objects")
    for item in rejected:
        _validate_debate_scope(
            item.operator_ids,
            item.evidence_chunk_ids,
            known_operator_ids=known_operator_ids,
            known_chunk_ids=known_chunk_ids,
            allowed_chunks_by_operator=allowed_chunks_by_operator,
        )

    raw_experiments = payload.get("combined_experiments")
    if not isinstance(raw_experiments, list) or len(raw_experiments) < 2:
        raise ValueError("operator debate requires at least two complementary combined_experiments")
    experiments = tuple(
        CombinedExperiment(
            experiment_id=str(raw.get("experiment_id") or ""),
            title=str(raw.get("title") or ""),
            operator_ids=_strings(raw.get("operator_ids"), "combined experiment operator_ids"),
            variables=_structured_strings(
                raw.get("variables"),
                "combined experiment variables",
            ),
            baselines=_structured_strings(
                raw.get("baselines"),
                "combined experiment baselines",
            ),
            metrics=_structured_strings(
                raw.get("metrics"),
                "combined experiment metrics",
            ),
            falsifiers=_structured_strings(
                raw.get("falsifiers"),
                "combined experiment falsifiers",
            ),
            evidence_chunk_ids=_strings(
                raw.get("evidence_chunk_ids"),
                "combined experiment evidence_chunk_ids",
            ),
        )
        for raw in raw_experiments
        if isinstance(raw, Mapping)
    )
    if len(experiments) != len(raw_experiments):
        raise ValueError("combined experiment entries must be objects")
    for item in experiments:
        _validate_debate_scope(
            item.operator_ids,
            item.evidence_chunk_ids,
            known_operator_ids=known_operator_ids,
            known_chunk_ids=known_chunk_ids,
            allowed_chunks_by_operator=allowed_chunks_by_operator,
        )

    contribution_by_id = {item.contribution_id: item for item in typed_contributions}
    raw_matrix = payload.get("operator_contribution_matrix")
    if not isinstance(raw_matrix, list) or not raw_matrix:
        raise ValueError("operator debate requires operator_contribution_matrix")
    matrix = tuple(
        OperatorContributionMatrixEntry(
            contribution_id=str(raw.get("contribution_id") or ""),
            operator_id=str(raw.get("operator_id") or ""),
            added_beyond_baseline=str(raw.get("added_beyond_baseline") or ""),
            evidence_chunk_ids=_strings(
                raw.get("evidence_chunk_ids"),
                "contribution matrix evidence_chunk_ids",
            ),
        )
        for raw in raw_matrix
        if isinstance(raw, Mapping)
    )
    if len(matrix) != len(raw_matrix) or len(matrix) != len(contribution_by_id):
        raise ValueError("contribution matrix must exactly cover validated contributions")
    if {item.contribution_id for item in matrix} != set(contribution_by_id):
        raise ValueError("contribution matrix must exactly cover validated contributions")
    for entry in matrix:
        contribution = contribution_by_id[entry.contribution_id]
        if entry.operator_id != contribution.operator_id:
            raise ValueError("contribution matrix operator does not own its contribution")
        if set(entry.evidence_chunk_ids) != set(contribution.evidence_chunk_ids):
            raise ValueError("contribution matrix evidence does not match its contribution")

    raw_winners = payload.get("winning_contribution_fragments")
    if not isinstance(raw_winners, list) or not raw_winners:
        raise ValueError("operator debate requires winning_contribution_fragments")
    winners = tuple(
        WinningContributionFragment(
            contribution_id=str(raw.get("contribution_id") or ""),
            claim_id=str(raw.get("claim_id") or ""),
            evidence_chunk_ids=_strings(
                raw.get("evidence_chunk_ids"),
                "winning fragment evidence_chunk_ids",
            ),
        )
        for raw in raw_winners
        if isinstance(raw, Mapping)
    )
    if len(winners) != len(raw_winners):
        raise ValueError("winning contribution fragments must be objects")
    for winner in winners:
        contribution = contribution_by_id.get(winner.contribution_id)
        if contribution is None:
            raise ValueError("winning fragment references an unknown contribution")
        claim = next((item for item in contribution.claims if item.claim_id == winner.claim_id), None)
        if claim is None or not set(winner.evidence_chunk_ids).issubset(claim.evidence_chunk_ids):
            raise ValueError("winning fragment is not bound to an evidence-backed claim")

    raw_critic = payload.get("critic")
    if not isinstance(raw_critic, Mapping):
        raise ValueError("operator debate requires critic")
    raw_scores = raw_critic.get("scores")
    if not isinstance(raw_scores, Mapping):
        raise ValueError("operator debate critic requires scores")
    critic = CriticAssessment(
        status=str(raw_critic.get("status") or ""),
        context_receipt_sha256=str(raw_critic.get("context_receipt_sha256") or ""),
        hat_swapping_detected=bool(raw_critic.get("hat_swapping_detected", False)),
        operator_distinctness=float(raw_scores.get("operator_distinctness") or 0),
        novelty=float(raw_scores.get("novelty") or 0),
        experiment_specificity=float(raw_scores.get("experiment_specificity") or 0),
        falsifiability=float(raw_scores.get("falsifiability") or 0),
        evidence_grounding=float(raw_scores.get("evidence_grounding") or 0),
        findings=_structured_strings(raw_critic.get("findings"), "critic findings"),
        evidence_chunk_ids=_strings(
            raw_critic.get("evidence_chunk_ids"),
            "critic evidence_chunk_ids",
        ),
    )
    if critic.context_receipt_sha256 != context.receipt.receipt_sha256:
        raise ValueError("critic context receipt does not match governed context")
    if not set(critic.evidence_chunk_ids).issubset(known_chunk_ids):
        raise ValueError("critic references unknown operator evidence")
    source_ids = _strings(payload.get("source_contribution_ids"), "source_contribution_ids")
    if set(source_ids) != set(contribution_by_id):
        raise ValueError("debate source contributions do not match validated contributions")
    debate = OperatorDebate(
        debate_id=str(payload.get("debate_id") or ""),
        status="validated",
        context_id=context.context_id,
        context_receipt_sha256=context.receipt.receipt_sha256,
        source_contribution_ids=source_ids,
        consensus=points("consensus"),
        disagreements=disagreements,
        rejected_claims=rejected,
        blind_spots=points("blind_spots"),
        combined_experiments=experiments,
        operator_contribution_matrix=matrix,
        winning_contribution_fragments=winners,
        next_questions=points("next_questions"),
        critic=critic,
    )
    _ensure_non_persona(_payload_strings(payload))
    return debate


def build_operator_debate_prompt(
    *,
    signal_context: Mapping[str, object],
    neutral_baseline: Mapping[str, object],
    contributions: Sequence[OperatorContribution],
    context: ContextEnvelope,
) -> str:
    """Build the semantic debate/critic request; this function never fabricates a debate."""

    typed = tuple(contributions)
    if len({item.operator_id for item in typed}) < 3:
        raise ValueError("debate requires three evidence-backed distinct operators")
    contribution_registry = [
        {
            "contribution_id": item.contribution_id,
            "operator_id": item.operator_id,
            "research_object_kind": item.research_object_kind,
            "claim_ids": [claim.claim_id for claim in item.claims],
            "evidence_chunk_ids": list(item.evidence_chunk_ids),
        }
        for item in typed
    ]
    governed_matrix = [
        {
            "contribution_id": item.contribution_id,
            "operator_id": item.operator_id,
            "added_beyond_baseline": "substantive comparison against the neutral baseline",
            "evidence_chunk_ids": list(item.evidence_chunk_ids),
        }
        for item in typed
    ]
    required_shape = {
        "debate_id": "non-empty stable debate identifier",
        "context_id": context.context_id,
        "context_receipt_sha256": context.receipt.receipt_sha256,
        "consensus": [
            {
                "text": "substantive evidence-backed point",
                "operator_ids": ["one or more exact registered operator IDs"],
                "evidence_chunk_ids": ["exact chunks owned by the named operators"],
            }
        ],
        "disagreements": [
            {
                "issue": "substantive incompatible assumption or result",
                "positions": ["at least two concrete positions"],
                "operator_ids": ["exact registered operator IDs"],
                "evidence_chunk_ids": ["exact chunks owned by the named operators"],
            }
        ],
        "rejected_claims": [
            {
                "text": "claim rejected by the debate",
                "reason": "evidence-backed rejection reason",
                "operator_ids": ["exact registered operator IDs"],
                "evidence_chunk_ids": ["exact chunks owned by the named operators"],
            }
        ],
        "blind_spots": [
            {
                "text": "uncovered research gap",
                "operator_ids": ["exact registered operator IDs most relevant to the gap"],
                "evidence_chunk_ids": ["exact chunks owned by the named operators"],
            }
        ],
        "combined_experiments": [
            {
                "experiment_id": "non-empty stable experiment identifier",
                "title": "specific cross-operator experiment",
                "operator_ids": ["at least two exact registered operator IDs"],
                "variables": ["substantive strings or structured objects"],
                "baselines": ["substantive strings or structured objects"],
                "metrics": ["substantive strings or structured objects"],
                "falsifiers": ["substantive strings or structured objects"],
                "evidence_chunk_ids": ["exact chunks owned by the named operators"],
            }
        ],
        "operator_contribution_matrix": governed_matrix,
        "winning_contribution_fragments": [
            {
                "contribution_id": "one exact registered contribution ID",
                "claim_id": "one exact claim ID owned by that contribution",
                "evidence_chunk_ids": ["a subset of that claim's exact evidence chunks"],
            }
        ],
        "next_questions": [
            {
                "text": "bounded next investigation question",
                "operator_ids": ["exact registered operator IDs"],
                "evidence_chunk_ids": ["exact chunks owned by the named operators"],
            }
        ],
        "critic": {
            "status": "pass",
            "context_receipt_sha256": context.receipt.receipt_sha256,
            "hat_swapping_detected": False,
            "scores": {
                "operator_distinctness": "number from 0 to 1",
                "novelty": "number from 0 to 1",
                "experiment_specificity": "number from 0 to 1",
                "falsifiability": "number from 0 to 1",
                "evidence_grounding": "number from 0 to 1",
            },
            "findings": ["substantive strings or structured objects"],
            "evidence_chunk_ids": ["exact registered operator evidence chunks"],
        },
        "source_contribution_ids": [item.contribution_id for item in typed],
    }
    return "\n".join(
        [
            "Run an evidence-backed semantic debate over distinct research objects.",
            "Do not imitate or attribute generated claims to any public person.",
            "Perform claim-by-claim evidence comparison against the neutral frontier baseline.",
            "Identify explicit agreement, incompatible assumptions, rejected claims, uncovered blind spots, and bounded next questions.",
            "Synthesize at least two complementary experiments combining evidence-backed fragments from two or more operators.",
            "One mechanism-isolation experiment must use an ablation or controlled intervention.",
            "A second experiment must test transfer/generalization/falsification beyond the tuning setting.",
            "A separate high-reasoning critic must validate distinctness, novelty, experiment specificity, falsifiability, and evidence grounding.",
            "Missing model output, blocked execution, or fallback output must remain blocked and cannot be normalized into success.",
            f"Governed context ID: {context.context_id}",
            f"Context receipt SHA-256: {context.receipt.receipt_sha256}",
            "Dossier anchors:",
            json.dumps(signal_context, ensure_ascii=False, indent=2, sort_keys=True),
            "Neutral frontier baseline:",
            json.dumps(neutral_baseline, ensure_ascii=False, indent=2, sort_keys=True),
            "Validated operator contributions:",
            json.dumps([item.to_dict() for item in typed], ensure_ascii=False, indent=2, sort_keys=True),
            "Allowed contribution, claim, operator, and evidence identity registry:",
            json.dumps(contribution_registry, ensure_ascii=False, indent=2, sort_keys=True),
            (
                "Identity and evidence fields must use only exact values from the registry. "
                "source_contribution_ids and operator_contribution_matrix must cover every "
                "registered contribution exactly once. Do not copy descriptive placeholder "
                "prose from the schema into substantive fields."
            ),
            "Return exactly one JSON object with this contract:",
            json.dumps(required_shape, ensure_ascii=False, indent=2, sort_keys=True),
        ]
    )


__all__ = [
    "CombinedExperiment",
    "CorpusCitation",
    "CriticAssessment",
    "DebateDisagreement",
    "DebatePoint",
    "EvidenceBackedClaim",
    "OperatorContribution",
    "OperatorContributionMatrixEntry",
    "OperatorCoverageGap",
    "OperatorDebate",
    "OperatorEvidence",
    "OperatorExclusion",
    "OperatorExperiment",
    "OperatorScore",
    "OperatorSelection",
    "OperatorTask",
    "ResearchOperator",
    "SelectionEvidenceReceipt",
    "WinningContributionFragment",
    "build_operator_debate_prompt",
    "build_operator_prompt",
    "build_operator_tasks",
    "build_research_operators",
    "operator_contract_from_profile",
    "select_research_operators",
    "validate_operator_contribution",
    "validate_operator_debate",
]
