from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from getinfo.dossiers.repository import SQLDossierRepository
from getinfo.experiments.persistence import ExperimentLifecycleRepository
from getinfo.experiments.serialization import blueprint_to_dict
from getinfo.harness.blackboard import ResearchBlackboard
from getinfo.harness.contracts import Observation
from getinfo.paper_atlas.builder import (
    PaperAtlasBuildRequestFactory,
    PaperAtlasBuilder,
    PaperAtlasProductionComposition,
)
from getinfo.paper_atlas.authority import PAPER_METHOD_COMPONENT_TYPES
from getinfo.paper_atlas.contracts import digest
from getinfo.paper_atlas.dependencies import (
    ExperimentBlueprintRef,
    PaperAtlasAnalysisOutputKind,
    PaperAtlasAnalysisOutputRef,
    PaperAtlasBuildRequest,
    PaperAtlasSeedRef,
    RepositoryPaperAtlasDependencyAuthority,
)
from getinfo.paper_atlas.integrity import (
    content_sha256,
    lineage_source_assertion_payload,
    relation_pair_assertion_payload,
)
from getinfo.paper_atlas.method_anatomy import (
    MethodAnatomyExtractor,
)
from getinfo.paper_atlas.models import (
    PAPER_ATLAS_CURRENT_SCHEMA_VERSION,
    PaperAtlasArtifact,
)
from getinfo.paper_atlas.opportunities import OpportunityAnalyzer
from getinfo.paper_atlas.projection_records import (
    parse_task4_projection_records,
)
from getinfo.paper_atlas.repository import (
    PaperAtlasRepository,
    _artifact_json,
    _artifact_sha256,
    _canonical_artifact,
)
from getinfo.paper_atlas.resolver import (
    PaperIdentityResolver,
    paper_identity_claim_payload,
)
from getinfo.paper_atlas.source_corroboration import (
    SourceCorroborationEvaluator,
)
from getinfo.paper_atlas.task23_producer import Task23ProducerExecutor

from ._builder_support import current_seed_atlas
from .authority_test_support import (
    AuthorityHarness,
    issue_method_chunks,
    issue_neighbor_relation,
    model_invocation_provenance,
    opportunity_claim,
)
from .task4_test_support import (
    EVIDENCE_IDS,
    KEY,
    FakeClock,
    FakeDriver,
    NullBroker,
    _blueprint,
    policy,
    registry,
    utcnow,
)


FIXTURES = Path(__file__).parents[1] / "fixtures" / "paper_atlas"


class TrustedRequestFactory(PaperAtlasBuildRequestFactory):
    def __init__(self, request: PaperAtlasBuildRequest) -> None:
        self.request = request
        self.calls = 0

    def create(
        self,
        dossier_id: str,
        focal_paper_id: str,
    ) -> PaperAtlasBuildRequest:
        self.calls += 1
        if (
            dossier_id != self.request.dossier_id
            or focal_paper_id != self.request.focal_paper_id
        ):
            raise ValueError("trusted request scope mismatch")
        return self.request


def _identity_record() -> dict[str, object]:
    return {
        "record_id": "record-round17-focus",
        "source": "round17",
        "title": "Verifier-Guided Search for Reliable Research Agents",
        "authors": ["Ada Example"],
        "publication_date": "2024-01-01",
        "external_ids": {"doi": "10.5555/round17-focus"},
        "evidence_ids": ["identity-round17-focus"],
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
    }


def _identity_resolution(harness: AuthorityHarness):
    record = _identity_record()
    harness.issue(
        "identity-round17-focus",
        purpose="identity",
        kind="paper_record",
        subject_id=str(record["record_id"]),
        object_id=str(record["record_id"]),
        predicate="paper_identity",
        claim_payload=paper_identity_claim_payload(record),
    )
    return PaperIdentityResolver(authority=harness.authority).resolve(
        (record,),
        evidence=harness.authority,
    )


def _opportunity_raw() -> dict[str, object]:
    fixture = json.loads(
        (FIXTURES / "research_opportunity.json").read_text(encoding="utf-8")
    )
    return {
        **dict(fixture["opportunity"]),
        "opportunity_id": "opportunity-a",
        "evidence_ids": list(EVIDENCE_IDS),
    }


def _seed_for_authority(
    *,
    focal_paper_id: str,
    source_document_id: str,
    comparison_paper_id: str,
    comparison_document_id: str,
    comparison_evidence_id: str,
) -> PaperAtlasArtifact:
    base = current_seed_atlas()
    focal = base.nodes[0].model_copy(
        update={
            "id": focal_paper_id,
            "entity_id": focal_paper_id,
            "document_id": source_document_id,
            "evidence_ids": ("ev-a",),
        }
    )
    comparison = focal.model_copy(
        update={
            "id": comparison_paper_id,
            "label": "Planner-Only Search Baseline",
            "entity_id": comparison_paper_id,
            "document_id": comparison_document_id,
            "evidence_ids": (comparison_evidence_id,),
        }
    )
    return base.model_copy(
        update={
            "focal_paper_id": focal_paper_id,
            "nodes": (focal, comparison),
        }
    )


def _store_blueprint(
    harness: AuthorityHarness,
    blueprint: object,
) -> None:
    payload = blueprint_to_dict(blueprint)  # type: ignore[arg-type]
    now = "2026-07-27T00:00:00Z"
    harness.connection.execute(
        """
        INSERT INTO experiment_blueprints
          (id, topic_id, research_idea_id, tier, experiment_type, title,
           status, dataset, code_plan, compute_estimate, evaluation_metric,
           falsification_criteria, blueprint_json, created_at, updated_at)
        VALUES (?, 'topic-task4', NULL, ?, 'strict_snapshot_bound', ?,
                'candidate', ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            blueprint.blueprint_id,  # type: ignore[attr-defined]
            blueprint.tier,  # type: ignore[attr-defined]
            "Round17 strict Task 4 blueprint",
            blueprint.dataset.name,  # type: ignore[attr-defined]
            blueprint.candidate.variant_id,  # type: ignore[attr-defined]
            json.dumps(
                blueprint.budget.__dict__,  # type: ignore[attr-defined]
                sort_keys=True,
            ),
            ", ".join(
                item.name for item in blueprint.metrics  # type: ignore[attr-defined]
            ),
            blueprint.falsification_rule,  # type: ignore[attr-defined]
            json.dumps(
                {
                    "schema_version": 2,
                    "kind": "strict_experiment_blueprint",
                    "blueprint": payload,
                },
                sort_keys=True,
                separators=(",", ":"),
            ),
            now,
            now,
        ),
    )
    harness.connection.commit()


def _method_chunks(
    focal_paper_id: str,
    comparison_paper_id: str,
) -> tuple[dict[str, object], ...]:
    chunks: list[dict[str, object]] = []
    for index, component_type in enumerate(PAPER_METHOD_COMPONENT_TYPES):
        for label, paper_id, method in (
            (
                "focus",
                focal_paper_id,
                "planner with verifier-guided search",
            ),
            (
                "comparison",
                comparison_paper_id,
                "planner-only search",
            ),
        ):
            chunks.append(
                {
                    "id": f"round17-{label}-{component_type}",
                    "paper_id": paper_id,
                    "component_type": component_type,
                    "chunk_index": index,
                    "text": (
                        f"The {component_type} uses {method} under a "
                        "fixed evaluation contract."
                    ),
                    "dossier_id": "dossier-paper",
                    "privacy_scope": "public",
                    "kind": "document_chunk",
                    "authorized": True,
                }
            )
    return tuple(chunks)


def _evidence_backed_producer_inputs(
    *,
    harness: AuthorityHarness,
    focal_paper_id: str,
    comparison_paper_id: str,
    opportunity_raw: dict[str, object],
    as_of: dt.datetime,
) -> dict[PaperAtlasAnalysisOutputKind, dict[str, object]]:
    lineage_receipt = harness.issue(
        "round17-lineage-source",
        purpose="lineage",
        kind="citation_record",
        subject_id=focal_paper_id,
        object_id=comparison_paper_id,
        predicate="cites",
        claim_payload=lineage_source_assertion_payload(
            subject_id=focal_paper_id,
            object_id=comparison_paper_id,
            predicate="cites",
            direction_policy="citation_direction",
            observation=(
                "The focal paper cites the planner-only baseline."
            ),
        ),
    )
    lineage_papers = (
        {
            "paper_id": focal_paper_id,
            "publication_date": "2024-01-01",
        },
        {
            "paper_id": comparison_paper_id,
            "publication_date": "2023-01-01",
        },
    )
    lineage_relations = (
        {
            "relation_id": "round17-lineage-edge",
            "source_id": focal_paper_id,
            "target_id": comparison_paper_id,
            "relation": "cites",
            "evidence_ids": [lineage_receipt.id],
        },
    )

    chunks = _method_chunks(focal_paper_id, comparison_paper_id)
    issue_method_chunks(harness, chunks)
    relation_receipt_id = issue_neighbor_relation(
        harness,
        focal_id=focal_paper_id,
        neighbor_id=comparison_paper_id,
        receipt_id="round17-semantic-neighbor",
    )
    replication_claim = relation_pair_assertion_payload(
        subject_id=focal_paper_id,
        object_id=comparison_paper_id,
        predicate="replicates",
        observation="The focal evaluation explicitly replicates the comparison.",
    )
    replication_receipt = harness.issue(
        "round17-explicit-replication",
        purpose="relation",
        kind="paper_record",
        subject_id=focal_paper_id,
        object_id=comparison_paper_id,
        predicate="replicates",
        claim_payload=replication_claim,
    )
    relation_evidence = {
        "id": replication_receipt.id,
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "kind": "paper_record",
        "authorized": True,
        "paper_ids": [focal_paper_id, comparison_paper_id],
        "predicate": "replicates",
        "content": replication_claim,
        "content_sha256": content_sha256(replication_claim),
    }
    relation_corpus = {
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "paper_ids": [focal_paper_id, comparison_paper_id],
        "evidence": [relation_evidence],
        "explicit_relations": [
            {
                "source_id": focal_paper_id,
                "target_id": comparison_paper_id,
                "relation": "replicates",
                "evidence_ids": [replication_receipt.id],
            },
        ],
    }
    return {
        PaperAtlasAnalysisOutputKind.IDENTITY_RESOLUTION: {
            "records": [_identity_record()],
            "dossier_id": "dossier-paper",
            "privacy_scope": "public",
        },
        PaperAtlasAnalysisOutputKind.LINEAGE: {
            "focal_paper_id": focal_paper_id,
            "papers": list(lineage_papers),
            "relations": list(lineage_relations),
            "dossier_id": "dossier-paper",
            "privacy_scope": "public",
        },
        PaperAtlasAnalysisOutputKind.RELATIONS: {
            "focal_id": focal_paper_id,
            "corpus": relation_corpus,
        },
        PaperAtlasAnalysisOutputKind.METHOD_ANATOMY: {
            "paper_id": focal_paper_id,
            "chunks": list(chunks),
            "dossier_id": "dossier-paper",
            "privacy_scope": "public",
        },
        PaperAtlasAnalysisOutputKind.NOVELTY: {
            "focal_id": focal_paper_id,
            "neighbor_ids": [comparison_paper_id],
            "chunks": list(chunks),
            "dossier_id": "dossier-paper",
            "privacy_scope": "public",
            "neighbor_relation_receipt_ids": {
                comparison_paper_id: relation_receipt_id,
            },
        },
        PaperAtlasAnalysisOutputKind.OPPORTUNITIES: {
            "candidates": [opportunity_raw],
            "structural_evidence": [],
            "evidence": [],
            "dossier_id": "dossier-paper",
            "privacy_scope": "public",
            "as_of": as_of.isoformat(),
        },
    }


class RealAuthorityBuilderFixture:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp_path = tmp_path
        self.harness = AuthorityHarness()
        identity = _identity_resolution(self.harness)
        self.focal_paper_id = identity.canonical_papers[0].paper_id

        opportunity_raw = _opportunity_raw()
        receipts = []
        for evidence_id in EVIDENCE_IDS:
            receipts.append(
                self.harness.issue(
                    evidence_id,
                    purpose="opportunity",
                    kind="document_chunk",
                    subject_id=self.focal_paper_id,
                    object_id=str(opportunity_raw["opportunity_id"]),
                    predicate=str(opportunity_raw["source_kind"]),
                    claim_payload=opportunity_claim(opportunity_raw),
                    canonical_work_id=f"round17-work-{evidence_id}",
                )
            )

        self.blackboard = ResearchBlackboard(tmp_path / "blackboard")
        for evidence_id, receipt in zip(EVIDENCE_IDS, receipts, strict=True):
            self.blackboard.ensure_observation(
                Observation(
                    dossier_id="dossier-paper",
                    observation_id=f"round17-observation-{evidence_id}",
                    evidence_ids=(evidence_id,),
                    chunk_id=str(receipt.document_chunk_id),
                    text=f"Independent retained source {evidence_id}.",
                    source_ref=f"https://round17.example/{evidence_id}",
                    observation_type="document_chunk",
                )
            )

        self.repository = PaperAtlasRepository(
            self.harness.connection,
            dialect="sqlite",
            authority=self.harness.authority,
        )
        comparison_paper_id = self.harness.canonical_paper(
            "round17-comparison"
        )
        comparison_identity = self.harness.authority.get_receipt(
            "identity-round17-comparison"
        )
        assert comparison_identity is not None
        self.seed = _seed_for_authority(
            focal_paper_id=self.focal_paper_id,
            source_document_id=str(receipts[0].source_document_id),
            comparison_paper_id=comparison_paper_id,
            comparison_document_id=str(
                comparison_identity.source_document_id
            ),
            comparison_evidence_id=comparison_identity.id,
        )
        self.seed_version = self.repository.save(self.seed)

        as_of = dt.datetime(2026, 7, 27, tzinfo=dt.UTC)
        opportunity_raw["generation_provenance"] = (
            model_invocation_provenance(
                "round17-task4-opportunity",
                harness=self.harness,
                raw=opportunity_raw,
                as_of=as_of,
            )
        )
        self.opportunity = OpportunityAnalyzer(
            authority=self.harness.authority
        ).normalize_opportunity(
            opportunity_raw,
            evidence=[],
            dossier_id="dossier-paper",
            privacy_scope="public",
            as_of=as_of,
        )
        assert self.opportunity.status == "accepted"

        self.blueprint = _blueprint()
        _store_blueprint(self.harness, self.blueprint)
        self.experiment_repository = ExperimentLifecycleRepository(
            self.harness.connection
        )

        producer_inputs = _evidence_backed_producer_inputs(
            harness=self.harness,
            focal_paper_id=self.focal_paper_id,
            comparison_paper_id=comparison_paper_id,
            opportunity_raw=opportunity_raw,
            as_of=as_of,
        )
        self.producer_inputs = producer_inputs
        producer_executor = Task23ProducerExecutor(repository=self.repository)
        selectors = []
        for kind in PaperAtlasAnalysisOutputKind:
            stored = producer_executor.execute_and_register(
                invocation_id=f"round17-{kind.value}",
                atlas_id=self.seed.id,
                source_atlas_version_id=self.seed_version.id,
                output_kind=kind,
                input_payload=producer_inputs[kind],
            )
            selectors.append(
                PaperAtlasAnalysisOutputRef(
                    kind=kind,
                    output_id=stored.output_id,
                )
            )

        self.request = PaperAtlasBuildRequest(
            dossier_id="dossier-paper",
            focal_paper_id=self.focal_paper_id,
            seed=PaperAtlasSeedRef(
                atlas_id=self.seed.id,
                version=self.seed_version.version,
            ),
            analysis_outputs=tuple(selectors),
            experiment_blueprints=(
                ExperimentBlueprintRef(
                    blueprint_id=self.blueprint.blueprint_id
                ),
            ),
            critical_evidence=tuple(
                {
                    "role": role,
                    "evidence_id": EVIDENCE_IDS[index % 2],
                }
                for index, role in enumerate(
                    (
                        "abstract_problem",
                        "method_architecture",
                        "evaluation_results",
                        "limitations",
                    )
                )
            ),
        )
        self.dependency_authority = (
            RepositoryPaperAtlasDependencyAuthority(
                repository=self.repository,
                blackboard=self.blackboard,
                experiment_repository=self.experiment_repository,
            )
        )
        self.dossier_repository = SQLDossierRepository(
            self.harness.connection,
            dialect="sqlite",
        )
        self.corroboration = SourceCorroborationEvaluator(
            evidence_authority=self.harness.authority,
            dossier_repository=self.dossier_repository,
        )
        self.driver = FakeDriver(
            authority=self.harness.authority,
            opportunity=self.opportunity,
            blueprint=self.blueprint,
        )

    def builder(
        self,
        *,
        request_factory: PaperAtlasBuildRequestFactory | None = None,
    ) -> PaperAtlasBuilder:
        composition = PaperAtlasProductionComposition.create(
            blackboard=self.blackboard,
            repository=self.repository,
            dependency_authority=self.dependency_authority,
            evidence_authority=self.harness.authority,
            dossier_repository=self.dossier_repository,
            corroboration_evaluator=self.corroboration,
        )
        return PaperAtlasBuilder(
            state_dir=self.tmp_path / "builder",
            gateway_state_dir=self.tmp_path / "gateway",
            composition=composition,
            model_registry=registry(self.driver),
            tool_broker=NullBroker(),
            integrity_key=KEY,
            request_factory=request_factory,
            clock=FakeClock(),
            utcnow=utcnow,
        )

    def close(self) -> None:
        self.harness.close()


@pytest.fixture
def real_builder(tmp_path: Path):
    fixture = RealAuthorityBuilderFixture(tmp_path)
    try:
        yield fixture
    finally:
        fixture.close()


def _store_legacy_seed(
    fixture: RealAuthorityBuilderFixture,
) -> PaperAtlasArtifact:
    legacy = fixture.seed.model_copy(
        update={
            "id": "atlas-builder-round17-legacy",
            "schema_version": 1,
        }
    )
    canonical = _canonical_artifact(legacy)
    payload_json = _artifact_json(canonical)
    fixture.harness.connection.execute(
        """
        INSERT INTO paper_atlases
          (id, dossier_id, focal_paper_id, privacy_scope, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            canonical.id,
            canonical.dossier_id,
            canonical.focal_paper_id,
            canonical.privacy_scope,
            canonical.created_at.isoformat(),
        ),
    )
    fixture.harness.connection.execute(
        """
        INSERT INTO paper_atlas_versions
          (id, atlas_id, version, schema_version, payload_json,
           payload_sha256, created_at)
        VALUES ('paper-atlas-version-round17-legacy', ?, 1, 1, ?, ?, ?)
        """,
        (
            canonical.id,
            payload_json,
            _artifact_sha256(payload_json),
            canonical.created_at.isoformat(),
        ),
    )
    fixture.harness.connection.commit()
    return fixture.repository.get_latest(canonical.id).artifact


def test_public_builder_persists_authority_resolved_task4_projection_in_sqlite(
    real_builder: RealAuthorityBuilderFixture,
) -> None:
    receipt = real_builder.builder().build(
        real_builder.request,
        policy(),
    )

    stored = real_builder.repository.get_latest(real_builder.seed.id)
    records = parse_task4_projection_records(stored.artifact)
    assert receipt.status == "completed_validated"
    assert real_builder.driver.calls == 12
    assert stored.version == 2
    assert stored.artifact.schema_version == PAPER_ATLAS_CURRENT_SCHEMA_VERSION
    assert records is not None
    assert len(records.research.accepted_operations) == len(
        receipt.completed_operations
    ) == 12
    assert len(stored.artifact.opportunity_hypotheses) == 1
    assert len(stored.artifact.experiment_paths) == 1


def test_public_positional_builder_uses_only_trusted_repository_request_factory(
    real_builder: RealAuthorityBuilderFixture,
) -> None:
    factory = TrustedRequestFactory(real_builder.request)
    receipt = real_builder.builder(request_factory=factory).build(
        "dossier-paper",
        real_builder.focal_paper_id,
        policy(),
    )

    assert receipt.status == "completed_validated"
    assert factory.calls == 1
    assert real_builder.driver.calls == 12
    assert real_builder.repository.get_latest(real_builder.seed.id).version == 2


def test_public_builder_treats_legacy_task4_state_as_diagnostic_only(
    real_builder: RealAuthorityBuilderFixture,
) -> None:
    legacy = _store_legacy_seed(real_builder)
    request = real_builder.request.model_copy(
        update={
            "seed": PaperAtlasSeedRef(
                atlas_id=legacy.id,
                version=1,
            )
        }
    )

    with pytest.raises(ValueError, match="seed atlas authority binding"):
        real_builder.builder().build(request, policy())

    assert real_builder.driver.calls == 0
    assert real_builder.repository.get_latest(legacy.id).version == 1
