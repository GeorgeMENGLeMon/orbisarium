from __future__ import annotations

import datetime as dt
import hashlib
import json
import tempfile
import uuid
from pathlib import Path
from typing import Any, Literal, Mapping

import pytest

from getinfo.harness.invocation_journal import GovernedInvocationJournal
from getinfo.paper_atlas.authority import RepositoryPaperAuthority
from getinfo.paper_atlas.authority_models import (
    EvidenceAuthorityIntegrityError,
)
from getinfo.paper_atlas.integrity import canonical_json, content_sha256
from getinfo.paper_atlas.method_anatomy import NoveltyAnalyzer
from getinfo.paper_atlas.models import (
    PaperAtlasArtifact,
    PaperAtlasNoveltyDelta,
    PaperAtlasOpportunityHypothesis,
    PaperNode,
)
from getinfo.paper_atlas.opportunities import (
    OpportunityAnalyzer,
    opportunity_structural_source_payload,
)
from getinfo.paper_atlas.repository import (
    PaperAtlasIntegrityError,
    PaperAtlasRepository,
)
from getinfo.paper_atlas.resolver import (
    PaperIdentityResolver,
    paper_identity_claim_payload,
)
from getinfo.storage.migration_runner import apply_migrations
from tests.paper_atlas.authority_test_support import (
    AuthorityHarness,
    genuine_source_claim,
    issue_method_chunks,
    issue_neighbor_relation,
    model_invocation_provenance,
    opportunity_claim,
)


FIXTURES = Path(__file__).parents[1] / "fixtures" / "paper_atlas"
AS_OF = dt.datetime(2026, 7, 27, tzinfo=dt.UTC)


class _PostgresAuthorityHarness:
    def __init__(self, database_url: str) -> None:
        psycopg = pytest.importorskip("psycopg")
        self.schema = f"paper_round15_{uuid.uuid4().hex[:12]}"
        self.connection = psycopg.connect(database_url)
        with self.connection.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{self.schema}"')
            cursor.execute(f'SET search_path TO "{self.schema}"')
        self.connection.commit()
        apply_migrations(self.connection)
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO research_dossiers
                  (id, slug, title, thesis, status, maturity, priority,
                   privacy_scope, primary_topic_id, version, created_at,
                   updated_at, raw_json)
                VALUES
                  ('dossier-paper', 'dossier-paper', 'Paper dossier',
                   'Round 15 PostgreSQL authority tests', 'investigating',
                   'researching', 'p0', 'public', NULL, 1,
                   '2026-07-27T00:00:00Z',
                   '2026-07-27T00:00:00Z', '{}')
                """
            )
        self.connection.commit()
        self._journal_directory = tempfile.TemporaryDirectory(
            prefix="paper-atlas-round15-postgres-"
        )
        self.invocation_journal = GovernedInvocationJournal(
            f"{self._journal_directory.name}/invocations.jsonl",
            b"paper-atlas-round15-postgres-journal-key",
        )
        self.authority = RepositoryPaperAuthority(
            self.connection,
            dialect="postgres",
            issuer_id="paper-atlas-round15-postgres",
            signing_key=b"paper-atlas-round15-postgres-authority-key",
            invocation_journal=self.invocation_journal,
        )
        self._position = 0

    def close(self) -> None:
        try:
            self.connection.rollback()
            with self.connection.cursor() as cursor:
                cursor.execute("SET search_path TO public")
                cursor.execute(
                    f'DROP SCHEMA IF EXISTS "{self.schema}" CASCADE'
                )
            self.connection.commit()
        finally:
            self.connection.close()
            self._journal_directory.cleanup()

    def issue(
        self,
        receipt_id: str,
        *,
        purpose: str,
        kind: str,
        subject_id: str,
        object_id: str,
        predicate: str,
        claim_payload: Mapping[str, Any],
        canonical_work_id: str | None = None,
    ) -> object:
        self._position += 1
        suffix = hashlib.sha256(
            receipt_id.encode("utf-8")
        ).hexdigest()[:20]
        document_id = f"round15-pg-document-{suffix}"
        chunk_id = (
            object_id
            if purpose == "method_anatomy"
            else f"round15-pg-chunk-{suffix}"
        )
        source_evidence_id = f"round15-pg-source-{suffix}"
        extraction_id = f"round15-pg-extraction-{suffix}"
        source_text, source_bindings, extraction_contract = (
            genuine_source_claim(
                purpose=purpose,
                claim_payload=claim_payload,
            )
        )
        source_hash = content_sha256(source_text)
        source_url = f"https://example.test/round15/postgres/{suffix}"
        now = f"2026-07-27T00:00:{self._position:02d}Z"
        governed_source_id = f"round15-pg-governed-source-{suffix}"
        governed_document_id = f"round15-pg-governed-document-{suffix}"
        governed_version_id = f"round15-pg-governed-version-{suffix}"
        capture_id = f"round15-pg-capture-{suffix}"
        anchor_id = f"round15-pg-anchor-{suffix}"
        admission = {
            "source_id": governed_source_id,
            "target_status": "canonical_verified",
            "trust_ceiling": "primary",
            "quality": {"authority": 1.0, "originality": 1.0},
            "blockers": [],
            "reasons": ["round15 fixture is an admitted original source"],
            "identity": {
                "identity_key": source_url,
                "canonical_url": source_url,
                "verified": True,
                "independent_evidence_count": 1,
                "evidence_ids": [capture_id],
                "conflicts": [],
            },
        }
        with self.connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO source_documents
                  (id, source_url, title, source_type, privacy_scope,
                   license_status, extraction_method, raw_json, created_at,
                   updated_at)
                VALUES (%s, %s, %s, 'paper', 'public',
                        'private_review_required', 'round15-postgres',
                        '{}', %s, %s)
                """,
                (document_id, source_url, receipt_id, now, now),
            )
            cursor.execute(
                """
                INSERT INTO document_chunks
                  (id, document_id, chunk_index, block_ids_json, text,
                   char_count, content_hash, raw_json, created_at)
                VALUES (%s, %s, 0, '[]', %s, %s, %s, '{}', %s)
                """,
                (
                    chunk_id,
                    document_id,
                    source_text,
                    len(source_text),
                    source_hash,
                    now,
                ),
            )
            cursor.execute(
                """
                INSERT INTO dossier_evidence
                  (id, dossier_id, evidence_id, evidence_type, ref_type,
                   ref_id, source_document_id, document_chunk_id,
                   relation_type, claim_type, confidence, privacy_scope,
                   position, added_at, raw_json)
                VALUES (%s, 'dossier-paper', %s, 'document',
                        'source_document', %s, %s, %s, 'supports', 'fact',
                        1.0, 'public', %s, %s, '{}')
                """,
                (
                    f"round15-pg-dossier-evidence-{suffix}",
                    source_evidence_id,
                    document_id,
                    document_id,
                    chunk_id,
                    self._position,
                    now,
                ),
            )
            cursor.execute(
                """
                INSERT INTO source_universe_sources
                  (id, identity_key, display_name, source_type, canonical_url,
                   lifecycle_status, trust_ceiling, parent_entity_id,
                   privacy_scope, quality_json, admission_json,
                   refresh_policy_json, created_at, updated_at, raw_json)
                VALUES (%s, %s, %s, 'paper', %s, 'canonical_verified',
                        'primary', NULL, 'public', %s, %s, '{}', %s, %s,
                        '{}')
                """,
                (
                    governed_source_id,
                    source_url,
                    receipt_id,
                    source_url,
                    canonical_json(admission["quality"]),
                    canonical_json(admission),
                    now,
                    now,
                ),
            )
            cursor.execute(
                """
                INSERT INTO source_capture_receipts_v2
                  (id, source_id, success, captured_at, method,
                   content_sha256, body_bytes, status_code, error_type,
                   privacy_scope, raw_json)
                VALUES (%s, %s, 1, %s, 'round15-postgres', %s, %s, 200,
                        NULL, 'public', '{}')
                """,
                (
                    capture_id,
                    governed_source_id,
                    now,
                    source_hash,
                    len(source_text.encode("utf-8")),
                ),
            )
            cursor.execute(
                """
                INSERT INTO source_document_records_v2
                  (id, canonical_url, source_id, title, author, publisher,
                   privacy_scope, rights_basis, created_at, updated_at,
                   raw_json)
                VALUES (%s, %s, %s, %s, NULL, 'round15 fixture',
                        'public', 'private_review_required', %s, %s, '{}')
                """,
                (
                    governed_document_id,
                    source_url,
                    governed_source_id,
                    receipt_id,
                    now,
                    now,
                ),
            )
            cursor.execute(
                """
                INSERT INTO source_document_versions_v2
                  (id, document_id, version_number, content_sha256,
                   semantic_sha256, object_path, content_type, byte_count,
                   capture_method, captured_at, privacy_scope, rights_basis,
                   raw_json)
                VALUES (%s, %s, 1, %s, %s, %s, 'text/plain', %s,
                        'round15-postgres', %s, 'public',
                        'private_review_required', '{}')
                """,
                (
                    governed_version_id,
                    governed_document_id,
                    source_hash,
                    source_hash,
                    f"fixtures/paper_atlas/{governed_version_id}.txt",
                    len(source_text.encode("utf-8")),
                    now,
                ),
            )
            cursor.execute(
                """
                INSERT INTO source_passage_anchors_v2
                  (id, document_id, version_id, representation_id,
                   anchor_key, block_index, block_type, start_offset,
                   end_offset, text_sha256, preview_text, created_at,
                   raw_json)
                VALUES (%s, %s, %s, NULL, %s, 0, 'paragraph', 0, %s, %s,
                        %s, %s, '{}')
                """,
                (
                    anchor_id,
                    governed_document_id,
                    governed_version_id,
                    chunk_id,
                    len(source_text),
                    source_hash,
                    source_text,
                    now,
                ),
            )
        self.connection.commit()
        self.authority.register_source_extraction(
            extraction_id=extraction_id,
            dossier_id="dossier-paper",
            privacy_scope="public",
            purpose=purpose,
            kind=kind,
            subject_id=subject_id,
            object_id=object_id,
            predicate=predicate,
            source_evidence_id=source_evidence_id,
            span_start=0,
            span_end=len(source_text),
            source_bindings=source_bindings,
            extraction_contract=extraction_contract,
        )
        return self.authority.issue_source_receipt(
            receipt_id=receipt_id,
            dossier_id="dossier-paper",
            privacy_scope="public",
            purpose=purpose,
            kind=kind,
            subject_id=subject_id,
            object_id=object_id,
            predicate=predicate,
            source_evidence_id=source_evidence_id,
            extraction_id=extraction_id,
            canonical_work_id=canonical_work_id,
        )

    def canonical_paper(self, label: str) -> str:
        record_id = f"record-{label}"
        evidence_id = f"identity-{label}"
        record = {
            "record_id": record_id,
            "source": "fixture",
            "title": f"Paper {label}",
            "authors": ["Ada Example"],
            "publication_date": "2024-01-01",
            "external_ids": {
                "doi": f"10.5555/{label.casefold().replace('_', '-')}"
            },
            "evidence_ids": [evidence_id],
            "dossier_id": "dossier-paper",
            "privacy_scope": "public",
        }
        self.issue(
            evidence_id,
            purpose="identity",
            kind="paper_record",
            subject_id=record_id,
            object_id=record_id,
            predicate="paper_identity",
            claim_payload=paper_identity_claim_payload(record),
        )
        result = PaperIdentityResolver(
            authority=self.authority
        ).resolve((record,), evidence=self.authority)
        return result.canonical_papers[0].paper_id


def _structural_signal(
    evidence_ids: tuple[str, ...] = (),
    *,
    gap: str = "the verifier contribution has not been isolated",
) -> dict[str, object]:
    return {
        "signal_id": "round15-structural-opportunity",
        "source_kind": "missing_ablation",
        "subject": "verifier feedback",
        "gap": gap,
        "baseline": "planner without verifier feedback",
        "candidate": "planner with verifier feedback",
        "metric": "valid-plan rate",
        "metric_id": "valid_plan_rate",
        "mechanism_id": "invalid_trajectory_filtering",
        "decision_threshold": "at least 5 percentage points",
        "threshold": {
            "value": 5,
            "unit": "percentage_points",
            "expected_operator": ">=",
            "disconfirming_operator": "<",
        },
        "mechanism_probe": {
            "mechanism": "invalid_trajectory_filtering",
            "measurement": "invalid trajectories rejected before selection",
        },
        "data": "200 public planning tasks",
        "code": "seeded Python evaluation harness",
        "compute_estimate": "under 10 GPU-hours",
        "evidence_ids": list(evidence_ids),
        "failure_modes": ["reward leakage", "task contamination"],
        "expires_at": "2027-01-01T00:00:00Z",
    }


def _artifact(
    *,
    artifact_id: str,
    focal_id: str,
    node_evidence_id: str,
    comparison_id: str | None = None,
    novelty_deltas: tuple[PaperAtlasNoveltyDelta, ...] = (),
    opportunity_hypotheses: tuple[
        PaperAtlasOpportunityHypothesis, ...
    ] = (),
    schema_version: int = 2,
) -> PaperAtlasArtifact:
    paper_ids = (focal_id,) + (
        (comparison_id,) if comparison_id is not None else ()
    )
    return PaperAtlasArtifact(
        id=artifact_id,
        schema_version=schema_version,
        dossier_id="dossier-paper",
        focal_paper_id=focal_id,
        privacy_scope="public",
        nodes=tuple(
            PaperNode(
                id=paper_id,
                label=f"Paper {index + 1}",
                node_type="paper",
                claim_type="fact",
                confidence=1.0,
                evidence_ids=(node_evidence_id,),
                discovery_method="round15-public-fixture",
            )
            for index, paper_id in enumerate(paper_ids)
        ),
        edges=(),
        clusters=(),
        taxonomy={},
        layouts={},
        novelty_deltas=novelty_deltas,
        unresolved_gaps=(),
        opportunity_hypotheses=opportunity_hypotheses,
        experiment_paths=(),
        evidence_coverage=1.0,
        build_receipts=(),
        review_receipts=(),
        created_at=AS_OF,
    )


def _deterministic_opportunity(
    harness: AuthorityHarness,
    *,
    source_receipt_id: str = "round15-deterministic-source",
    gap: str = "the verifier contribution has not been isolated",
) -> tuple[PaperAtlasOpportunityHypothesis, object]:
    structural = _structural_signal(gap=gap)
    source = harness.issue(
        source_receipt_id,
        purpose="opportunity",
        kind="document_chunk",
        subject_id="paper-focus",
        object_id=str(structural["signal_id"]),
        predicate=str(structural["source_kind"]),
        claim_payload=opportunity_structural_source_payload(structural),
    )
    structural["evidence_ids"] = [source.id]
    mined = OpportunityAnalyzer(authority=harness.authority).mine(
        (),
        structural_evidence=(structural,),
        evidence=(),
        dossier_id="dossier-paper",
        privacy_scope="public",
        as_of=AS_OF,
    )
    assert mined.rejected == ()
    assert len(mined.accepted) == 1
    return mined.accepted[0].to_persisted(), source


def _journal_opportunity(
    harness: AuthorityHarness,
) -> tuple[PaperAtlasOpportunityHypothesis, object]:
    fixture = json.loads(
        (FIXTURES / "research_opportunity.json").read_text(
            encoding="utf-8"
        )
    )
    raw = dict(fixture["opportunity"])
    source = harness.issue(
        "round15-journal-source",
        purpose="opportunity",
        kind="document_chunk",
        subject_id="paper-focus",
        object_id=str(raw["opportunity_id"]),
        predicate=str(raw["source_kind"]),
        claim_payload=opportunity_claim(
            {
                "source_kind": raw["source_kind"],
                "source_observation": (
                    "The retained evaluation reports the combined system "
                    "without the requested ablation."
                ),
            }
        ),
    )
    raw["evidence_ids"] = [source.id]
    raw["generation_provenance"] = model_invocation_provenance(
        "round15-journal",
        harness=harness,
        raw=raw,
        as_of=AS_OF,
    )
    candidate = OpportunityAnalyzer(
        authority=harness.authority
    ).normalize_opportunity(
        raw,
        evidence=(),
        dossier_id="dossier-paper",
        privacy_scope="public",
        as_of=AS_OF,
    )
    assert candidate.status == "accepted"
    return candidate.to_persisted(), source


def _chunk(
    chunk_id: str,
    paper_id: str,
    text: str,
) -> dict[str, object]:
    return {
        "id": chunk_id,
        "paper_id": paper_id,
        "component_type": "architecture",
        "chunk_index": 0,
        "text": text,
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "kind": "document_chunk",
        "authorized": True,
    }


def _legitimate_novelty(
    harness: AuthorityHarness,
) -> tuple[PaperAtlasNoveltyDelta, str, str, str]:
    focal_id = harness.canonical_paper("round15-novelty-focus")
    comparison_id = harness.canonical_paper(
        "round15-novelty-comparison"
    )
    chunks = (
        _chunk(
            "round15-focus-method",
            focal_id,
            "The focal method uses a planner and verifier.",
        ),
        _chunk(
            "round15-comparison-method",
            comparison_id,
            "The comparison method uses only a planner.",
        ),
    )
    issue_method_chunks(harness, chunks)
    relation_receipt_id = issue_neighbor_relation(
        harness,
        focal_id=focal_id,
        neighbor_id=comparison_id,
        receipt_id="round15-novelty-neighbor",
    )
    result = NoveltyAnalyzer(authority=harness.authority).compare(
        focal_id,
        (comparison_id,),
        chunks,
        dossier_id="dossier-paper",
        privacy_scope="public",
        neighbor_relation_receipt_ids={
            comparison_id: relation_receipt_id,
        },
    )
    assert len(result.deltas) == 1
    persisted = result.to_persisted()[0]
    source = harness.authority.get_receipt(persisted.evidence_ids[0])
    assert source is not None
    assert source.source_evidence_id is not None
    return (
        persisted,
        focal_id,
        comparison_id,
        source.source_evidence_id,
    )


def test_deterministic_opportunity_rejects_unrelated_source_mapping() -> None:
    harness = AuthorityHarness()
    try:
        structural = _structural_signal()
        source = harness.issue(
            "round15-unrelated-source",
            purpose="opportunity",
            kind="document_chunk",
            subject_id="paper-focus",
            object_id=str(structural["signal_id"]),
            predicate=str(structural["source_kind"]),
            claim_payload=opportunity_claim(
                {
                    "source_kind": structural["source_kind"],
                    "source_observation": (
                        "The retained source only lists the paper title "
                        "and authors; it makes no ablation claim."
                    ),
                }
            ),
        )
        structural["evidence_ids"] = [source.id]

        mined = OpportunityAnalyzer(authority=harness.authority).mine(
            (),
            structural_evidence=(structural,),
            evidence=(),
            dossier_id="dossier-paper",
            privacy_scope="public",
            as_of=AS_OF,
        )

        assert mined.accepted == ()
        assert len(mined.rejected) == 1
        assert "opportunity_receipt_issue_failed" in mined.rejected[0].blockers
    finally:
        harness.close()


def test_opportunity_issuance_rejects_provenance_from_another_source() -> None:
    harness = AuthorityHarness()
    try:
        first, _ = _deterministic_opportunity(
            harness,
            source_receipt_id="round15-issuance-source-a",
        )
        second, second_source = _deterministic_opportunity(
            harness,
            source_receipt_id="round15-issuance-source-b",
            gap="the planner contribution has not been isolated",
        )
        first_receipt = harness.authority.get_receipt(
            str(first.authority_receipt_id)
        )
        assert first_receipt is not None
        first_claim = dict(first_receipt.claim_payload)

        with pytest.raises(
            EvidenceAuthorityIntegrityError,
            match="structural input.*source observations",
        ):
            harness.authority.issue_opportunity_receipt(
                dossier_id="dossier-paper",
                privacy_scope="public",
                opportunity_id=second.id,
                source_kind=second.source_kind,
                input_receipt_ids=(second_source.id,),
                generated_design=dict(first_claim["generated_design"]),
                provenance=dict(first_claim["provenance"]),
            )
    finally:
        harness.close()


def test_repository_replays_source_to_structural_design_binding() -> None:
    harness = AuthorityHarness()
    try:
        first, _ = _deterministic_opportunity(
            harness,
            source_receipt_id="round15-save-source-a",
        )
        second, second_source = _deterministic_opportunity(
            harness,
            source_receipt_id="round15-save-source-b",
            gap="the planner contribution has not been isolated",
        )
        first_payload = first.model_dump(
            mode="python",
            exclude={
                "content_sha256",
                "evidence_ids",
                "authority_receipt_id",
                "authority_issuer_id",
                "authority_receipt_sha256",
                "authority_signature_sha256",
            },
        )
        mismatched = PaperAtlasOpportunityHypothesis.create(
            **first_payload,
            evidence_ids=second.evidence_ids,
            authority_receipt_id=second.authority_receipt_id,
            authority_issuer_id=second.authority_issuer_id,
            authority_receipt_sha256=second.authority_receipt_sha256,
            authority_signature_sha256=(
                second.authority_signature_sha256
            ),
        )
        artifact = _artifact(
            artifact_id="round15-source-structural-mismatch",
            focal_id="paper-focus",
            node_evidence_id=str(second_source.source_evidence_id),
            opportunity_hypotheses=(mismatched,),
        )
        repository = PaperAtlasRepository(
            harness.connection,
            dialect="sqlite",
            authority=harness.authority,
        )

        with pytest.raises(
            PaperAtlasIntegrityError,
            match="deterministic derivation output mismatch",
        ):
            repository.save(artifact)
    finally:
        harness.close()


@pytest.mark.parametrize(
    "route",
    ("deterministic", "journal", "novelty"),
)
def test_legitimate_task3_routes_save_and_reload(
    route: Literal["deterministic", "journal", "novelty"],
) -> None:
    harness = AuthorityHarness()
    try:
        if route == "deterministic":
            opportunity, source = _deterministic_opportunity(harness)
            artifact = _artifact(
                artifact_id="round15-deterministic-atlas",
                focal_id="paper-focus",
                node_evidence_id=str(source.source_evidence_id),
                opportunity_hypotheses=(opportunity,),
            )
            expected_receipt_id = opportunity.authority_receipt_id
        elif route == "journal":
            opportunity, source = _journal_opportunity(harness)
            artifact = _artifact(
                artifact_id="round15-journal-atlas",
                focal_id="paper-focus",
                node_evidence_id=str(source.source_evidence_id),
                opportunity_hypotheses=(opportunity,),
            )
            expected_receipt_id = opportunity.authority_receipt_id
        else:
            novelty, focal_id, comparison_id, source_evidence_id = (
                _legitimate_novelty(harness)
            )
            artifact = _artifact(
                artifact_id="round15-novelty-atlas",
                focal_id=focal_id,
                comparison_id=comparison_id,
                node_evidence_id=source_evidence_id,
                novelty_deltas=(novelty,),
            )
            expected_receipt_id = novelty.authority_receipt_id
        repository = PaperAtlasRepository(
            harness.connection,
            dialect="sqlite",
            authority=harness.authority,
        )

        stored = repository.save(artifact)
        reloaded = repository.get_latest(artifact.id).artifact

        assert stored.version == 1
        if route == "novelty":
            assert (
                reloaded.novelty_deltas[0].authority_receipt_id
                == expected_receipt_id
            )
        else:
            assert (
                reloaded.opportunity_hypotheses[0].authority_receipt_id
                == expected_receipt_id
            )
    finally:
        harness.close()


@pytest.mark.parametrize(
    "route",
    ("deterministic", "journal", "novelty"),
)
def test_postgres_legitimate_task3_routes_save_and_reload_when_configured(
    route: Literal["deterministic", "journal", "novelty"],
    paper_atlas_database_url: str | None,
) -> None:
    if not paper_atlas_database_url:
        pytest.skip("GETINFO_TEST_DATABASE_URL is not configured")
    harness = _PostgresAuthorityHarness(paper_atlas_database_url)
    try:
        if route == "deterministic":
            opportunity, source = _deterministic_opportunity(harness)
            artifact = _artifact(
                artifact_id="round15-pg-deterministic-atlas",
                focal_id="paper-focus",
                node_evidence_id=str(source.source_evidence_id),
                opportunity_hypotheses=(opportunity,),
            )
            expected_receipt_id = opportunity.authority_receipt_id
        elif route == "journal":
            opportunity, source = _journal_opportunity(harness)
            artifact = _artifact(
                artifact_id="round15-pg-journal-atlas",
                focal_id="paper-focus",
                node_evidence_id=str(source.source_evidence_id),
                opportunity_hypotheses=(opportunity,),
            )
            expected_receipt_id = opportunity.authority_receipt_id
        else:
            novelty, focal_id, comparison_id, source_evidence_id = (
                _legitimate_novelty(harness)
            )
            artifact = _artifact(
                artifact_id="round15-pg-novelty-atlas",
                focal_id=focal_id,
                comparison_id=comparison_id,
                node_evidence_id=source_evidence_id,
                novelty_deltas=(novelty,),
            )
            expected_receipt_id = novelty.authority_receipt_id
        repository = PaperAtlasRepository(
            harness.connection,
            dialect="postgres",
            authority=harness.authority,
        )

        stored = repository.save(artifact)
        reloaded = repository.get_latest(artifact.id).artifact

        assert stored.version == 1
        if route == "novelty":
            assert (
                reloaded.novelty_deltas[0].authority_receipt_id
                == expected_receipt_id
            )
        else:
            assert (
                reloaded.opportunity_hypotheses[0].authority_receipt_id
                == expected_receipt_id
            )
    finally:
        harness.close()


@pytest.mark.parametrize("schema_version", (1, 3))
@pytest.mark.parametrize("route", ("journal", "novelty"))
def test_repository_rejects_schema_version_downgrade(
    route: Literal["journal", "novelty"],
    schema_version: int,
) -> None:
    harness = AuthorityHarness()
    try:
        if route == "journal":
            opportunity, source = _journal_opportunity(harness)
            artifact = _artifact(
                artifact_id="round15-schema1-journal",
                focal_id="paper-focus",
                node_evidence_id=str(source.source_evidence_id),
                opportunity_hypotheses=(opportunity,),
                schema_version=schema_version,
            )
        else:
            novelty, focal_id, comparison_id, source_evidence_id = (
                _legitimate_novelty(harness)
            )
            artifact = _artifact(
                artifact_id="round15-schema1-novelty",
                focal_id=focal_id,
                comparison_id=comparison_id,
                node_evidence_id=source_evidence_id,
                novelty_deltas=(novelty,),
                schema_version=schema_version,
            )
        repository = PaperAtlasRepository(
            harness.connection,
            dialect="sqlite",
            authority=harness.authority,
        )

        with pytest.raises(
            PaperAtlasIntegrityError,
            match="schema version 2",
        ):
            repository.save(artifact)
    finally:
        harness.close()


@pytest.mark.parametrize("record_type", ("novelty", "opportunity"))
def test_repository_rejects_generic_derived_task3_evidence(
    record_type: Literal["novelty", "opportunity"],
) -> None:
    harness = AuthorityHarness()
    try:
        harness.canonical_paper(f"round15-generic-{record_type}")
        source = harness.authority.get_receipt(
            f"identity-round15-generic-{record_type}"
        )
        assert source is not None
        generic = harness.authority.issue_derived_receipt(
            purpose=record_type,
            dossier_id="dossier-paper",
            privacy_scope="public",
            kind="generic_derived",
            subject_id="paper-focus",
            object_id="paper-comparison",
            predicate=(
                "novelty_delta"
                if record_type == "novelty"
                else "missing_ablation"
            ),
            input_receipt_ids=(source.id,),
            claim_payload={"claim": f"generic {record_type}"},
            algorithm_version="paper-generic-derived.v1",
            receipt_id=f"round15-generic-{record_type}-evidence",
        )
        if record_type == "novelty":
            novelty = PaperAtlasNoveltyDelta.create(
                id="round15-generic-novelty",
                focal_paper_id="paper-focus",
                comparison_paper_id="paper-comparison",
                component_type="architecture",
                delta_type="modified",
                basis="deterministically_computed",
                claim_type="computed_relation",
                confidence=0.8,
                explanation="A generic receipt claims an architecture delta.",
                dossier_id="dossier-paper",
                privacy_scope="public",
                evidence_ids=(generic.id,),
                focal_chunk_ids=(generic.id,),
                comparison_chunk_ids=(generic.id,),
                discovery_method="round15-generic-bypass",
            )
            artifact = _artifact(
                artifact_id="round15-generic-novelty-atlas",
                focal_id="paper-focus",
                comparison_id="paper-comparison",
                node_evidence_id=generic.id,
                novelty_deltas=(novelty,),
            )
        else:
            opportunity = PaperAtlasOpportunityHypothesis.create(
                id="round15-generic-opportunity",
                source_kind="missing_ablation",
                dossier_id="dossier-paper",
                privacy_scope="public",
                evidence_ids=(generic.id,),
                research_problem_reframe="How much does component X matter?",
                falsifiable_hypothesis=(
                    "Component X improves held-out accuracy by at least "
                    "5 percentage points."
                ),
                mechanistic_rationale="Component X filters invalid paths.",
                minimum_experiment={
                    "steps": ["freeze", "run", "compare"],
                    "controls": ["same model"],
                    "seeds": [1, 2, 3],
                    "evaluation_protocol": "paired bootstrap",
                    "decision_threshold": "5 percentage points",
                },
                gap="component X has not been isolated",
                baseline="model without component X",
                candidate="model with component X",
                metric="held-out accuracy",
                metric_id="held_out_accuracy",
                mechanism_id="invalid_path_filtering",
                expected_observation="Gain is at least 5 percentage points.",
                disconfirming_observation="Gain is below 5 percentage points.",
                data="200 public examples",
                code="seeded evaluation harness",
                compute_estimate="under 5 GPU-hours",
                uncertainty=0.5,
                expires_at="2027-01-01T00:00:00Z",
                failure_modes=("leakage",),
                stop_rule="stop after three seeds",
                discovery_method="round15-generic-bypass",
            )
            artifact = _artifact(
                artifact_id="round15-generic-opportunity-atlas",
                focal_id="paper-focus",
                node_evidence_id=generic.id,
                opportunity_hypotheses=(opportunity,),
            )
        repository = PaperAtlasRepository(
            harness.connection,
            dialect="sqlite",
            authority=harness.authority,
        )

        with pytest.raises(
            PaperAtlasIntegrityError,
            match=f"generic_derived.*{record_type}",
        ):
            repository.save(artifact)
    finally:
        harness.close()
