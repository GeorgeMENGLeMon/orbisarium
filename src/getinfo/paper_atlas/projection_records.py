from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator

from getinfo.experiments.models import ExperimentBlueprint
from getinfo.paper_atlas.contracts import (
    MANDATORY_OPERATIONS,
    PaperAtlasOperationName,
    digest,
)
from getinfo.paper_atlas.convergence import ConvergenceState
from getinfo.paper_atlas.dependencies import (
    AuthoritativeDependencySnapshot,
    AuthoritativeObjectRef,
    ResolvedCriticalEvidence,
)
from getinfo.paper_atlas.investigation_outbox import InvestigationImportPlan
from getinfo.paper_atlas.model_execution import ModelAttemptRecord
from getinfo.paper_atlas.models import PaperAtlasArtifact, _thaw_json
from getinfo.paper_atlas.operation_models import (
    GraphObjectReference,
    OperationEnvelope,
    operation_envelope_model,
)
from getinfo.paper_atlas.source_corroboration import SourceCorroborationReport


_HEX_64 = r"^[a-f0-9]{64}$"
_TASK4_BUILD_KINDS = {
    "paper_atlas_dependency_snapshot.v1",
    "paper_atlas_research_bundle.v1",
    "paper_atlas_execution_manifest.v2",
}
_TASK4_REVIEW_KINDS = {
    "paper_atlas_critic_review.v1",
    "paper_atlas_synthesis_review.v1",
}


class StrictModel(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        arbitrary_types_allowed=True,
    )


class AcceptedOperation(StrictModel):
    operation_name: PaperAtlasOperationName
    operation_key: str = Field(min_length=1)
    attempt_record_sha256: str = Field(pattern=_HEX_64)
    output_sha256: str = Field(pattern=_HEX_64)
    output: Mapping[str, JsonValue]

    @model_validator(mode="before")
    @classmethod
    def serialize_output(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        payload = dict(value)
        output = payload.get("output")
        if isinstance(output, BaseModel):
            payload["output"] = output.model_dump(mode="json")
        return payload

    @model_validator(mode="after")
    def validate_output(self) -> Self:
        parsed = operation_envelope_model(self.operation_name).model_validate(
            self.output
        )
        if parsed.operation_id != self.operation_name:
            raise ValueError("accepted operation identity mismatch")
        if parsed.status not in {"completed", "completed_with_gaps"}:
            raise ValueError("accepted operation must have a completed status")
        if self.output_sha256 != digest(parsed):
            raise ValueError("accepted operation output hash mismatch")
        return self

    @property
    def parsed_output(self) -> OperationEnvelope[BaseModel]:
        return operation_envelope_model(self.operation_name).model_validate(
            self.output
        )

    @classmethod
    def create(
        cls,
        *,
        operation_name: PaperAtlasOperationName,
        operation_key: str,
        attempt_record_sha256: str,
        output: BaseModel,
    ) -> AcceptedOperation:
        return cls(
            operation_name=operation_name,
            operation_key=operation_key,
            attempt_record_sha256=attempt_record_sha256,
            output_sha256=digest(output),
            output=output.model_dump(mode="json"),
        )


class Task4ResearchBundle(StrictModel):
    kind: Literal["paper_atlas_research_bundle.v1"] = (
        "paper_atlas_research_bundle.v1"
    )
    accepted_operations: tuple[AcceptedOperation, ...]
    bundle_sha256: str = Field(pattern=_HEX_64)

    @model_validator(mode="after")
    def validate_bundle(self) -> Self:
        names = {item.operation_name for item in self.accepted_operations}
        if names != set(MANDATORY_OPERATIONS):
            raise ValueError("research bundle is missing mandatory operations")
        keys = [item.operation_key for item in self.accepted_operations]
        if len(keys) != len(set(keys)):
            raise ValueError("research bundle operation keys must be unique")
        expected = digest(
            self.model_dump(mode="json", exclude={"bundle_sha256"})
        )
        if self.bundle_sha256 != expected:
            raise ValueError("research bundle hash mismatch")
        return self

    @classmethod
    def create(
        cls,
        *,
        accepted_operations: tuple[AcceptedOperation, ...],
    ) -> Task4ResearchBundle:
        payload = {
            "kind": "paper_atlas_research_bundle.v1",
            "accepted_operations": accepted_operations,
        }
        return cls(**payload, bundle_sha256=digest(payload))


class DependencyOutputRecord(StrictModel):
    output_id: str
    kind: str
    status: str
    source_atlas_version_id: str
    payload_sha256: str = Field(pattern=_HEX_64)
    object_refs: tuple[AuthoritativeObjectRef, ...]
    producer_receipt_id: str
    producer_receipt_sha256: str = Field(pattern=_HEX_64)
    producer_execution_record_id: str
    producer_execution_record_sha256: str = Field(pattern=_HEX_64)
    canonical_source_root_sha256: str = Field(pattern=_HEX_64)


class BlueprintRecord(StrictModel):
    blueprint_id: str
    blueprint_sha256: str = Field(pattern=_HEX_64)


class Task4DependencySnapshotRecord(StrictModel):
    kind: Literal["paper_atlas_dependency_snapshot.v1"] = (
        "paper_atlas_dependency_snapshot.v1"
    )
    seed_version_id: str
    seed_version: int = Field(ge=1)
    seed_content_sha256: str = Field(pattern=_HEX_64)
    identity_receipt_sha256: str = Field(pattern=_HEX_64)
    outputs: tuple[DependencyOutputRecord, ...]
    experiment_blueprints: tuple[BlueprintRecord, ...]
    critical_evidence: tuple[ResolvedCriticalEvidence, ...]
    repository_attestation_sha256: str = Field(pattern=_HEX_64)
    dependency_sha256: str = Field(pattern=_HEX_64)
    record_sha256: str = Field(pattern=_HEX_64)

    @model_validator(mode="after")
    def verify_record(self) -> Self:
        output_kinds = [item.kind for item in self.outputs]
        if len(output_kinds) != len(set(output_kinds)) or set(
            output_kinds
        ) != {
            "identity_resolution",
            "lineage",
            "relations",
            "method_anatomy",
            "novelty",
            "opportunities",
        }:
            raise ValueError("dependency snapshot requires all Task 2/3 outputs")
        blueprint_ids = [
            item.blueprint_id for item in self.experiment_blueprints
        ]
        if len(blueprint_ids) != len(set(blueprint_ids)):
            raise ValueError("dependency blueprint identities must be unique")
        roles = [item.role for item in self.critical_evidence]
        if len(roles) != len(set(roles)) or set(roles) != {
            "abstract_problem",
            "method_architecture",
            "evaluation_results",
            "limitations",
        }:
            raise ValueError("dependency snapshot requires all critical roles")
        if self.record_sha256 != digest(
            self.model_dump(mode="json", exclude={"record_sha256"})
        ):
            raise ValueError("dependency snapshot record hash mismatch")
        return self

    @classmethod
    def create(
        cls,
        snapshot: AuthoritativeDependencySnapshot,
    ) -> Task4DependencySnapshotRecord:
        payload = {
            "kind": "paper_atlas_dependency_snapshot.v1",
            "seed_version_id": snapshot.seed_version_id,
            "seed_version": snapshot.seed_version,
            "seed_content_sha256": snapshot.seed_content_sha256,
            "identity_receipt_sha256": snapshot.identity_receipt_sha256,
            "outputs": tuple(
                DependencyOutputRecord(
                    output_id=item.output_id,
                    kind=item.kind.value,
                    status=item.status,
                    source_atlas_version_id=(
                        item.source_atlas_version_id
                    ),
                    payload_sha256=item.payload_sha256,
                    object_refs=item.object_refs,
                    producer_receipt_id=item.producer_receipt_id,
                    producer_receipt_sha256=(
                        item.producer_receipt_sha256
                    ),
                    producer_execution_record_id=(
                        item.producer_execution_record_id
                    ),
                    producer_execution_record_sha256=(
                        item.producer_execution_record_sha256
                    ),
                    canonical_source_root_sha256=(
                        item.canonical_source_root_sha256
                    ),
                )
                for item in snapshot.outputs
            ),
            "experiment_blueprints": tuple(
                BlueprintRecord(
                    blueprint_id=item.blueprint_id,
                    blueprint_sha256=item.blueprint_sha256,
                )
                for item in snapshot.experiment_blueprints
            ),
            "critical_evidence": snapshot.critical_evidence,
            "repository_attestation_sha256": (
                snapshot.repository_attestation_sha256
            ),
            "dependency_sha256": snapshot.dependency_sha256,
        }
        return cls(**payload, record_sha256=digest(payload))


class BuildReceiptRef(StrictModel):
    build_id: str = Field(min_length=1)
    receipt_sha256: str = Field(pattern=_HEX_64)


class Task4ExecutionManifest(StrictModel):
    kind: Literal["paper_atlas_execution_manifest.v2"] = (
        "paper_atlas_execution_manifest.v2"
    )
    build_receipt_ref: BuildReceiptRef
    dependency_record_sha256: str = Field(pattern=_HEX_64)
    research_bundle_sha256: str = Field(pattern=_HEX_64)
    attempt_record_sha256s: tuple[str, ...]
    request_manifest_sha256s: tuple[str, ...]
    response_manifest_sha256s: tuple[str, ...]
    investigation_import_sha256s: tuple[str, ...]
    convergence_snapshot_sha256s: tuple[str, ...]
    convergence_delta_sha256s: tuple[str, ...]
    corroboration_report_sha256: str = Field(pattern=_HEX_64)
    manifest_sha256: str = Field(pattern=_HEX_64)

    @model_validator(mode="after")
    def verify_manifest(self) -> Self:
        lengths = {
            len(self.attempt_record_sha256s),
            len(self.request_manifest_sha256s),
            len(self.response_manifest_sha256s),
        }
        if len(lengths) != 1:
            raise ValueError("execution manifest attempt ledgers are incomplete")
        if self.manifest_sha256 != digest(
            self.model_dump(mode="json", exclude={"manifest_sha256"})
        ):
            raise ValueError("execution manifest hash mismatch")
        return self

    @classmethod
    def create(
        cls,
        *,
        build_receipt_ref: BuildReceiptRef,
        dependency: Task4DependencySnapshotRecord,
        bundle: Task4ResearchBundle,
        attempts: tuple[ModelAttemptRecord, ...],
        investigations: tuple[InvestigationImportPlan, ...],
        convergence: ConvergenceState,
        corroboration: SourceCorroborationReport,
    ) -> Task4ExecutionManifest:
        payload = {
            "kind": "paper_atlas_execution_manifest.v2",
            "build_receipt_ref": build_receipt_ref,
            "dependency_record_sha256": dependency.record_sha256,
            "research_bundle_sha256": bundle.bundle_sha256,
            "attempt_record_sha256s": tuple(
                item.record_sha256 for item in attempts
            ),
            "request_manifest_sha256s": tuple(
                item.request.manifest_sha256 for item in attempts
            ),
            "response_manifest_sha256s": tuple(
                item.response.manifest_sha256 for item in attempts
            ),
            "investigation_import_sha256s": tuple(
                item.plan_sha256 for item in investigations
            ),
            "convergence_snapshot_sha256s": tuple(
                item.snapshot_sha256 for item in convergence.snapshots
            ),
            "convergence_delta_sha256s": tuple(
                item.delta_sha256 for item in convergence.deltas
            ),
            "corroboration_report_sha256": corroboration.report_sha256,
        }
        return cls(**payload, manifest_sha256=digest(payload))


class Task4GapRecord(StrictModel):
    kind: Literal["paper_atlas_gap.v1"] = "paper_atlas_gap.v1"
    gap_sha256: str = Field(pattern=_HEX_64)
    gap_kind: str
    severity: str
    subject_refs: tuple[str, ...]
    question: str
    required_evidence_kind: str
    status: Literal["open", "resolved"]
    resolution_receipt_sha256s: tuple[str, ...]


class PortableExperimentProjection(StrictModel):
    kind: Literal["paper_atlas_experiment_projection.v1"] = (
        "paper_atlas_experiment_projection.v1"
    )
    blueprint_id: str
    blueprint_sha256: str = Field(pattern=_HEX_64)
    opportunity_id: str
    hypothesis_id: str
    source_snapshot_id: str
    source_snapshot_sha256: str = Field(pattern=_HEX_64)
    tier: str
    dataset_manifest_sha256: str = Field(pattern=_HEX_64)
    baseline_artifact_sha256: str = Field(pattern=_HEX_64)
    candidate_artifact_sha256: str = Field(pattern=_HEX_64)
    environment_manifest_sha256: str = Field(pattern=_HEX_64)
    metrics: tuple[Mapping[str, JsonValue], ...]
    budget: Mapping[str, JsonValue]
    falsification_rule: str
    evidence_ids: tuple[str, ...]
    reviewer_requirements: tuple[str, ...]
    projection_sha256: str = Field(pattern=_HEX_64)

    @model_validator(mode="after")
    def verify_projection(self) -> Self:
        if self.projection_sha256 != digest(
            self.model_dump(mode="json", exclude={"projection_sha256"})
        ):
            raise ValueError("experiment projection hash mismatch")
        return self

    @classmethod
    def create(
        cls,
        blueprint: ExperimentBlueprint,
        *,
        opportunity_id: str,
    ) -> PortableExperimentProjection:
        payload = {
            "kind": "paper_atlas_experiment_projection.v1",
            "blueprint_id": blueprint.blueprint_id,
            "blueprint_sha256": blueprint.blueprint_sha256,
            "opportunity_id": opportunity_id,
            "hypothesis_id": blueprint.hypothesis_id,
            "source_snapshot_id": blueprint.source_snapshot_id,
            "source_snapshot_sha256": blueprint.source_snapshot_sha256,
            "tier": blueprint.tier,
            "dataset_manifest_sha256": blueprint.dataset.manifest_sha256,
            "baseline_artifact_sha256": (
                blueprint.baseline.artifact.content_sha256
            ),
            "candidate_artifact_sha256": (
                blueprint.candidate.artifact.content_sha256
            ),
            "environment_manifest_sha256": (
                blueprint.environment.manifest_sha256
            ),
            "metrics": tuple(asdict(item) for item in blueprint.metrics),
            "budget": asdict(blueprint.budget),
            "falsification_rule": blueprint.falsification_rule,
            "evidence_ids": blueprint.evidence_ids,
            "reviewer_requirements": blueprint.reviewer_requirements,
        }
        return cls(**payload, projection_sha256=digest(payload))


class Task4ReviewRecord(StrictModel):
    kind: Literal[
        "paper_atlas_critic_review.v1",
        "paper_atlas_synthesis_review.v1",
    ]
    operation_key: str
    output_sha256: str = Field(pattern=_HEX_64)
    attempt_record_sha256: str = Field(pattern=_HEX_64)
    decision: str
    record_sha256: str = Field(pattern=_HEX_64)

    @model_validator(mode="after")
    def verify_record(self) -> Self:
        if self.record_sha256 != digest(
            self.model_dump(mode="json", exclude={"record_sha256"})
        ):
            raise ValueError("Task 4 review record hash mismatch")
        return self


class Task4ProjectionRecords(StrictModel):
    dependency: Task4DependencySnapshotRecord
    research: Task4ResearchBundle
    execution: Task4ExecutionManifest
    critic: Task4ReviewRecord
    synthesis: Task4ReviewRecord


def create_review_record(
    operation: AcceptedOperation,
) -> Task4ReviewRecord:
    payload = operation.parsed_output.payload
    if operation.operation_name == "skeptical_critique":
        kind = "paper_atlas_critic_review.v1"
        decision = str(getattr(payload, "gate_decision"))
    elif operation.operation_name == "synthesis":
        kind = "paper_atlas_synthesis_review.v1"
        decision = str(getattr(payload, "completion_recommendation"))
    else:
        raise ValueError("review records require critic or synthesis")
    values = {
        "kind": kind,
        "operation_key": operation.operation_key,
        "output_sha256": operation.output_sha256,
        "attempt_record_sha256": operation.attempt_record_sha256,
        "decision": decision,
    }
    return Task4ReviewRecord(**values, record_sha256=digest(values))


def parse_task4_projection_records(
    artifact: PaperAtlasArtifact,
) -> Task4ProjectionRecords | None:
    build = [
        dict(item)
        for item in artifact.build_receipts
        if item.get("kind") in _TASK4_BUILD_KINDS
    ]
    reviews = [
        dict(item)
        for item in artifact.review_receipts
        if item.get("kind") in _TASK4_REVIEW_KINDS
    ]
    if not build and not reviews:
        return None
    if len(build) != 3 or len(reviews) != 2:
        raise ValueError("Task 4 projection records are incomplete or duplicated")
    by_kind = {str(item["kind"]): item for item in build}
    review_by_kind = {str(item["kind"]): item for item in reviews}
    if len(by_kind) != 3 or len(review_by_kind) != 2:
        raise ValueError("Task 4 projection record kinds must be unique")
    records = Task4ProjectionRecords(
        dependency=Task4DependencySnapshotRecord.model_validate(
            _thaw_json(by_kind["paper_atlas_dependency_snapshot.v1"])
        ),
        research=Task4ResearchBundle.model_validate(
            _thaw_json(by_kind["paper_atlas_research_bundle.v1"])
        ),
        execution=Task4ExecutionManifest.model_validate(
            _thaw_json(by_kind["paper_atlas_execution_manifest.v2"])
        ),
        critic=Task4ReviewRecord.model_validate(
            _thaw_json(review_by_kind["paper_atlas_critic_review.v1"])
        ),
        synthesis=Task4ReviewRecord.model_validate(
            _thaw_json(review_by_kind["paper_atlas_synthesis_review.v1"])
        ),
    )
    if (
        records.execution.dependency_record_sha256
        != records.dependency.record_sha256
        or records.execution.research_bundle_sha256
        != records.research.bundle_sha256
    ):
        raise ValueError("Task 4 projection record bindings do not match")
    operation_by_name = {
        item.operation_name: item
        for item in records.research.accepted_operations
    }
    for review, name in (
        (records.critic, "skeptical_critique"),
        (records.synthesis, "synthesis"),
    ):
        operation = operation_by_name[name]
        if (
            review.operation_key != operation.operation_key
            or review.output_sha256 != operation.output_sha256
            or review.attempt_record_sha256
            != operation.attempt_record_sha256
        ):
            raise ValueError("Task 4 review does not bind accepted output")
    return records


def task4_research_evidence_ids(
    records: Task4ProjectionRecords | None,
) -> set[str]:
    if records is None:
        return set()
    return {
        evidence_id
        for operation in records.research.accepted_operations
        for evidence_id in operation.parsed_output.evidence_ids
    }


def accepted_authoritative_refs(
    records: Task4ProjectionRecords,
) -> tuple[GraphObjectReference, ...]:
    refs: dict[tuple[str, str], GraphObjectReference] = {}

    def visit(value: object) -> None:
        if (
            isinstance(value, GraphObjectReference)
            and value.reference_type == "authoritative"
        ):
            refs[(value.object_id, value.object_sha256)] = value
        elif isinstance(value, BaseModel):
            for name in value.__class__.model_fields:
                visit(getattr(value, name))
        elif isinstance(value, (tuple, list)):
            for item in value:
                visit(item)

    for operation in records.research.accepted_operations:
        visit(operation.parsed_output)
    return tuple(refs[key] for key in sorted(refs))


__all__ = [
    "AcceptedOperation",
    "BlueprintRecord",
    "BuildReceiptRef",
    "DependencyOutputRecord",
    "PortableExperimentProjection",
    "Task4DependencySnapshotRecord",
    "Task4ExecutionManifest",
    "Task4GapRecord",
    "Task4ProjectionRecords",
    "Task4ResearchBundle",
    "Task4ReviewRecord",
    "accepted_authoritative_refs",
    "create_review_record",
    "parse_task4_projection_records",
    "task4_research_evidence_ids",
]
