from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)


ReviewState = Literal[
    "draft",
    "deterministic_check",
    "semantic_critic",
    "visual_critic",
    "revision_required",
    "completed_validated",
    "completed_with_gaps",
    "failed_quality_gate",
    "blocked_capability",
]
TerminalReviewStatus = Literal[
    "completed_validated",
    "completed_with_gaps",
    "failed_quality_gate",
    "blocked_capability",
]
CriticStage = Literal["semantic_critic", "visual_critic"]
FindingStage = Literal[
    "deterministic_check",
    "semantic_critic",
    "visual_critic",
    "revision_required",
]
FindingSeverity = Literal["info", "minor", "major", "critical"]
ArtifactType = Literal["report", "graph", "generated_image"]


REPORT_RUBRIC = (
    "evidence_fidelity",
    "mechanism_depth",
    "context_completeness",
    "novelty",
    "experiment_specificity",
    "falsifiability",
    "readability",
    "unsupported_compression",
)
GRAPH_RUBRIC = (
    "manifest_parity",
    "label_correctness",
    "relation_semantics",
    "overlap",
    "density",
    "hierarchy",
    "accessibility",
    "connection_explanations",
)
GENERATED_IMAGE_RUBRIC = (
    "intent_fidelity",
    "factual_text_risk",
    "legibility",
    "composition",
    "visual_defects",
    "explanation_only_labelling",
)


def canonical_sha256(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            _canonical_value(value),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _canonical_value(value: object) -> object:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, Mapping):
        return {
            str(key): _canonical_value(item)
            for key, item in value.items()
        }
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return [_canonical_value(item) for item in value]
    return value


def _content_bytes(content: str, encoding: str) -> bytes:
    if encoding == "utf-8":
        return content.encode("utf-8")
    try:
        return base64.b64decode(content.encode("ascii"), validate=True)
    except (UnicodeEncodeError, ValueError) as exc:
        raise ValueError("content is not valid canonical base64") from exc


class _HashedRecord(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        protected_namespaces=(),
    )

    _hash_field: ClassVar[str] = ""

    def _hash_payload(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude={self._hash_field})

    def expected_record_sha256(self) -> str:
        return canonical_sha256(self._hash_payload())

    def verify_integrity(self) -> None:
        actual = str(getattr(self, self._hash_field))
        expected = self.expected_record_sha256()
        if actual != expected:
            raise ValueError(f"{self._hash_field} does not match canonical payload")

    @model_validator(mode="after")
    def populate_or_verify_hash(self) -> Self:
        expected = self.expected_record_sha256()
        actual = str(getattr(self, self._hash_field))
        if actual and actual != expected:
            raise ValueError(f"{self._hash_field} does not match canonical payload")
        if not actual:
            object.__setattr__(self, self._hash_field, expected)
        return self


class ReviewContextBinding(_HashedRecord):
    _hash_field = "binding_sha256"

    review_id: str = Field(min_length=1)
    artifact_id: str = Field(min_length=1)
    snapshot_id: str = Field(min_length=1)
    snapshot_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    evidence_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    generated_asset_ids: tuple[str, ...] = ()
    binding_sha256: str = ""

    @model_validator(mode="after")
    def normalize_and_separate_sources(self) -> Self:
        evidence = tuple(sorted(set(item.strip() for item in self.evidence_ids if item.strip())))
        generated = tuple(
            sorted(set(item.strip() for item in self.generated_asset_ids if item.strip()))
        )
        if not evidence:
            raise ValueError("review context requires evidence IDs")
        overlap = set(evidence).intersection(generated)
        if overlap:
            raise ValueError(f"generated media cannot be evidence: {sorted(overlap)}")
        if evidence != self.evidence_ids:
            object.__setattr__(self, "evidence_ids", evidence)
            object.__setattr__(self, "binding_sha256", "")
        if generated != self.generated_asset_ids:
            object.__setattr__(self, "generated_asset_ids", generated)
            object.__setattr__(self, "binding_sha256", "")
        return self.populate_or_verify_hash()


class GraphManifestBinding(_HashedRecord):
    _hash_field = "manifest_sha256"

    candidate_content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_spec_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    expected_node_ids: tuple[str, ...]
    actual_node_ids: tuple[str, ...]
    expected_edge_ids: tuple[str, ...]
    actual_edge_ids: tuple[str, ...]
    manifest_sha256: str = ""


class ScreenshotRecord(_HashedRecord):
    _hash_field = "screenshot_sha256"

    screenshot_id: str = Field(min_length=1)
    media_type: Literal["image/png"] = "image/png"
    image_base64: str = Field(min_length=1)
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    candidate_content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    graph_manifest_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    snapshot_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    evidence_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    capture_tool: str = Field(min_length=1)
    screenshot_sha256: str = ""

    @model_validator(mode="after")
    def verify_image_content(self) -> Self:
        content = _content_bytes(self.image_base64, "base64")
        if hashlib.sha256(content).hexdigest() != self.content_sha256:
            raise ValueError("screenshot content_sha256 does not match image bytes")
        return self

    @classmethod
    def from_bytes(
        cls,
        *,
        screenshot_id: str,
        content: bytes,
        candidate_content_sha256: str,
        graph_manifest_sha256: str | None,
        snapshot_sha256: str,
        evidence_sha256: str,
        capture_tool: str,
    ) -> ScreenshotRecord:
        return cls(
            screenshot_id=screenshot_id,
            image_base64=base64.b64encode(content).decode("ascii"),
            content_sha256=hashlib.sha256(content).hexdigest(),
            candidate_content_sha256=candidate_content_sha256,
            graph_manifest_sha256=graph_manifest_sha256,
            snapshot_sha256=snapshot_sha256,
            evidence_sha256=evidence_sha256,
            capture_tool=capture_tool,
        )


class ArtifactCandidate(_HashedRecord):
    _hash_field = "candidate_sha256"

    candidate_id: str = Field(min_length=1)
    artifact_id: str = Field(min_length=1)
    artifact_type: ArtifactType
    media_type: str = Field(min_length=1)
    content: str
    content_encoding: Literal["utf-8", "base64"] = "utf-8"
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    context_binding_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    evidence_ids: tuple[str, ...]
    parent_candidate_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    addressed_finding_ids: tuple[str, ...] = ()
    graph_manifest: GraphManifestBinding | None = None
    screenshot: ScreenshotRecord | None = None
    candidate_sha256: str = ""

    @model_validator(mode="after")
    def verify_candidate_content(self) -> Self:
        content = _content_bytes(self.content, self.content_encoding)
        if hashlib.sha256(content).hexdigest() != self.content_sha256:
            raise ValueError("candidate content_sha256 does not match candidate bytes")
        if self.artifact_type == "graph" and self.graph_manifest is None:
            raise ValueError("graph candidates require a graph manifest")
        if self.artifact_type != "graph" and self.graph_manifest is not None:
            raise ValueError("only graph candidates may carry a graph manifest")
        if self.artifact_type == "generated_image" and self.content_encoding != "base64":
            raise ValueError("generated image candidates require base64 content")
        return self


class ReviewFinding(_HashedRecord):
    _hash_field = "finding_sha256"

    finding_id: str = Field(min_length=1)
    stage: FindingStage
    rubric: str = Field(min_length=1)
    severity: FindingSeverity
    message: str = Field(min_length=1)
    candidate_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    context_binding_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    evidence_ids: tuple[str, ...] = ()
    screenshot_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    finding_sha256: str = ""


class ModelRoute(_HashedRecord):
    _hash_field = "route_sha256"

    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    capability: str = Field(min_length=1)
    request_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    config_revision: str = Field(min_length=1)
    route_sha256: str = ""


class CriticRequest(_HashedRecord):
    _hash_field = "request_sha256"

    stage: CriticStage
    candidate: ArtifactCandidate
    context: ReviewContextBinding
    rubric: tuple[str, ...] = Field(min_length=1)
    remaining_model_calls: int = Field(ge=0)
    remaining_cost_usd: float = Field(ge=0.0)
    remaining_wall_time_seconds: float = Field(ge=0.0)
    request_sha256: str = ""


class CriticReview(_HashedRecord):
    _hash_field = "review_sha256"

    stage: CriticStage
    status: Literal["pass", "needs_revision", "unavailable", "invalid"]
    candidate_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    context_binding_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    screenshot_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    findings: tuple[ReviewFinding, ...] = ()
    model_route: ModelRoute
    cost_usd: float = Field(ge=0.0)
    unavailable_reason: str | None = None
    review_sha256: str = ""


class RevisionRequest(_HashedRecord):
    _hash_field = "request_sha256"

    candidate: ArtifactCandidate
    context: ReviewContextBinding
    findings: tuple[ReviewFinding, ...] = Field(min_length=1)
    revision_number: int = Field(ge=1)
    remaining_model_calls: int = Field(ge=0)
    remaining_cost_usd: float = Field(ge=0.0)
    remaining_wall_time_seconds: float = Field(ge=0.0)
    request_sha256: str = ""


class RevisionResult(_HashedRecord):
    _hash_field = "result_sha256"

    status: Literal["completed", "unavailable", "failed"]
    candidate: ArtifactCandidate | None = None
    model_route: ModelRoute | None = None
    cost_usd: float = Field(ge=0.0)
    unavailable_reason: str | None = None
    result_sha256: str = ""

    @model_validator(mode="after")
    def validate_result_shape(self) -> Self:
        if self.status == "completed" and (
            self.candidate is None or self.model_route is None
        ):
            raise ValueError("completed revision requires candidate and model route")
        if self.status != "completed" and not self.unavailable_reason:
            raise ValueError("non-completed revision requires a truthful reason")
        return self


class ModelCallEstimate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", protected_namespaces=())

    estimated_cost_usd: float = Field(ge=0.0)


class MediaCapabilities(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", protected_namespaces=())

    semantic_review: bool
    vision_review: bool
    image_generation: bool
    unavailable_reasons: tuple[str, ...] = ()


class ReviewPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", protected_namespaces=())

    min_revision_rounds: int = Field(default=2, ge=2)
    max_rounds: int = Field(default=5, ge=1)
    max_model_calls: int = Field(default=20, ge=0)
    max_cost_usd: float = Field(default=5.0, ge=0.0)
    max_wall_time_seconds: float = Field(default=300.0, gt=0.0)
    require_semantic_review: bool = True
    require_visual_review: bool = True
    allow_completed_with_gaps: bool = True
    report_rubric: tuple[str, ...] = REPORT_RUBRIC
    graph_rubric: tuple[str, ...] = GRAPH_RUBRIC
    generated_image_rubric: tuple[str, ...] = GENERATED_IMAGE_RUBRIC

    @model_validator(mode="after")
    def validate_round_limits(self) -> Self:
        if self.max_rounds < self.min_revision_rounds + 1:
            raise ValueError(
                "max_rounds must cover the initial review plus minimum revisions"
            )
        return self

    @property
    def policy_sha256(self) -> str:
        return canonical_sha256(
            self.model_dump(mode="json", exclude={"policy_sha256"})
        )

    def rubric_for(self, artifact_type: ArtifactType) -> tuple[str, ...]:
        return {
            "report": self.report_rubric,
            "graph": self.graph_rubric,
            "generated_image": self.generated_image_rubric,
        }[artifact_type]


class CapabilityReceipt(_HashedRecord):
    _hash_field = "capability_receipt_sha256"

    capability: Literal[
        "semantic_review",
        "vision_review",
        "image_generation",
        "model_budget",
        "wall_time_budget",
    ]
    status: Literal["available", "unavailable", "queued", "exhausted"]
    reason: str = Field(min_length=1)
    request_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    capability_receipt_sha256: str = ""


class ReviewDecision(_HashedRecord):
    _hash_field = "decision_sha256"

    sequence: int = Field(ge=0)
    round_index: int = Field(ge=0)
    state: ReviewState
    candidate_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    finding_sha256s: tuple[str, ...] = ()
    blockers: tuple[str, ...] = ()
    previous_decision_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    decision_sha256: str = ""


class ArtifactReviewReceipt(_HashedRecord):
    _hash_field = "receipt_sha256"

    review_id: str = Field(min_length=1)
    status: TerminalReviewStatus
    policy_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    context_binding_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    final_candidate_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    revision_rounds: int = Field(ge=0)
    review_rounds: int = Field(ge=0)
    model_calls: int = Field(ge=0)
    cost_usd: float = Field(ge=0.0)
    wall_time_seconds: float = Field(ge=0.0)
    candidates: tuple[ArtifactCandidate, ...] = Field(min_length=1)
    findings: tuple[ReviewFinding, ...]
    critic_reviews: tuple[CriticReview, ...]
    model_routes: tuple[ModelRoute, ...]
    decisions: tuple[ReviewDecision, ...] = Field(min_length=1)
    capability_receipts: tuple[CapabilityReceipt, ...]
    blockers: tuple[str, ...]
    receipt_sha256: str = ""

    @property
    def publishable(self) -> bool:
        return (
            self.status == "completed_validated"
            and self.revision_rounds >= 2
            and not self.blockers
        )

    @model_validator(mode="after")
    def validate_history(self) -> Self:
        if self.final_candidate_sha256 not in {
            candidate.candidate_sha256 for candidate in self.candidates
        }:
            raise ValueError("final candidate is absent from review history")
        previous: str | None = None
        for decision in self.decisions:
            if decision.previous_decision_sha256 != previous:
                raise ValueError("decision hash chain is broken")
            previous = decision.decision_sha256
        if self.status == "completed_validated" and (
            self.revision_rounds < 2 or self.blockers
        ):
            raise ValueError("validated review has not satisfied publication gates")
        return self


class GeneratedMediaIntent(_HashedRecord):
    _hash_field = "intent_sha256"

    intent_id: str = Field(min_length=1)
    artifact_id: str = Field(min_length=1)
    purpose: str = Field(min_length=1)
    prompt: str = Field(min_length=1)
    media_type: Literal["image/png", "image/jpeg", "image/webp"]
    requested_candidates: int = Field(ge=2, le=4)
    input_evidence_ids: tuple[str, ...] = Field(min_length=1)
    context_binding_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    version: int = Field(ge=1)
    intent_sha256: str = ""


class GeneratedMediaAsset(_HashedRecord):
    _hash_field = "provenance_sha256"

    asset_id: str = Field(min_length=1)
    intent_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    version: int = Field(ge=1)
    media_type: Literal["image/png", "image/jpeg", "image/webp"]
    content_base64: str = Field(min_length=1)
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    input_evidence_ids: tuple[str, ...] = Field(min_length=1)
    artifact_role: Literal["explanation_only"] = "explanation_only"
    establishes_facts: Literal[False] = False
    can_be_evidence: Literal[False] = False
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    model_route_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    created_at: AwareDatetime
    provenance_sha256: str = ""

    @model_validator(mode="after")
    def verify_asset_content(self) -> Self:
        content = _content_bytes(self.content_base64, "base64")
        if hashlib.sha256(content).hexdigest() != self.content_sha256:
            raise ValueError("generated media content hash does not match bytes")
        return self

    @classmethod
    def from_bytes(
        cls,
        *,
        asset_id: str,
        intent_sha256: str,
        version: int,
        content: bytes,
        media_type: Literal["image/png", "image/jpeg", "image/webp"],
        input_evidence_ids: tuple[str, ...],
        provider: str,
        model: str,
        model_route_sha256: str,
        created_at: str,
    ) -> GeneratedMediaAsset:
        return cls(
            asset_id=asset_id,
            intent_sha256=intent_sha256,
            version=version,
            media_type=media_type,
            content_base64=base64.b64encode(content).decode("ascii"),
            content_sha256=hashlib.sha256(content).hexdigest(),
            input_evidence_ids=input_evidence_ids,
            provider=provider,
            model=model,
            model_route_sha256=model_route_sha256,
            created_at=created_at,
        )


class MediaGenerationRequest(_HashedRecord):
    _hash_field = "request_sha256"

    intent: GeneratedMediaIntent
    context: ReviewContextBinding
    remaining_model_calls: int = Field(ge=0)
    remaining_cost_usd: float = Field(ge=0.0)
    remaining_wall_time_seconds: float = Field(ge=0.0)
    request_sha256: str = ""


class MediaGenerationResult(_HashedRecord):
    _hash_field = "result_sha256"

    status: Literal["completed", "unavailable", "failed"]
    intent_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    assets: tuple[GeneratedMediaAsset, ...] = ()
    model_route: ModelRoute | None = None
    cost_usd: float = Field(ge=0.0)
    unavailable_reason: str | None = None
    result_sha256: str = ""

    @model_validator(mode="after")
    def validate_generation_result(self) -> Self:
        if self.status == "completed":
            if self.model_route is None:
                raise ValueError("completed media generation requires a model route")
            if not 2 <= len(self.assets) <= 4:
                raise ValueError("completed media generation requires two to four assets")
        elif not self.unavailable_reason:
            raise ValueError("unavailable generation requires a truthful reason")
        return self


class GeneratedMediaSelection(_HashedRecord):
    _hash_field = "selection_sha256"

    intent_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    selected_asset_id: str = Field(min_length=1)
    rejected_asset_ids: tuple[str, ...]
    review_sha256s: tuple[str, ...] = Field(min_length=1)
    selection_sha256: str = ""


class QueuedMediaRequest(_HashedRecord):
    _hash_field = "queue_sha256"

    generation_request: MediaGenerationRequest
    capability_receipt: CapabilityReceipt
    queue_sha256: str = ""


class GeneratedMediaReceipt(_HashedRecord):
    _hash_field = "receipt_sha256"

    intent_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    status: Literal[
        "selected",
        "queued_capability_unavailable",
        "failed_quality_gate",
        "blocked_budget",
    ]
    assets: tuple[GeneratedMediaAsset, ...]
    reviews: tuple[CriticReview, ...]
    selection: GeneratedMediaSelection | None
    queued_request: QueuedMediaRequest | None
    model_calls: int = Field(ge=0)
    cost_usd: float = Field(ge=0.0)
    blockers: tuple[str, ...]
    receipt_sha256: str = ""
