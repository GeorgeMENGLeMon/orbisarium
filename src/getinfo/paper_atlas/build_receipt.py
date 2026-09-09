from __future__ import annotations

from decimal import Decimal
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from getinfo.paper_atlas.contracts import (
    MANDATORY_OPERATIONS,
    PaperAtlasOperationName,
    PinnedModelRoute,
    digest,
)


_HEX_64 = r"^[a-f0-9]{64}$"
BuildReceiptStatus = Literal[
    "completed_validated",
    "retryable_blocked",
    "interrupted",
    "blocked_missing_evidence",
    "blocked_unresolved_identity",
    "blocked_source_independence",
    "blocked_model_unavailable",
    "blocked_budget",
    "blocked_non_converged",
    "blocked_critical_contradiction",
    "failed_quality_gate",
]


class StrictModel(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        protected_namespaces=(),
    )


class AttemptSummary(StrictModel):
    attempt_id: str
    operation_key: str
    attempt_no: int = Field(ge=1)
    request_manifest_sha256: str = Field(pattern=_HEX_64)
    response_manifest_sha256: str = Field(pattern=_HEX_64)
    attempt_record_sha256: str = Field(pattern=_HEX_64)
    parse_status: str
    decision: str
    failure_kind: str | None
    charged_cost_usd: Decimal = Field(ge=Decimal("0"))
    accounting_uncertain: bool

    @classmethod
    def from_attempt(cls, attempt: object) -> AttemptSummary:
        return cls(
            attempt_id=attempt.attempt_id,
            operation_key=attempt.operation_key,
            attempt_no=attempt.attempt_no,
            request_manifest_sha256=attempt.request.manifest_sha256,
            response_manifest_sha256=attempt.response.manifest_sha256,
            attempt_record_sha256=attempt.record_sha256,
            parse_status=attempt.response.parse_status,
            decision=attempt.decision,
            failure_kind=attempt.response.failure_kind,
            charged_cost_usd=attempt.response.charged_cost_usd,
            accounting_uncertain=attempt.response.accounting_uncertain,
        )


class BlockerAttemptBinding(StrictModel):
    blocker_code: str = Field(min_length=1)
    attempt_id: str | None = None
    attempt_record_sha256: str | None = Field(
        default=None, pattern=_HEX_64
    )

    @model_validator(mode="after")
    def exact_attempt_binding(self) -> Self:
        if (self.attempt_id is None) != (
            self.attempt_record_sha256 is None
        ):
            raise ValueError("blocker attempt binding is incomplete")
        return self


class PaperAtlasBuildReceipt(StrictModel):
    schema_version: Literal[2] = 2
    build_id: str = Field(min_length=1)
    predecessor_build_id: str | None = None
    dossier_id: str = Field(min_length=1)
    focal_paper_id: str = Field(min_length=1)
    status: BuildReceiptStatus
    blockers: tuple[str, ...]
    blocker_attempt_bindings: tuple[BlockerAttemptBinding, ...]
    request_sha256: str = Field(pattern=_HEX_64)
    dependency_sha256: str = Field(pattern=_HEX_64)
    policy_sha256: str = Field(pattern=_HEX_64)
    pinned_model_route: PinnedModelRoute | None
    completed_operations: tuple[PaperAtlasOperationName, ...]
    attempts: tuple[AttemptSummary, ...]
    request_replay_sha256: str = Field(pattern=_HEX_64)
    response_replay_sha256: str = Field(pattern=_HEX_64)
    accounting_uncertain: bool
    investigation_import_sha256s: tuple[str, ...]
    critic_decision: Literal[
        "accept", "research_required", "reject"
    ] | None
    synthesis_recommendation: Literal[
        "complete", "research_required", "reject"
    ] | None
    source_corroboration_report_sha256: str | None = Field(
        default=None, pattern=_HEX_64
    )
    source_independence_count: int = Field(ge=0)
    minimum_claim_source_count: int = Field(ge=0)
    unresolved_critical_gap_sha256s: tuple[str, ...]
    convergence_snapshot_sha256s: tuple[str, ...]
    convergence_delta_sha256s: tuple[str, ...]
    zero_gain_rounds: int = Field(ge=0)
    charged_model_cost_usd: Decimal = Field(ge=Decimal("0"))
    consumed_wall_seconds: Decimal = Field(ge=Decimal("0"))
    outstanding_duration_reservation_sha256s: tuple[str, ...]
    checkpoint_state_sha256: str = Field(pattern=_HEX_64)
    checkpoint_revision: int = Field(ge=0)
    initial_blackboard_sequence: int = Field(ge=0)
    current_blackboard_sequence: int = Field(ge=0)
    current_blackboard_frontier_sha256: str = Field(pattern=_HEX_64)
    artifact_version_id: str | None = None
    artifact_sha256: str | None = Field(default=None, pattern=_HEX_64)
    projection_sha256: str | None = Field(default=None, pattern=_HEX_64)
    receipt_sha256: str = Field(pattern=_HEX_64)

    @model_validator(mode="after")
    def validate_receipt(self) -> Self:
        expected = digest(
            self.model_dump(mode="json", exclude={"receipt_sha256"})
        )
        if self.receipt_sha256 != expected:
            raise ValueError("Paper Atlas build receipt hash mismatch")
        attempt_ids = {item.attempt_id for item in self.attempts}
        if any(
            item.attempt_id is not None
            and item.attempt_id not in attempt_ids
            for item in self.blocker_attempt_bindings
        ):
            raise ValueError("blocker binds an unknown model attempt")
        if self.status == "completed_validated":
            if set(self.completed_operations) != set(MANDATORY_OPERATIONS):
                raise ValueError("validated build is missing mandatory operations")
            if (
                self.critic_decision != "accept"
                or self.synthesis_recommendation != "complete"
                or self.unresolved_critical_gap_sha256s
                or self.zero_gain_rounds < 2
                or self.accounting_uncertain
                or not self.artifact_version_id
                or not self.artifact_sha256
                or not self.projection_sha256
                or self.source_corroboration_report_sha256 is None
            ):
                raise ValueError("validated build has unsatisfied final gates")
        return self

    @classmethod
    def create(cls, **values: object) -> PaperAtlasBuildReceipt:
        payload = dict(values)
        payload.setdefault("schema_version", 2)
        payload["receipt_sha256"] = digest(payload)
        return cls.model_validate(payload)


__all__ = [
    "AttemptSummary",
    "BlockerAttemptBinding",
    "BuildReceiptStatus",
    "PaperAtlasBuildReceipt",
]
