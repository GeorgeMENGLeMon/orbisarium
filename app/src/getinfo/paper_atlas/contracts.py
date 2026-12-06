from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict, is_dataclass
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

from getinfo.paper_atlas.models import (
    PaperAtlasArtifact,
    _freeze_json_mapping,
    _thaw_json,
)


PaperAtlasOperationName = Literal[
    "paper_walkthrough",
    "nearest_neighbor_search",
    "ancestry_analysis",
    "competing_route_analysis",
    "missing_evidence_search",
    "novelty_analysis",
    "skeptical_critique",
    "targeted_research",
    "opportunity_analysis",
    "experiment_compilation",
    "synthesis",
]
PaperAtlasBuildStatus = Literal[
    "completed_validated",
    "blocked_missing_evidence",
    "blocked_unresolved_identity",
    "blocked_source_independence",
    "blocked_model_unavailable",
    "blocked_budget",
    "blocked_non_converged",
    "blocked_critical_contradiction",
    "failed_quality_gate",
    "interrupted",
]
CriticalChunkRole = Literal[
    "abstract_problem",
    "method_architecture",
    "evaluation_results",
    "limitations",
]
DependencyType = Literal[
    "identity_resolution",
    "lineage",
    "relations",
    "novelty",
    "opportunities",
    "experiments",
]

MANDATORY_OPERATIONS: tuple[PaperAtlasOperationName, ...] = (
    "paper_walkthrough",
    "nearest_neighbor_search",
    "ancestry_analysis",
    "competing_route_analysis",
    "missing_evidence_search",
    "novelty_analysis",
    "skeptical_critique",
    "targeted_research",
    "opportunity_analysis",
    "experiment_compilation",
    "synthesis",
)
REQUIRED_DEPENDENCIES: tuple[DependencyType, ...] = (
    "identity_resolution",
    "lineage",
    "relations",
    "novelty",
    "opportunities",
    "experiments",
)
REQUIRED_CRITICAL_ROLES: tuple[CriticalChunkRole, ...] = (
    "abstract_problem",
    "method_architecture",
    "evaluation_results",
    "limitations",
)
_HEX_64 = r"^[a-f0-9]{64}$"


def _plain(value: object) -> object:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if is_dataclass(value):
        return _plain(asdict(value))
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted((_plain(item) for item in value), key=_canonical_json)
    return value


def _canonical_json(value: object) -> str:
    return json.dumps(
        _plain(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def digest(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def artifact_sha256(artifact: PaperAtlasArtifact) -> str:
    return digest(
        artifact.model_dump(
            mode="json",
            exclude={"edges": {"__all__": {"visual_style"}}},
        )
    )


def _source_identity(source_ref: str) -> str:
    parsed = urlparse(source_ref)
    if parsed.scheme and parsed.netloc:
        return (parsed.hostname or parsed.netloc).casefold().removeprefix("www.")
    return source_ref.strip().casefold()


class PaperAtlasPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    max_wall_seconds: float = Field(gt=0.0)
    max_model_cost_usd: float = Field(gt=0.0)
    max_cost_per_call_usd: float = Field(gt=0.0)
    max_research_rounds: int = Field(ge=2, le=20)
    max_child_workflows: int = Field(ge=0, le=100)
    min_independent_sources: int = Field(ge=2)
    context_max_chars: int = Field(gt=0)
    context_max_chunks: int = Field(gt=0)
    context_max_tokens: int | None = Field(default=None, gt=0)
    minimum_reasoning_tier: Literal["high", "xhigh"] = "high"
    preferred_providers: tuple[str, ...] = ()
    allow_configured_health: bool = False
    allow_degraded_health: bool = False
    zero_gain_rounds_required: Literal[2] = 2

    @property
    def policy_sha256(self) -> str:
        return digest(self)

    @classmethod
    def fixture(cls) -> PaperAtlasPolicy:
        return cls(
            max_wall_seconds=120.0,
            max_model_cost_usd=2.0,
            max_cost_per_call_usd=0.1,
            max_research_rounds=4,
            max_child_workflows=2,
            min_independent_sources=2,
            context_max_chars=20_000,
            context_max_chunks=20,
            context_max_tokens=8_000,
        )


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
        return tuple(sorted(set(item.strip() for item in value if item.strip())))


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
            raise ValueError("negative search requires two independent source refs")
        payload = self.model_dump(mode="json", exclude={"receipt_sha256"})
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
        types = tuple(item.dependency_type for item in self.dependency_receipts)
        if len(set(types)) != len(types):
            raise ValueError("dependency receipt types must be unique")
        if set(types) != set(REQUIRED_DEPENDENCIES):
            raise ValueError("all authoritative dependency receipts are required")
        if any(
            item.status not in {"completed_validated", "completed_with_gaps"}
            for item in self.dependency_receipts
        ):
            raise ValueError("dependency receipt is not consumable")
        roles = set(self.critical_chunk_ids)
        unexpected = roles - set(REQUIRED_CRITICAL_ROLES)
        if unexpected:
            raise ValueError(f"unsupported critical chunk roles: {unexpected}")
        for role, chunk_id in self.critical_chunk_ids.items():
            if not str(chunk_id).strip():
                raise ValueError(f"critical chunk id is empty: {role}")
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

    def dependency(self, kind: DependencyType) -> DependencyArtifactReceipt:
        return next(
            receipt
            for receipt in self.dependency_receipts
            if receipt.dependency_type == kind
        )


class PaperAtlasClaim(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    claim_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    claim_type: Literal["fact", "computed_relation", "hypothesis", "question"]
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: tuple[str, ...] = Field(min_length=1)

    @field_validator("evidence_ids")
    @classmethod
    def normalize_evidence(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(sorted(set(item.strip() for item in value if item.strip())))


class PaperAtlasContradiction(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    contradiction_id: str = Field(min_length=1)
    statement: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=2)
    critical: bool = False

    @field_validator("evidence_ids")
    @classmethod
    def normalize_evidence(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        normalized = tuple(sorted(set(item.strip() for item in value if item.strip())))
        if len(normalized) < 2:
            raise ValueError("contradiction requires at least two evidence items")
        return normalized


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
    def serialize_payload(self, value: Mapping[str, Any]) -> dict[str, Any]:
        return _thaw_json(value)

    @model_validator(mode="after")
    def bind_payload_claim(self) -> Self:
        if self.payload.get("claim_type") != self.claim_type:
            raise ValueError("graph update claim type mismatches payload")
        payload_evidence = tuple(self.payload.get("evidence_ids", ()))
        if set(payload_evidence) != set(self.evidence_ids):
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

    @field_validator(
        "evidence_ids",
        "uncertainty",
        "missing_evidence",
    )
    @classmethod
    def normalize_strings(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(sorted(set(item.strip() for item in value if item.strip())))

    @model_validator(mode="after")
    def bind_nested_evidence(self) -> Self:
        declared = set(self.evidence_ids)
        nested = {
            evidence_id
            for claim in self.claims
            for evidence_id in claim.evidence_ids
        }
        nested.update(
            evidence_id
            for item in self.contradictions
            for evidence_id in item.evidence_ids
        )
        nested.update(
            evidence_id
            for update in self.graph_updates
            for evidence_id in update.evidence_ids
        )
        nested.update(
            evidence_id
            for request in self.child_workflow_requests
            for evidence_id in request.evidence_ids
        )
        if not nested <= declared:
            raise ValueError("nested operation evidence is undeclared")
        return self


class PinnedModelRoute(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    reasoning_tier: Literal["high", "xhigh"]
    capability_sha256: str = Field(pattern=_HEX_64)
    registry_revision: str = Field(min_length=1)
    route_receipt_sha256: str = Field(pattern=_HEX_64)

    @property
    def model_id(self) -> str:
        return f"{self.provider}:{self.model}"

    @model_validator(mode="after")
    def validate_route_receipt(self) -> Self:
        payload = self.model_dump(
            mode="json", exclude={"route_receipt_sha256"}
        )
        if self.route_receipt_sha256 != digest(payload):
            raise ValueError("pinned model route receipt hash mismatch")
        return self

    @classmethod
    def create(
        cls,
        *,
        provider: str,
        model: str,
        reasoning_tier: Literal["high", "xhigh"],
        capability_sha256: str,
        registry_revision: str,
    ) -> PinnedModelRoute:
        payload = {
            "provider": provider,
            "model": model,
            "reasoning_tier": reasoning_tier,
            "capability_sha256": capability_sha256,
            "registry_revision": registry_revision,
        }
        return cls(**payload, route_receipt_sha256=digest(payload))


class PaperAtlasContextReceipt(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    operation_key: str = Field(min_length=1)
    context_id: str = Field(min_length=1)
    receipt_sha256: str = Field(pattern=_HEX_64)
    sequence_no: int = Field(ge=0)
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    chunk_ids: tuple[str, ...] = Field(min_length=1)
    source_refs: tuple[str, ...] = Field(min_length=1)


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
        if len(self.capture_receipt_sha256s) != len(self.new_evidence_ids):
            raise ValueError(
                "every investigated evidence item requires a capture receipt"
            )
        if any(
            len(item) != 64
            or any(character not in "0123456789abcdef" for character in item)
            for item in self.capture_receipt_sha256s
        ):
            raise ValueError("investigation capture receipt hash is invalid")
        payload = self.model_dump(mode="json", exclude={"receipt_sha256"})
        if self.receipt_sha256 != digest(payload):
            raise ValueError("investigation receipt hash mismatch")
        return self

    @property
    def gain_count(self) -> int:
        return (
            self.high_confidence_relation_count
            + self.novel_claim_count
            + self.contradiction_count
            + self.experiment_changing_evidence_count
            + len(self.new_evidence_ids)
        )

    @classmethod
    def create(cls, **values: Any) -> PaperAtlasInvestigationReceipt:
        payload = dict(values)
        payload["receipt_sha256"] = digest(payload)
        return cls(**payload)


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


class FrontierInterrupt(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    after_operation: PaperAtlasOperationName
    reason: str = Field(min_length=1)


class PaperAtlasBuildReceipt(BaseModel):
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
    artifact_sha256: str | None = Field(default=None, pattern=_HEX_64)
    response_replay_sha256: str = Field(pattern=_HEX_64)
    receipt_sha256: str = Field(pattern=_HEX_64)

    @model_validator(mode="after")
    def validate_receipt_hash_and_completion(self) -> Self:
        payload = self.model_dump(mode="json", exclude={"receipt_sha256"})
        if self.receipt_sha256 != digest(payload):
            raise ValueError("paper atlas build receipt hash mismatch")
        if self.status == "completed_validated":
            if set(self.completed_operations) != set(MANDATORY_OPERATIONS):
                raise ValueError("validated build is missing mandatory operations")
            if self.unresolved_critical_gaps:
                raise ValueError("validated build has unresolved critical gaps")
            if self.zero_gain_rounds < 2:
                raise ValueError("validated build has not converged")
            if self.independent_model_count != 1:
                raise ValueError("single-model build must report exactly one model")
            if not self.artifact_id or not self.artifact_sha256:
                raise ValueError("validated build requires persisted artifact")
        return self

    @classmethod
    def create(cls, **values: Any) -> PaperAtlasBuildReceipt:
        payload = dict(values)
        payload["receipt_sha256"] = digest(payload)
        return cls(**payload)


__all__ = [
    "CriticalNegativeSearchReceipt",
    "DependencyArtifactReceipt",
    "FrontierInterrupt",
    "MANDATORY_OPERATIONS",
    "PaperAtlasBuildInputs",
    "PaperAtlasBuildReceipt",
    "PaperAtlasBuildStatus",
    "PaperAtlasChildWorkflowRequest",
    "PaperAtlasClaim",
    "PaperAtlasContextReceipt",
    "PaperAtlasContradiction",
    "PaperAtlasGraphUpdate",
    "PaperAtlasInvestigationReceipt",
    "PaperAtlasModelCallReceipt",
    "PaperAtlasOperationName",
    "PaperAtlasOperationOutput",
    "PaperAtlasOperationReceipt",
    "PaperAtlasPolicy",
    "PinnedModelRoute",
    "artifact_sha256",
    "digest",
]
