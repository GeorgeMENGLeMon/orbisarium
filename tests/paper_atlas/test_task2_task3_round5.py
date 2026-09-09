from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from getinfo.paper_atlas.authority import RepositoryPaperAuthority
from getinfo.paper_atlas.authority_models import (
    EvidenceAuthorityIntegrityError,
)
from getinfo.paper_atlas.integrity import (
    canonical_json,
    content_sha256,
    relation_endpoint_input_payload,
)
from getinfo.paper_atlas.method_anatomy import MethodAnatomyExtractor
from getinfo.paper_atlas.opportunities import (
    OpportunityAnalyzer,
    opportunity_structural_source_payload,
)
from getinfo.paper_atlas.repository import PaperAtlasRepository
from getinfo.storage.migration_runner import apply_migrations
from tests.paper_atlas.authority_test_support import (
    AuthorityHarness,
    admit_source_as_original,
    genuine_source_claim,
    model_invocation_provenance,
)


FIXTURES = Path(__file__).parents[1] / "fixtures" / "paper_atlas"


def _seed_source(
    harness: AuthorityHarness,
    *,
    source_evidence_id: str,
    chunk_id: str,
    text: str,
) -> None:
    suffix = source_evidence_id.replace("/", "-")
    document_id = f"round5-document-{suffix}"
    now = "2026-07-27T12:00:00Z"
    harness.connection.execute(
        """
        INSERT INTO source_documents
          (id, source_url, title, source_type, privacy_scope, license_status,
           extraction_method, raw_json, created_at, updated_at)
        VALUES (?, ?, ?, 'paper', 'public', 'private_review_required',
                'round5-fixture', '{}', ?, ?)
        """,
        (
            document_id,
            f"https://example.test/round5/{suffix}",
            source_evidence_id,
            now,
            now,
        ),
    )
    harness.connection.execute(
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES (?, ?, 0, '[]', ?, ?, ?, '{}', ?)
        """,
        (
            chunk_id,
            document_id,
            text,
            len(text),
            content_sha256(text),
            now,
        ),
    )
    harness.connection.execute(
        """
        INSERT INTO dossier_evidence
          (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
           source_document_id, document_chunk_id, relation_type, claim_type,
           confidence, privacy_scope, position, added_at, raw_json)
        VALUES (?, 'dossier-paper', ?, 'document', 'source_document', ?, ?, ?,
                'supports', 'fact', 1.0, 'public', 0, ?, '{}')
        """,
        (
            f"round5-dossier-evidence-{suffix}",
            source_evidence_id,
            document_id,
            document_id,
            chunk_id,
            now,
        ),
    )
    harness.connection.commit()
    admit_source_as_original(
        harness,
        source_evidence_id=source_evidence_id,
    )


def _register_and_issue(
    harness: AuthorityHarness,
    *,
    receipt_id: str,
    extraction_id: str,
    purpose: str,
    kind: str,
    subject_id: str,
    object_id: str,
    predicate: str,
    source_evidence_id: str,
    source_text: str,
    source_bindings: tuple[dict[str, object], ...],
    extraction_contract: Mapping[str, object],
):
    harness.authority.register_source_extraction(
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
    return harness.authority.issue_source_receipt(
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
    )


def test_repository_constructs_source_claim_from_exact_stored_span() -> None:
    harness = AuthorityHarness()
    try:
        claim = relation_endpoint_input_payload(
            paper_id="paper-a",
            predicate="dataset_overlap",
            feature="dataset_release",
            values=["AtlasBench v1"],
        )
        (
            source_text,
            source_bindings,
            extraction_contract,
        ) = genuine_source_claim(
            purpose="relation",
            claim_payload=claim,
        )
        _seed_source(
            harness,
            source_evidence_id="source-round5-exact",
            chunk_id="chunk-round5-exact",
            text=source_text,
        )

        receipt = _register_and_issue(
            harness,
            receipt_id="receipt-round5-exact",
            extraction_id="extraction-round5-exact",
            purpose="relation",
            kind="document_chunk",
            subject_id="paper-a",
            object_id="paper-a",
            predicate="dataset_overlap",
            source_evidence_id="source-round5-exact",
            source_text=source_text,
            source_bindings=source_bindings,
            extraction_contract=extraction_contract,
        )

        assert dict(receipt.claim_payload) == claim
        extraction = harness.connection.execute(
            """
            SELECT claim_payload_json, claim_bindings_json,
                   transform_receipt_json
            FROM paper_source_extractions
            WHERE extraction_id = 'extraction-round5-exact'
            """
        ).fetchone()
        assert extraction is not None
        assert json.loads(extraction["claim_payload_json"]) == claim
        assert json.loads(extraction["claim_bindings_json"])
        transform = json.loads(extraction["transform_receipt_json"])
        assert transform["replayability"] == "deterministic"
        assert transform["output_claim_payload_sha256"] == content_sha256(
            claim
        )

        with pytest.raises(TypeError, match="claim_payload"):
            harness.authority.issue_source_receipt(
                receipt_id="receipt-round5-caller-claim",
                dossier_id="dossier-paper",
                privacy_scope="public",
                purpose="relation",
                kind="document_chunk",
                subject_id="paper-a",
                object_id="paper-a",
                predicate="dataset_overlap",
                source_evidence_id="source-round5-exact",
                extraction_id="extraction-round5-exact",
                claim_payload={"fabricated": True},
            )
    finally:
        harness.close()


def test_round4_ungrounded_opportunity_claim_cannot_be_registered() -> None:
    harness = AuthorityHarness()
    try:
        source_text = "This chunk only reports a dataset release."
        _seed_source(
            harness,
            source_evidence_id="source-round5-ungrounded",
            chunk_id="chunk-round5-ungrounded",
            text=source_text,
        )

        with pytest.raises(
            EvidenceAuthorityIntegrityError,
            match="opportunity source extraction",
        ):
            harness.authority.register_source_extraction(
                extraction_id="extraction-round5-ungrounded",
                dossier_id="dossier-paper",
                privacy_scope="public",
                purpose="opportunity",
                kind="document_chunk",
                subject_id="paper-a",
                object_id="opportunity-a",
                predicate="missing_ablation",
                source_evidence_id="source-round5-ungrounded",
                span_start=0,
                span_end=len(source_text),
                source_bindings=(
                    {
                        "json_pointer": "/observation",
                        "span_start": 0,
                        "span_end": len(source_text),
                        "decoder": "text",
                    },
                ),
            )

        with pytest.raises(TypeError, match="claim_payload"):
            harness.authority.register_source_extraction(
                extraction_id="extraction-round5-forged",
                dossier_id="dossier-paper",
                privacy_scope="public",
                purpose="opportunity",
                kind="document_chunk",
                subject_id="paper-a",
                object_id="opportunity-a",
                predicate="missing_ablation",
                source_evidence_id="source-round5-ungrounded",
                span_start=0,
                span_end=len(source_text),
                source_bindings=(
                    {
                        "json_pointer": "/observation",
                        "span_start": 0,
                        "span_end": len(source_text),
                        "decoder": "text",
                    },
                ),
                claim_payload={
                    "schema": "paper-opportunity-source-assertion.v1",
                    "source_kind": "missing_ablation",
                    "gap": "the verifier contribution has not been isolated",
                },
            )
    finally:
        harness.close()


def test_round4_method_annotations_are_individually_exact_span_bound() -> None:
    harness = AuthorityHarness()
    try:
        chunk_id = "chunk-round5-method"
        claim = {
            "chunk_id": chunk_id,
            "paper_id": "paper-a",
            "component_type": "architecture",
            "chunk_index": 0,
            "text": "The model uses a two-layer transformer encoder.",
            "annotations": {
                "section": "Method",
                "author_claim": "We use a two-layer transformer encoder.",
                "combines_components": [
                    "token embedding",
                    "transformer encoder",
                ],
                "component_parts": [
                    "token embedding",
                    "transformer encoder",
                ],
            },
        }
        (
            source_text,
            source_bindings,
            extraction_contract,
        ) = genuine_source_claim(
            purpose="method_anatomy",
            claim_payload=claim,
        )
        _seed_source(
            harness,
            source_evidence_id="source-round5-method",
            chunk_id=chunk_id,
            text=source_text,
        )
        receipt = _register_and_issue(
            harness,
            receipt_id="receipt-round5-method",
            extraction_id="extraction-round5-method",
            purpose="method_anatomy",
            kind="document_chunk",
            subject_id="paper-a",
            object_id=chunk_id,
            predicate="method_component",
            source_evidence_id="source-round5-method",
            source_text=source_text,
            source_bindings=source_bindings,
            extraction_contract=extraction_contract,
        )

        row = harness.connection.execute(
            """
            SELECT claim_bindings_json
            FROM paper_source_extractions
            WHERE extraction_id = 'extraction-round5-method'
            """
        ).fetchone()
        assert row is not None
        bindings = json.loads(row["claim_bindings_json"])
        by_pointer = {item["json_pointer"]: item for item in bindings}
        required = {
            "/annotations/section",
            "/annotations/author_claim",
            "/annotations/combines_components/0",
            "/annotations/combines_components/1",
            "/annotations/component_parts/0",
            "/annotations/component_parts/1",
        }
        assert required <= by_pointer.keys()
        for pointer in required:
            binding = by_pointer[pointer]
            assert source_text[
                binding["span_start"] : binding["span_end"]
            ] == binding["source_text"]

        legitimate = {
            "id": chunk_id,
            "paper_id": "paper-a",
            "component_type": "architecture",
            "chunk_index": 0,
            "text": claim["text"],
            "section": claim["annotations"]["section"],
            "author_claim": claim["annotations"]["author_claim"],
            "combines_components": claim["annotations"][
                "combines_components"
            ],
            "component_parts": claim["annotations"]["component_parts"],
            "dossier_id": "dossier-paper",
            "privacy_scope": "public",
            "kind": "document_chunk",
            "authorized": True,
            "authority_receipt_id": receipt.id,
        }
        accepted = MethodAnatomyExtractor(
            authority=harness.authority
        ).extract(
            "paper-a",
            [legitimate],
            dossier_id="dossier-paper",
            privacy_scope="public",
        )
        assert len(accepted.components) == 1

        fabricated = {
            **legitimate,
            "author_claim": "We prove causal world-model optimality.",
            "combines_components": [
                "causal planner",
                "theorem verifier",
            ],
            "component_parts": [
                "causal planner",
                "theorem verifier",
            ],
        }
        rejected = MethodAnatomyExtractor(
            authority=harness.authority
        ).extract(
            "paper-a",
            [fabricated],
            dossier_id="dossier-paper",
            privacy_scope="public",
        )
        assert rejected.components == ()
        assert f"authority_claim_mismatch:{chunk_id}" in rejected.blockers
    finally:
        harness.close()


def test_opportunity_gap_is_derived_inference_with_model_receipt() -> None:
    fixture = json.loads(
        (FIXTURES / "research_opportunity.json").read_text(
            encoding="utf-8"
        )
    )
    raw = {
        **fixture["opportunity"],
        "evidence_ids": ["receipt-round5-opportunity-source"],
    }
    source_claim = {
        "schema": "paper-opportunity-source-observation.v2",
        "assertion_type": "source_observation",
        "source_kind": raw["source_kind"],
        "observation": (
            "The compared papers report verifier-guided and likelihood-only "
            "search configurations."
        ),
    }
    (
        source_text,
        source_bindings,
        extraction_contract,
    ) = genuine_source_claim(
        purpose="opportunity",
        claim_payload=source_claim,
    )
    as_of = dt.datetime(2026, 7, 27, tzinfo=dt.UTC)
    harness = AuthorityHarness()
    try:
        _seed_source(
            harness,
            source_evidence_id="source-round5-opportunity",
            chunk_id="chunk-round5-opportunity",
            text=source_text,
        )
        source_receipt = _register_and_issue(
            harness,
            receipt_id="receipt-round5-opportunity-source",
            extraction_id="extraction-round5-opportunity",
            purpose="opportunity",
            kind="document_chunk",
            subject_id="paper-focus",
            object_id=str(raw["opportunity_id"]),
            predicate=str(raw["source_kind"]),
            source_evidence_id="source-round5-opportunity",
            source_text=source_text,
            source_bindings=source_bindings,
            extraction_contract=extraction_contract,
        )
        raw["generation_provenance"] = model_invocation_provenance(
            "round5-opportunity",
            harness=harness,
            raw=raw,
            as_of=as_of,
        )

        result = OpportunityAnalyzer(
            authority=harness.authority,
            algorithm_version="paper-opportunity-round5",
        ).normalize_opportunity(
            raw,
            evidence=[],
            dossier_id="dossier-paper",
            privacy_scope="public",
            as_of=as_of,
        )

        assert result.status == "accepted"
        assert "gap" not in source_receipt.claim_payload
        derived_receipt = harness.authority.get_receipt(
            str(result.authority_receipt_id)
        )
        assert derived_receipt is not None
        derivation = dict(derived_receipt.claim_payload)
        assert derivation["schema"] == "paper-opportunity-derivation.v2"
        assert derivation["claim_classification"] == "derived_inference"
        assert derivation["replayability"] == (
            "authenticated_not_executable"
        )
        provenance = dict(derivation["provenance"])
        assert provenance["schema"] == (
            "paper-authenticated-model-invocation-receipt.v2"
        )
        assert provenance["invocation_receipt_sha256"] == content_sha256(
            {
                key: value
                for key, value in provenance.items()
                if key != "invocation_receipt_sha256"
            }
        )
        assert derivation["generated_design"]["gap"] == raw["gap"]
    finally:
        harness.close()


def test_structural_opportunity_derivation_replays_deterministically() -> None:
    structural = {
        "signal_id": "round5-structural-opportunity",
        "source_kind": "missing_ablation",
        "subject": "verifier feedback",
        "gap": "the verifier contribution has not been isolated",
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
        "evidence_ids": ["receipt-round5-structural-source"],
        "failure_modes": ["reward leakage", "task contamination"],
        "expires_at": "2027-01-01T00:00:00Z",
    }
    source_claim = opportunity_structural_source_payload(structural)
    (
        source_text,
        source_bindings,
        extraction_contract,
    ) = genuine_source_claim(
        purpose="opportunity",
        claim_payload=source_claim,
    )
    harness = AuthorityHarness()
    try:
        _seed_source(
            harness,
            source_evidence_id="source-round5-structural",
            chunk_id="chunk-round5-structural",
            text=source_text,
        )
        _register_and_issue(
            harness,
            receipt_id="receipt-round5-structural-source",
            extraction_id="extraction-round5-structural",
            purpose="opportunity",
            kind="document_chunk",
            subject_id="paper-focus",
            object_id="round5-structural-opportunity",
            predicate="missing_ablation",
            source_evidence_id="source-round5-structural",
            source_text=source_text,
            source_bindings=source_bindings,
            extraction_contract=extraction_contract,
        )
        analyzer = OpportunityAnalyzer(
            authority=harness.authority,
            algorithm_version="paper-opportunity-structural-round5",
        )

        mined = analyzer.mine(
            (),
            structural_evidence=[structural],
            evidence=[],
            dossier_id="dossier-paper",
            privacy_scope="public",
            as_of=dt.datetime(2026, 7, 27, tzinfo=dt.UTC),
        )

        assert len(mined.accepted) == 1
        opportunity = mined.accepted[0]
        receipt = harness.authority.get_receipt(
            str(opportunity.authority_receipt_id)
        )
        assert receipt is not None
        derivation = dict(receipt.claim_payload)
        assert derivation["replayability"] == "deterministic"
        provenance = dict(derivation["provenance"])
        replayed = OpportunityAnalyzer.replay_derivation(provenance)
        assert replayed == dict(derivation["generated_design"])
        assert provenance["transform_output_sha256"] == content_sha256(
            replayed
        )
    finally:
        harness.close()


def test_receipt_replays_retained_source_version_and_detects_tampering() -> None:
    harness = AuthorityHarness()
    try:
        claim = relation_endpoint_input_payload(
            paper_id="paper-a",
            predicate="benchmark_overlap",
            feature="benchmark",
            values=["AtlasBench"],
        )
        (
            source_text,
            source_bindings,
            extraction_contract,
        ) = genuine_source_claim(
            purpose="relation",
            claim_payload=claim,
        )
        _seed_source(
            harness,
            source_evidence_id="source-round5-version",
            chunk_id="chunk-round5-version",
            text=source_text,
        )
        receipt = _register_and_issue(
            harness,
            receipt_id="receipt-round5-version",
            extraction_id="extraction-round5-version",
            purpose="relation",
            kind="document_chunk",
            subject_id="paper-a",
            object_id="paper-a",
            predicate="benchmark_overlap",
            source_evidence_id="source-round5-version",
            source_text=source_text,
            source_bindings=source_bindings,
            extraction_contract=extraction_contract,
        )
        version_id = str(receipt.source_chunk_version_id)
        assert version_id

        replacement = canonical_json(
            {"paper_id": "paper-a", "feature": "replacement"}
        )
        harness.connection.execute(
            """
            UPDATE document_chunks
            SET text = ?, char_count = ?, content_hash = ?
            WHERE id = 'chunk-round5-version'
            """,
            (replacement, len(replacement), content_sha256(replacement)),
        )
        harness.connection.commit()
        assert harness.authority.get_receipt(receipt.id) == receipt

        with pytest.raises(sqlite3.IntegrityError):
            harness.connection.execute(
                """
                DELETE FROM paper_source_chunk_versions
                WHERE source_chunk_version_id = ?
                """,
                (version_id,),
            )
        harness.connection.rollback()

        harness.connection.execute(
            """
            UPDATE paper_source_chunk_versions
            SET source_text = 'tampered retained source'
            WHERE source_chunk_version_id = ?
            """,
            (version_id,),
        )
        harness.connection.commit()
        with pytest.raises(
            EvidenceAuthorityIntegrityError,
            match="retained source version",
        ):
            harness.authority.get_receipt(receipt.id)
    finally:
        harness.close()


def test_repository_uuid_is_re_read_for_every_authority_operation() -> None:
    harness = AuthorityHarness()
    try:
        attestation = harness.authority.repository_attestation
        assert attestation.database_name == "sqlite"
        assert attestation.schema_name == "main"
        assert attestation.search_path == "main"

        harness.connection.execute(
            """
            UPDATE paper_atlas_repository_identity
            SET repository_uuid = ?
            WHERE namespace = 'getinformation.paper-atlas'
            """,
            (str(uuid.uuid4()),),
        )
        harness.connection.commit()

        with pytest.raises(
            EvidenceAuthorityIntegrityError,
            match="repository namespace binding",
        ):
            _ = harness.authority.repository_attestation
    finally:
        harness.close()


def test_repository_authority_holder_rejects_two_field_swap() -> None:
    harness = AuthorityHarness()
    try:
        second = RepositoryPaperAuthority(
            harness.connection,
            dialect="sqlite",
            issuer_id="paper-atlas-second-authority",
            signing_key=b"paper-atlas-second-authority-key",
        )
        repository = PaperAtlasRepository(
            harness.connection,
            dialect="sqlite",
            authority=harness.authority,
        )

        with pytest.raises(AttributeError, match="authority binding is sealed"):
            repository._authority = second

        object.__setattr__(repository, "_authority", second)
        object.__setattr__(
            repository,
            "_authority_attestation",
            second.repository_attestation,
        )
        with pytest.raises(
            EvidenceAuthorityIntegrityError,
            match="construction seal",
        ):
            repository.validate_authority()
    finally:
        harness.close()


class _StaticPostgresCursor:
    def __init__(self, connection: _StaticPostgresConnection) -> None:
        self.connection = connection
        self._row: object = None
        self.description = None

    def __enter__(self) -> _StaticPostgresCursor:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def execute(
        self,
        statement: str,
        params: tuple[object, ...] = (),
    ) -> _StaticPostgresCursor:
        sql = " ".join(statement.split())
        self.connection.statements.append(sql)
        if "SELECT current_database(), current_schema()" in sql:
            self.connection.namespace_reads += 1
            self._row = (
                self.connection.database_name,
                self.connection.schema_name,
                self.connection.search_path,
            )
        elif "SELECT 1 FROM schema_migrations" in sql:
            self._row = (1,)
        elif "INSERT INTO paper_atlas_repository_identity" in sql:
            if self.connection.identity is None:
                self.connection.identity = {
                    "repository_uuid": str(params[1]),
                    "database_name": str(params[2]),
                    "schema_name": str(params[3]),
                    "search_path": str(params[4]),
                }
            self._row = None
        elif (
            "SELECT repository_uuid, database_name, schema_name, search_path "
            "FROM paper_atlas_repository_identity"
        ) in sql:
            self._row = self.connection.identity
        else:
            raise AssertionError(f"unexpected PostgreSQL statement: {sql}")
        return self

    def fetchone(self) -> object:
        return self._row

    def fetchall(self) -> list[object]:
        return [] if self._row is None else [self._row]


class _StaticPostgresTransaction:
    def __enter__(self) -> _StaticPostgresTransaction:
        return self

    def __exit__(self, *_args: object) -> None:
        return None


class _StaticPostgresConnection:
    def __init__(self) -> None:
        self.database_name = "paper_atlas_test"
        self.schema_name = "paper_authority"
        self.search_path = '"paper_authority", public'
        self.identity: dict[str, str] | None = None
        self.namespace_reads = 0
        self.statements: list[str] = []

    def cursor(self) -> _StaticPostgresCursor:
        return _StaticPostgresCursor(self)

    def transaction(self) -> _StaticPostgresTransaction:
        return _StaticPostgresTransaction()


def test_postgres_namespace_is_re_read_without_live_database() -> None:
    connection = _StaticPostgresConnection()
    authority = RepositoryPaperAuthority(
        connection,
        dialect="postgres",
        issuer_id="paper-atlas-static-postgres",
        signing_key=b"paper-atlas-static-postgres-key",
    )

    attestation = authority.repository_attestation
    assert attestation.database_name == "paper_atlas_test"
    assert attestation.schema_name == "paper_authority"
    assert attestation.search_path == '"paper_authority", public'
    reads_before_drift = connection.namespace_reads

    connection.schema_name = "other_schema"
    connection.search_path = '"other_schema", public'
    with pytest.raises(
        EvidenceAuthorityIntegrityError,
        match="repository namespace binding",
    ):
        _ = authority.repository_attestation
    assert connection.namespace_reads > reads_before_drift


def test_postgres_authority_fails_closed_after_search_path_drift() -> None:
    database_url = os.environ.get("GETINFO_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("GETINFO_TEST_DATABASE_URL is not configured")
    psycopg = pytest.importorskip("psycopg")
    schema_a = f"paper_round5_a_{uuid.uuid4().hex[:10]}"
    schema_b = f"paper_round5_b_{uuid.uuid4().hex[:10]}"
    connection = psycopg.connect(database_url)
    try:
        with connection.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{schema_a}"')
            cursor.execute(f'CREATE SCHEMA "{schema_b}"')
            cursor.execute(f'SET search_path TO "{schema_a}"')
        connection.commit()
        apply_migrations(connection)
        authority = RepositoryPaperAuthority(
            connection,
            dialect="postgres",
            issuer_id="paper-atlas-round5-schema-test",
            signing_key=b"paper-atlas-round5-schema-test-key",
        )
        attestation = authority.repository_attestation
        assert attestation.database_name
        assert attestation.schema_name == schema_a
        assert schema_a in attestation.search_path

        with connection.cursor() as cursor:
            cursor.execute(f'SET search_path TO "{schema_b}"')
        connection.commit()
        apply_migrations(connection)

        with pytest.raises(
            EvidenceAuthorityIntegrityError,
            match="repository namespace binding",
        ):
            _ = authority.repository_attestation
    finally:
        connection.rollback()
        with connection.cursor() as cursor:
            cursor.execute("SET search_path TO public")
            cursor.execute(f'DROP SCHEMA IF EXISTS "{schema_a}" CASCADE')
            cursor.execute(f'DROP SCHEMA IF EXISTS "{schema_b}" CASCADE')
        connection.commit()
        connection.close()
