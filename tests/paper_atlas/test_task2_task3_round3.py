from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from getinfo.dossiers.source_identity import CanonicalSourceIdentity
from getinfo.paper_atlas.authority import (
    EvidenceAuthorityIntegrityError,
    PAPER_OPPORTUNITY_ALGORITHM_VERSION,
    RepositoryPaperAuthority,
)
from getinfo.paper_atlas.integrity import canonical_json, content_sha256
from getinfo.paper_atlas.opportunities import OpportunityAnalyzer
from getinfo.paper_atlas.relations import RelationMiner
from getinfo.paper_atlas.repository import PaperAtlasRepository
from getinfo.paper_atlas.resolver import (
    PaperIdentityResolver,
    SQLitePaperIdentityAuthority,
    paper_identity_claim_payload,
)
from getinfo.storage.migration_runner import (
    apply_migrations,
    discover_migrations,
)
from tests.paper_atlas.authority_test_support import (
    AuthorityHarness,
    admit_source_as_original,
    genuine_source_claim,
    model_invocation_provenance,
    opportunity_claim,
)


def _record(
    *,
    record_id: str,
    title: str,
    external_ids: dict[str, str],
    evidence_id: str,
) -> dict[str, object]:
    return {
        "record_id": record_id,
        "source": "official",
        "title": title,
        "authors": ["Ada Example", "Bo Researcher"],
        "publication_date": "2024-01-03",
        "external_ids": external_ids,
        "evidence_ids": [evidence_id],
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
    }


def _resolve_one(
    database: Path,
    key: bytes,
    record: dict[str, object],
):
    authority = SQLitePaperIdentityAuthority(database, signing_key=key)
    harness = _seed_file_authority(
        database,
        key,
        record=record,
        authority=authority,
    )
    try:
        return PaperIdentityResolver(authority=authority).resolve(
            [record],
            evidence=authority,
        )
    finally:
        harness.close()


class _ConnectionHandle:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def close(self) -> None:
        self.connection.close()


def _seed_file_authority(
    database: Path,
    key: bytes,
    *,
    record: dict[str, object],
    authority: RepositoryPaperAuthority,
) -> _ConnectionHandle:
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    evidence_id = str(record["evidence_ids"][0])
    suffix = evidence_id.replace("/", "-")
    document_id = f"document-{suffix}"
    chunk_id = f"chunk-{suffix}"
    source_evidence_id = f"source-{suffix}"
    claim = paper_identity_claim_payload(record)
    (
        source_span,
        source_bindings,
        extraction_contract,
    ) = genuine_source_claim(
        purpose="identity",
        claim_payload=claim,
    )
    now = "2026-07-27T00:00:00Z"
    connection.execute(
        """
        INSERT OR IGNORE INTO research_dossiers
          (id, slug, title, thesis, status, maturity, priority, privacy_scope,
           primary_topic_id, version, created_at, updated_at, raw_json)
        VALUES ('dossier-paper', 'dossier-paper', 'Paper dossier',
                'Round 3 authority tests', 'investigating', 'researching',
                'p0', 'public', NULL, 1, ?, ?, '{}')
        """,
        (now, now),
    )
    connection.execute(
        """
        INSERT INTO source_documents
          (id, source_url, title, source_type, privacy_scope, license_status,
           extraction_method, raw_json, created_at, updated_at)
        VALUES (?, ?, ?, 'paper', 'public', 'private_review_required',
                'fixture', '{}', ?, ?)
        """,
        (
            document_id,
            f"https://example.test/{suffix}",
            evidence_id,
            now,
            now,
        ),
    )
    connection.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES (?, ?, 0, '[]', ?, ?, ?, '{}', ?)
        """,
        (
            chunk_id,
            document_id,
            source_span,
            len(source_span),
            content_sha256(source_span),
            now,
        ),
    )
    connection.execute(
        """
        INSERT INTO dossier_evidence
          (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
           source_document_id, document_chunk_id, relation_type, claim_type,
           confidence, privacy_scope, position, added_at, raw_json)
        VALUES (?, 'dossier-paper', ?, 'document', 'source_document', ?, ?, ?,
                'supports', 'fact', 1.0, 'public', 0, ?, '{}')
        """,
        (
            f"dossier-evidence-{suffix}",
            source_evidence_id,
            document_id,
            document_id,
            chunk_id,
            now,
        ),
    )
    connection.commit()
    admit_source_as_original(
        _ConnectionHandle(connection),
        source_evidence_id=source_evidence_id,
    )
    authority.register_source_extraction(
        extraction_id=f"extraction-{suffix}",
        dossier_id="dossier-paper",
        privacy_scope="public",
        purpose="identity",
        kind="paper_record",
        subject_id=str(record["record_id"]),
        object_id=str(record["record_id"]),
        predicate="paper_identity",
        source_evidence_id=source_evidence_id,
        span_start=0,
        span_end=len(source_span),
        source_bindings=source_bindings,
        extraction_contract=extraction_contract,
    )
    authority.issue_source_receipt(
        receipt_id=evidence_id,
        dossier_id="dossier-paper",
        privacy_scope="public",
        purpose="identity",
        kind="paper_record",
        subject_id=str(record["record_id"]),
        object_id=str(record["record_id"]),
        predicate="paper_identity",
        source_evidence_id=source_evidence_id,
        extraction_id=f"extraction-{suffix}",
    )
    return _ConnectionHandle(connection)


def _opportunity() -> dict[str, object]:
    return {
        "opportunity_id": "opportunity-round3",
        "source_kind": "missing_ablation",
        "research_problem_reframe": (
            "Does verifier feedback improve valid planning at equal budget?"
        ),
        "falsifiable_hypothesis": "This display text must be derived.",
        "mechanistic_rationale": (
            "Invalid-trajectory rejection should mediate the treatment effect."
        ),
        "minimum_experiment": {
            "steps": [
                "freeze 200 held-out tasks",
                "run baseline and candidate over five seeds",
                "compare paired valid-plan rates",
            ],
            "controls": ["same model", "same decoding budget"],
            "seeds": [1, 2, 3, 4, 5],
            "evaluation_protocol": "paired bootstrap confidence interval",
            "metric_id": "valid_plan_rate",
            "outcome_predicates": {
                "expected": {
                    "metric_id": "valid_plan_rate",
                    "operator": ">=",
                    "value": 5,
                    "unit": "percentage_points",
                    "population": "200 held-out public planning tasks",
                    "evaluation_window": "one seeded evaluation run",
                },
                "disconfirming": {
                    "metric_id": "valid_plan_rate",
                    "operator": "<",
                    "value": 5,
                    "unit": "percentage_points",
                    "population": "200 held-out public planning tasks",
                    "evaluation_window": "one seeded evaluation run",
                },
            },
            "mechanism_probe": {
                "mechanism_id": "invalid_trajectory_filtering",
                "mediator_metric_id": "preselection_rejection_rate",
                "treatment": "planner with verifier feedback",
                "control": "planner without verifier feedback",
                "population": "200 held-out public planning tasks",
                "evaluation_window": "one seeded evaluation run",
                "expected_contrast": {
                    "operator": ">",
                    "value": 0,
                    "unit": "percentage_points",
                },
                "disconfirming_contrast": {
                    "operator": "<=",
                    "value": 0,
                    "unit": "percentage_points",
                },
            },
        },
        "baseline": "planner without verifier feedback",
        "candidate": "planner with verifier feedback",
        "metric": "valid-plan rate in percentage points",
        "metric_id": "valid_plan_rate",
        "mechanism_id": "invalid_trajectory_filtering",
        "expected_observation": "the moon appears brighter",
        "disconfirming_observation": "a notebook remains closed",
        "data": "200 held-out public planning tasks",
        "code": "seeded Python evaluation harness",
        "compute_estimate": "under 10 GPU-hours",
        "evidence_ids": ["ev-gap"],
        "uncertainty": 0.4,
        "expires_at": "2027-01-01T00:00:00Z",
        "failure_modes": ["reward leakage", "task contamination"],
        "stop_rule": "stop after five seeds and reject below threshold",
        "gap": "the verifier contribution has not been isolated",
    }


def _issue_opportunity_source(
    harness: AuthorityHarness,
    raw: dict[str, object],
) -> None:
    harness.issue(
        "ev-gap",
        purpose="opportunity",
        kind="document_chunk",
        subject_id="paper-focus",
        object_id=str(raw["opportunity_id"]),
        predicate=str(raw["source_kind"]),
        claim_payload=opportunity_claim(raw),
    )


def test_title_change_cannot_merge_two_doi_values_into_one_identity(
    tmp_path: Path,
) -> None:
    database = tmp_path / "identity.sqlite"
    key = b"round3-title-independent-hard-id"
    first = _record(
        record_id="preprint",
        title="Preprint title",
        external_ids={"arxiv": "2401.01234v1", "doi": "10.1000/a"},
        evidence_id="ev-preprint",
    )
    second = _record(
        record_id="publisher",
        title="Publisher title changed",
        external_ids={"arxiv": "2401.01234v2", "doi": "10.1000/b"},
        evidence_id="ev-publisher",
    )

    assert len(_resolve_one(database, key, first).canonical_papers) == 1
    conflict = _resolve_one(database, key, second)

    assert conflict.canonical_papers == ()
    assert "identity_authority_conflict:conflicting_doi" in (
        conflict.unresolved_records[0].reasons
    )
    with sqlite3.connect(database) as connection:
        ownership = connection.execute(
            """
            SELECT hard_id_kind, hard_id_value, paper_id
            FROM paper_identity_hard_id_ownership
            ORDER BY hard_id_kind, hard_id_value
            """
        ).fetchall()
    assert ("doi", "10.1000/a") in {
        (kind, value) for kind, value, _paper_id in ownership
    }
    assert ("doi", "10.1000/b") not in {
        (kind, value) for kind, value, _paper_id in ownership
    }


def test_source_receipt_requires_registered_exact_chunk_extraction() -> None:
    harness = AuthorityHarness()
    try:
        with pytest.raises(
            EvidenceAuthorityIntegrityError,
            match="registered source extraction",
        ):
            harness.authority.issue_source_receipt(
                receipt_id="fabricated-method",
                dossier_id="dossier-paper",
                privacy_scope="public",
                purpose="method_anatomy",
                kind="document_chunk",
                subject_id="paper-a",
                object_id="fabricated-chunk",
                predicate="method_component",
                source_evidence_id="missing-extraction",
                extraction_id="fabricated-extraction",
            )
    finally:
        harness.close()


def test_repository_authority_is_immutable_and_revalidated_per_operation() -> None:
    harness = AuthorityHarness()
    try:
        repository = PaperAtlasRepository(
            harness.connection,
            dialect="sqlite",
            authority=harness.authority,
        )
        with pytest.raises(AttributeError):
            repository.authority = object()  # type: ignore[misc]

        harness.authority._repository_attestation = (  # type: ignore[attr-defined]
            harness.authority.repository_attestation.model_copy(
                update={"issuer_id": "tampered"}
            )
        )
        with pytest.raises(
            (TypeError, EvidenceAuthorityIntegrityError),
            match="repository authority attestation",
        ):
            repository.validate_authority()
    finally:
        harness.close()


def test_repository_uuid_and_binding_survive_sqlite_reconnect(
    tmp_path: Path,
) -> None:
    database = tmp_path / "stable-repository.sqlite"
    first = SQLitePaperIdentityAuthority(
        database,
        signing_key=b"stable-repository",
    )
    first_attestation = first.repository_attestation
    second = SQLitePaperIdentityAuthority(
        database,
        signing_key=b"stable-repository",
    )
    second_attestation = second.repository_attestation

    assert first_attestation.repository_uuid
    assert second_attestation.repository_uuid == first_attestation.repository_uuid
    assert (
        second_attestation.repository_binding_sha256
        == first_attestation.repository_binding_sha256
    )
    assert (
        second_attestation.authority_instance_id
        != first_attestation.authority_instance_id
    )


def test_sequential_reopened_ingestion_is_order_independent(
    tmp_path: Path,
) -> None:
    arxiv = _record(
        record_id="arxiv",
        title="One stable paper",
        external_ids={"arxiv": "2401.01234v1"},
        evidence_id="ev-arxiv",
    )
    doi = _record(
        record_id="publisher",
        title="One stable paper",
        external_ids={"doi": "10.1000/stable"},
        evidence_id="ev-doi",
    )
    results = []
    for label, order in (("arxiv-first", (arxiv, doi)), ("doi-first", (doi, arxiv))):
        database = tmp_path / f"{label}.sqlite"
        key = b"order-independent-canonical-paper"
        final = None
        for record in order:
            final = _resolve_one(database, key, record)
        assert final is not None
        results.append(final)

    left, right = results
    assert left.canonical_papers[0].paper_id == right.canonical_papers[0].paper_id
    assert (
        left.canonical_papers[0].external_ids
        == right.canonical_papers[0].external_ids
    )
    assert (
        left.canonical_papers[0].identity_receipt_sha256
        == right.canonical_papers[0].identity_receipt_sha256
    )
    assert (
        left.canonical_papers[0].authority_receipt_sha256
        == right.canonical_papers[0].authority_receipt_sha256
    )
    assert left.final_state_sha256 == right.final_state_sha256
    assert left.operation_audit_sha256 != right.operation_audit_sha256


def test_opportunity_uses_source_observation_plus_tamper_evident_derivation() -> None:
    raw = _opportunity()
    harness = AuthorityHarness()
    try:
        _issue_opportunity_source(harness, raw)
        as_of = dt.datetime(2026, 7, 27, tzinfo=dt.UTC)
        raw["generation_provenance"] = model_invocation_provenance(
            "round3-opportunity",
            harness=harness,
            raw=raw,
            as_of=as_of,
        )
        result = OpportunityAnalyzer(
            authority=harness.authority,
        ).normalize_opportunity(
            raw,
            evidence=[],
            dossier_id="dossier-paper",
            privacy_scope="public",
            as_of=as_of,
        )

        assert result.status == "accepted"
        receipt = harness.authority.get_receipt(
            str(result.authority_receipt_id)
        )
        assert receipt is not None
        derivation = dict(receipt.claim_payload)
        assert derivation["schema"] == "paper-opportunity-derivation.v2"
        assert derivation["claim_classification"] == "derived_inference"
        assert derivation["replayability"] == (
            "authenticated_not_executable"
        )
        assert (
            derivation["algorithm_version"]
            == PAPER_OPPORTUNITY_ALGORITHM_VERSION
        )
        assert derivation["input_receipt_ids"] == ["ev-gap"]
        generated = dict(derivation["generated_design"])
        for field in (
            "research_problem_reframe",
            "mechanistic_rationale",
            "minimum_experiment",
            "expected_observation",
            "disconfirming_observation",
            "data",
            "code",
            "compute_estimate",
            "failure_modes",
            "stop_rule",
        ):
            assert field in generated
        assert derivation["generated_design_sha256"] == content_sha256(
            generated
        )
    finally:
        harness.close()


def test_outcomes_and_mechanism_are_structured_and_display_is_derived() -> None:
    raw = _opportunity()
    harness = AuthorityHarness()
    try:
        _issue_opportunity_source(harness, raw)
        as_of = dt.datetime(2026, 7, 27, tzinfo=dt.UTC)
        raw["generation_provenance"] = model_invocation_provenance(
            "round3-structured-outcomes",
            harness=harness,
            raw=raw,
            as_of=as_of,
        )
        result = OpportunityAnalyzer(
            authority=harness.authority
        ).normalize_opportunity(
            raw,
            evidence=[],
            dossier_id="dossier-paper",
            privacy_scope="public",
            as_of=as_of,
        )

        assert result.status == "accepted"
        assert "moon" not in result.expected_observation
        assert "notebook" not in result.disconfirming_observation
        assert "valid_plan_rate" in result.expected_observation
        predicates = result.minimum_experiment["outcome_predicates"]
        assert predicates["expected"]["population"] == (
            predicates["disconfirming"]["population"]
        )
        probe = result.minimum_experiment["mechanism_probe"]
        assert probe["mediator_metric_id"] == "preselection_rejection_rate"
        assert probe["treatment"] == result.candidate
        assert probe["control"] == result.baseline
    finally:
        harness.close()


@pytest.mark.parametrize(
    ("path", "value", "expected_blocker"),
    [
        (
            ("outcome_predicates", "expected", "population"),
            "a different population",
            "outcome_predicates_not_comparable",
        ),
        (
            ("outcome_predicates", "disconfirming", "metric_id"),
            "unrelated_metric",
            "outcome_predicate_metric_mismatch",
        ),
        (
            ("mechanism_probe", "mediator_metric_id"),
            "",
            "mechanism_probe_missing_mediator_metric",
        ),
        (
            ("mechanism_probe", "treatment"),
            "unrelated treatment",
            "mechanism_probe_causal_contrast_mismatch",
        ),
    ],
)
def test_semantic_falsifiability_rejects_unbound_structured_predicates(
    path: tuple[str, ...],
    value: str,
    expected_blocker: str,
) -> None:
    raw = _opportunity()
    experiment = dict(raw["minimum_experiment"])
    parent: dict[str, Any] = experiment
    for part in path[:-1]:
        nested = dict(parent[part])
        parent[part] = nested
        parent = nested
    parent[path[-1]] = value
    raw["minimum_experiment"] = experiment
    harness = AuthorityHarness()
    try:
        _issue_opportunity_source(harness, raw)
        result = OpportunityAnalyzer(
            authority=harness.authority
        ).normalize_opportunity(
            raw,
            evidence=[],
            dossier_id="dossier-paper",
            privacy_scope="public",
            as_of=dt.datetime(2026, 7, 27, tzinfo=dt.UTC),
        )
        assert result.status == "rejected"
        assert expected_blocker in result.blockers
    finally:
        harness.close()


@pytest.mark.parametrize(
    ("actor_kind", "provenance_kind"),
    [
        ("invented_actor", "primary_research"),
        ("research_lab", "invented_provenance"),
    ],
)
def test_unknown_source_identity_vocabulary_is_quarantined(
    actor_kind: str,
    provenance_kind: str,
) -> None:
    identity = CanonicalSourceIdentity(
        source_id="source-a",
        identity_key="source-key",
        actor_id="actor-a",
        actor_kind=actor_kind,
        owner_id="owner-a",
        independence_group="owner:owner-a",
        canonical_work_id="work-a",
        provenance_kind=provenance_kind,
        derivation_kind="original",
        lifecycle_status="active",
        verified=True,
        independently_verified=True,
        identity_sha256="a" * 64,
    )

    assert identity.vocabulary_version == "source-identity-v1"
    assert identity.vocabulary_valid is False
    assert identity.counts_as_independent is False


def test_relation_mine_applies_explicit_source_alias_contract_end_to_end() -> None:
    result = RelationMiner().mine(
        {
            "dossier_id": "dossier-paper",
            "privacy_scope": "public",
            "paper_ids": ["paper-a", "paper-b"],
            "citing_records": {
                "paper-a": ["provider-post-1", "provider-post-2"],
                "paper-b": ["provider-post-2"],
            },
            "source_aliases": {
                "provider-post-1": "canonical-citing-work",
                "provider-post-2": "canonical-citing-work",
            },
            "evidence": [],
        },
        "paper-a",
    )

    receipt = next(
        item for item in result.candidates if item.relation == "co_citation"
    )
    assert receipt.score == pytest.approx(1.0)
    assert receipt.inputs["shared_citing_ids"] == ["canonical-citing-work"]
    assert receipt.inputs["citing_union_count"] == 1


def test_migration_manifest_integrates_task12_and_paper_authority_chain() -> None:
    migrations = discover_migrations()
    assert [item.version for item in migrations] == list(
        range(1, len(migrations) + 1)
    )
    by_version = {item.version: item for item in migrations}
    assert by_version[15].path.name == (
        "0015_task12_governed_foresight_operations.sql"
    )
    assert by_version[16].path.name == "0016_paper_atlas_authority.sql"
    assert by_version[17].path.name == "0017_paper_atlas_analysis_outputs.sql"
    assert by_version[18].path.name == (
        "0018_paper_atlas_task23_producer_receipts.sql"
    )
    assert by_version[19].path.name == (
        "0019_paper_atlas_task23_execution_journal.sql"
    )
    assert by_version[20].path.name == (
        "0020_paper_atlas_versioned_task23_persistence.sql"
    )
    assert (
        "requires integrated migration 0015" in by_version[16].sql.lower()
    )
    assert "not independently cherry-pickable" in by_version[16].sql.lower()
    assert "paper_identity_hard_id_ownership" in by_version[16].sql
    assert "paper_atlas_repository_identity" in by_version[16].sql
    assert "paper_identity_scope_locks" in by_version[16].sql


def test_migrated_identity_constraints_enforce_one_value_per_hard_kind() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        apply_migrations(connection)
        connection.execute(
            """
            INSERT INTO research_dossiers
              (id, slug, title, thesis, status, maturity, priority,
               privacy_scope, version, created_at, updated_at, raw_json)
            VALUES ('dossier-paper', 'dossier-paper', 'Paper dossier',
                    'Round 3 ownership constraint', 'investigating',
                    'researching', 'p0', 'public', 1,
                    '2026-07-27T00:00:00Z', '2026-07-27T00:00:00Z', '{}')
            """
        )
        connection.execute(
            """
            INSERT INTO paper_identity_hard_id_ownership
              (dossier_id, privacy_scope, hard_id_kind, hard_id_value,
               paper_id, created_at)
            VALUES ('dossier-paper', 'public', 'doi', '10.1000/a',
                    'paper-a', '2026-07-27T00:00:00Z')
            """
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO paper_identity_hard_id_ownership
                  (dossier_id, privacy_scope, hard_id_kind, hard_id_value,
                   paper_id, created_at)
                VALUES ('dossier-paper', 'public', 'doi', '10.1000/b',
                        'paper-a', '2026-07-27T00:00:00Z')
                """
            )
    finally:
        connection.close()


def test_postgres_concurrent_enrichment_serializes_without_lost_update() -> None:
    database_url = os.environ.get("GETINFO_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("GETINFO_TEST_DATABASE_URL is not configured")
    psycopg = pytest.importorskip("psycopg")
    schema = f"paper_round3_{uuid.uuid4().hex[:12]}"
    key = b"round3-postgres-concurrency"
    base = _record(
        record_id="base",
        title="Concurrent identity",
        external_ids={"arxiv": "2401.01234v1"},
        evidence_id="ev-base",
    )
    doi = _record(
        record_id="doi",
        title="Concurrent identity",
        external_ids={
            "arxiv": "2401.01234v2",
            "doi": "10.1000/concurrent",
        },
        evidence_id="ev-doi",
    )
    openalex = _record(
        record_id="openalex",
        title="Concurrent identity",
        external_ids={
            "arxiv": "2401.01234v2",
            "openalex": "W123456789",
        },
        evidence_id="ev-openalex",
    )
    worker_application_name = f"paper_atlas_round11_{schema}"

    def open_connection():
        connection = psycopg.connect(
            database_url,
            application_name=worker_application_name,
        )
        with connection.cursor() as cursor:
            cursor.execute(f'SET search_path TO "{schema}"')
        connection.commit()
        return connection

    def seed_record(
        connection: Any,
        authority: RepositoryPaperAuthority,
        record: dict[str, object],
    ) -> None:
        evidence_id = str(record["evidence_ids"][0])
        source_evidence_id = f"source-{evidence_id}"
        document_id = f"document-{evidence_id}"
        chunk_id = f"chunk-{evidence_id}"
        claim = paper_identity_claim_payload(record)
        (
            source_span,
            source_bindings,
            extraction_contract,
        ) = genuine_source_claim(
            purpose="identity",
            claim_payload=claim,
        )
        now = "2026-07-27T00:00:00Z"
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO source_documents
                  (id, source_url, title, source_type, privacy_scope,
                   license_status, extraction_method, raw_json, created_at,
                   updated_at)
                VALUES (%s, %s, %s, 'paper', 'public',
                        'private_review_required', 'fixture', '{}', %s, %s)
                """,
                (
                    document_id,
                    f"https://example.test/{evidence_id}",
                    evidence_id,
                    now,
                    now,
                ),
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
                    source_span,
                    len(source_span),
                    content_sha256(source_span),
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
                        1.0, 'public', 0, %s, '{}')
                """,
                (
                    f"dossier-evidence-{evidence_id}",
                    source_evidence_id,
                    document_id,
                    document_id,
                    chunk_id,
                    now,
                ),
            )
            source_hash = content_sha256(source_span)
            governed_source_id = f"governed-source-{evidence_id}"
            governed_document_id = f"governed-document-{evidence_id}"
            governed_version_id = f"governed-version-{evidence_id}"
            governed_capture_id = f"governed-capture-{evidence_id}"
            source_url = f"https://example.test/{evidence_id}"
            admission = {
                "source_id": governed_source_id,
                "target_status": "canonical_verified",
                "trust_ceiling": "primary",
                "quality": {"authority": 1.0, "originality": 1.0},
                "blockers": [],
                "reasons": [
                    "concurrency fixture is an admitted original paper"
                ],
                "identity": {
                    "identity_key": source_url,
                    "canonical_url": source_url,
                    "verified": True,
                    "independent_evidence_count": 1,
                    "evidence_ids": [governed_capture_id],
                    "conflicts": [],
                },
            }
            cursor.execute(
                """
                INSERT INTO source_universe_sources
                  (id, identity_key, display_name, source_type, canonical_url,
                   lifecycle_status, trust_ceiling, parent_entity_id,
                   privacy_scope, quality_json, admission_json,
                   refresh_policy_json, created_at, updated_at, raw_json)
                VALUES (%s, %s, %s, 'paper', %s, 'canonical_verified',
                        'primary', NULL, 'public', %s, %s, '{}', %s, %s, '{}')
                """,
                (
                    governed_source_id,
                    source_url,
                    evidence_id,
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
                VALUES (%s, %s, 1, %s, 'concurrency-original-capture',
                        %s, %s, 200, NULL, 'public', '{}')
                """,
                (
                    governed_capture_id,
                    governed_source_id,
                    now,
                    source_hash,
                    len(source_span.encode("utf-8")),
                ),
            )
            cursor.execute(
                """
                INSERT INTO source_document_records_v2
                  (id, canonical_url, source_id, title, author, publisher,
                   privacy_scope, rights_basis, created_at, updated_at,
                   raw_json)
                VALUES (%s, %s, %s, %s, NULL, 'test publisher', 'public',
                        'private_review_required', %s, %s, '{}')
                """,
                (
                    governed_document_id,
                    source_url,
                    governed_source_id,
                    evidence_id,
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
                        'concurrency-original-capture', %s, 'public',
                        'private_review_required', '{}')
                """,
                (
                    governed_version_id,
                    governed_document_id,
                    source_hash,
                    source_hash,
                    (
                        "fixtures/paper_atlas/"
                        f"{governed_version_id}.txt"
                    ),
                    len(source_span.encode("utf-8")),
                    now,
                ),
            )
        connection.commit()
        authority.register_source_extraction(
            extraction_id=f"extraction-{evidence_id}",
            dossier_id="dossier-paper",
            privacy_scope="public",
            purpose="identity",
            kind="paper_record",
            subject_id=str(record["record_id"]),
            object_id=str(record["record_id"]),
            predicate="paper_identity",
            source_evidence_id=source_evidence_id,
            span_start=0,
            span_end=len(source_span),
            source_bindings=source_bindings,
            extraction_contract=extraction_contract,
        )
        authority.issue_source_receipt(
            receipt_id=evidence_id,
            dossier_id="dossier-paper",
            privacy_scope="public",
            purpose="identity",
            kind="paper_record",
            subject_id=str(record["record_id"]),
            object_id=str(record["record_id"]),
            predicate="paper_identity",
            source_evidence_id=source_evidence_id,
            extraction_id=f"extraction-{evidence_id}",
        )

    setup = psycopg.connect(database_url)
    try:
        with setup.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{schema}"')
            cursor.execute(f'SET search_path TO "{schema}"')
        setup.commit()
        apply_migrations(setup)
        with setup.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO research_dossiers
                  (id, slug, title, thesis, status, maturity, priority,
                   privacy_scope, version, created_at, updated_at, raw_json)
                VALUES ('dossier-paper', 'dossier-paper', 'Paper dossier',
                        'Concurrent authority test', 'investigating',
                        'researching', 'p0', 'public', 1,
                        '2026-07-27T00:00:00Z',
                        '2026-07-27T00:00:00Z', '{}')
                """
            )
        setup.commit()
        setup_authority = RepositoryPaperAuthority(
            setup,
            dialect="postgres",
            issuer_id="paper-atlas-round3",
            signing_key=key,
        )
        for record in (base, doi, openalex):
            seed_record(setup, setup_authority, record)
        PaperIdentityResolver(authority=setup_authority).resolve(
            [base],
            evidence=setup_authority,
        )

        def enrich(record: dict[str, object]) -> None:
            connection = open_connection()
            try:
                authority = RepositoryPaperAuthority(
                    connection,
                    dialect="postgres",
                    issuer_id="paper-atlas-round3",
                    signing_key=key,
                )
                result = PaperIdentityResolver(authority=authority).resolve(
                    [record],
                    evidence=authority,
                )
                assert not result.unresolved_records
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(enrich, record) for record in (doi, openalex)]
            for future in futures:
                future.result(timeout=15)

        with setup.cursor() as cursor:
            cursor.execute(
                """
                SELECT payload_json
                FROM paper_identity_authority current_identity
                WHERE dossier_id = 'dossier-paper'
                  AND privacy_scope = 'public'
                  AND NOT EXISTS (
                    SELECT 1
                    FROM paper_identity_redirect_authority redirect
                    WHERE redirect.dossier_id = current_identity.dossier_id
                      AND redirect.privacy_scope =
                          current_identity.privacy_scope
                      AND redirect.source_paper_id =
                          current_identity.paper_id
                  )
                """
            )
            roots = cursor.fetchall()
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM pg_stat_activity
                WHERE application_name = %s
                  AND state = 'idle in transaction'
                """,
                (worker_application_name,),
            )
            idle_in_transaction = int(cursor.fetchone()[0])
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM pg_stat_activity
                WHERE application_name = %s
                  AND wait_event_type = 'Lock'
                  AND wait_event = 'transactionid'
                """,
                (worker_application_name,),
            )
            transaction_id_waiters = int(cursor.fetchone()[0])
        assert len(roots) == 1
        assert idle_in_transaction == 0
        assert transaction_id_waiters == 0
        payload = json.loads(roots[0][0])
        assert dict(payload["external_ids"]) == {
            "arxiv": "2401.01234",
            "doi": "10.1000/concurrent",
            "openalex": "W123456789",
        }
    finally:
        if setup.closed:
            setup = psycopg.connect(database_url)
        setup.rollback()
        with setup.cursor() as cursor:
            cursor.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        setup.commit()
        setup.close()
