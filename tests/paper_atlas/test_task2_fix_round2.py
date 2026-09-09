from __future__ import annotations

import importlib
import json
import os
import sqlite3
import uuid
from pathlib import Path
from typing import Any

import pytest

from getinfo.dossiers.source_identity import CanonicalSourceIdentity
from getinfo.paper_atlas.integrity import canonical_json, content_sha256
from getinfo.paper_atlas.lineage import LineageBuilder, lineage_claim_sha256
from getinfo.paper_atlas.resolver import (
    IdentityAuthorityIntegrityError,
    PaperIdentityResolver,
    SQLitePaperIdentityAuthority,
    paper_identity_claim_payload,
    paper_identity_claim_sha256,
)
from getinfo.storage.migration_runner import apply_migrations
from tests.paper_atlas.authority_test_support import (
    AuthorityHarness,
    genuine_source_claim,
    store_test_receipts,
)


def _record(**overrides: object) -> dict[str, object]:
    value: dict[str, object] = {
        "record_id": "record-a",
        "source": "official",
        "title": "A Reliable Research Agent",
        "authors": ["Ada Example", "Bo Researcher"],
        "publication_date": "2024-01-03",
        "external_ids": {"doi": "10.1000/a"},
        "evidence_ids": ["ev-a"],
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
    }
    value.update(overrides)
    return value


def _identity_evidence(
    records: list[dict[str, object]],
) -> list[dict[str, object]]:
    receipts: list[dict[str, object]] = []
    for record in records:
        for evidence_id in record.get("evidence_ids", []):
            record_id = str(record["record_id"])
            receipts.append(
                {
                    "id": evidence_id,
                    "dossier_id": record["dossier_id"],
                    "privacy_scope": record["privacy_scope"],
                    "kind": "paper_record",
                    "authorized": True,
                    "authorization_scope": "identity",
                    "subject_id": record_id,
                    "object_id": record_id,
                    "predicate": "paper_identity",
                    "source_span": f"record:{record_id}",
                    "claim_payload": paper_identity_claim_payload(record),
                    "claim_sha256": paper_identity_claim_sha256(record),
                }
            )
    return receipts


def _resolver(database: Path, signing_key: bytes) -> PaperIdentityResolver:
    return PaperIdentityResolver(
        identity_authority=SQLitePaperIdentityAuthority(
            database,
            signing_key=signing_key,
        )
    )


def _resolve(
    resolver: PaperIdentityResolver,
    records: list[dict[str, object]],
):
    authority = resolver._authority
    store_test_receipts(authority, _identity_evidence(records))
    return resolver.resolve(
        records,
        evidence=authority,
    )


def _lineage_evidence(
    evidence_id: str,
    *,
    source_id: str,
    target_id: str,
) -> dict[str, object]:
    return {
        "id": evidence_id,
        "dossier_id": "dossier-paper",
        "privacy_scope": "public",
        "kind": "citation_record",
        "authorized": True,
        "authorization_scope": "lineage",
        "subject_id": source_id,
        "object_id": target_id,
        "predicate": "cites",
        "source_span": f"{source_id} cites {target_id}",
        "claim_sha256": lineage_claim_sha256(
            dossier_id="dossier-paper",
            privacy_scope="public",
            subject_id=source_id,
            object_id=target_id,
            predicate="cites",
            source_span=f"{source_id} cites {target_id}",
        ),
    }


def _build_lineage(
    focal_paper_id: str,
    papers: list[dict[str, object]],
    relations: list[dict[str, object]],
    evidence: list[dict[str, object]],
):
    harness = AuthorityHarness()
    try:
        store_test_receipts(harness.authority, evidence)
        return LineageBuilder().build(
            focal_paper_id,
            papers,
            relations,
            harness.authority,
            dossier_id="dossier-paper",
            privacy_scope="public",
        )
    finally:
        harness.close()


def test_persistent_exact_title_cannot_override_conflicting_same_kind_hard_id(
    tmp_path: Path,
) -> None:
    database = tmp_path / "identity.sqlite"
    key = b"persistent-hard-id-conflict"
    first = _resolve(
        _resolver(database, key),
        [_record(external_ids={"doi": "10.1000/a"})],
    ).canonical_papers[0]

    conflict = _resolve(
        _resolver(database, key),
        [
            _record(
                record_id="record-b",
                external_ids={"doi": "10.1000/b"},
                evidence_ids=["ev-b"],
            )
        ],
    )

    assert conflict.canonical_papers == ()
    assert "identity_authority_conflict:conflicting_doi" in (
        conflict.unresolved_records[0].reasons
    )
    with sqlite3.connect(database) as connection:
        payloads = [
            json.loads(row[0])
            for row in connection.execute(
                "SELECT payload_json FROM paper_identity_authority"
            )
        ]
    assert all(
        not {"10.1000/a", "10.1000/b"}.issubset(
            {value for kind, value in payload["external_ids"] if kind == "doi"}
        )
        for payload in payloads
    )
    assert first.paper_id


def test_partial_replay_returns_cumulative_authority_history(
    tmp_path: Path,
) -> None:
    database = tmp_path / "identity.sqlite"
    key = b"cumulative-authority-history"
    arxiv = _record(
        record_id="arxiv-v1",
        title="Reliable Agent: Preprint",
        external_ids={"arxiv": "2401.01234v1"},
        evidence_ids=["ev-arxiv-v1"],
    )
    bridge = _record(
        record_id="bridge",
        title="A Reliable Research Agent",
        external_ids={
            "arxiv": "2401.01234v2",
            "doi": "10.1000/cumulative",
        },
        evidence_ids=["ev-bridge"],
    )
    _resolve(_resolver(database, key), [arxiv, bridge])
    doi_only = _record(
        record_id="publisher-replay",
        title="A Reliable Research Agent",
        external_ids={"doi": "10.1000/cumulative"},
        evidence_ids=["ev-publisher-replay"],
    )

    replay = _resolve(_resolver(database, key), [doi_only]).canonical_papers[0]

    assert dict(replay.external_ids) == {
        "arxiv": "2401.01234",
        "doi": "10.1000/cumulative",
    }
    assert replay.version_history == ("2401.01234v1", "2401.01234v2")
    assert set(replay.title_aliases) == {
        "Reliable Agent: Preprint",
        "A Reliable Research Agent",
    }
    assert set(replay.source_record_ids) == {
        "arxiv-v1",
        "bridge",
        "publisher-replay",
    }
    assert set(replay.evidence_ids) == {
        "ev-arxiv-v1",
        "ev-bridge",
        "ev-publisher-replay",
    }
    assert replay.identity_receipt_sha256 == content_sha256(
        {
            "external_ids": replay.external_ids,
            "titles": replay.title_aliases,
            "authors": replay.authors,
            "publication_dates": replay.publication_dates,
            "version_history": replay.version_history,
            "source_record_ids": replay.source_record_ids,
            "evidence_ids": replay.evidence_ids,
            "privacy_scope": replay.privacy_scope,
        }
    )


def test_public_resolver_rejects_caller_self_attested_evidence_mappings(
    tmp_path: Path,
) -> None:
    record = _record()
    resolver = _resolver(tmp_path / "identity.sqlite", b"no-self-attestation")

    with pytest.raises(TypeError, match="repository authority attestation"):
        resolver.resolve([record], evidence=_identity_evidence([record]))


def test_identity_and_evidence_authority_tables_are_migration_backed() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        apply_migrations(connection)
        tables = {
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    finally:
        connection.close()

    assert {
        "paper_authority_receipts",
        "paper_identity_authority",
        "paper_identity_authority_history",
        "paper_identity_redirect_authority",
    } <= tables


@pytest.mark.parametrize("derivation_kind", ["miror", "aggregated", "unknown", ""])
def test_unknown_source_derivation_kinds_never_count_as_independent(
    derivation_kind: str,
) -> None:
    identity = CanonicalSourceIdentity(
        source_id="source-a",
        identity_key="source-key",
        actor_id="actor-a",
        actor_kind="organization",
        owner_id="owner-a",
        independence_group="owner:owner-a",
        canonical_work_id="work-a",
        provenance_kind="official_release",
        derivation_kind=derivation_kind,
        lifecycle_status="active",
        verified=True,
        independently_verified=True,
        identity_sha256="a" * 64,
    )

    assert identity.counts_as_independent is False


def test_resolver_canonical_outputs_feed_temporal_lineage_directly(
    tmp_path: Path,
) -> None:
    records = [
        _record(
            record_id="ancestor",
            title="Earlier Method",
            publication_date="2020-01-01",
            external_ids={"doi": "10.1000/ancestor"},
            evidence_ids=["ev-ancestor"],
        ),
        _record(
            record_id="focal",
            title="Later Method",
            publication_date="2024-01-01",
            external_ids={"doi": "10.1000/focal"},
            evidence_ids=["ev-focal"],
        ),
    ]
    resolution = _resolve(
        _resolver(tmp_path / "identity.sqlite", b"resolver-to-lineage"),
        records,
    )
    papers = {
        dict(item.external_ids)["doi"]: item
        for item in resolution.canonical_papers
    }
    focal_id = papers["10.1000/focal"].paper_id
    ancestor_id = papers["10.1000/ancestor"].paper_id

    lineage = _build_lineage(
        focal_id,
        [item.model_dump(mode="json") for item in resolution.canonical_papers],
        [
            {
                "relation_id": "citation",
                "source_id": focal_id,
                "target_id": ancestor_id,
                "relation": "cites",
                "evidence_ids": ["ev-citation"],
            }
        ],
        [
            _lineage_evidence(
                "ev-citation",
                source_id=focal_id,
                target_id=ancestor_id,
            )
        ],
    )

    assert lineage.ancestor_ids == (ancestor_id,)


def test_identity_authority_verifies_every_historical_predecessor(
    tmp_path: Path,
) -> None:
    database = tmp_path / "identity.sqlite"
    key = b"full-history-chain"
    claims = [
        _record(
            record_id="arxiv",
            external_ids={"arxiv": "2401.01234v1"},
            evidence_ids=["ev-arxiv"],
        ),
        _record(
            record_id="doi-bridge",
            external_ids={
                "arxiv": "2401.01234v2",
                "doi": "10.1000/history",
            },
            evidence_ids=["ev-doi-bridge"],
        ),
        _record(
            record_id="openalex-bridge",
            external_ids={
                "doi": "10.1000/history",
                "openalex": "W123",
            },
            evidence_ids=["ev-openalex-bridge"],
        ),
    ]
    for claim in claims:
        _resolve(_resolver(database, key), [claim])
    with sqlite3.connect(database) as connection:
        deleted = connection.execute(
            """
            DELETE FROM paper_identity_authority_history
            WHERE revision = 1
              AND paper_id = (
                SELECT paper_id
                FROM paper_identity_authority
                ORDER BY revision DESC, paper_id
                LIMIT 1
              )
            """
        ).rowcount
        assert deleted == 1

    with pytest.raises(
        IdentityAuthorityIntegrityError,
        match="predecessor|history|revision",
    ):
        _resolve(_resolver(database, key), [claims[-1]])


def test_lineage_hash_sorts_nested_evidence_ids() -> None:
    papers = [
        {"paper_id": "paper-old", "publication_date": "2020-01-01"},
        {"paper_id": "paper-focus", "publication_date": "2024-01-01"},
    ]
    evidence = [
        _lineage_evidence(
            "ev-a",
            source_id="paper-focus",
            target_id="paper-old",
        ),
        _lineage_evidence(
            "ev-b",
            source_id="paper-focus",
            target_id="paper-old",
        ),
    ]
    relation = {
        "relation_id": "citation",
        "source_id": "paper-focus",
        "target_id": "paper-old",
        "relation": "cites",
        "evidence_ids": ["ev-a", "ev-b"],
    }

    forward = _build_lineage(
        "paper-focus",
        papers,
        [relation],
        evidence,
    )
    reverse = _build_lineage(
        "paper-focus",
        papers,
        [{**relation, "evidence_ids": ["ev-b", "ev-a"]}],
        list(reversed(evidence)),
    )

    assert forward.result_sha256 == reverse.result_sha256
    assert forward.model_dump(mode="json") == reverse.model_dump(mode="json")


def _execute(
    connection: Any,
    dialect: str,
    statement: str,
    params: tuple[object, ...],
) -> None:
    sql = statement if dialect == "sqlite" else statement.replace("?", "%s")
    if dialect == "sqlite":
        connection.execute(sql, params)
        return
    with connection.cursor() as cursor:
        cursor.execute(sql, params)


def _authority_source_material() -> tuple[
    str,
    tuple[dict[str, object], ...],
    dict[str, object],
]:
    return genuine_source_claim(
        purpose="identity",
        claim_payload={
            "record_id": "record-a",
            "source": "fixture",
            "title": "paper a",
            "authors": ["ada example"],
            "publication_date": "2024-01-01",
            "external_ids": [["doi", "10.1000/a"]],
            "arxiv_version": None,
            "dossier_id": "dossier-paper",
            "privacy_scope": "public",
        },
    )


def _authority_source_span() -> str:
    source_text, _bindings, _contract = _authority_source_material()
    return source_text


def _authority_source_bindings() -> tuple[dict[str, object], ...]:
    _source_text, bindings, _contract = _authority_source_material()
    return bindings


def _authority_source_contract() -> dict[str, object]:
    _source_text, _bindings, contract = _authority_source_material()
    return contract


def _seed_authority_source(connection: Any, dialect: str) -> None:
    _execute(
        connection,
        dialect,
        """
        INSERT INTO research_dossiers
          (id, slug, title, thesis, status, maturity, priority, privacy_scope,
           primary_topic_id, version, created_at, updated_at, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, 1, ?, ?, '{}')
        """,
        (
            "dossier-paper",
            "dossier-paper",
            "Paper dossier",
            "Authority conformance",
            "investigating",
            "researching",
            "p0",
            "public",
            "2026-07-10T00:00:00Z",
            "2026-07-10T00:00:00Z",
        ),
    )
    _execute(
        connection,
        dialect,
        """
        INSERT INTO source_documents
          (id, source_url, title, source_type, privacy_scope, license_status,
           extraction_method, raw_json, created_at, updated_at)
        VALUES (?, ?, ?, 'paper', 'public', 'private_review_required',
                'fixture', '{}', ?, ?)
        """,
        (
            "document-paper",
            "https://example.test/paper",
            "Paper record",
            "2026-07-10T00:00:00Z",
            "2026-07-10T00:00:00Z",
        ),
    )
    source_span = _authority_source_span()
    _execute(
        connection,
        dialect,
        """
        INSERT INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES (?, ?, 0, '[]', ?, ?, ?, '{}', ?)
        """,
        (
            "chunk-paper",
            "document-paper",
            source_span,
            len(source_span),
            content_sha256(source_span),
            "2026-07-10T00:00:00Z",
        ),
    )
    _execute(
        connection,
        dialect,
        """
        INSERT INTO dossier_evidence
          (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
           source_document_id, document_chunk_id, relation_type, claim_type,
           confidence, privacy_scope, position, added_at, raw_json)
        VALUES (?, ?, ?, 'document', 'source_document', ?, ?, ?, 'supports',
                'fact', 1.0, 'public', 0, ?, '{}')
        """,
        (
            "dossier-evidence-paper",
            "dossier-paper",
            "source-paper-record",
            "document-paper",
            "document-paper",
            "chunk-paper",
            "2026-07-10T00:00:00Z",
        ),
    )
    source_hash = content_sha256(source_span)
    admission = {
        "source_id": "governed-source-paper",
        "target_status": "canonical_verified",
        "trust_ceiling": "primary",
        "quality": {"authority": 1.0, "originality": 1.0},
        "blockers": [],
        "reasons": ["live test source is an admitted original paper"],
        "identity": {
            "identity_key": "https://example.test/paper",
            "canonical_url": "https://example.test/paper",
            "verified": True,
            "independent_evidence_count": 1,
            "evidence_ids": ["governed-capture-paper"],
            "conflicts": [],
        },
    }
    _execute(
        connection,
        dialect,
        """
        INSERT INTO source_universe_sources
          (id, identity_key, display_name, source_type, canonical_url,
           lifecycle_status, trust_ceiling, parent_entity_id, privacy_scope,
           quality_json, admission_json, refresh_policy_json, created_at,
           updated_at, raw_json)
        VALUES (?, ?, ?, 'paper', ?, 'canonical_verified', 'primary', NULL,
                'public', ?, ?, '{}', ?, ?, '{}')
        """,
        (
            "governed-source-paper",
            "https://example.test/paper",
            "Paper record",
            "https://example.test/paper",
            canonical_json(admission["quality"]),
            canonical_json(admission),
            "2026-07-10T00:00:00Z",
            "2026-07-10T00:00:00Z",
        ),
    )
    _execute(
        connection,
        dialect,
        """
        INSERT INTO source_capture_receipts_v2
          (id, source_id, success, captured_at, method, content_sha256,
           body_bytes, status_code, error_type, privacy_scope, raw_json)
        VALUES (?, ?, 1, ?, 'live-test-original-capture', ?, ?, 200, NULL,
                'public', '{}')
        """,
        (
            "governed-capture-paper",
            "governed-source-paper",
            "2026-07-10T00:00:00Z",
            source_hash,
            len(source_span.encode("utf-8")),
        ),
    )
    _execute(
        connection,
        dialect,
        """
        INSERT INTO source_document_records_v2
          (id, canonical_url, source_id, title, author, publisher,
           privacy_scope, rights_basis, created_at, updated_at, raw_json)
        VALUES (?, ?, ?, ?, NULL, 'test publisher', 'public',
                'private_review_required', ?, ?, '{}')
        """,
        (
            "governed-document-paper",
            "https://example.test/paper",
            "governed-source-paper",
            "Paper record",
            "2026-07-10T00:00:00Z",
            "2026-07-10T00:00:00Z",
        ),
    )
    _execute(
        connection,
        dialect,
        """
        INSERT INTO source_document_versions_v2
          (id, document_id, version_number, content_sha256, semantic_sha256,
           object_path, content_type, byte_count, capture_method, captured_at,
           privacy_scope, rights_basis, raw_json)
        VALUES (?, ?, 1, ?, ?, ?, 'text/plain', ?,
                'live-test-original-capture', ?, 'public',
                'private_review_required', '{}')
        """,
        (
            "governed-version-paper",
            "governed-document-paper",
            source_hash,
            source_hash,
            "fixtures/paper_atlas/governed-version-paper.txt",
            len(source_span.encode("utf-8")),
            "2026-07-10T00:00:00Z",
        ),
    )
    _execute(
        connection,
        dialect,
        """
        INSERT INTO source_passage_anchors_v2
          (id, document_id, version_id, representation_id, anchor_key,
           block_index, block_type, start_offset, end_offset, text_sha256,
           preview_text, created_at, raw_json)
        VALUES (?, ?, ?, NULL, ?, 0, 'paragraph', 0, ?, ?, ?, ?, '{}')
        """,
        (
            "governed-anchor-paper",
            "governed-document-paper",
            "governed-version-paper",
            "chunk-paper",
            len(source_span),
            source_hash,
            source_span,
            "2026-07-10T00:00:00Z",
        ),
    )
    connection.commit()


def test_postgres_authority_reconnect_conformance_when_configured() -> None:
    database_url = os.environ.get("GETINFO_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("GETINFO_TEST_DATABASE_URL is not configured")
    psycopg = pytest.importorskip("psycopg")
    authority_module = importlib.import_module("getinfo.paper_atlas.authority")
    authority_type = authority_module.RepositoryPaperAuthority
    schema = f"paper_authority_{uuid.uuid4().hex[:12]}"
    connection = psycopg.connect(database_url)
    try:
        with connection.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{schema}"')
            cursor.execute(f'SET search_path TO "{schema}"')
        connection.commit()
        apply_migrations(connection)
        _seed_authority_source(connection, "postgres")
        authority = authority_type(
            connection,
            dialect="postgres",
            issuer_id="paper-atlas-test",
            signing_key=b"postgres-authority-conformance",
        )
        assert connection.info.transaction_status.name == "IDLE"
        first_attestation = authority.repository_attestation
        assert connection.info.transaction_status.name == "IDLE"
        authority.register_source_extraction(
            extraction_id="extraction-paper-record",
            dossier_id="dossier-paper",
            privacy_scope="public",
            purpose="identity",
            kind="paper_record",
            subject_id="record-a",
            object_id="record-a",
            predicate="paper_identity",
            source_evidence_id="source-paper-record",
            span_start=0,
            span_end=len(_authority_source_span()),
            source_bindings=_authority_source_bindings(),
            extraction_contract=_authority_source_contract(),
        )
        assert connection.info.transaction_status.name == "IDLE"
        receipt = authority.issue_source_receipt(
            receipt_id="ev-paper-record",
            dossier_id="dossier-paper",
            privacy_scope="public",
            purpose="identity",
            kind="paper_record",
            subject_id="record-a",
            object_id="record-a",
            predicate="paper_identity",
            source_evidence_id="source-paper-record",
            extraction_id="extraction-paper-record",
            source_span=_authority_source_span(),
        )
        assert connection.info.transaction_status.name == "IDLE"
        connection.close()

        connection = psycopg.connect(database_url)
        with connection.cursor() as cursor:
            cursor.execute(f'SET search_path TO "{schema}"')
        connection.commit()
        reconnected = authority_type(
            connection,
            dialect="postgres",
            issuer_id="paper-atlas-test",
            signing_key=b"postgres-authority-conformance",
        )
        assert connection.info.transaction_status.name == "IDLE"
        assert reconnected.get_receipt(receipt.id) == receipt
        assert connection.info.transaction_status.name == "IDLE"
        assert receipt.issuer_id == "paper-atlas-test"
        assert (
            reconnected.repository_attestation.repository_uuid
            == first_attestation.repository_uuid
        )
        assert (
            reconnected.repository_attestation.repository_binding_sha256
            == first_attestation.repository_binding_sha256
        )
    finally:
        if connection.closed:
            connection = psycopg.connect(database_url)
        connection.rollback()
        with connection.cursor() as cursor:
            cursor.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        connection.commit()
        connection.close()
