from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from getinfo.experiments.models import ExperimentBlueprint
from getinfo.paper_atlas.contracts import (
    MANDATORY_OPERATIONS,
    artifact_sha256,
)
from getinfo.paper_atlas.convergence import (
    ConvergenceState,
    canonical_gap_sha256,
)
from getinfo.paper_atlas.dependencies import (
    AuthoritativeDependencySnapshot,
    AuthoritativeObjectRef,
)
from getinfo.paper_atlas.investigation_outbox import InvestigationImportPlan
from getinfo.paper_atlas.lineage import LineageEdge, LineageResult
from getinfo.paper_atlas.method_anatomy import MethodAnatomy, MethodComponent
from getinfo.paper_atlas.model_execution import ModelAttemptRecord
from getinfo.paper_atlas.models import (
    PAPER_ATLAS_CURRENT_SCHEMA_VERSION,
    PaperAtlasArtifact,
    PaperAtlasNoveltyDelta,
    PaperAtlasOpportunityHypothesis,
    PaperEdge,
    PaperNode,
)
from getinfo.paper_atlas.operation_models import GraphObjectReference
from getinfo.paper_atlas.opportunities import (
    OpportunityCandidate,
    OpportunityMiningResult,
)
from getinfo.paper_atlas.projection_records import (
    AcceptedOperation,
    BuildReceiptRef,
    PortableExperimentProjection,
    Task4DependencySnapshotRecord,
    Task4ExecutionManifest,
    Task4GapRecord,
    Task4ResearchBundle,
    create_review_record,
    parse_task4_projection_records,
    task4_research_evidence_ids,
)
from getinfo.paper_atlas.relations import RelationMiningResult, RelationReceipt
from getinfo.paper_atlas.resolver import (
    CanonicalPaperIdentity,
    PaperIdentityResolution,
)
from getinfo.paper_atlas.source_corroboration import SourceCorroborationReport


class StrictModel(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        arbitrary_types_allowed=True,
    )


class ArtifactProjectionInput(StrictModel):
    seed: PaperAtlasArtifact
    dependencies: AuthoritativeDependencySnapshot
    operations: tuple[AcceptedOperation, ...]
    attempts: tuple[ModelAttemptRecord, ...]
    investigations: tuple[InvestigationImportPlan, ...]
    convergence: ConvergenceState
    corroboration: SourceCorroborationReport
    build_receipt_ref: BuildReceiptRef


class ArtifactProjectionResult(StrictModel):
    artifact: PaperAtlasArtifact
    projection_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    projected_object_refs: tuple[AuthoritativeObjectRef, ...]


def _operation_refs(
    operation: AcceptedOperation,
) -> tuple[GraphObjectReference, ...]:
    refs: dict[tuple[str, str], GraphObjectReference] = {}

    def visit(value: object) -> None:
        if isinstance(value, GraphObjectReference):
            refs[(value.object_id, value.object_sha256)] = value
        elif isinstance(value, BaseModel):
            for name in value.__class__.model_fields:
                visit(getattr(value, name))
        elif isinstance(value, (tuple, list)):
            for item in value:
                visit(item)

    visit(operation.parsed_output)
    return tuple(refs[key] for key in sorted(refs))


def _dependency_objects(
    snapshot: AuthoritativeDependencySnapshot,
) -> dict[tuple[str, str], tuple[AuthoritativeObjectRef, object]]:
    objects: dict[tuple[str, str], tuple[AuthoritativeObjectRef, object]] = {}
    for output in snapshot.outputs:
        payload = output.payload
        by_id: dict[str, object] = {}
        if isinstance(payload, PaperIdentityResolution):
            by_id = {item.paper_id: item for item in payload.canonical_papers}
        elif isinstance(payload, LineageResult):
            by_id = {item.relation_id: item for item in payload.factual_edges}
        elif isinstance(payload, RelationMiningResult):
            by_id = {
                item.relation_id: item
                for item in payload.relations
                if item.status == "accepted"
            }
        elif isinstance(payload, MethodAnatomy):
            by_id = {item.component_id: item for item in payload.components}
        elif hasattr(payload, "deltas"):
            by_id = {item.delta_id: item for item in payload.deltas}
        elif isinstance(payload, OpportunityMiningResult):
            by_id = {
                item.opportunity_id: item
                for item in payload.accepted
                if item.status == "accepted" and not item.blockers
            }
        for ref in output.object_refs:
            value = by_id.get(ref.object_id)
            if value is None:
                raise ValueError("dependency object reference has no typed object")
            key = (ref.object_id, ref.content_sha256)
            if key in objects:
                raise ValueError("duplicate authoritative dependency object")
            objects[key] = (ref, value)
    for blueprint in snapshot.experiment_blueprints:
        ref = AuthoritativeObjectRef(
            kind="experiment",
            object_id=blueprint.blueprint_id,
            content_sha256=blueprint.blueprint_sha256,
            evidence_ids=blueprint.evidence_ids,
        )
        objects[(ref.object_id, ref.content_sha256)] = (ref, blueprint)
    return objects


def _merge_by_id(seed: tuple[Any, ...], additions: list[Any]) -> tuple[Any, ...]:
    values = {item.id: item for item in seed}
    if len(values) != len(seed):
        raise ValueError("seed contains duplicate semantic keys")
    for item in additions:
        prior = values.get(item.id)
        if prior is not None and prior != item:
            raise ValueError(f"conflicting projected object id: {item.id}")
        values[item.id] = item
    return tuple(values[key] for key in sorted(values))


def _collect_projection_state(
    inputs: ArtifactProjectionInput,
    known: dict[tuple[str, str], tuple[AuthoritativeObjectRef, object]],
) -> tuple[
    dict[tuple[str, str], tuple[AuthoritativeObjectRef, object]],
    dict[str, str],
    dict[str, Task4GapRecord],
]:
    selected: dict[
        tuple[str, str], tuple[AuthoritativeObjectRef, object]
    ] = {}
    experiment_bindings: dict[str, str] = {}
    gaps: dict[str, Task4GapRecord] = {}
    resolution_hashes: dict[str, set[str]] = {}
    for plan in inputs.investigations:
        if plan.status != "applied":
            raise ValueError("only applied investigation imports can project")
        for gap_hash in plan.resolved_gap_sha256s:
            resolution_hashes.setdefault(gap_hash, set()).add(
                plan.investigation_receipt_sha256
            )
    for operation in inputs.operations:
        parsed = operation.parsed_output
        for gap in parsed.gaps:
            gap_hash = canonical_gap_sha256(
                gap_kind=gap.gap_kind,
                severity=gap.severity,
                subject_refs=gap.subject_refs,
                question=gap.question,
                required_evidence_kind=gap.required_evidence_kind,
            )
            receipts = tuple(sorted(resolution_hashes.get(gap_hash, set())))
            gaps[gap_hash] = Task4GapRecord(
                gap_sha256=gap_hash,
                gap_kind=gap.gap_kind,
                severity=gap.severity,
                subject_refs=gap.subject_refs,
                question=gap.question,
                required_evidence_kind=gap.required_evidence_kind,
                status="resolved" if receipts else "open",
                resolution_receipt_sha256s=receipts,
            )
        for ref in _operation_refs(operation):
            if ref.reference_type != "authoritative":
                continue
            key = (ref.object_id, ref.object_sha256)
            if key not in known:
                raise ValueError("model reference is not repository-resolved")
            selected[key] = known[key]
        if operation.operation_name == "experiment_compilation":
            for binding in parsed.payload.opportunity_blueprint_bindings:
                experiment_bindings[
                    binding.blueprint_ref.object_id
                ] = binding.opportunity_ref.object_id
    return selected, experiment_bindings, gaps


def _project_objects(
    seed: PaperAtlasArtifact,
    selected: dict[
        tuple[str, str], tuple[AuthoritativeObjectRef, object]
    ],
    experiment_bindings: dict[str, str],
) -> tuple[
    tuple[PaperNode, ...],
    tuple[PaperEdge, ...],
    tuple[PaperAtlasNoveltyDelta, ...],
    tuple[PaperAtlasOpportunityHypothesis, ...],
    tuple[PortableExperimentProjection, ...],
]:
    nodes: list[PaperNode] = []
    edges: list[PaperEdge] = []
    novelty: list[PaperAtlasNoveltyDelta] = []
    opportunities: list[PaperAtlasOpportunityHypothesis] = []
    experiments: list[PortableExperimentProjection] = []
    for _key, (_ref, value) in sorted(selected.items()):
        if isinstance(value, CanonicalPaperIdentity):
            if not any(item.id == value.paper_id for item in seed.nodes):
                nodes.append(
                    PaperNode(
                        id=value.paper_id,
                        label=value.title,
                        node_type="paper",
                        claim_type="fact",
                        confidence=1.0,
                        evidence_ids=value.evidence_ids,
                        discovery_method="repository_identity_resolution",
                        entity_id=value.paper_id,
                    )
                )
        elif isinstance(value, MethodComponent):
            nodes.append(
                PaperNode(
                    id=value.component_id,
                    label=value.text,
                    node_type="method",
                    claim_type="fact",
                    confidence=1.0,
                    evidence_ids=value.evidence_ids,
                    discovery_method="repository_method_anatomy",
                    properties={"component_type": value.component_type},
                )
            )
        elif isinstance(value, LineageEdge):
            edges.append(value.to_paper_edge())
        elif isinstance(value, RelationReceipt):
            edges.append(value.to_paper_edge(value.relation_id))
        elif hasattr(value, "to_persisted") and hasattr(value, "delta_id"):
            novelty.append(value.to_persisted())
        elif isinstance(value, OpportunityCandidate):
            opportunities.append(value.to_persisted())
        elif isinstance(value, ExperimentBlueprint):
            opportunity_id = experiment_bindings.get(value.blueprint_id)
            if opportunity_id is None:
                raise ValueError("experiment blueprint lacks opportunity binding")
            experiments.append(
                PortableExperimentProjection.create(
                    value, opportunity_id=opportunity_id
                )
            )
    projected_nodes = _merge_by_id(seed.nodes, nodes)
    projected_edges = _merge_by_id(seed.edges, edges)
    node_ids = {item.id for item in projected_nodes}
    if any(
        item.source_id not in node_ids or item.target_id not in node_ids
        for item in projected_edges
    ):
        raise ValueError("projected graph contains an orphan edge")
    return (
        projected_nodes,
        projected_edges,
        _merge_by_id(seed.novelty_deltas, novelty),
        _merge_by_id(seed.opportunity_hypotheses, opportunities),
        tuple(sorted(experiments, key=lambda item: item.blueprint_id)),
    )


class PaperAtlasArtifactProjector:
    @staticmethod
    def require_current_seed(seed: PaperAtlasArtifact) -> PaperAtlasArtifact:
        if seed.schema_version != PAPER_ATLAS_CURRENT_SCHEMA_VERSION:
            raise ValueError(
                "Paper Atlas projection requires the current schema version"
            )
        return seed

    @classmethod
    def compile(
        cls,
        inputs: ArtifactProjectionInput,
    ) -> ArtifactProjectionResult:
        seed = cls.require_current_seed(inputs.seed)
        if seed != inputs.dependencies.seed_artifact:
            raise ValueError("projection seed differs from dependency snapshot")
        bundle = Task4ResearchBundle.create(
            accepted_operations=inputs.operations
        )
        dependency = Task4DependencySnapshotRecord.create(inputs.dependencies)
        execution = Task4ExecutionManifest.create(
            build_receipt_ref=inputs.build_receipt_ref,
            dependency=dependency,
            bundle=bundle,
            attempts=inputs.attempts,
            investigations=inputs.investigations,
            convergence=inputs.convergence,
            corroboration=inputs.corroboration,
        )
        selected, bindings, gaps = _collect_projection_state(
            inputs, _dependency_objects(inputs.dependencies)
        )
        nodes, edges, novelty, opportunities, experiments = _project_objects(
            seed, selected, bindings
        )
        total_slots = len(MANDATORY_OPERATIONS) + len(
            inputs.dependencies.critical_evidence
        )
        supported_slots = len(
            {item.operation_name for item in inputs.operations}
        ) + sum(
            bool(item.evidence_ids or item.negative_finding_claim_sha256)
            for item in inputs.dependencies.critical_evidence
        )
        critic = next(
            item
            for item in inputs.operations
            if item.operation_name == "skeptical_critique"
        )
        synthesis = next(
            item
            for item in inputs.operations
            if item.operation_name == "synthesis"
        )
        artifact = seed.model_copy(
            update={
                "nodes": nodes,
                "edges": edges,
                "novelty_deltas": novelty,
                "unresolved_gaps": tuple(
                    gaps[key].model_dump(mode="json") for key in sorted(gaps)
                ),
                "opportunity_hypotheses": opportunities,
                "experiment_paths": (
                    *seed.experiment_paths,
                    *(item.model_dump(mode="json") for item in experiments),
                ),
                "evidence_coverage": supported_slots / total_slots,
                "build_receipts": (
                    *seed.build_receipts,
                    dependency.model_dump(mode="json"),
                    bundle.model_dump(mode="json"),
                    execution.model_dump(mode="json"),
                ),
                "review_receipts": (
                    *seed.review_receipts,
                    create_review_record(critic).model_dump(mode="json"),
                    create_review_record(synthesis).model_dump(mode="json"),
                ),
            }
        )
        validated = PaperAtlasArtifact.model_validate(
            artifact.model_dump(mode="json")
        )
        return ArtifactProjectionResult(
            artifact=validated,
            projection_sha256=artifact_sha256(validated),
            projected_object_refs=tuple(
                selected[key][0] for key in sorted(selected)
            ),
        )


__all__ = [
    "AcceptedOperation",
    "ArtifactProjectionInput",
    "ArtifactProjectionResult",
    "BuildReceiptRef",
    "PaperAtlasArtifactProjector",
    "PortableExperimentProjection",
    "Task4DependencySnapshotRecord",
    "Task4ExecutionManifest",
    "Task4GapRecord",
    "Task4ResearchBundle",
    "parse_task4_projection_records",
    "task4_research_evidence_ids",
]
