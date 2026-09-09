from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal, Self
from urllib.parse import urlparse

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)

from getinfo.paper_atlas.contracts import (
    MANDATORY_OPERATIONS,
    REQUIRED_CRITICAL_ROLES,
    REQUIRED_DEPENDENCIES,
    CriticalChunkRole,
    DependencyType,
    PaperAtlasBuildStatus,
    PaperAtlasContextReceipt,
    PaperAtlasOperationName,
    PinnedModelRoute,
    artifact_sha256,
    digest,
)
from getinfo.paper_atlas.models import (
    PaperAtlasArtifact,
    _freeze_json_mapping,
    _thaw_json,
)


_HEX_64 = r"^[a-f0-9]{64}$"


def _source_identity(source_ref: str) -> str:
    parsed = urlparse(source_ref)
    if parsed.scheme and parsed.netloc:
        return (
            parsed.hostname or parsed.netloc
        ).casefold().removeprefix("www.")
    return source_ref.strip().casefold()


class DependencyArtifactReceipt(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    dependency_type: DependencyType
    artifact_id: str = Field(min_length=1)
    artifact_sha256: str = Field(pattern=_HEX_64)
    status: Literal[
        "completed_validated",
        "completed_with_gaps",
        "rejected",
        "blocked",
    ]
    unresolved_ids: tuple[str, ...] = ()
    rejected_ids: tuple[str, ...] = ()

    @field_validator("unresolved_ids", "rejected_ids")
    @classmethod
    def normalize_ids(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(
            sorted(set(item.strip() for item in value if item.strip()))
        )


class CriticalNegativeSearchReceipt(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    role: Literal["limitations"]
    query: str = Field(min_length=1)
    source_refs: tuple[str, ...] = Field(min_length=2)
    searched_at: str = Field(min_length=1)
    status: Literal["explicit_negative_search"] = "explicit_negative_search"
    receipt_sha256: str = Field(pattern=_HEX_64)

    @model_validator(mode="after")
    def validate_hash_and_sources(self) -> Self:
        if len({_source_identity(item) for item in self.source_refs}) < 2:
            raise ValueError(
                "negative search requires two independent source refs"
            )
        payload = self.model_dump(
            mode="json", exclude={"receipt_sha256"}
        )
        if self.receipt_sha256 != digest(payload):
            raise ValueError("critical negative-search receipt hash mismatch")
        return self

    @classmethod
    def create(
        cls,
        *,
        role: Literal["limitations"],
        query: str,
        source_refs: tuple[str, ...],
        searched_at: str,
    ) -> CriticalNegativeSearchReceipt:
        payload = {
            "role": role,
            "query": query,
            "source_refs": tuple(sorted(set(source_refs))),
            "searched_at": searched_at,
            "status": "explicit_negative_search",
        }
        return cls(**payload, receipt_sha256=digest(payload))


class PaperAtlasBuildInputs(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    seed_atlas: PaperAtlasArtifact
    dependency_receipts: tuple[DependencyArtifactReceipt, ...]
    critical_chunk_ids: Mapping[CriticalChunkRole, str]
    critical_negative_search_receipts: tuple[
        CriticalNegativeSearchReceipt, ...
    ] = ()

    _freeze_critical_chunks = field_validator(
        "critical_chunk_ids", mode="after"
    )(_freeze_json_mapping)

    @field_serializer("critical_chunk_ids")
    def serialize_critical_chunks(
        self,
        value: Mapping[CriticalChunkRole, str],
    ) -> dict[str, Any]:
        return _thaw_json(value)

    @model_validator(mode="after")
    def validate_authoritative_dependencies(self) -> Self:
        types = tuple(
            item.dependency_type for item in self.dependency_receipts
        )
        if len(set(types)) != len(types):
            raise ValueError("dependency receipt types must be unique")
        if set(types) != set(REQUIRED_DEPENDENCIES):
            raise ValueError(
                "all authoritative dependency receipts are required"
            )
        if any(
            item.status
            not in {"completed_validated", "completed_with_gaps"}
            for item in self.dependency_receipts
        ):
            raise ValueError("dependency receipt is not consumable")
        unexpected = set(self.critical_chunk_ids) - set(
            REQUIRED_CRITICAL_ROLES
        )
        if unexpected:
            raise ValueError(
                f"unsupported critical chunk roles: {unexpected}"
            )
        if any(
            not str(chunk_id).strip()
            for chunk_id in self.critical_chunk_ids.values()
        ):
            raise ValueError("critical chunk id is empty")
        return self

    @property
    def input_sha256(self) -> str:
        return digest(
            {
                "seed_atlas_sha256": artifact_sha256(self.seed_atlas),
                "dependency_receipts": self.dependency_receipts,
                "critical_chunk_ids": self.critical_chunk_ids,
                "critical_negative_search_receipts": (
                    self.critical_negative_search_receipts
                ),
            }
        )

    def dependency(
        self, kind: DependencyType
    ) -> DependencyArtifactReceipt:
        return next(
            item
            for item in self.dependency_receipts
            if item.dependency_type == kind
        )


class PaperAtlasClaim(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    claim_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    claim_type: Literal["fact", "computed_relation", "hypothesis", "question"]
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class PaperAtlasContradiction(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    contradiction_id: str = Field(min_length=1)
    statement: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=2)
    critical: bool = False


class PaperAtlasGraphUpdate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    update_id: str = Field(min_length=1)
    update_type: Literal["node", "edge"]
    claim_type: Literal["computed_relation", "hypothesis"]
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    payload: Mapping[str, Any]

    _freeze_payload = field_validator("payload", mode="after")(
        _freeze_json_mapping
    )

    @field_serializer("payload")
    def serialize_payload(
        self, value: Mapping[str, Any]
    ) -> dict[str, Any]:
        return _thaw_json(value)

    @model_validator(mode="after")
    def bind_payload_claim(self) -> Self:
        if self.payload.get("claim_type") != self.claim_type:
            raise ValueError("graph update claim type mismatches payload")
        if set(self.payload.get("evidence_ids", ())) != set(
            self.evidence_ids
        ):
            raise ValueError("graph update evidence mismatches payload")
        return self


class PaperAtlasChildWorkflowRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    request_id: str = Field(min_length=1)
    objective: str = Field(min_length=1)
    query: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    expected_evidence_kind: str = Field(min_length=1)
    critical_gap_ids: tuple[str, ...] = ()


class PaperAtlasOperationOutput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    operation_id: PaperAtlasOperationName
    status: Literal[
        "completed",
        "completed_with_gaps",
        "needs_more_context",
        "blocked_missing_evidence",
    ]
    claims: tuple[PaperAtlasClaim, ...]
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    uncertainty: tuple[str, ...]
    missing_evidence: tuple[str, ...]
    contradictions: tuple[PaperAtlasContradiction, ...]
    graph_updates: tuple[PaperAtlasGraphUpdate, ...]
    child_workflow_requests: tuple[PaperAtlasChildWorkflowRequest, ...]
    operation_payload: Mapping[str, Any]

    _freeze_operation_payload = field_validator(
        "operation_payload", mode="after"
    )(_freeze_json_mapping)

    @field_serializer("operation_payload")
    def serialize_operation_payload(
        self, value: Mapping[str, Any]
    ) -> dict[str, Any]:
        return _thaw_json(value)


class PaperAtlasModelCallReceipt(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", protected_namespaces=()
    )

    operation_key: str = Field(min_length=1)
    call_id: str = Field(min_length=1)
    model_id: str = Field(min_length=1)
    context_receipt_sha256: str = Field(pattern=_HEX_64)
    cost_usd: float = Field(ge=0.0)
    status: str = Field(min_length=1)
    permit_id: str = Field(min_length=1)


class PaperAtlasInvestigationReceipt(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    request_id: str = Field(min_length=1)
    operation_key: str = Field(min_length=1)
    status: Literal["completed", "blocked", "failed"]
    new_evidence_ids: tuple[str, ...] = ()
    capture_receipt_sha256s: tuple[str, ...] = ()
    resolved_gap_ids: tuple[str, ...] = ()
    high_confidence_relation_count: int = Field(ge=0)
    novel_claim_count: int = Field(ge=0)
    contradiction_count: int = Field(ge=0)
    experiment_changing_evidence_count: int = Field(ge=0)
    receipt_sha256: str = Field(pattern=_HEX_64)

    @model_validator(mode="after")
    def validate_receipt_hash(self) -> Self:
        if len(self.capture_receipt_sha256s) != len(
            self.new_evidence_ids
        ):
            raise ValueError(
                "every investigated evidence item requires a capture receipt"
            )
        payload = self.model_dump(
            mode="json", exclude={"receipt_sha256"}
        )
        if self.receipt_sha256 != digest(payload):
            raise ValueError("investigation receipt hash mismatch")
        return self

    @classmethod
    def create(cls, **values: Any) -> PaperAtlasInvestigationReceipt:
        payload = dict(values)
        return cls(**payload, receipt_sha256=digest(payload))


class PaperAtlasOperationReceipt(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", protected_namespaces=()
    )

    operation_key: str = Field(min_length=1)
    operation_name: PaperAtlasOperationName
    round_no: int = Field(ge=1)
    output: PaperAtlasOperationOutput
    output_sha256: str = Field(pattern=_HEX_64)
    context_receipt: PaperAtlasContextReceipt
    model_call: PaperAtlasModelCallReceipt
    investigation_receipts: tuple[PaperAtlasInvestigationReceipt, ...] = ()

    @model_validator(mode="after")
    def validate_output_hash_and_operation(self) -> Self:
        if self.output.operation_id != self.operation_name:
            raise ValueError("operation receipt name mismatches output")
        if self.output_sha256 != digest(self.output):
            raise ValueError("operation output replay hash mismatch")
        return self


class LegacyPaperAtlasBuildReceipt(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", protected_namespaces=()
    )

    build_id: str = Field(min_length=1)
    dossier_id: str = Field(min_length=1)
    focal_paper_id: str = Field(min_length=1)
    status: PaperAtlasBuildStatus
    blockers: tuple[str, ...]
    input_sha256: str = Field(pattern=_HEX_64)
    policy_sha256: str = Field(pattern=_HEX_64)
    pinned_model_route: PinnedModelRoute | None
    completed_operations: tuple[PaperAtlasOperationName, ...]
    operation_receipts: tuple[PaperAtlasOperationReceipt, ...]
    model_calls: tuple[PaperAtlasModelCallReceipt, ...]
    investigation_receipts: tuple[PaperAtlasInvestigationReceipt, ...]
    dependency_receipts: tuple[DependencyArtifactReceipt, ...]
    source_independence_count: int = Field(ge=0)
    independent_model_count: int = Field(ge=0)
    unresolved_critical_gaps: tuple[str, ...]
    zero_gain_rounds: int = Field(ge=0)
    cumulative_model_cost_usd: float = Field(ge=0.0)
    checkpoint_identity: str = Field(min_length=1)
    blackboard_sequence: int = Field(ge=0)
    artifact_id: str | None = None
    artifact_sha256: str | None = Field(
        default=None, pattern=_HEX_64
    )
    response_replay_sha256: str = Field(pattern=_HEX_64)
    receipt_sha256: str = Field(pattern=_HEX_64)

    @model_validator(mode="after")
    def validate_receipt(self) -> Self:
        payload = self.model_dump(
            mode="json", exclude={"receipt_sha256"}
        )
        if self.receipt_sha256 != digest(payload):
            raise ValueError("paper atlas build receipt hash mismatch")
        if self.status == "completed_validated" and (
            set(self.completed_operations) != set(MANDATORY_OPERATIONS)
            or self.unresolved_critical_gaps
            or self.zero_gain_rounds < 2
            or self.independent_model_count != 1
            or not self.artifact_id
            or not self.artifact_sha256
        ):
            raise ValueError("legacy validated build is incomplete")
        return self

    @classmethod
    def create(
        cls, **values: Any
    ) -> LegacyPaperAtlasBuildReceipt:
        payload = dict(values)
        return cls(**payload, receipt_sha256=digest(payload))


__all__ = [
    "CriticalNegativeSearchReceipt",
    "DependencyArtifactReceipt",
    "LegacyPaperAtlasBuildReceipt",
    "PaperAtlasBuildInputs",
    "PaperAtlasChildWorkflowRequest",
    "PaperAtlasClaim",
    "PaperAtlasContradiction",
    "PaperAtlasGraphUpdate",
    "PaperAtlasInvestigationReceipt",
    "PaperAtlasModelCallReceipt",
    "PaperAtlasOperationOutput",
    "PaperAtlasOperationReceipt",
]
