from __future__ import annotations

import sqlite3
import uuid
from typing import Any

import pytest

from getinfo.storage.migration_runner import apply_migrations


ARCHIVE_TABLE = "paper_atlas_task23_persistence_archive"
OUTPUT_TABLE = "paper_atlas_analysis_outputs"
RECEIPT_TABLE = "paper_atlas_task23_producer_receipts"
EXECUTION_TABLE = "paper_atlas_task23_execution_records"
NOW = "2026-07-28T00:00:00Z"
SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "c" * 64
SHA_D = "d" * 64
SHA_E = "e" * 64
SHA_F = "f" * 64


def _seed_atlas_scope(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        INSERT INTO research_dossiers
          (id, slug, title, thesis, status, maturity, priority, privacy_scope,
           version, created_at, updated_at, raw_json)
        VALUES ('dossier-a', 'dossier-a', 'Dossier A', 'Migration fixture',
                'investigating', 'researching', 'p0', 'public', 1, ?, ?, '{}')
        """,
        (NOW, NOW),
    )
    connection.execute(
        """
        INSERT INTO paper_atlases
          (id, dossier_id, focal_paper_id, privacy_scope, created_at)
        VALUES ('atlas-a', 'dossier-a', 'paper-a', 'public', ?)
        """,
        (NOW,),
    )
    for version, payload_sha256 in ((1, SHA_A), (2, SHA_B)):
        connection.execute(
            """
            INSERT INTO paper_atlas_versions
              (id, atlas_id, version, schema_version, payload_json,
               payload_sha256, created_at)
            VALUES (?, 'atlas-a', ?, 1, '{}', ?, ?)
            """,
            (f"atlas-version-{version}", version, payload_sha256, NOW),
        )


def _insert_legacy_output(
    connection: sqlite3.Connection,
    *,
    output_id: str,
    source_atlas_version_id: str | None,
    producer_receipt_id: str | None = None,
    payload_sha256: str = SHA_C,
) -> None:
    columns = [
        "id",
        "atlas_id",
        "source_atlas_version_id",
        "dossier_id",
        "focal_paper_id",
        "privacy_scope",
        "output_kind",
        "status",
        "payload_json",
        "payload_sha256",
        "authority_issuer_id",
        "authority_attestation_sha256",
        "identity_authority_receipt_sha256",
        "created_at",
    ]
    values: list[str | None] = [
        output_id,
        "atlas-a",
        source_atlas_version_id,
        "dossier-a",
        "paper-a",
        "public",
        "novelty_delta",
        "complete",
        '{"value":"same"}',
        payload_sha256,
        "issuer-a",
        SHA_D,
        SHA_E,
        NOW,
    ]
    if producer_receipt_id is not None:
        columns.append("producer_receipt_id")
        values.append(producer_receipt_id)
    placeholders = ", ".join("?" for _ in values)
    connection.execute(
        f"""
        INSERT INTO {OUTPUT_TABLE} ({", ".join(columns)})
        VALUES ({placeholders})
        """,
        values,
    )


def _insert_legacy_receipt(
    connection: sqlite3.Connection,
    *,
    receipt_id: str,
    execution_record_id: str | None = None,
) -> None:
    columns = [
        "id",
        "atlas_id",
        "output_kind",
        "canonical_payload_sha256",
        "receipt_json",
        "receipt_sha256",
        "signature_sha256",
        "created_at",
    ]
    values: list[str | None] = [
        receipt_id,
        "atlas-a",
        "novelty_delta",
        SHA_C,
        '{"receipt":"legacy"}',
        SHA_D,
        SHA_E,
        NOW,
    ]
    if execution_record_id is not None:
        columns.extend(
            (
                "execution_record_id",
                "execution_record_sha256",
                "canonical_source_root_sha256",
            )
        )
        values.extend((execution_record_id, SHA_F, SHA_A))
    placeholders = ", ".join("?" for _ in values)
    connection.execute(
        f"""
        INSERT INTO {RECEIPT_TABLE} ({", ".join(columns)})
        VALUES ({placeholders})
        """,
        values,
    )


def _insert_legacy_execution(
    connection: sqlite3.Connection,
    *,
    execution_id: str,
    source_atlas_version_id: str,
) -> None:
    connection.execute(
        f"""
        INSERT INTO {EXECUTION_TABLE}
          (id, invocation_id, atlas_id, source_atlas_version_id, output_kind,
           producer_kind, producer_version, request_sha256, input_sha256,
           code_identity_sha256, status, record_json, record_sha256,
           signature_sha256, started_at, completed_at)
        VALUES (?, 'invocation-a', 'atlas-a', ?, 'novelty_delta',
                'novelty_delta_producer', '1', ?, ?, ?, 'completed',
                '{{"record":"valid"}}', ?, ?, ?, ?)
        """,
        (
            execution_id,
            source_atlas_version_id,
            SHA_A,
            SHA_B,
            SHA_C,
            SHA_F,
            SHA_E,
            NOW,
            NOW,
        ),
    )


def _sqlite_columns(
    connection: sqlite3.Connection,
    table: str,
) -> dict[str, tuple[Any, ...]]:
    return {
        str(row[1]): tuple(row)
        for row in connection.execute(f"PRAGMA table_info({table})")
    }


def _sqlite_primary_key(
    connection: sqlite3.Connection,
    table: str,
) -> tuple[str, ...]:
    columns = _sqlite_columns(connection, table)
    return tuple(
        name
        for name, row in sorted(
            columns.items(),
            key=lambda item: int(item[1][5]),
        )
        if int(row[5]) > 0
    )


def _insert_versioned_chain(
    connection: sqlite3.Connection,
    *,
    source_atlas_version_id: str,
    suffix: str,
) -> None:
    connection.execute(
        f"""
        INSERT INTO {EXECUTION_TABLE}
          (source_atlas_version_id, id, invocation_id, atlas_id, output_kind,
           producer_kind, producer_version, request_sha256, input_sha256,
           code_identity_sha256, status, record_json, record_sha256,
           signature_sha256, started_at, completed_at)
        VALUES (?, 'shared-execution-id', 'shared-invocation', 'atlas-a',
                'novelty_delta', 'novelty_delta_producer', '1', ?, ?, ?,
                'completed', ?, ?, ?, ?, ?)
        """,
        (
            source_atlas_version_id,
            SHA_A,
            SHA_B,
            SHA_C,
            f'{{"record":"{suffix}"}}',
            SHA_F,
            SHA_E,
            NOW,
            NOW,
        ),
    )
    connection.execute(
        f"""
        INSERT INTO {RECEIPT_TABLE}
          (source_atlas_version_id, id, atlas_id, output_kind,
           canonical_payload_sha256, receipt_json, receipt_sha256,
           signature_sha256, created_at, execution_record_id,
           execution_record_sha256, canonical_source_root_sha256)
        VALUES (?, 'shared-receipt-id', 'atlas-a', 'novelty_delta', ?,
                ?, ?, ?, ?, 'shared-execution-id', ?, ?)
        """,
        (
            source_atlas_version_id,
            SHA_C,
            f'{{"receipt":"{suffix}"}}',
            SHA_D,
            SHA_E,
            NOW,
            SHA_F,
            SHA_A,
        ),
    )
    connection.execute(
        f"""
        INSERT INTO {OUTPUT_TABLE}
          (source_atlas_version_id, id, atlas_id, dossier_id, focal_paper_id,
           privacy_scope, output_kind, status, payload_json, payload_sha256,
           authority_issuer_id, authority_attestation_sha256,
           identity_authority_receipt_sha256, producer_receipt_id, created_at)
        VALUES (?, 'shared-output-id', 'atlas-a', 'dossier-a', 'paper-a',
                'public', 'novelty_delta', 'complete', '{{"value":"same"}}', ?,
                'issuer-a', ?, ?, 'shared-receipt-id', ?)
        """,
        (source_atlas_version_id, SHA_C, SHA_D, SHA_E, NOW),
    )


def test_upgrade_from_22_quarantines_completed_execution_without_receipt() -> None:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        apply_migrations(connection, target_version=22)
        _seed_atlas_scope(connection)
        _insert_versioned_chain(
            connection,
            source_atlas_version_id="atlas-version-1",
            suffix="valid",
        )
        connection.execute(
            f"""
            INSERT INTO {EXECUTION_TABLE}
              (source_atlas_version_id, id, invocation_id, atlas_id,
               output_kind, producer_kind, producer_version, request_sha256,
               input_sha256, code_identity_sha256, status, record_json,
               record_sha256, signature_sha256, started_at, completed_at)
            VALUES ('atlas-version-1', 'missing-receipt-execution',
                    'missing-receipt-invocation', 'atlas-a',
                    'method_anatomy', 'method_anatomy_producer', '1',
                    ?, ?, ?, 'completed', '{{"record":"unbound"}}',
                    ?, ?, ?, ?)
            """,
            (SHA_A, SHA_B, SHA_C, SHA_F, SHA_E, NOW, NOW),
        )
        connection.commit()

        upgraded = apply_migrations(connection, target_version=23)

        assert upgraded.applied_versions == (23,)
        quarantined = connection.execute(
            f"""
            SELECT status, record_json, record_sha256, signature_sha256,
                   completed_at, error_type
            FROM {EXECUTION_TABLE}
            WHERE source_atlas_version_id='atlas-version-1'
              AND id='missing-receipt-execution'
            """
        ).fetchone()
        assert quarantined is not None
        assert quarantined["status"] == "failed"
        assert quarantined["record_json"] is None
        assert quarantined["record_sha256"] is None
        assert quarantined["signature_sha256"] is None
        assert quarantined["completed_at"] == NOW
        assert quarantined["error_type"] == "MigrationMissingExecutionReceipt"
        valid = connection.execute(
            f"""
            SELECT status, error_type
            FROM {EXECUTION_TABLE}
            WHERE source_atlas_version_id='atlas-version-1'
              AND id='shared-execution-id'
            """
        ).fetchone()
        assert valid is not None
        assert valid["status"] == "completed"
        assert valid["error_type"] is None
        missing_completed = connection.execute(
            f"""
            SELECT COUNT(*)
            FROM {EXECUTION_TABLE} AS execution
            WHERE execution.status='completed'
              AND NOT EXISTS (
                SELECT 1
                FROM {RECEIPT_TABLE} AS receipt
                WHERE receipt.source_atlas_version_id
                      = execution.source_atlas_version_id
                  AND receipt.execution_record_id = execution.id
              )
            """
        ).fetchone()[0]
        assert missing_completed == 0
    finally:
        connection.close()


def test_upgrade_from_17_archives_null_and_unbound_outputs() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        apply_migrations(connection, target_version=17)
        _seed_atlas_scope(connection)
        _insert_legacy_output(
            connection,
            output_id="legacy-null-output",
            source_atlas_version_id=None,
        )
        _insert_legacy_output(
            connection,
            output_id="legacy-unbound-output",
            source_atlas_version_id="atlas-version-1",
            payload_sha256=SHA_F,
        )
        connection.commit()

        result = apply_migrations(connection, target_version=20)

        assert result.previous_version == 17
        assert result.applied_versions == (18, 19, 20)
        assert connection.execute(
            f"SELECT COUNT(*) FROM {OUTPUT_TABLE}"
        ).fetchone() == (0,)
        assert connection.execute(
            f"""
            SELECT legacy_id, archive_reason
            FROM {ARCHIVE_TABLE}
            WHERE source_table=?
            ORDER BY legacy_id
            """,
            (OUTPUT_TABLE,),
        ).fetchall() == [
            ("legacy-null-output", "missing_source_atlas_version"),
            ("legacy-unbound-output", "missing_producer_receipt_binding"),
        ]
    finally:
        connection.close()


def test_upgrade_from_18_archives_receipts_without_execution_bindings() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        apply_migrations(connection, target_version=18)
        _seed_atlas_scope(connection)
        _insert_legacy_receipt(connection, receipt_id="legacy-receipt")
        _insert_legacy_output(
            connection,
            output_id="legacy-output",
            source_atlas_version_id="atlas-version-1",
            producer_receipt_id="legacy-receipt",
        )
        connection.commit()

        result = apply_migrations(connection, target_version=20)

        assert result.previous_version == 18
        assert result.applied_versions == (19, 20)
        assert connection.execute(
            f"SELECT COUNT(*) FROM {RECEIPT_TABLE}"
        ).fetchone() == (0,)
        assert connection.execute(
            f"SELECT COUNT(*) FROM {OUTPUT_TABLE}"
        ).fetchone() == (0,)
        assert connection.execute(
            f"""
            SELECT source_table, legacy_id, archive_reason
            FROM {ARCHIVE_TABLE}
            ORDER BY source_table, legacy_id
            """
        ).fetchall() == [
            (
                OUTPUT_TABLE,
                "legacy-output",
                "invalid_producer_receipt_binding",
            ),
            (
                RECEIPT_TABLE,
                "legacy-receipt",
                "missing_execution_record_binding",
            ),
        ]
    finally:
        connection.close()


def test_upgrade_from_19_preserves_valid_version_bound_chain() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        apply_migrations(connection, target_version=19)
        _seed_atlas_scope(connection)
        _insert_legacy_execution(
            connection,
            execution_id="execution-a",
            source_atlas_version_id="atlas-version-1",
        )
        _insert_legacy_receipt(
            connection,
            receipt_id="receipt-a",
            execution_record_id="execution-a",
        )
        _insert_legacy_output(
            connection,
            output_id="output-a",
            source_atlas_version_id="atlas-version-1",
            producer_receipt_id="receipt-a",
        )
        connection.commit()

        first = apply_migrations(connection, target_version=20)
        second = apply_migrations(connection, target_version=20)

        assert first.previous_version == 19
        assert first.applied_versions == (20,)
        assert second.previous_version == 20
        assert second.applied_versions == ()
        assert connection.execute(
            f"""
            SELECT id, source_atlas_version_id, producer_receipt_id
            FROM {OUTPUT_TABLE}
            """
        ).fetchall() == [("output-a", "atlas-version-1", "receipt-a")]
        assert connection.execute(
            f"""
            SELECT id, source_atlas_version_id, execution_record_id
            FROM {RECEIPT_TABLE}
            """
        ).fetchall() == [("receipt-a", "atlas-version-1", "execution-a")]
        assert connection.execute(
            f"SELECT id, source_atlas_version_id FROM {EXECUTION_TABLE}"
        ).fetchall() == [("execution-a", "atlas-version-1")]
        assert connection.execute(
            f"SELECT COUNT(*) FROM {ARCHIVE_TABLE}"
        ).fetchone() == (0,)
    finally:
        connection.close()


def test_version_scoped_ids_and_keys_allow_successor_payload_reuse() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        apply_migrations(connection, target_version=20)
        _seed_atlas_scope(connection)
        _insert_versioned_chain(
            connection,
            source_atlas_version_id="atlas-version-1",
            suffix="v1",
        )
        _insert_versioned_chain(
            connection,
            source_atlas_version_id="atlas-version-2",
            suffix="v2",
        )

        assert _sqlite_primary_key(connection, OUTPUT_TABLE) == (
            "source_atlas_version_id",
            "id",
        )
        assert _sqlite_primary_key(connection, RECEIPT_TABLE) == (
            "source_atlas_version_id",
            "id",
        )
        assert _sqlite_primary_key(connection, EXECUTION_TABLE) == (
            "source_atlas_version_id",
            "id",
        )
        assert connection.execute(
            f"SELECT COUNT(*) FROM {OUTPUT_TABLE}"
        ).fetchone() == (2,)
        assert connection.execute(
            f"SELECT COUNT(*) FROM {RECEIPT_TABLE}"
        ).fetchone() == (2,)
        assert connection.execute(
            f"SELECT COUNT(*) FROM {EXECUTION_TABLE}"
        ).fetchone() == (2,)
    finally:
        connection.close()


def test_active_version_bindings_are_non_null_and_fail_closed() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        apply_migrations(connection, target_version=20)
        _seed_atlas_scope(connection)
        for table, column in (
            (OUTPUT_TABLE, "source_atlas_version_id"),
            (OUTPUT_TABLE, "producer_receipt_id"),
            (RECEIPT_TABLE, "source_atlas_version_id"),
            (RECEIPT_TABLE, "execution_record_id"),
            (EXECUTION_TABLE, "source_atlas_version_id"),
        ):
            assert int(_sqlite_columns(connection, table)[column][3]) == 1

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                f"""
                INSERT INTO {EXECUTION_TABLE}
                  (source_atlas_version_id, id, invocation_id, atlas_id,
                   output_kind, producer_kind, producer_version,
                   request_sha256, input_sha256, code_identity_sha256,
                   status, started_at)
                VALUES (NULL, 'bad-execution', 'bad-invocation', 'atlas-a',
                        'novelty_delta', 'producer', '1', ?, ?, ?, 'running', ?)
                """,
                (SHA_A, SHA_B, SHA_C, NOW),
            )

        _insert_versioned_chain(
            connection,
            source_atlas_version_id="atlas-version-1",
            suffix="v1",
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                f"""
                UPDATE {OUTPUT_TABLE}
                SET source_atlas_version_id='atlas-version-2'
                WHERE source_atlas_version_id='atlas-version-1'
                  AND id='shared-output-id'
                """
            )
    finally:
        connection.close()


def test_postgres_versioned_persistence_migration_when_configured(
    paper_atlas_database_url: str | None,
) -> None:
    if not paper_atlas_database_url:
        pytest.skip("GETINFO_TEST_DATABASE_URL is not configured")
    psycopg = pytest.importorskip("psycopg")
    schema = f"paper_atlas_v20_{uuid.uuid4().hex[:12]}"
    connection = psycopg.connect(paper_atlas_database_url)
    try:
        with connection.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{schema}"')
            cursor.execute(f'SET search_path TO "{schema}"')
        connection.commit()

        first = apply_migrations(connection, target_version=20)
        second = apply_migrations(connection, target_version=20)

        assert first.current_version == 20
        assert first.applied_versions[-1:] == (20,)
        assert second.applied_versions == ()
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT column_name, is_nullable
                FROM information_schema.columns
                WHERE table_schema=%s
                  AND table_name IN (
                    'paper_atlas_analysis_outputs',
                    'paper_atlas_task23_producer_receipts',
                    'paper_atlas_task23_execution_records'
                  )
                  AND column_name='source_atlas_version_id'
                ORDER BY table_name
                """,
                (schema,),
            )
            assert cursor.fetchall() == [
                ("source_atlas_version_id", "NO"),
                ("source_atlas_version_id", "NO"),
                ("source_atlas_version_id", "NO"),
            ]
            cursor.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema=%s AND table_name=%s
                """,
                (schema, ARCHIVE_TABLE),
            )
            assert cursor.fetchone() == (ARCHIVE_TABLE,)
    finally:
        connection.rollback()
        with connection.cursor() as cursor:
            cursor.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        connection.commit()
        connection.close()
