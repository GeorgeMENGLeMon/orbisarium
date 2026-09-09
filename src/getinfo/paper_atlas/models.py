from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator, Mapping, Sequence
from datetime import date, datetime
from enum import Enum
from typing import Any, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    computed_field,
    field_serializer,
    field_validator,
    model_validator,
)

from getinfo.paper_atlas.integrity import EvidenceReceipt


PAPER_ATLAS_CURRENT_SCHEMA_VERSION = 2


PaperRelation = Literal[
    "cites",
    "extends",
    "author_stated_follow_up",
    "contradicts",
    "replicates",
    "compares_to",
    "uses_method",
    "uses_dataset",
    "uses_benchmark",
    "implements",
    "shared_author",
    "same_lab",
    "dataset_overlap",
    "benchmark_overlap",
    "method_component_overlap",
    "benchmark_disagreement",
    "negative_result",
    "bibliographic_coupling",
    "co_citation",
    "semantic_neighbor",
    "method_dependency",
    "possible_method_transfer",
]
PaperClaimType = Literal["fact", "computed_relation", "hypothesis"]
PaperNodeType = Literal[
    "paper",
    "problem",
    "method",
    "dataset",
    "benchmark",
    "code",
    "author",
    "lab",
    "organization",
    "venue",
    "opportunity",
]
PaperClusterType = Literal[
    "taxonomy",
    "lineage",
    "problem_family",
    "method_family",
    "temporal",
    "computed",
]
PaperPrivacyScope = Literal["public", "internal", "private", "restricted"]
PaperOpportunitySourceKind = Literal[
    "benchmark_saturation",
    "contradiction",
    "cross_field_method_transfer",
    "dataset_gap",
    "failed_replication",
    "missing_ablation",
    "uncombined_method_components",
    "untested_scale_regime",
]

PAPER_RELATION_ENDPOINT_TYPES: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "cites": (frozenset({"paper"}), frozenset({"paper"})),
    "extends": (frozenset({"paper"}), frozenset({"paper"})),
    "author_stated_follow_up": (frozenset({"paper"}), frozenset({"paper"})),
    "contradicts": (frozenset({"paper"}), frozenset({"paper"})),
    "replicates": (frozenset({"paper"}), frozenset({"paper"})),
    "compares_to": (frozenset({"paper"}), frozenset({"paper"})),
    "uses_method": (frozenset({"paper"}), frozenset({"method"})),
    "uses_dataset": (frozenset({"paper"}), frozenset({"dataset"})),
    "uses_benchmark": (frozenset({"paper"}), frozenset({"benchmark"})),
    "implements": (frozenset({"paper"}), frozenset({"code"})),
    "shared_author": (frozenset({"paper"}), frozenset({"paper"})),
    "same_lab": (frozenset({"paper"}), frozenset({"paper"})),
    "dataset_overlap": (frozenset({"paper"}), frozenset({"paper"})),
    "benchmark_overlap": (frozenset({"paper"}), frozenset({"paper"})),
    "method_component_overlap": (frozenset({"paper"}), frozenset({"paper"})),
    "benchmark_disagreement": (frozenset({"paper"}), frozenset({"paper"})),
    "negative_result": (frozenset({"paper"}), frozenset({"paper"})),
    "bibliographic_coupling": (frozenset({"paper"}), frozenset({"paper"})),
    "co_citation": (frozenset({"paper"}), frozenset({"paper"})),
    "semantic_neighbor": (frozenset({"paper"}), frozenset({"paper"})),
    "method_dependency": (frozenset({"paper"}), frozenset({"paper"})),
    "possible_method_transfer": (
        frozenset({"paper", "method"}),
        frozenset({"paper", "method", "opportunity"}),
    ),
}


class _ImmutableJsonMapping(
    tuple[Any, ...],
    Mapping[str, Any],
):
    """JSON mapping with immutable pair storage and an immutable hash index."""

    __slots__ = ()

    def __new__(
        cls,
        items: Mapping[str, Any],
    ) -> "_ImmutableJsonMapping":
        pairs = tuple(items.items())
        capacity = 2
        while capacity < len(pairs) * 2:
            capacity *= 2
        slots = [-1] * capacity
        mask = capacity - 1
        for pair_index, (key, _value) in enumerate(pairs):
            slot = hash(key) & mask
            while slots[slot] != -1:
                slot = (slot + 1) & mask
            slots[slot] = pair_index
        return tuple.__new__(cls, (pairs, tuple(slots)))

    def iter_pairs(self) -> Iterator[tuple[str, Any]]:
        return iter(tuple.__getitem__(self, 0))

    def __getitem__(self, key: str) -> Any:
        pairs = tuple.__getitem__(self, 0)
        slots = tuple.__getitem__(self, 1)
        mask = len(slots) - 1
        slot = hash(key) & mask
        while True:
            pair_index = slots[slot]
            if pair_index == -1:
                break
            item_key, value = pairs[pair_index]
            if item_key == key:
                return value
            slot = (slot + 1) & mask
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        return (key for key, _value in self.iter_pairs())

    def __len__(self) -> int:
        return len(tuple.__getitem__(self, 0))

    def __repr__(self) -> str:
        return repr({key: value for key, value in self.iter_pairs()})

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Mapping):
            return False
        return dict(self.items()) == dict(other.items())

    def __ne__(self, other: object) -> bool:
        return not self == other


class _ImmutableJsonSequence(tuple[Any, ...]):
    """JSON sequence stored entirely in an immutable tuple payload."""

    __slots__ = ()

    def __new__(
        cls,
        items: Sequence[Any],
    ) -> "_ImmutableJsonSequence":
        return tuple.__new__(cls, tuple(items))

    def __repr__(self) -> str:
        return repr(list(tuple.__iter__(self)))

    def __eq__(self, other: object) -> bool:
        if isinstance(other, (str, bytes)) or not isinstance(other, Sequence):
            return False
        return tuple(self) == tuple(other)

    def __ne__(self, other: object) -> bool:
        return not self == other

    def append(self, _value: Any) -> None:
        raise TypeError("Paper Atlas payload lists are immutable")


def _freeze_json(value: Any) -> Any:
    if isinstance(value, Mapping):
        return _ImmutableJsonMapping(
            {str(key): _freeze_json(item) for key, item in value.items()}
        )
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return _ImmutableJsonSequence(
            tuple(_freeze_json(item) for item in value)
        )
    return value


def _thaw_json(value: Any) -> Any:
    if isinstance(value, _ImmutableJsonMapping):
        return {
            str(key): _thaw_json(item)
            for key, item in value.iter_pairs()
        }
    if isinstance(value, Mapping):
        return {
            str(key): _thaw_json(item)
            for key, item in value.items()
        }
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return [_thaw_json(item) for item in value]
    return value


def _freeze_json_mapping(
    value: Mapping[str, JsonValue],
) -> Mapping[str, JsonValue]:
    return _freeze_json(value)


def _freeze_json_records(
    value: tuple[Mapping[str, JsonValue], ...],
) -> tuple[Mapping[str, JsonValue], ...]:
    return tuple(_freeze_json(item) for item in value)


def _has_bound_evidence(evidence_ids: tuple[str, ...]) -> bool:
    return bool(evidence_ids) and all(item.strip() for item in evidence_ids)


def _canonical_json_value(value: object) -> object:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, datetime):
        rendered = value.isoformat()
        return rendered[:-6] + "Z" if rendered.endswith("+00:00") else rendered
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Enum):
        return _canonical_json_value(value.value)
    if isinstance(value, Mapping):
        return {
            str(key): _canonical_json_value(item)
            for key, item in value.items()
        }
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return [_canonical_json_value(item) for item in value]
    return value


def _canonical_digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            _canonical_json_value(value),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


class PaperNode(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    label: str
    node_type: PaperNodeType
    claim_type: PaperClaimType
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: tuple[str, ...]
    discovery_method: str
    entity_id: str | None = None
    document_id: str | None = None
    version: int = Field(default=1, ge=1)
    properties: Mapping[str, JsonValue] = Field(default_factory=dict)

    _freeze_properties = field_validator("properties", mode="after")(
        _freeze_json_mapping
    )

    @field_serializer("properties")
    def serialize_properties(self, value: Mapping[str, JsonValue]) -> dict[str, Any]:
        return _thaw_json(value)

    @model_validator(mode="after")
    def enforce_claim_integrity(self) -> Self:
        if self.claim_type == "fact" and not _has_bound_evidence(self.evidence_ids):
            raise ValueError("factual nodes require evidence_ids")
        if self.node_type == "opportunity" and self.claim_type != "hypothesis":
            raise ValueError("opportunity nodes must be hypotheses")
        return self


class PaperCluster(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    label: str
    cluster_type: PaperClusterType
    member_ids: tuple[str, ...] = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: tuple[str, ...]
    discovery_method: str
    version: int = Field(default=1, ge=1)
    properties: Mapping[str, JsonValue] = Field(default_factory=dict)

    _freeze_properties = field_validator("properties", mode="after")(
        _freeze_json_mapping
    )

    @field_serializer("properties")
    def serialize_properties(self, value: Mapping[str, JsonValue]) -> dict[str, Any]:
        return _thaw_json(value)


class PaperAtlasExplanatoryAsset(BaseModel):
    """Generated media is explanation-only and never part of the factual graph."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    artifact_role: Literal["explanation_only"] = "explanation_only"
    establishes_facts: Literal[False] = False
    asset_type: Literal["diagram", "image", "animation", "walkthrough"]
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    input_evidence_ids: tuple[str, ...]
    generator: str
    created_at: AwareDatetime
    properties: Mapping[str, JsonValue] = Field(default_factory=dict)

    _freeze_properties = field_validator("properties", mode="after")(
        _freeze_json_mapping
    )

    @field_serializer("properties")
    def serialize_properties(self, value: Mapping[str, JsonValue]) -> dict[str, Any]:
        return _thaw_json(value)


class PaperAtlasNoveltyDelta(BaseModel):
    """Persisted, evidence-bound novelty conclusion.

    A novelty delta is not a free-form report fragment. It is a computed claim
    whose scope, comparison target, evidence and canonical payload are fixed.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1)
    focal_paper_id: str = Field(min_length=1)
    comparison_paper_id: str = Field(min_length=1)
    component_type: str = Field(min_length=1)
    delta_type: Literal[
        "introduced",
        "modified",
        "removed",
        "combined",
        "unproven",
    ]
    basis: Literal[
        "author_stated",
        "deterministically_computed",
        "model_inferred",
    ]
    claim_type: Literal["computed_relation", "hypothesis"]
    confidence: float = Field(ge=0.0, le=1.0)
    explanation: str = Field(min_length=1)
    dossier_id: str = Field(min_length=1)
    privacy_scope: PaperPrivacyScope
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    focal_chunk_ids: tuple[str, ...] = ()
    comparison_chunk_ids: tuple[str, ...] = ()
    discovery_method: str = Field(min_length=1)
    blockers: tuple[str, ...] = ()
    authority_receipt_id: str | None = None
    authority_issuer_id: str | None = None
    authority_receipt_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    authority_signature_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    authority_authorized: bool | None = None
    authority_receipt_type: Literal[
        "source",
        "governed_transform",
        "generic_derived",
    ] | None = None
    authority_transform_id: str | None = None
    authority_kind: str | None = None
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    @field_validator(
        "evidence_ids",
        "focal_chunk_ids",
        "comparison_chunk_ids",
    )
    @classmethod
    def normalize_ids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(sorted(set(item.strip() for item in value if item.strip())))

    @model_validator(mode="after")
    def enforce_authority(self) -> Self:
        if not self.evidence_ids:
            raise ValueError("persisted novelty requires evidence_ids")
        if self.focal_paper_id == self.comparison_paper_id:
            raise ValueError("novelty comparison paper must differ from focal paper")
        authority_fields = (
            self.authority_receipt_id,
            self.authority_issuer_id,
            self.authority_receipt_sha256,
            self.authority_signature_sha256,
        )
        authority_contract = (
            self.authority_authorized,
            self.authority_receipt_type,
            self.authority_transform_id,
            self.authority_kind,
        )
        if any(authority_fields) and not all(authority_fields):
            raise ValueError("novelty authority binding is incomplete")
        if all(authority_fields):
            expected_kind = (
                "unproven_novelty_hypothesis"
                if self.delta_type == "unproven"
                else "novelty_computation"
            )
            if (
                self.authority_authorized is not True
                or self.authority_receipt_type != "governed_transform"
                or self.authority_transform_id
                != "paper-novelty-analysis.v1"
                or self.authority_kind != expected_kind
            ):
                raise ValueError(
                    "novelty authority receipt must be an authorized "
                    "governed transform"
                )
        elif any(value is not None for value in authority_contract):
            raise ValueError("novelty authority binding is incomplete")
        if self.delta_type == "unproven":
            if self.claim_type != "hypothesis":
                raise ValueError("unproven novelty must remain a hypothesis")
            if self.basis != "model_inferred" or not self.blockers:
                raise ValueError(
                    "unproven novelty requires explicit uncertainty blockers"
                )
            if not all(authority_fields):
                raise ValueError(
                    "unproven novelty requires an issuer-bound receipt"
                )
        elif self.claim_type != "computed_relation" or self.blockers:
            raise ValueError(
                "proven novelty must be an unblocked computed relation"
            )
        if self.delta_type == "introduced" and not self.focal_chunk_ids:
            raise ValueError("introduced novelty requires focal chunks")
        if self.delta_type == "removed" and not self.comparison_chunk_ids:
            raise ValueError("removed novelty requires comparison chunks")
        if self.delta_type in {"modified", "combined"} and (
            not self.focal_chunk_ids or not self.comparison_chunk_ids
        ):
            raise ValueError(
                "modified/combined novelty requires both comparison sides"
            )
        evidence_ids = set(self.evidence_ids)
        if not set(self.focal_chunk_ids).issubset(evidence_ids):
            raise ValueError("novelty focal chunks must be evidence")
        if not set(self.comparison_chunk_ids).issubset(evidence_ids):
            raise ValueError("novelty comparison chunks must be evidence")
        expected = _canonical_digest(
            self.model_dump(
                mode="json",
                exclude={"content_sha256"},
                exclude_none=True,
            )
        )
        if self.content_sha256 != expected:
            raise ValueError("novelty content_sha256 mismatch")
        return self

    @classmethod
    def create(cls, **payload: Any) -> PaperAtlasNoveltyDelta:
        canonical = dict(payload)
        canonical.pop("content_sha256", None)
        authority_receipt = canonical.pop("authority_receipt", None)
        if authority_receipt is not None:
            if not isinstance(authority_receipt, EvidenceReceipt):
                raise ValueError(
                    "novelty authority receipt must be an authorized "
                    "governed transform"
                )
            expected_kind = (
                "unproven_novelty_hypothesis"
                if canonical.get("delta_type") == "unproven"
                else "novelty_computation"
            )
            if (
                authority_receipt.authorized is not True
                or authority_receipt.receipt_type
                != "governed_transform"
                or authority_receipt.transform_id
                != "paper-novelty-analysis.v1"
                or authority_receipt.kind != expected_kind
                or authority_receipt.purpose != "novelty"
                or authority_receipt.predicate != "novelty_delta"
            ):
                raise ValueError(
                    "novelty authority receipt must be an authorized "
                    "governed transform"
                )
            receipt_fields = {
                "authority_receipt_id": authority_receipt.id,
                "authority_issuer_id": authority_receipt.issuer_id,
                "authority_receipt_sha256": (
                    authority_receipt.receipt_sha256
                ),
                "authority_signature_sha256": (
                    authority_receipt.signature_sha256
                ),
                "authority_authorized": authority_receipt.authorized,
                "authority_receipt_type": (
                    authority_receipt.receipt_type
                ),
                "authority_transform_id": authority_receipt.transform_id,
                "authority_kind": authority_receipt.kind,
            }
            if any(
                key in canonical and canonical[key] != value
                for key, value in receipt_fields.items()
            ):
                raise ValueError(
                    "novelty authority receipt binding mismatch"
                )
            canonical.update(receipt_fields)
        for key in (
            "authority_receipt_id",
            "authority_issuer_id",
            "authority_receipt_sha256",
            "authority_signature_sha256",
            "authority_authorized",
            "authority_receipt_type",
            "authority_transform_id",
            "authority_kind",
        ):
            if canonical.get(key) is None:
                canonical.pop(key, None)
        canonical.setdefault(
            "claim_type",
            (
                "hypothesis"
                if canonical.get("delta_type") == "unproven"
                else "computed_relation"
            ),
        )
        for key in (
            "evidence_ids",
            "focal_chunk_ids",
            "comparison_chunk_ids",
            "blockers",
        ):
            canonical[key] = tuple(
                sorted(
                    {
                        str(item).strip()
                        for item in canonical.get(key, ())
                        if str(item).strip()
                    }
                )
            )
        return cls(
            **canonical,
            content_sha256=_canonical_digest(canonical),
        )


class PaperAtlasOpportunityHypothesis(BaseModel):
    """Persisted accepted opportunity with an executable falsification contract."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1)
    source_kind: PaperOpportunitySourceKind
    claim_type: Literal["hypothesis"] = "hypothesis"
    status: Literal["accepted"] = "accepted"
    dossier_id: str = Field(min_length=1)
    privacy_scope: PaperPrivacyScope
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    research_problem_reframe: str = Field(min_length=1)
    falsifiable_hypothesis: str = Field(min_length=1)
    mechanistic_rationale: str = Field(min_length=1)
    minimum_experiment: Mapping[str, JsonValue]
    gap: str = Field(min_length=1)
    baseline: str = Field(min_length=1)
    candidate: str = Field(min_length=1)
    metric: str = Field(min_length=1)
    metric_id: str = Field(min_length=1)
    mechanism_id: str = Field(min_length=1)
    expected_observation: str = Field(min_length=1)
    disconfirming_observation: str = Field(min_length=1)
    data: str = Field(min_length=1)
    code: str = Field(min_length=1)
    compute_estimate: str = Field(min_length=1)
    uncertainty: float = Field(ge=0.0, le=1.0)
    expires_at: AwareDatetime
    failure_modes: tuple[str, ...] = Field(min_length=1)
    stop_rule: str = Field(min_length=1)
    discovery_method: str = Field(min_length=1)
    authority_receipt_id: str | None = None
    authority_issuer_id: str | None = None
    authority_receipt_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    authority_signature_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    content_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    _freeze_experiment = field_validator("minimum_experiment", mode="after")(
        _freeze_json_mapping
    )

    @field_validator("evidence_ids", "failure_modes")
    @classmethod
    def normalize_strings(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(sorted(set(item.strip() for item in value if item.strip())))

    @field_serializer("minimum_experiment")
    def serialize_experiment(
        self,
        value: Mapping[str, JsonValue],
    ) -> dict[str, Any]:
        return _thaw_json(value)

    @model_validator(mode="after")
    def enforce_authority(self) -> Self:
        if not self.evidence_ids:
            raise ValueError("persisted opportunity requires evidence_ids")
        if not self.failure_modes:
            raise ValueError("persisted opportunity requires failure_modes")
        authority_fields = (
            self.authority_receipt_id,
            self.authority_issuer_id,
            self.authority_receipt_sha256,
            self.authority_signature_sha256,
        )
        if any(authority_fields) and not all(authority_fields):
            raise ValueError("opportunity authority binding is incomplete")
        experiment = _thaw_json(self.minimum_experiment)
        steps = experiment.get("steps")
        controls = experiment.get("controls")
        seeds = experiment.get("seeds")
        protocol = str(experiment.get("evaluation_protocol") or "").strip()
        threshold = str(experiment.get("decision_threshold") or "").strip()
        if (
            not isinstance(steps, Sequence)
            or isinstance(steps, (str, bytes))
            or len([item for item in steps if str(item).strip()]) < 3
            or not isinstance(controls, Sequence)
            or isinstance(controls, (str, bytes))
            or not [item for item in controls if str(item).strip()]
            or not isinstance(seeds, Sequence)
            or isinstance(seeds, (str, bytes))
            or len({str(item).strip() for item in seeds if str(item).strip()}) < 3
            or not protocol
            or not threshold
        ):
            raise ValueError(
                "persisted opportunity requires a reproducible minimum experiment"
            )
        if not re.search(r"\d", f"{self.falsifiable_hypothesis} {threshold}"):
            raise ValueError("persisted opportunity requires a quantitative threshold")
        if self.baseline.casefold() == self.candidate.casefold():
            raise ValueError("opportunity baseline and candidate must differ")
        if (
            self.expected_observation.casefold()
            == self.disconfirming_observation.casefold()
        ):
            raise ValueError("opportunity outcomes must be discriminative")
        if self.metric.casefold() in {
            "better",
            "improvement",
            "performance",
            "quality",
            "score",
        } or len(self.metric.split()) < 2:
            raise ValueError("persisted opportunity metric must be operational")
        expected = _canonical_digest(
            self.model_dump(
                mode="json",
                exclude={"content_sha256"},
                exclude_none=True,
            )
        )
        if self.content_sha256 != expected:
            raise ValueError("opportunity content_sha256 mismatch")
        return self

    @classmethod
    def create(cls, **payload: Any) -> PaperAtlasOpportunityHypothesis:
        canonical = dict(payload)
        canonical.pop("content_sha256", None)
        for key in (
            "authority_receipt_id",
            "authority_issuer_id",
            "authority_receipt_sha256",
            "authority_signature_sha256",
        ):
            if canonical.get(key) is None:
                canonical.pop(key, None)
        canonical.setdefault("claim_type", "hypothesis")
        canonical.setdefault("status", "accepted")
        for key in ("evidence_ids", "failure_modes"):
            canonical[key] = tuple(
                sorted(
                    {
                        str(item).strip()
                        for item in canonical.get(key, ())
                        if str(item).strip()
                    }
                )
            )
        canonical["minimum_experiment"] = _thaw_json(
            canonical.get("minimum_experiment", {})
        )
        return cls(
            **canonical,
            content_sha256=_canonical_digest(canonical),
        )


class PaperAtlasArtifact(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    schema_version: int = Field(ge=1)
    dossier_id: str
    focal_paper_id: str
    privacy_scope: str
    nodes: tuple[PaperNode, ...]
    edges: tuple[PaperEdge, ...]
    clusters: tuple[PaperCluster, ...]
    taxonomy: Mapping[str, JsonValue]
    layouts: Mapping[str, JsonValue]
    novelty_deltas: tuple[PaperAtlasNoveltyDelta, ...]
    unresolved_gaps: tuple[Mapping[str, JsonValue], ...]
    opportunity_hypotheses: tuple[PaperAtlasOpportunityHypothesis, ...]
    experiment_paths: tuple[Mapping[str, JsonValue], ...]
    explanatory_assets: tuple[PaperAtlasExplanatoryAsset, ...] = ()
    evidence_coverage: float = Field(ge=0.0, le=1.0)
    build_receipts: tuple[Mapping[str, JsonValue], ...]
    review_receipts: tuple[Mapping[str, JsonValue], ...]
    created_at: AwareDatetime

    _freeze_mappings = field_validator("taxonomy", "layouts", mode="after")(
        _freeze_json_mapping
    )
    _freeze_records = field_validator(
        "unresolved_gaps",
        "experiment_paths",
        "build_receipts",
        "review_receipts",
        mode="after",
    )(_freeze_json_records)

    @field_serializer("taxonomy", "layouts")
    def serialize_mapping(
        self,
        value: Mapping[str, JsonValue],
    ) -> dict[str, Any]:
        return _thaw_json(value)

    @field_serializer(
        "unresolved_gaps",
        "experiment_paths",
        "build_receipts",
        "review_receipts",
    )
    def serialize_records(
        self,
        value: tuple[Mapping[str, JsonValue], ...],
    ) -> list[dict[str, Any]]:
        return [_thaw_json(item) for item in value]


class PaperEdge(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    source_id: str
    target_id: str
    relation: PaperRelation
    claim_type: PaperClaimType
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: tuple[str, ...]
    discovery_method: str
    version: int = Field(default=1, ge=1)
    relation_receipt_id: str | None = None
    relation_receipt_issuer_id: str | None = None
    relation_receipt_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    relation_receipt_signature_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    relation_score: float | None = Field(default=None, ge=0.0, le=1.0)
    relation_algorithm_version: str | None = None
    relation_inputs: Mapping[str, JsonValue] | None = None
    relation_inputs_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )

    @field_validator("relation_inputs", mode="after")
    @classmethod
    def freeze_relation_inputs(
        cls,
        value: Mapping[str, JsonValue] | None,
    ) -> Mapping[str, JsonValue] | None:
        return None if value is None else _freeze_json_mapping(value)

    @field_serializer("relation_inputs")
    def serialize_relation_inputs(
        self,
        value: Mapping[str, JsonValue] | None,
    ) -> dict[str, Any] | None:
        return None if value is None else _thaw_json(value)

    @model_validator(mode="after")
    def require_evidence_for_fact(self) -> Self:
        if self.claim_type == "fact" and not _has_bound_evidence(self.evidence_ids):
            raise ValueError("factual edges require evidence_ids")
        if self.claim_type == "computed_relation":
            required = (
                self.relation_receipt_id,
                self.relation_receipt_issuer_id,
                self.relation_receipt_sha256,
                self.relation_receipt_signature_sha256,
                self.relation_algorithm_version,
                self.relation_inputs_sha256,
            )
            if (
                not all(required)
                or self.relation_score is None
                or self.relation_inputs is None
                or not _has_bound_evidence(self.evidence_ids)
            ):
                raise ValueError(
                    "computed relation requires an issuer-bound relation receipt"
                )
            if _canonical_digest(self.relation_inputs) != self.relation_inputs_sha256:
                raise ValueError("computed relation receipt inputs hash mismatch")
        return self

    @computed_field
    @property
    def visual_style(self) -> Literal["solid", "dashed", "dotted"]:
        return {
            "fact": "solid",
            "computed_relation": "dashed",
            "hypothesis": "dotted",
        }[self.claim_type]
