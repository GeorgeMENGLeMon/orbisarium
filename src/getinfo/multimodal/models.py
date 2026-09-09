from __future__ import annotations

import base64
import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    field_serializer,
    model_validator,
)

from getinfo.multimodal.capture import (
    HTML_CAPTURE_RECIPE,
    MARKDOWN_CAPTURE_RECIPE,
    MAX_REPORT_DOCUMENT_HEIGHT,
    MAX_REPORT_SEGMENTS,
    SVG_CAPTURE_RECIPE,
    canonical_report_offsets,
    png_dimensions,
    validate_capture_viewport,
)
from getinfo.paper_atlas.svg_renderer import (
    AtlasGraphManifest,
    RenderedAtlas,
    render_svg,
)
from getinfo.paper_atlas.visual_spec import PaperAtlasVisualSpec
from getinfo.multimodal.raster import (
    MAX_RASTER_DIMENSION,
    decode_raster_dimensions,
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
    "blocked_budget",
    "failed_provider",
]
TerminalReviewStatus = Literal[
    "completed_validated",
    "completed_with_gaps",
    "failed_quality_gate",
    "blocked_capability",
    "blocked_budget",
    "failed_provider",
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


def validate_media_signature(
    content: bytes,
    media_type: str,
) -> None:
    """Reject mislabeled or structurally impossible raster media."""

    if media_type == "image/png":
        if (
            len(content) < 24
            or not content.startswith(b"\x89PNG\r\n\x1a\n")
            or content[12:16] != b"IHDR"
        ):
            raise ValueError("image/png content has an invalid PNG signature")
        return
    if media_type == "image/jpeg":
        if len(content) < 4 or not (
            content.startswith(b"\xff\xd8") and content.endswith(b"\xff\xd9")
        ):
            raise ValueError("image/jpeg content has an invalid JPEG signature")
        return
    if media_type == "image/webp":
        if (
            len(content) < 12
            or content[:4] != b"RIFF"
            or content[8:12] != b"WEBP"
        ):
            raise ValueError("image/webp content has an invalid WebP signature")
        return
    raise ValueError(f"unsupported raster media type: {media_type}")


def rubric_sha256(rubric: Sequence[str]) -> str:
    return hashlib.sha256(
        json.dumps(
            tuple(rubric),
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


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
    source_spec: PaperAtlasVisualSpec
    rendered_atlas: RenderedAtlas
    manifest_sha256: str = ""

    @field_serializer("source_spec")
    def serialize_source_spec(
        self,
        value: PaperAtlasVisualSpec,
    ) -> dict[str, Any]:
        return value.model_dump(mode="json", exclude={"node_ids"})

    @property
    def graph_contract_sha256(self) -> str:
        return canonical_sha256(
            {
                "atlas_id": self.source_spec.atlas_id,
                "view": self.source_spec.view,
                "focus_id": self.source_spec.focus_id,
                "node_ids": self.renderer_manifest.node_ids,
                "edge_ids": self.renderer_manifest.edge_ids,
                "evidence_ids": self.renderer_manifest.evidence_ids,
            }
        )

    @property
    def renderer_manifest(self) -> AtlasGraphManifest:
        return self.rendered_atlas.manifest

    @model_validator(mode="after")
    def verify_renderer_output(self) -> Self:
        try:
            rendered = RenderedAtlas.model_validate(
                self.rendered_atlas.model_dump(mode="python")
            )
            trusted = render_svg(self.source_spec)
        except Exception as exc:
            raise ValueError("graph rendered output failed strict validation") from exc
        if self.candidate_content_sha256 != rendered.content_sha256:
            raise ValueError("graph binding does not match rendered output bytes")
        if (
            rendered.content_sha256 != trusted.content_sha256
            or rendered.svg_bytes != trusted.svg_bytes
            or rendered.manifest != trusted.manifest
        ):
            raise ValueError(
                "graph rendered output was not emitted by the trusted renderer"
            )
        return self

    @classmethod
    def from_trusted_renderer(
        cls,
        *,
        source_spec: PaperAtlasVisualSpec,
        rendered_atlas: RenderedAtlas,
    ) -> GraphManifestBinding:
        if not isinstance(source_spec, PaperAtlasVisualSpec):
            raise TypeError("source_spec must be a PaperAtlasVisualSpec")
        if not isinstance(rendered_atlas, RenderedAtlas):
            raise TypeError("rendered_atlas must be a complete RenderedAtlas")
        return cls(
            candidate_content_sha256=rendered_atlas.content_sha256,
            source_spec=source_spec,
            rendered_atlas=rendered_atlas,
        )


class ScreenshotSegment(_HashedRecord):
    _hash_field = "segment_sha256"

    segment_index: int = Field(ge=0)
    offset_y: int = Field(ge=0)
    image_base64: str = Field(min_length=1)
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    image_width: int = Field(gt=0, le=4096)
    image_height: int = Field(gt=0, le=4096)
    document_width: int = Field(default=0, ge=0, le=4096)
    document_height: int = Field(
        default=0,
        ge=0,
        le=MAX_REPORT_DOCUMENT_HEIGHT,
    )
    segment_sha256: str = ""

    @model_validator(mode="after")
    def verify_segment_content(self) -> Self:
        content = _content_bytes(self.image_base64, "base64")
        if hashlib.sha256(content).hexdigest() != self.content_sha256:
            raise ValueError("capture segment hash does not match PNG bytes")
        validate_media_signature(content, "image/png")
        if png_dimensions(content) != (self.image_width, self.image_height):
            raise ValueError("capture segment dimensions do not match PNG bytes")
        return self.populate_or_verify_hash()


class ScreenshotRecord(_HashedRecord):
    _hash_field = "screenshot_sha256"

    screenshot_id: str = Field(min_length=1)
    media_type: Literal["image/png"] = "image/png"
    image_base64: str = Field(min_length=1)
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    candidate_media_type: str = Field(min_length=1)
    candidate_content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    graph_manifest_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    snapshot_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    evidence_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    capture_recipe: str = Field(min_length=1)
    capture_tool: str = Field(min_length=1)
    capture_tool_version: str = Field(min_length=1)
    viewport_width: int = Field(gt=0, le=4096)
    viewport_height: int = Field(gt=0, le=4096)
    image_width: int = Field(gt=0, le=4096)
    image_height: int = Field(gt=0, le=4096)
    document_width: int = Field(gt=0, le=4096)
    document_height: int = Field(gt=0, le=MAX_REPORT_DOCUMENT_HEIGHT)
    segment_count: int = Field(ge=1, le=MAX_REPORT_SEGMENTS)
    segment_limit: int = Field(ge=1, le=MAX_REPORT_SEGMENTS)
    segments: tuple[ScreenshotSegment, ...] = Field(min_length=1)
    capture_binding_sha256: str = Field(
        default="",
        pattern=r"^$|^[a-f0-9]{64}$",
    )
    screenshot_sha256: str = ""

    @model_validator(mode="after")
    def verify_image_content(self) -> Self:
        content = _content_bytes(self.image_base64, "base64")
        if hashlib.sha256(content).hexdigest() != self.content_sha256:
            raise ValueError("screenshot content_sha256 does not match image bytes")
        validate_media_signature(content, self.media_type)
        validate_capture_viewport(
            candidate_media_type=self.candidate_media_type,
            width=self.viewport_width,
            height=self.viewport_height,
        )
        if png_dimensions(content) != (self.image_width, self.image_height):
            raise ValueError("screenshot dimensions do not match PNG bytes")
        if (self.image_width, self.image_height) != (
            self.viewport_width,
            self.viewport_height,
        ):
            raise ValueError("screenshot dimensions do not match capture viewport")
        if self.document_width > self.viewport_width:
            raise ValueError("capture document width exceeds the canonical viewport")
        if self.segment_count != len(self.segments):
            raise ValueError("capture segment count does not match segment ledger")
        if self.segment_count > self.segment_limit:
            raise ValueError("capture exceeds its explicit segment policy")
        if tuple(item.segment_index for item in self.segments) != tuple(
            range(self.segment_count)
        ):
            raise ValueError("capture segment order is not canonical")
        expected_offsets = canonical_report_offsets(
            self.document_height,
            self.viewport_height,
        )
        if tuple(item.offset_y for item in self.segments) != expected_offsets:
            raise ValueError("capture segment offsets are not canonical")
        if any(
            (item.image_width, item.image_height)
            != (self.viewport_width, self.viewport_height)
            for item in self.segments
        ):
            raise ValueError("capture segment dimensions differ from viewport")
        if any(
            (item.document_width, item.document_height)
            != (self.document_width, self.document_height)
            for item in self.segments
        ):
            raise ValueError(
                "capture segment post-layout metrics differ from document"
            )
        first_segment = self.segments[0]
        if (
            first_segment.image_base64 != self.image_base64
            or first_segment.content_sha256 != self.content_sha256
            or first_segment.image_width != self.image_width
            or first_segment.image_height != self.image_height
        ):
            raise ValueError("primary screenshot differs from first capture segment")
        if self.candidate_media_type in {"text/markdown", "text/html"}:
            expected_recipe = (
                MARKDOWN_CAPTURE_RECIPE
                if self.candidate_media_type == "text/markdown"
                else HTML_CAPTURE_RECIPE
            )
            if self.capture_recipe != expected_recipe:
                raise ValueError("report capture recipe is not canonical")
            expected_count = max(
                1,
                math.ceil(self.document_height / self.viewport_height),
            )
            if self.segment_count != expected_count:
                raise ValueError("report capture does not cover the complete document")
            if self.segment_limit != MAX_REPORT_SEGMENTS:
                raise ValueError("report capture segment policy is not canonical")
        elif self.candidate_media_type == "image/svg+xml":
            if self.capture_recipe != SVG_CAPTURE_RECIPE:
                raise ValueError("graph capture recipe is not canonical")
            if (
                self.segment_count != 1
                or self.document_height != self.viewport_height
                or self.segment_limit != 1
            ):
                raise ValueError("graph capture must contain exactly one segment")
        expected_capture = canonical_sha256(
            {
                "content_sha256": self.content_sha256,
                "candidate_media_type": self.candidate_media_type,
                "candidate_content_sha256": self.candidate_content_sha256,
                "graph_manifest_sha256": self.graph_manifest_sha256,
                "snapshot_sha256": self.snapshot_sha256,
                "evidence_sha256": self.evidence_sha256,
                "capture_recipe": self.capture_recipe,
                "capture_tool": self.capture_tool,
                "capture_tool_version": self.capture_tool_version,
                "viewport_width": self.viewport_width,
                "viewport_height": self.viewport_height,
                "image_width": self.image_width,
                "image_height": self.image_height,
                "document_width": self.document_width,
                "document_height": self.document_height,
                "segment_count": self.segment_count,
                "segment_limit": self.segment_limit,
                "segment_sha256s": tuple(
                    item.segment_sha256 for item in self.segments
                ),
            }
        )
        if (
            self.capture_binding_sha256
            and self.capture_binding_sha256 != expected_capture
        ):
            raise ValueError("screenshot capture binding is stale")
        if not self.capture_binding_sha256:
            object.__setattr__(
                self,
                "capture_binding_sha256",
                expected_capture,
            )
            object.__setattr__(self, "screenshot_sha256", "")
        return self.populate_or_verify_hash()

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
        if self.graph_manifest is not None:
            if (
                self.graph_manifest.candidate_content_sha256
                != self.content_sha256
                or self.graph_manifest.rendered_atlas.svg_bytes != content
            ):
                raise ValueError(
                    "graph candidate bytes differ from trusted renderer output"
                )
        if self.artifact_type == "generated_image" and self.content_encoding != "base64":
            raise ValueError("generated image candidates require base64 content")
        if self.screenshot is not None:
            if (
                self.screenshot.candidate_content_sha256
                != self.content_sha256
            ):
                raise ValueError("screenshot captures another candidate")
            expected_manifest = (
                self.graph_manifest.manifest_sha256
                if self.graph_manifest is not None
                else None
            )
            if self.screenshot.graph_manifest_sha256 != expected_manifest:
                raise ValueError("screenshot captures another graph manifest")
            from getinfo.multimodal.capture import (
                assert_trusted_screenshot_derivation,
            )

            assert_trusted_screenshot_derivation(self)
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
    generated_media_intent: GeneratedMediaIntent | None = None
    generated_media_asset: GeneratedMediaAsset | None = None
    request_sha256: str = ""

    @property
    def rubric_sha256(self) -> str:
        return rubric_sha256(self.rubric)

    @model_validator(mode="after")
    def validate_generated_media_context(self) -> Self:
        if self.candidate.artifact_id != self.context.artifact_id:
            raise ValueError("critic candidate belongs to another artifact")
        if (
            self.candidate.context_binding_sha256
            != self.context.binding_sha256
        ):
            raise ValueError("critic candidate and context binding differ")
        if not set(self.candidate.evidence_ids).issubset(
            self.context.evidence_ids
        ):
            raise ValueError("critic candidate cites evidence outside context")
        has_intent = self.generated_media_intent is not None
        has_asset = self.generated_media_asset is not None
        if has_intent != has_asset:
            raise ValueError(
                "generated media review requires both intent and asset provenance"
            )
        if self.candidate.artifact_type == "generated_image" and not has_intent:
            raise ValueError(
                "generated image critic requires complete intent and provenance"
            )
        if self.candidate.artifact_type != "generated_image" and has_intent:
            raise ValueError(
                "only generated image critics may carry generated media context"
            )
        if has_intent and has_asset:
            assert self.generated_media_intent is not None
            assert self.generated_media_asset is not None
            if (
                self.generated_media_asset.intent_sha256
                != self.generated_media_intent.intent_sha256
                or self.generated_media_asset.asset_id
                != self.candidate.candidate_id
                or self.generated_media_asset.content_sha256
                != self.candidate.content_sha256
            ):
                raise ValueError(
                    "generated media critic context does not match candidate"
                )
            if (
                self.generated_media_intent.context_binding_sha256
                != self.context.binding_sha256
                or self.generated_media_asset.input_evidence_ids
                != self.generated_media_intent.input_evidence_ids
                or self.candidate.evidence_ids
                != self.generated_media_intent.input_evidence_ids
            ):
                raise ValueError(
                    "generated media critic uses another context or evidence set"
                )
        return self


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

    @model_validator(mode="after")
    def validate_finding_targets(self) -> Self:
        from getinfo.multimodal.validation import validate_finding_target

        if self.candidate.artifact_id != self.context.artifact_id:
            raise ValueError("revision request candidate belongs to another artifact")
        if self.candidate.context_binding_sha256 != self.context.binding_sha256:
            raise ValueError("revision request candidate changed review context")
        finding_hashes = tuple(item.finding_sha256 for item in self.findings)
        finding_ids = tuple(item.finding_id for item in self.findings)
        if (
            len(set(finding_hashes)) != len(finding_hashes)
            or len(set(finding_ids)) != len(finding_ids)
        ):
            raise ValueError("revision request findings must be unique")
        for finding in self.findings:
            validate_finding_target(
                finding,
                candidate=self.candidate,
                context=self.context,
            )
        return self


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


class ModelCallEstimateRecord(_HashedRecord):
    _hash_field = "estimate_sha256"

    sequence: int = Field(ge=0)
    operation: Literal[
        "semantic_critic",
        "visual_critic",
        "artifact_revision",
        "image_generation",
    ]
    request_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    estimated_cost_usd: float = Field(ge=0.0)
    model_calls_before: int = Field(ge=0)
    cost_before_usd: float = Field(ge=0.0)
    elapsed_after_seconds: float = Field(ge=0.0)
    estimate_sha256: str = ""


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
        if not self.require_semantic_review or not self.require_visual_review:
            raise ValueError(
                "semantic and visual critics are mandatory for publishable output"
            )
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
        "artifact_revision",
        "provider_runtime",
        "model_budget",
        "wall_time_budget",
    ]
    status: Literal["available", "unavailable", "queued", "exhausted", "failed"]
    reason: str = Field(min_length=1)
    request_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    selection_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    capability_receipt_sha256: str = ""

    @model_validator(mode="after")
    def validate_trigger_identity(self) -> Self:
        if self.request_sha256 is not None and self.selection_sha256 is not None:
            raise ValueError(
                "capability receipt cannot target both request and selection"
            )
        return self


class TerminalBudgetEvent(_HashedRecord):
    _hash_field = "event_sha256"

    sequence: int = Field(ge=0)
    phase: Literal["request", "selection", "finalization"]
    request_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    selection_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    elapsed_seconds: float = Field(ge=0.0)
    timeline_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    terminal_decision_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    authority_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    authority_sequence: int = Field(ge=0)
    authority_tag: str = Field(pattern=r"^[a-f0-9]{64}$")
    event_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    def authority_payload(self) -> dict[str, object]:
        return {
            "sequence": self.sequence,
            "phase": self.phase,
            "request_sha256": self.request_sha256,
            "selection_sha256": self.selection_sha256,
            "elapsed_seconds": self.elapsed_seconds,
            "timeline_sha256": self.timeline_sha256,
            "terminal_decision_sha256": self.terminal_decision_sha256,
        }

    @model_validator(mode="after")
    def validate_phase_identity(self) -> Self:
        if self.phase == "selection":
            if self.selection_sha256 is None or self.request_sha256 is not None:
                raise ValueError(
                    "selection terminal event requires one exact selection identity"
                )
        elif self.phase == "request":
            if self.request_sha256 is None or self.selection_sha256 is not None:
                raise ValueError(
                    "request terminal event requires one exact request identity"
                )
        elif self.selection_sha256 is not None:
            raise ValueError(
                "finalization terminal event cannot carry a selection identity"
            )
        return self


class ReviewDecision(_HashedRecord):
    _hash_field = "decision_sha256"

    sequence: int = Field(ge=0)
    round_index: int = Field(ge=0)
    state: ReviewState
    candidate_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    context_binding_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    rubric_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    request_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    review_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    finding_sha256s: tuple[str, ...] = ()
    blockers: tuple[str, ...] = ()
    previous_decision_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    decision_sha256: str = ""


class ModelCallRecord(_HashedRecord):
    _hash_field = "call_sha256"

    sequence: int = Field(ge=0)
    operation: Literal[
        "semantic_critic",
        "visual_critic",
        "artifact_revision",
        "image_generation",
    ]
    request_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    status: Literal["completed", "unavailable", "failed", "malformed"]
    cost_usd: float = Field(ge=0.0)
    elapsed_after_seconds: float = Field(ge=0.0)
    model_route_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    result_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    failure_reason: str | None = None
    call_sha256: str = ""

    @model_validator(mode="after")
    def validate_call_shape(self) -> Self:
        has_route = self.model_route_sha256 is not None
        has_result = self.result_sha256 is not None
        if self.status == "completed" and not (has_route and has_result):
            raise ValueError(
                "completed model call requires an exact route and typed result"
            )
        if self.status == "malformed" and (has_route or has_result):
            raise ValueError("malformed discarded exchange cannot retain route or result")
        if self.status in {"failed", "malformed", "unavailable"} and not self.failure_reason:
            raise ValueError("non-completed model call requires a truthful reason")
        return self


class ArtifactReviewReceipt(_HashedRecord):
    _hash_field = "receipt_sha256"

    review_id: str = Field(min_length=1)
    status: TerminalReviewStatus
    policy: ReviewPolicy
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
    critic_requests: tuple[CriticRequest, ...]
    critic_reviews: tuple[CriticReview, ...]
    revision_requests: tuple[RevisionRequest, ...] = ()
    revision_results: tuple[RevisionResult, ...] = ()
    model_routes: tuple[ModelRoute, ...]
    estimate_records: tuple[ModelCallEstimateRecord, ...] = ()
    call_records: tuple[ModelCallRecord, ...]
    terminal_budget_event: TerminalBudgetEvent
    decisions: tuple[ReviewDecision, ...] = Field(min_length=1)
    capability_receipts: tuple[CapabilityReceipt, ...]
    blockers: tuple[str, ...]
    receipt_sha256: str = ""

    @property
    def publishable(self) -> bool:
        try:
            self.assert_publishable()
        except (TypeError, ValueError):
            return False
        return True

    def assert_publishable(self) -> ArtifactReviewReceipt:
        from getinfo.multimodal.receipt_validation import (
            assert_artifact_receipt_publishable,
        )

        return assert_artifact_receipt_publishable(self)

    @model_validator(mode="after")
    def validate_history(self) -> Self:
        from getinfo.multimodal.receipt_validation import (
            validate_artifact_review_receipt,
        )

        validate_artifact_review_receipt(self)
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
    image_width: int = Field(gt=0, le=MAX_RASTER_DIMENSION)
    image_height: int = Field(gt=0, le=MAX_RASTER_DIMENSION)
    input_evidence_ids: tuple[str, ...] = Field(min_length=1)
    artifact_role: Literal["explanation_only"] = "explanation_only"
    establishes_facts: Literal[False] = False
    can_be_evidence: Literal[False] = False
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    model_route_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    created_at: AwareDatetime
    provenance_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def verify_asset_content(self) -> Self:
        content = _content_bytes(self.content_base64, "base64")
        if hashlib.sha256(content).hexdigest() != self.content_sha256:
            raise ValueError("generated media content hash does not match bytes")
        validate_media_signature(content, self.media_type)
        decoded_width, decoded_height = decode_raster_dimensions(
            content,
            self.media_type,
        )
        if (
            self.image_width != decoded_width
            or self.image_height != decoded_height
        ):
            raise ValueError(
                "generated media dimensions differ from decoded image"
            )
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
        try:
            image_width, image_height = decode_raster_dimensions(
                content,
                media_type,
            )
        except ValueError:
            # Re-enter through Pydantic so malformed provider bytes keep the
            # same typed ValidationError boundary as all other asset failures.
            image_width, image_height = 1, 1
        payload: dict[str, object] = {
            "asset_id": asset_id,
            "intent_sha256": intent_sha256,
            "version": version,
            "media_type": media_type,
            "content_base64": base64.b64encode(content).decode("ascii"),
            "content_sha256": hashlib.sha256(content).hexdigest(),
            "image_width": image_width,
            "image_height": image_height,
            "input_evidence_ids": input_evidence_ids,
            "artifact_role": "explanation_only",
            "establishes_facts": False,
            "can_be_evidence": False,
            "provider": provider,
            "model": model,
            "model_route_sha256": model_route_sha256,
            "created_at": TypeAdapter(AwareDatetime).validate_python(created_at),
        }
        unhashed = cls.model_construct(
            **payload,
            provenance_sha256="",
        )
        return cls(
            **payload,
            provenance_sha256=unhashed.expected_record_sha256(),
        )


class MediaGenerationRequest(_HashedRecord):
    _hash_field = "request_sha256"

    intent: GeneratedMediaIntent
    context: ReviewContextBinding
    remaining_model_calls: int = Field(ge=0)
    remaining_cost_usd: float = Field(ge=0.0)
    remaining_wall_time_seconds: float = Field(ge=0.0)
    request_sha256: str = ""

    @model_validator(mode="after")
    def validate_context_binding(self) -> Self:
        if self.intent.artifact_id != self.context.artifact_id:
            raise ValueError("generation intent belongs to another artifact")
        if (
            self.intent.context_binding_sha256
            != self.context.binding_sha256
        ):
            raise ValueError("generation intent and context binding differ")
        if not set(self.intent.input_evidence_ids).issubset(
            self.context.evidence_ids
        ):
            raise ValueError("generation intent cites evidence outside context")
        return self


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
        else:
            if self.assets:
                raise ValueError(
                    "non-completed media generation result cannot contain assets"
                )
            if not self.unavailable_reason:
                raise ValueError(
                    "non-completed generation requires a truthful reason"
                )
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
    review_request: CriticRequest | None = None
    capability_receipt: CapabilityReceipt
    queue_sha256: str = ""

    @model_validator(mode="after")
    def validate_pending_request(self) -> Self:
        expected_request_sha256 = (
            self.review_request.request_sha256
            if self.review_request is not None
            else self.generation_request.request_sha256
        )
        if self.capability_receipt.request_sha256 != expected_request_sha256:
            raise ValueError(
                "queued capability does not target its exact pending request"
            )
        if self.capability_receipt.selection_sha256 is not None:
            raise ValueError(
                "queued capability cannot target a generated selection"
            )
        if self.review_request is not None and (
            self.review_request.generated_media_intent
            != self.generation_request.intent
            or self.review_request.context
            != self.generation_request.context
        ):
            raise ValueError(
                "queued visual review changed generation intent or context"
            )
        return self


class GeneratedMediaReceipt(_HashedRecord):
    _hash_field = "receipt_sha256"

    intent: GeneratedMediaIntent
    intent_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    context_binding_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    policy: ReviewPolicy
    status: Literal[
        "selected",
        "queued_capability_unavailable",
        "failed_quality_gate",
        "blocked_budget",
        "failed_provider",
    ]
    generation_request: MediaGenerationRequest
    generation_result: MediaGenerationResult | None
    assets: tuple[GeneratedMediaAsset, ...]
    review_requests: tuple[CriticRequest, ...]
    reviews: tuple[CriticReview, ...]
    selection: GeneratedMediaSelection | None
    queued_request: QueuedMediaRequest | None
    capability_receipts: tuple[CapabilityReceipt, ...]
    estimate_records: tuple[ModelCallEstimateRecord, ...] = ()
    call_records: tuple[ModelCallRecord, ...]
    terminal_budget_event: TerminalBudgetEvent
    model_calls: int = Field(ge=0)
    cost_usd: float = Field(ge=0.0)
    wall_time_seconds: float = Field(ge=0.0)
    blockers: tuple[str, ...]
    receipt_sha256: str = ""

    @property
    def publishable(self) -> bool:
        try:
            self.assert_publishable()
        except (TypeError, ValueError):
            return False
        return True

    def assert_publishable(self) -> GeneratedMediaReceipt:
        from getinfo.multimodal.receipt_validation import (
            assert_generated_media_receipt_publishable,
        )

        return assert_generated_media_receipt_publishable(self)

    @model_validator(mode="after")
    def validate_history(self) -> Self:
        from getinfo.multimodal.receipt_validation import (
            validate_generated_media_receipt,
        )

        validate_generated_media_receipt(self)
        return self


CriticRequest.model_rebuild()
