from __future__ import annotations

from dataclasses import asdict, is_dataclass
from enum import StrEnum
from typing import Any, Literal, Protocol, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from getinfo.experiments.models import ExperimentBlueprint
from getinfo.paper_atlas.analysis_provenance import Task23ProducerReceipt
from getinfo.paper_atlas.contracts import digest
from getinfo.paper_atlas.lineage import LineageResult
from getinfo.paper_atlas.method_anatomy import MethodAnatomy, NoveltyDelta
from getinfo.paper_atlas.models import (
    PAPER_ATLAS_CURRENT_SCHEMA_VERSION,
    PaperAtlasArtifact,
)
from getinfo.paper_atlas.opportunities import OpportunityMiningResult
from getinfo.paper_atlas.relations import RelationMiningResult
from getinfo.paper_atlas.resolver import PaperIdentityResolution


_HEX_64 = r"^[a-f0-9]{64}$"
Task23Output = (
    PaperIdentityResolution
    | LineageResult
    | RelationMiningResult
    | MethodAnatomy
    | NoveltyDelta
    | OpportunityMiningResult
)


class StrictModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PaperAtlasSeedRef(StrictModel):
    atlas_id: str = Field(min_length=1)
    version: int | None = Field(default=None, ge=1)


class PaperAtlasAnalysisOutputKind(StrEnum):
    IDENTITY_RESOLUTION = "identity_resolution"
    LINEAGE = "lineage"
    RELATIONS = "relations"
    METHOD_ANATOMY = "method_anatomy"
    NOVELTY = "novelty"
    OPPORTUNITIES = "opportunities"


class PaperAtlasAnalysisOutputRef(StrictModel):
    kind: PaperAtlasAnalysisOutputKind
    output_id: str = Field(min_length=1)


class ExperimentBlueprintRef(StrictModel):
    blueprint_id: str = Field(min_length=1)


class CriticalEvidenceSelector(StrictModel):
    role: Literal[
        "abstract_problem",
        "method_architecture",
        "evaluation_results",
        "limitations",
    ]
    evidence_id: str | None = Field(default=None, min_length=1)
    negative_investigation_receipt_id: str | None = Field(
        default=None, min_length=1
    )

    @model_validator(mode="after")
    def exactly_one_selector(self) -> Self:
        if (self.evidence_id is None) == (
            self.negative_investigation_receipt_id is None
        ):
            raise ValueError("critical evidence requires exactly one selector")
        if (
            self.role != "limitations"
            and self.negative_investigation_receipt_id is not None
        ):
            raise ValueError("only limitations support a negative investigation")
        return self


class PaperAtlasBuildRequest(StrictModel):
    dossier_id: str = Field(min_length=1)
    focal_paper_id: str = Field(min_length=1)
    seed: PaperAtlasSeedRef
    analysis_outputs: tuple[PaperAtlasAnalysisOutputRef, ...]
    experiment_blueprints: tuple[ExperimentBlueprintRef, ...] = ()
    critical_evidence: tuple[CriticalEvidenceSelector, ...]

    @model_validator(mode="after")
    def exact_selectors(self) -> Self:
        kinds = tuple(item.kind for item in self.analysis_outputs)
        if len(kinds) != len(set(kinds)) or set(kinds) != set(
            PaperAtlasAnalysisOutputKind
        ):
            raise ValueError("exactly one selector for each Task 2/3 output is required")
        roles = tuple(item.role for item in self.critical_evidence)
        if len(roles) != len(set(roles)) or set(roles) != {
            "abstract_problem",
            "method_architecture",
            "evaluation_results",
            "limitations",
        }:
            raise ValueError("exactly one selector for each critical role is required")
        blueprint_ids = [item.blueprint_id for item in self.experiment_blueprints]
        if len(blueprint_ids) != len(set(blueprint_ids)):
            raise ValueError("experiment blueprint selectors must be unique")
        return self

    @property
    def request_sha256(self) -> str:
        return digest(self)


class AuthoritativeObjectRef(StrictModel):
    kind: str = Field(min_length=1)
    object_id: str = Field(min_length=1)
    content_sha256: str = Field(pattern=_HEX_64)
    authority_receipt_id: str | None = None
    authority_receipt_sha256: str | None = Field(
        default=None, pattern=_HEX_64
    )
    evidence_ids: tuple[str, ...]


class StoredPaperAtlasAnalysisOutput(StrictModel):
    output_id: str
    atlas_id: str
    source_atlas_version_id: str
    dossier_id: str
    focal_paper_id: str
    privacy_scope: str
    kind: PaperAtlasAnalysisOutputKind
    status: Literal["completed_validated", "completed_with_gaps"]
    payload_sha256: str = Field(pattern=_HEX_64)
    payload: Task23Output
    authority_issuer_id: str
    authority_attestation_sha256: str = Field(pattern=_HEX_64)
    identity_authority_receipt_sha256: str = Field(pattern=_HEX_64)
    producer_receipt: Task23ProducerReceipt
    created_at: str


class ResolvedAnalysisOutput(StrictModel):
    output_id: str
    kind: PaperAtlasAnalysisOutputKind
    status: Literal["completed_validated", "completed_with_gaps"]
    source_atlas_version_id: str
    payload_sha256: str = Field(pattern=_HEX_64)
    payload: Task23Output
    object_refs: tuple[AuthoritativeObjectRef, ...]
    producer_receipt_id: str
    producer_receipt_sha256: str = Field(pattern=_HEX_64)
    producer_execution_record_id: str
    producer_execution_record_sha256: str = Field(pattern=_HEX_64)
    canonical_source_root_sha256: str = Field(pattern=_HEX_64)


class ResolvedCriticalEvidence(StrictModel):
    role: str
    evidence_ids: tuple[str, ...]
    chunk_ids: tuple[str, ...]
    authority_receipt_sha256s: tuple[str, ...]
    negative_finding_claim_sha256: str | None = None


class AuthoritativeDependencySnapshot(StrictModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", arbitrary_types_allowed=True
    )

    seed_version_id: str
    seed_version: int
    seed_content_sha256: str = Field(pattern=_HEX_64)
    seed_artifact: PaperAtlasArtifact
    identity_receipt_sha256: str = Field(pattern=_HEX_64)
    outputs: tuple[ResolvedAnalysisOutput, ...]
    experiment_blueprints: tuple[ExperimentBlueprint, ...]
    critical_evidence: tuple[ResolvedCriticalEvidence, ...]
    repository_attestation_sha256: str = Field(pattern=_HEX_64)
    dependency_sha256: str = Field(pattern=_HEX_64)


class PaperAtlasDependencyAuthority(Protocol):
    def resolve(
        self,
        request: PaperAtlasBuildRequest,
        *,
        blackboard_sequence: int,
    ) -> AuthoritativeDependencySnapshot: ...


class InvestigationReceiptStore(Protocol):
    def load(self, receipt_id: str) -> object: ...

    @property
    def integrity_key(self) -> bytes: ...


_MODEL_BY_KIND: dict[PaperAtlasAnalysisOutputKind, type[BaseModel]] = {
    PaperAtlasAnalysisOutputKind.IDENTITY_RESOLUTION: PaperIdentityResolution,
    PaperAtlasAnalysisOutputKind.LINEAGE: LineageResult,
    PaperAtlasAnalysisOutputKind.RELATIONS: RelationMiningResult,
    PaperAtlasAnalysisOutputKind.METHOD_ANATOMY: MethodAnatomy,
    PaperAtlasAnalysisOutputKind.NOVELTY: NoveltyDelta,
    PaperAtlasAnalysisOutputKind.OPPORTUNITIES: OpportunityMiningResult,
}
_KIND_BY_MODEL = {model: kind for kind, model in _MODEL_BY_KIND.items()}


def analysis_output_kind(output: Task23Output) -> PaperAtlasAnalysisOutputKind:
    for model, kind in _KIND_BY_MODEL.items():
        if isinstance(output, model):
            return kind
    raise TypeError(f"unsupported Paper Atlas analysis output: {type(output)!r}")


def parse_analysis_output(
    kind: PaperAtlasAnalysisOutputKind,
    payload: object,
) -> Task23Output:
    return _MODEL_BY_KIND[kind].model_validate(payload)  # type: ignore[return-value]


def analysis_output_status(
    output: Task23Output,
) -> Literal["completed_validated", "completed_with_gaps"]:
    gaps = ()
    if isinstance(output, PaperIdentityResolution):
        gaps = (*output.alias_candidates, *output.unresolved_records)
    elif isinstance(output, LineageResult):
        gaps = (*output.candidate_edges, *output.conflicts)
    elif isinstance(output, RelationMiningResult):
        gaps = output.candidates
    elif isinstance(output, MethodAnatomy):
        gaps = (*output.missing_components, *output.blockers)
    elif isinstance(output, NoveltyDelta):
        gaps = output.blockers
    elif isinstance(output, OpportunityMiningResult):
        gaps = output.rejected
    return "completed_with_gaps" if gaps else "completed_validated"


def _scope(output: Task23Output) -> tuple[str | None, str | None, str | None]:
    if isinstance(output, PaperIdentityResolution):
        papers = output.canonical_papers
        return (
            papers[0].paper_id if len(papers) == 1 else None,
            None,
            papers[0].privacy_scope if len(papers) == 1 else None,
        )
    return (
        getattr(output, "focal_paper_id", None)
        or getattr(output, "focal_id", None)
        or getattr(output, "paper_id", None),
        getattr(output, "dossier_id", None),
        getattr(output, "privacy_scope", None),
    )


def authoritative_object_refs(
    output: Task23Output,
) -> tuple[AuthoritativeObjectRef, ...]:
    records: list[tuple[str, str, str, tuple[str, ...], str | None, str | None]] = []
    if isinstance(output, PaperIdentityResolution):
        records.extend(
            (
                "identity",
                item.paper_id,
                item.authority_receipt_sha256,
                item.evidence_ids,
                None,
                item.authority_receipt_sha256,
            )
            for item in output.canonical_papers
        )
    elif isinstance(output, LineageResult):
        records.extend(
            ("lineage_edge", item.relation_id, digest(item), item.evidence_ids, None, None)
            for item in output.factual_edges
        )
    elif isinstance(output, RelationMiningResult):
        records.extend(
            (
                "relation",
                item.relation_id,
                item.receipt_sha256,
                item.evidence_ids,
                item.authority_receipt_id,
                item.authority_receipt_sha256,
            )
            for item in output.relations
            if item.status == "accepted"
        )
    elif isinstance(output, MethodAnatomy):
        records.extend(
            ("method_component", item.component_id, item.component_sha256, item.evidence_ids, None, None)
            for item in output.components
        )
    elif isinstance(output, NoveltyDelta):
        records.extend(
            ("novelty", item.delta_id, item.delta_sha256, item.evidence_ids, item.authority_receipt_id, item.authority_receipt_sha256)
            for item in output.deltas
            if not item.blockers
        )
    elif isinstance(output, OpportunityMiningResult):
        records.extend(
            ("opportunity", item.opportunity_id, item.opportunity_sha256, item.evidence_ids, item.authority_receipt_id, item.authority_receipt_sha256)
            for item in output.accepted
            if item.status == "accepted" and not item.blockers
        )
    return tuple(
        sorted(
            (
                AuthoritativeObjectRef(
                    kind=kind,
                    object_id=object_id,
                    content_sha256=content_hash,
                    authority_receipt_id=receipt_id,
                    authority_receipt_sha256=receipt_hash,
                    evidence_ids=tuple(sorted(set(evidence_ids))),
                )
                for kind, object_id, content_hash, evidence_ids, receipt_id, receipt_hash in records
            ),
            key=lambda item: (item.kind, item.object_id, item.content_sha256),
        )
    )


class RepositoryPaperAtlasDependencyAuthority:
    def __init__(
        self,
        *,
        repository: object,
        blackboard: object,
        experiment_repository: object | None = None,
        investigation_receipt_store: InvestigationReceiptStore | None = None,
    ) -> None:
        from getinfo.paper_atlas.authority import RepositoryPaperAuthority
        from getinfo.paper_atlas.repository import PaperAtlasRepository

        if type(repository) is not PaperAtlasRepository:
            raise TypeError("dependency authority requires PaperAtlasRepository")
        authority = repository.validate_authority()
        if type(authority) is not RepositoryPaperAuthority:
            raise TypeError("dependency authority requires sealed repository authority")
        self.repository = repository
        self.authority = authority
        self.blackboard = blackboard
        self.experiment_repository = experiment_repository
        self.investigation_receipt_store = investigation_receipt_store

    def _critical(
        self,
        request: PaperAtlasBuildRequest,
        selector: CriticalEvidenceSelector,
        *,
        blackboard_sequence: int,
    ) -> ResolvedCriticalEvidence:
        if selector.evidence_id is not None:
            receipt = self.authority.get_receipt(selector.evidence_id)
            if (
                receipt is None
                or not receipt.authorized
                or receipt.dossier_id != request.dossier_id
                or receipt.subject_id != request.focal_paper_id
                or receipt.document_chunk_id is None
                or receipt.receipt_sha256 is None
            ):
                raise ValueError(f"critical evidence is not authoritative: {selector.role}")
            snapshot = self.blackboard.snapshot(
                request.dossier_id, sequence_no=blackboard_sequence
            )
            matched = [
                item
                for item in snapshot.observations
                if selector.evidence_id in item.evidence_ids
                and item.chunk_id == receipt.document_chunk_id
            ]
            if len(matched) != 1:
                raise ValueError("critical evidence does not match blackboard frontier")
            return ResolvedCriticalEvidence(
                role=selector.role,
                evidence_ids=(selector.evidence_id,),
                chunk_ids=(receipt.document_chunk_id,),
                authority_receipt_sha256s=(receipt.receipt_sha256,),
            )
        store = self.investigation_receipt_store
        if store is None:
            raise ValueError("negative investigation receipt store is unavailable")
        from getinfo.investigation.loop import audit_investigation_receipt

        investigation = store.load(
            str(selector.negative_investigation_receipt_id)
        )
        failures = audit_investigation_receipt(
            investigation, integrity_key=store.integrity_key
        )
        target = f"limitations:{request.focal_paper_id}"
        claims = [
            claim
            for claim in investigation.final_evidence.claims
            if claim.claim_type == "bounded_negative_finding"
            and claim.bounded_scope == target
            and claim.exhaustive_within_scope
        ]
        if (
            failures
            or investigation.dossier_id != request.dossier_id
            or investigation.status
            not in {"completed_validated", "completed_with_gaps"}
            or len(claims) != 1
        ):
            raise ValueError("negative investigation receipt is not authoritative")
        claim = claims[0]
        receipt_hash = digest(investigation.to_dict())
        return ResolvedCriticalEvidence(
            role=selector.role,
            evidence_ids=claim.supporting_evidence_ids,
            chunk_ids=(),
            authority_receipt_sha256s=(receipt_hash,),
            negative_finding_claim_sha256=digest(claim.to_dict()),
        )

    def resolve(
        self,
        request: PaperAtlasBuildRequest,
        *,
        blackboard_sequence: int,
    ) -> AuthoritativeDependencySnapshot:
        version = (
            self.repository.get_version(request.seed.atlas_id, request.seed.version)
            if request.seed.version is not None
            else self.repository.get_latest(request.seed.atlas_id)
        )
        seed = version.artifact
        if (
            seed.schema_version != PAPER_ATLAS_CURRENT_SCHEMA_VERSION
            or seed.dossier_id != request.dossier_id
            or seed.focal_paper_id != request.focal_paper_id
            or not any(item.id == request.focal_paper_id for item in seed.nodes)
        ):
            raise ValueError("seed atlas authority binding mismatch")
        identity = self.authority.get_identity_receipt(
            request.focal_paper_id,
            dossier_id=request.dossier_id,
            privacy_scope=seed.privacy_scope,
        )
        if identity is None:
            raise ValueError("blocked_unresolved_identity")
        resolved: list[ResolvedAnalysisOutput] = []
        for selector in request.analysis_outputs:
            from getinfo.paper_atlas.repository import PaperAtlasNotFound

            try:
                stored = self.repository.get_analysis_output(
                    selector.output_id,
                    source_atlas_version_id=version.id,
                )
            except PaperAtlasNotFound as exc:
                raise ValueError(
                    "analysis output source version mismatch"
                ) from exc
            focal, dossier, privacy = _scope(stored.payload)
            if (
                stored.source_atlas_version_id != version.id
                or stored.producer_receipt.source_atlas_version_id
                != version.id
            ):
                raise ValueError("analysis output source version mismatch")
            if (
                stored.kind != selector.kind
                or stored.atlas_id != seed.id
                or stored.dossier_id != request.dossier_id
                or stored.focal_paper_id != request.focal_paper_id
                or stored.privacy_scope != seed.privacy_scope
                or (focal is not None and focal != request.focal_paper_id)
                or (dossier is not None and dossier != request.dossier_id)
                or (privacy is not None and privacy != seed.privacy_scope)
                or stored.identity_authority_receipt_sha256
                != identity.authority_receipt_sha256
                or stored.producer_receipt.focal_identity_receipt_sha256
                != identity.authority_receipt_sha256
            ):
                raise ValueError("analysis output authority binding mismatch")
            resolved.append(
                ResolvedAnalysisOutput(
                    output_id=stored.output_id,
                    kind=stored.kind,
                    status=stored.status,
                    source_atlas_version_id=stored.source_atlas_version_id,
                    payload_sha256=stored.payload_sha256,
                    payload=stored.payload,
                    object_refs=authoritative_object_refs(stored.payload),
                    producer_receipt_id=(
                        stored.producer_receipt.record_id
                    ),
                    producer_receipt_sha256=digest(
                        stored.producer_receipt
                    ),
                    producer_execution_record_id=(
                        stored.producer_receipt.execution_record_id
                    ),
                    producer_execution_record_sha256=(
                        stored.producer_receipt.execution_record_sha256
                    ),
                    canonical_source_root_sha256=(
                        stored.producer_receipt.canonical_source_root_sha256
                    ),
                )
            )
        blueprints: list[ExperimentBlueprint] = []
        for selector in request.experiment_blueprints:
            if self.experiment_repository is None:
                raise ValueError("experiment repository is unavailable")
            blueprint = self.experiment_repository.load_blueprint(
                selector.blueprint_id
            )
            if (
                blueprint.dossier_id != request.dossier_id
                or not set(blueprint.evidence_ids)
            ):
                raise ValueError("experiment blueprint authority binding mismatch")
            blueprints.append(blueprint)
        critical = tuple(
            self._critical(
                request,
                selector,
                blackboard_sequence=blackboard_sequence,
            )
            for selector in request.critical_evidence
        )
        attestation_hash = self.authority.repository_attestation.attestation_sha256
        dependency_payload = {
            "seed_version_id": version.id,
            "seed_version": version.version,
            "seed_content_sha256": version.content_sha256,
            "identity_receipt_sha256": identity.authority_receipt_sha256,
            "outputs": resolved,
            "experiment_blueprints": [
                asdict(item) if is_dataclass(item) else item for item in blueprints
            ],
            "critical_evidence": critical,
            "repository_attestation_sha256": attestation_hash,
        }
        return AuthoritativeDependencySnapshot(
            seed_artifact=seed,
            seed_version_id=version.id,
            seed_version=version.version,
            seed_content_sha256=version.content_sha256,
            identity_receipt_sha256=identity.authority_receipt_sha256,
            outputs=tuple(resolved),
            experiment_blueprints=tuple(blueprints),
            critical_evidence=critical,
            repository_attestation_sha256=attestation_hash,
            dependency_sha256=digest(dependency_payload),
        )


__all__ = [
    "AuthoritativeDependencySnapshot",
    "AuthoritativeObjectRef",
    "CriticalEvidenceSelector",
    "ExperimentBlueprintRef",
    "PaperAtlasAnalysisOutputKind",
    "PaperAtlasAnalysisOutputRef",
    "PaperAtlasBuildRequest",
    "PaperAtlasDependencyAuthority",
    "PaperAtlasSeedRef",
    "RepositoryPaperAtlasDependencyAuthority",
    "ResolvedAnalysisOutput",
    "ResolvedCriticalEvidence",
    "StoredPaperAtlasAnalysisOutput",
    "Task23Output",
    "analysis_output_kind",
    "analysis_output_status",
    "authoritative_object_refs",
    "parse_analysis_output",
]
