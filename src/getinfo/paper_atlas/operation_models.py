from __future__ import annotations

from collections.abc import Iterable
from functools import lru_cache
from typing import Generic, Literal, TypeVar, cast

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    create_model,
    field_validator,
    model_validator,
)

from getinfo.paper_atlas.contracts import PaperAtlasOperationName


_HEX_64 = r"^[a-f0-9]{64}$"
OperationStatus = Literal[
    "completed",
    "completed_with_gaps",
    "needs_more_context",
    "blocked_missing_evidence",
]


class StrictModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _normalized(values: Iterable[str]) -> tuple[str, ...]:
    return tuple(sorted({item.strip() for item in values if item.strip()}))


class EvidenceBoundClaim(StrictModel):
    proposition: str = Field(min_length=1)
    claim_type: Literal[
        "fact",
        "computed_relation",
        "hypothesis",
        "question",
        "bounded_negative_finding",
    ]
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    completion_relevance: Literal["supporting", "critical"]
    subject_refs: tuple[str, ...] = ()

    _normalize_evidence = field_validator("evidence_ids", mode="after")(
        _normalized
    )
    _normalize_subjects = field_validator("subject_refs", mode="after")(
        _normalized
    )


class EvidenceGap(StrictModel):
    gap_kind: Literal[
        "missing_source",
        "missing_chunk",
        "unresolved_identity",
        "unresolved_relation",
        "conflicting_result",
        "missing_experiment_input",
    ]
    severity: Literal["low", "medium", "high", "critical"]
    subject_refs: tuple[str, ...] = Field(min_length=1)
    question: str = Field(min_length=1)
    required_evidence_kind: str = Field(min_length=1)
    basis_evidence_ids: tuple[str, ...] = Field(min_length=1)

    _normalize_subjects = field_validator("subject_refs", mode="after")(
        _normalized
    )
    _normalize_evidence = field_validator(
        "basis_evidence_ids", mode="after"
    )(_normalized)


class EvidenceBoundContradiction(StrictModel):
    proposition: str = Field(min_length=1)
    severity: Literal["low", "medium", "high", "critical"]
    evidence_ids: tuple[str, ...] = Field(min_length=2)
    resolution: Literal["open", "resolved"]
    resolution_evidence_ids: tuple[str, ...] = ()

    _normalize_evidence = field_validator("evidence_ids", mode="after")(
        _normalized
    )
    _normalize_resolution = field_validator(
        "resolution_evidence_ids", mode="after"
    )(_normalized)

    @model_validator(mode="after")
    def validate_resolution(self) -> EvidenceBoundContradiction:
        if len(self.evidence_ids) < 2:
            raise ValueError("contradiction requires two evidence items")
        if self.resolution == "resolved" and not self.resolution_evidence_ids:
            raise ValueError("resolved contradiction requires resolution evidence")
        if self.resolution == "open" and self.resolution_evidence_ids:
            raise ValueError("open contradiction cannot carry resolution evidence")
        return self


class GraphObjectReference(StrictModel):
    reference_type: Literal["authoritative", "hypothesis"]
    object_kind: Literal["node", "edge", "novelty", "opportunity", "experiment"]
    object_id: str = Field(min_length=1)
    object_sha256: str = Field(pattern=_HEX_64)
    evidence_ids: tuple[str, ...] = Field(min_length=1)

    _normalize_evidence = field_validator("evidence_ids", mode="after")(
        _normalized
    )


class BoundedInvestigationRequest(StrictModel):
    objective: str = Field(min_length=1)
    query: str = Field(min_length=1)
    expected_evidence_kind: str = Field(min_length=1)
    gap_sha256s: tuple[str, ...] = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)

    _normalize_gaps = field_validator("gap_sha256s", mode="after")(_normalized)
    _normalize_evidence = field_validator("evidence_ids", mode="after")(
        _normalized
    )

    @field_validator("gap_sha256s")
    @classmethod
    def valid_gap_hashes(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        if any(
            len(item) != 64 or set(item) - set("0123456789abcdef")
            for item in values
        ):
            raise ValueError("investigation gap hashes must be sha256 values")
        return values


class PaperWalkthrough(StrictModel):
    problem: EvidenceBoundClaim
    prerequisites: tuple[EvidenceBoundClaim, ...] = ()
    method_component_refs: tuple[GraphObjectReference, ...] = Field(min_length=1)
    evaluation_claims: tuple[EvidenceBoundClaim, ...] = Field(min_length=1)
    limitation_claims: tuple[EvidenceBoundClaim, ...] = ()
    negative_limitation_ref: GraphObjectReference | None = None

    @model_validator(mode="after")
    def limitation_boundary(self) -> PaperWalkthrough:
        if not self.limitation_claims and self.negative_limitation_ref is None:
            raise ValueError(
                "walkthrough requires a limitation claim or authoritative negative ref"
            )
        return self


class NeighborAssessment(StrictModel):
    canonical_paper_id: str = Field(min_length=1)
    basis: Literal["citation", "method", "task", "benchmark", "author_stated"]
    disposition: Literal["neighbor", "not_neighbor", "unresolved"]
    rationale: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    relation_ref: GraphObjectReference | None = None

    _normalize_evidence = field_validator("evidence_ids", mode="after")(
        _normalized
    )


class NearestNeighborAnalysis(StrictModel):
    neighbors: tuple[NeighborAssessment, ...] = Field(min_length=1)


class AncestryAnalysis(StrictModel):
    lineage_path_refs: tuple[GraphObjectReference, ...] = ()
    factual_edge_refs: tuple[GraphObjectReference, ...] = ()
    candidate_edge_refs: tuple[GraphObjectReference, ...] = ()
    conflict_refs: tuple[GraphObjectReference, ...] = ()

    @model_validator(mode="after")
    def require_lineage_object(self) -> AncestryAnalysis:
        if not any(
            (
                self.lineage_path_refs,
                self.factual_edge_refs,
                self.candidate_edge_refs,
                self.conflict_refs,
            )
        ):
            raise ValueError("ancestry analysis requires a lineage object ref")
        if any(
            item.reference_type != "authoritative"
            for item in (*self.lineage_path_refs, *self.factual_edge_refs)
        ):
            raise ValueError("factual ancestry refs must be authoritative")
        return self


class CompetingRoute(StrictModel):
    route_ref: GraphObjectReference
    label: str = Field(min_length=1)
    rationale: str = Field(min_length=1)
    evidence_ids: tuple[str, ...] = Field(min_length=1)

    _normalize_evidence = field_validator("evidence_ids", mode="after")(
        _normalized
    )


class CompetingRouteAnalysis(StrictModel):
    routes: tuple[CompetingRoute, ...] = Field(min_length=2)
    comparison_dimensions: tuple[str, ...] = Field(min_length=1)

    _normalize_dimensions = field_validator(
        "comparison_dimensions", mode="after"
    )(_normalized)


class MissingEvidenceAudit(StrictModel):
    audited_claim_sha256s: tuple[str, ...] = Field(min_length=1)
    gaps: tuple[EvidenceGap, ...] = ()
    search_requests: tuple[BoundedInvestigationRequest, ...] = ()

    _normalize_claims = field_validator(
        "audited_claim_sha256s", mode="after"
    )(_normalized)


class NoveltyAnalysis(StrictModel):
    novelty_refs: tuple[GraphObjectReference, ...] = ()
    unproven_questions: tuple[EvidenceBoundClaim, ...] = ()

    @model_validator(mode="after")
    def require_novelty_content(self) -> NoveltyAnalysis:
        if not self.novelty_refs and not self.unproven_questions:
            raise ValueError("novelty analysis requires a ref or unproven question")
        return self


class SkepticalCritique(StrictModel):
    gate_decision: Literal["accept", "research_required", "reject"]
    blocker_gap_sha256s: tuple[str, ...] = ()
    unsupported_claim_sha256s: tuple[str, ...] = ()
    alternative_explanations: tuple[EvidenceBoundClaim, ...] = Field(min_length=1)

    _normalize_blockers = field_validator(
        "blocker_gap_sha256s", mode="after"
    )(_normalized)
    _normalize_unsupported = field_validator(
        "unsupported_claim_sha256s", mode="after"
    )(_normalized)

    @model_validator(mode="after")
    def decision_requirements(self) -> SkepticalCritique:
        if self.gate_decision == "accept" and self.blocker_gap_sha256s:
            raise ValueError("critic accept cannot carry blocker gaps")
        if self.gate_decision == "research_required" and not self.blocker_gap_sha256s:
            raise ValueError("research_required must identify blocker gaps")
        return self


class TargetedResearchRound(StrictModel):
    addressed_gap_sha256s: tuple[str, ...] = ()
    observed_object_refs: tuple[GraphObjectReference, ...] = ()
    unchanged_object_refs: tuple[GraphObjectReference, ...] = ()
    experiment_impact: Literal["unchanged", "changed"]

    _normalize_gaps = field_validator(
        "addressed_gap_sha256s", mode="after"
    )(_normalized)

    @model_validator(mode="after")
    def experiment_change_requires_ref(self) -> TargetedResearchRound:
        if not self.observed_object_refs and not self.unchanged_object_refs:
            raise ValueError("targeted research requires an observed or unchanged ref")
        if self.experiment_impact == "changed" and not any(
            item.reference_type == "authoritative"
            and item.object_kind == "experiment"
            for item in self.observed_object_refs
        ):
            raise ValueError(
                "changed experiment impact requires an authoritative experiment ref"
            )
        return self


class OpportunityAnalysis(StrictModel):
    accepted_opportunity_refs: tuple[GraphObjectReference, ...] = ()
    rejected_candidate_refs: tuple[GraphObjectReference, ...] = ()

    @model_validator(mode="after")
    def require_opportunity_content(self) -> OpportunityAnalysis:
        if not self.accepted_opportunity_refs and not self.rejected_candidate_refs:
            raise ValueError("opportunity analysis requires accepted or rejected refs")
        if any(
            item.reference_type != "authoritative"
            or item.object_kind != "opportunity"
            for item in self.accepted_opportunity_refs
        ):
            raise ValueError("accepted opportunities must be authoritative refs")
        return self


class OpportunityBlueprintBinding(StrictModel):
    opportunity_ref: GraphObjectReference
    blueprint_ref: GraphObjectReference
    binding_evidence_ids: tuple[str, ...] = Field(min_length=1)

    _normalize_evidence = field_validator(
        "binding_evidence_ids", mode="after"
    )(_normalized)

    @model_validator(mode="after")
    def validate_kinds(self) -> OpportunityBlueprintBinding:
        if (
            self.opportunity_ref.object_kind != "opportunity"
            or self.blueprint_ref.object_kind != "experiment"
            or self.opportunity_ref.reference_type != "authoritative"
            or self.blueprint_ref.reference_type != "authoritative"
        ):
            raise ValueError("experiment compilation requires authoritative bindings")
        return self


class ExperimentCompilation(StrictModel):
    opportunity_blueprint_bindings: tuple[
        OpportunityBlueprintBinding, ...
    ] = Field(min_length=1)


class PaperAtlasSynthesis(StrictModel):
    thesis: str = Field(min_length=1)
    claim_sha256s: tuple[str, ...] = Field(min_length=1)
    object_refs: tuple[GraphObjectReference, ...] = Field(min_length=1)
    unresolved_gap_sha256s: tuple[str, ...] = ()
    completion_recommendation: Literal["complete", "research_required", "reject"]

    _normalize_claims = field_validator("claim_sha256s", mode="after")(
        _normalized
    )
    _normalize_gaps = field_validator(
        "unresolved_gap_sha256s", mode="after"
    )(_normalized)


PayloadT = TypeVar("PayloadT", bound=BaseModel)


def _nested_evidence(value: object) -> set[str]:
    if isinstance(value, BaseModel):
        evidence: set[str] = set()
        for name in value.__class__.model_fields:
            item = getattr(value, name)
            if name in {
                "evidence_ids",
                "basis_evidence_ids",
                "binding_evidence_ids",
            }:
                evidence.update(cast(tuple[str, ...], item))
            else:
                evidence.update(_nested_evidence(item))
        return evidence
    if isinstance(value, (tuple, list)):
        return {
            item
            for value_item in value
            for item in _nested_evidence(value_item)
        }
    return set()


class OperationEnvelope(StrictModel, Generic[PayloadT]):
    operation_id: PaperAtlasOperationName
    status: OperationStatus
    claims: tuple[EvidenceBoundClaim, ...]
    evidence_ids: tuple[str, ...] = Field(min_length=1)
    uncertainty: tuple[str, ...]
    gaps: tuple[EvidenceGap, ...]
    contradictions: tuple[EvidenceBoundContradiction, ...]
    graph_updates: tuple[GraphObjectReference, ...]
    child_workflow_requests: tuple[BoundedInvestigationRequest, ...]
    payload: PayloadT

    _normalize_evidence = field_validator("evidence_ids", mode="after")(
        _normalized
    )
    _normalize_uncertainty = field_validator("uncertainty", mode="after")(
        _normalized
    )

    @model_validator(mode="after")
    def exact_evidence_and_status(self) -> OperationEnvelope[PayloadT]:
        nested: set[str] = set()
        for value in (
            self.claims,
            self.gaps,
            self.contradictions,
            self.graph_updates,
            self.child_workflow_requests,
            self.payload,
        ):
            nested.update(_nested_evidence(value))
        if set(self.evidence_ids) != nested:
            raise ValueError(
                "top-level evidence_ids must be exactly equal to nested evidence"
            )
        if self.status == "completed_with_gaps" and not self.gaps:
            raise ValueError("completed_with_gaps requires a typed gap")
        if (
            self.status in {"needs_more_context", "blocked_missing_evidence"}
            and not self.gaps
        ):
            raise ValueError(f"{self.status} requires a typed gap")
        return self


OPERATION_PAYLOAD_MODELS: dict[PaperAtlasOperationName, type[BaseModel]] = {
    "paper_walkthrough": PaperWalkthrough,
    "nearest_neighbor_search": NearestNeighborAnalysis,
    "ancestry_analysis": AncestryAnalysis,
    "competing_route_analysis": CompetingRouteAnalysis,
    "missing_evidence_search": MissingEvidenceAudit,
    "novelty_analysis": NoveltyAnalysis,
    "skeptical_critique": SkepticalCritique,
    "targeted_research": TargetedResearchRound,
    "opportunity_analysis": OpportunityAnalysis,
    "experiment_compilation": ExperimentCompilation,
    "synthesis": PaperAtlasSynthesis,
}


@lru_cache(maxsize=None)
def operation_envelope_model(
    operation: PaperAtlasOperationName,
) -> type[OperationEnvelope[BaseModel]]:
    payload_model = OPERATION_PAYLOAD_MODELS[operation]
    model = create_model(
        "".join(part.title() for part in operation.split("_")) + "Envelope",
        __base__=OperationEnvelope[payload_model],  # type: ignore[valid-type]
        operation_id=(Literal[operation], operation),  # type: ignore[valid-type]
    )
    return cast(type[OperationEnvelope[BaseModel]], model)


__all__ = [
    "AncestryAnalysis",
    "BoundedInvestigationRequest",
    "CompetingRoute",
    "CompetingRouteAnalysis",
    "EvidenceBoundClaim",
    "EvidenceBoundContradiction",
    "EvidenceGap",
    "ExperimentCompilation",
    "GraphObjectReference",
    "MissingEvidenceAudit",
    "NearestNeighborAnalysis",
    "NeighborAssessment",
    "NoveltyAnalysis",
    "OPERATION_PAYLOAD_MODELS",
    "OperationEnvelope",
    "OpportunityAnalysis",
    "OpportunityBlueprintBinding",
    "PaperAtlasSynthesis",
    "PaperWalkthrough",
    "SkepticalCritique",
    "TargetedResearchRound",
    "operation_envelope_model",
]
