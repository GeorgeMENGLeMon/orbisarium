from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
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


PaperRelation = Literal[
    "cites",
    "extends",
    "contradicts",
    "replicates",
    "compares_to",
    "uses_method",
    "uses_dataset",
    "uses_benchmark",
    "implements",
    "shared_author",
    "same_lab",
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
    novelty_deltas: tuple[Mapping[str, JsonValue], ...]
    unresolved_gaps: tuple[Mapping[str, JsonValue], ...]
    opportunity_hypotheses: tuple[Mapping[str, JsonValue], ...]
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
        "novelty_deltas",
        "unresolved_gaps",
        "opportunity_hypotheses",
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
        "novelty_deltas",
        "unresolved_gaps",
        "opportunity_hypotheses",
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

    @model_validator(mode="after")
    def require_evidence_for_fact(self) -> Self:
        if self.claim_type == "fact" and not _has_bound_evidence(self.evidence_ids):
            raise ValueError("factual edges require evidence_ids")
        return self

    @computed_field
    @property
    def visual_style(self) -> Literal["solid", "dashed", "dotted"]:
        return {
            "fact": "solid",
            "computed_relation": "dashed",
            "hypothesis": "dotted",
        }[self.claim_type]
