from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from datetime import datetime
from decimal import Decimal
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from getinfo.paper_atlas.models import PaperAtlasArtifact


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
        return {
            field.name: _plain(getattr(value, field.name))
            for field in fields(value)
        }
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted((_plain(item) for item in value), key=_canonical_json)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def _canonical_json(value: object) -> str:
    return json.dumps(
        _plain(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def digest(value: object) -> str:
    return hashlib.sha256(
        _canonical_json(value).encode("utf-8")
    ).hexdigest()


def artifact_sha256(artifact: PaperAtlasArtifact) -> str:
    return digest(
        artifact.model_dump(
            mode="json",
            exclude={"edges": {"__all__": {"visual_style"}}},
        )
    )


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
        return cls(
            **payload, route_receipt_sha256=digest(payload)
        )


class PaperAtlasContextReceipt(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    operation_key: str = Field(min_length=1)
    context_id: str = Field(min_length=1)
    receipt_sha256: str = Field(pattern=_HEX_64)
    sequence_no: int = Field(ge=0)
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    chunk_ids: tuple[str, ...] = Field(min_length=1)
    source_refs: tuple[str, ...] = Field(min_length=1)


class FrontierInterrupt(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    after_operation: PaperAtlasOperationName
    reason: str = Field(min_length=1)


from getinfo.paper_atlas.build_receipt import (  # noqa: E402
    PaperAtlasBuildReceipt,
)
from getinfo.paper_atlas.legacy_task4_contracts import (  # noqa: E402
    CriticalNegativeSearchReceipt,
    DependencyArtifactReceipt,
    LegacyPaperAtlasBuildReceipt,
    PaperAtlasBuildInputs,
    PaperAtlasChildWorkflowRequest,
    PaperAtlasClaim,
    PaperAtlasContradiction,
    PaperAtlasGraphUpdate,
    PaperAtlasInvestigationReceipt,
    PaperAtlasModelCallReceipt,
    PaperAtlasOperationOutput,
    PaperAtlasOperationReceipt,
)


__all__ = [
    "CriticalNegativeSearchReceipt",
    "DependencyArtifactReceipt",
    "FrontierInterrupt",
    "LegacyPaperAtlasBuildReceipt",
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
