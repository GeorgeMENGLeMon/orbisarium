from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from getinfo.storage.migration_runner import (
    MigrationChecksumMismatch,
    MigrationTargetError,
    apply_migrations,
    discover_migrations,
)
from getinfo.storage.sqlite_capsule import init_sqlite


DOSSIER_TABLES = {
    "research_dossiers",
    "dossier_evidence",
    "dossier_questions",
    "dossier_claims",
    "dossier_hypotheses",
    "dossier_forecasts",
    "dossier_actions",
    "dossier_events",
    "dossier_snapshots",
}

SOURCE_UNIVERSE_TABLES = {
    "source_universe_sources",
    "source_universe_channels",
    "source_identity_aliases_v2",
    "source_identity_evidence",
    "source_quality_assessments",
    "source_capture_receipts_v2",
    "source_discovery_candidates_v2",
    "source_coverage_snapshots_v2",
    "source_document_records_v2",
    "source_document_versions_v2",
    "source_document_representations_v2",
    "source_passage_anchors_v2",
    "entity_profiles_v2",
    "entity_profile_channels_v2",
    "entity_profile_claims_v2",
}
ANALYSIS_DERIVATION_TABLES = {"analysis_artifact_derivations"}
MICROKERNEL_TABLES = {
    "research_processes",
    "research_interrupts",
    "autonomy_leases",
    "cognitive_decisions",
    "research_process_events",
}
PAPER_ATLAS_BASE_TABLES = {
    "paper_atlases",
    "paper_nodes",
    "paper_edges",
    "paper_atlas_versions",
}
PAPER_ATLAS_PROJECTION_TABLES = {
    "paper_atlas_generated_assets",
    "paper_atlas_generated_asset_producers",
    "paper_atlas_generated_asset_versions",
    "paper_atlas_generated_asset_progress",
}
PAPER_ATLAS_AUTHORITY_TABLES = {
    "paper_authority_receipts",
    "paper_identity_authority",
    "paper_identity_authority_history",
    "paper_identity_redirect_authority",
}
PAPER_ATLAS_ANALYSIS_TABLES = {
    "paper_atlas_analysis_outputs",
    "paper_atlas_task23_producer_receipts",
    "paper_atlas_task23_execution_records",
    "paper_atlas_task23_persistence_archive",
}
PAPER_ATLAS_TABLES = PAPER_ATLAS_BASE_TABLES | PAPER_ATLAS_PROJECTION_TABLES
PAPER_ATLAS_MIGRATION_TABLES = (
    PAPER_ATLAS_TABLES
    | PAPER_ATLAS_AUTHORITY_TABLES
    | PAPER_ATLAS_ANALYSIS_TABLES
)
PAPER_ATLAS_PROJECTION_INDEXES = {
    "idx_paper_atlas_generated_producers_atlas",
    "idx_paper_atlas_generated_versions_asset",
    "idx_paper_atlas_generated_progress_version",
}
FORESIGHT_TABLES = {"foresight_calibration_aggregates"}
FORESIGHT_GOVERNANCE_TABLES = {
    "foresight_operations",
    "foresight_contract_envelopes",
    "foresight_resolution_outbox",
}
MICROKERNEL_INDEXES = {
    "idx_research_processes_state_priority_updated",
    "idx_research_processes_state_oldest",
    "idx_research_processes_state_updated_epoch",
    "idx_research_processes_state_priority_epoch",
    "idx_research_interrupts_state_seen",
    "idx_research_interrupts_dedupe",
    "idx_research_interrupts_pending",
    "idx_research_interrupts_priority_backfill",
    "idx_autonomy_leases_state_expiry",
    "idx_cognitive_decisions_process",
    "idx_research_process_events_sequence",
}


def _table_names(connection: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }


def test_dossier_migration_is_idempotent() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        first = apply_migrations(connection)
        second = apply_migrations(connection)

        assert first.previous_version == 0
        assert first.current_version == 28
        assert first.applied_versions == tuple(range(1, 29))
        assert second.current_version == 28
        assert second.applied_versions == ()
        assert DOSSIER_TABLES <= _table_names(connection)
        assert SOURCE_UNIVERSE_TABLES <= _table_names(connection)
        assert ANALYSIS_DERIVATION_TABLES <= _table_names(connection)
        assert MICROKERNEL_TABLES <= _table_names(connection)
        assert PAPER_ATLAS_MIGRATION_TABLES <= _table_names(connection)
        assert FORESIGHT_TABLES <= _table_names(connection)
        assert FORESIGHT_GOVERNANCE_TABLES <= _table_names(connection)
    finally:
        connection.close()


def test_init_sqlite_records_versioned_migrations(tmp_path: Path) -> None:
    database = init_sqlite(tmp_path / "run.sqlite")
    with sqlite3.connect(database) as connection:
        versions = [
            int(row[0])
            for row in connection.execute(
                "SELECT version FROM schema_migrations ORDER BY version"
            ).fetchall()
        ]
    assert versions == list(range(1, 29))


def test_existing_database_can_upgrade_one_version_at_a_time() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        baseline = apply_migrations(connection, target_version=1)
        assert baseline.current_version == 1
        assert "sources" in _table_names(connection)
        assert "research_dossiers" not in _table_names(connection)

        upgraded = apply_migrations(connection, target_version=2)
        assert upgraded.previous_version == 1
        assert upgraded.applied_versions == (2,)
        assert DOSSIER_TABLES <= _table_names(connection)

        source_upgrade = apply_migrations(connection, target_version=3)
        assert source_upgrade.previous_version == 2
        assert source_upgrade.applied_versions == (3,)
        assert SOURCE_UNIVERSE_TABLES <= _table_names(connection)

        derivation_upgrade = apply_migrations(connection, target_version=4)
        assert derivation_upgrade.previous_version == 3
        assert derivation_upgrade.applied_versions == (4,)
        assert ANALYSIS_DERIVATION_TABLES <= _table_names(connection)

        microkernel_upgrade = apply_migrations(connection, target_version=5)
        assert microkernel_upgrade.previous_version == 4
        assert microkernel_upgrade.applied_versions == (5,)
        assert MICROKERNEL_TABLES <= _table_names(connection)

        interrupt_priority_upgrade = apply_migrations(connection, target_version=6)
        assert interrupt_priority_upgrade.previous_version == 5
        assert interrupt_priority_upgrade.applied_versions == (6,)

        backfill_index_upgrade = apply_migrations(connection, target_version=7)
        assert backfill_index_upgrade.previous_version == 6
        assert backfill_index_upgrade.applied_versions == (7,)

        oldest_queue_upgrade = apply_migrations(connection, target_version=8)
        assert oldest_queue_upgrade.previous_version == 7
        assert oldest_queue_upgrade.applied_versions == (8,)

        epoch_upgrade = apply_migrations(connection, target_version=9)
        assert epoch_upgrade.previous_version == 8
        assert epoch_upgrade.applied_versions == (9,)

        repair_upgrade = apply_migrations(connection, target_version=10)
        assert repair_upgrade.previous_version == 9
        assert repair_upgrade.applied_versions == (10,)

        priority_epoch_upgrade = apply_migrations(connection, target_version=11)
        assert priority_epoch_upgrade.previous_version == 10
        assert priority_epoch_upgrade.applied_versions == (11,)

        paper_atlas_upgrade = apply_migrations(connection, target_version=12)
        assert paper_atlas_upgrade.previous_version == 11
        assert paper_atlas_upgrade.applied_versions == (12,)
        assert PAPER_ATLAS_BASE_TABLES <= _table_names(connection)

        foresight_upgrade = apply_migrations(connection, target_version=13)
        assert foresight_upgrade.previous_version == 12
        assert foresight_upgrade.applied_versions == (13,)
        assert FORESIGHT_TABLES <= _table_names(connection)

        projection_upgrade = apply_migrations(connection, target_version=14)
        assert projection_upgrade.previous_version == 13
        assert projection_upgrade.applied_versions == (14,)
        assert PAPER_ATLAS_TABLES <= _table_names(connection)

        governance_upgrade = apply_migrations(connection, target_version=15)
        assert governance_upgrade.previous_version == 14
        assert governance_upgrade.applied_versions == (15,)
        assert FORESIGHT_GOVERNANCE_TABLES <= _table_names(connection)

        authority_upgrade = apply_migrations(connection, target_version=16)
        assert authority_upgrade.previous_version == 15
        assert authority_upgrade.applied_versions == (16,)
        assert PAPER_ATLAS_AUTHORITY_TABLES <= _table_names(connection)

        authority_rerun = apply_migrations(connection, target_version=16)
        assert authority_rerun.previous_version == 16
        assert authority_rerun.applied_versions == ()
    finally:
        connection.close()


def test_unversioned_legacy_schema_is_adopted_without_data_loss() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        baseline = discover_migrations()[0]
        connection.executescript(baseline.sql)
        connection.execute(
            """
            INSERT INTO sources (id, name, status, raw_json)
            VALUES ('legacy_source', 'Legacy Source', 'active', '{}')
            """
        )
        connection.commit()

        result = apply_migrations(connection)

        assert result.applied_versions == tuple(range(1, 29))
        assert connection.execute(
            "SELECT name FROM sources WHERE id = 'legacy_source'"
        ).fetchone()[0] == "Legacy Source"
        assert DOSSIER_TABLES <= _table_names(connection)
        assert SOURCE_UNIVERSE_TABLES <= _table_names(connection)
        assert ANALYSIS_DERIVATION_TABLES <= _table_names(connection)
        assert MICROKERNEL_TABLES <= _table_names(connection)
        assert PAPER_ATLAS_MIGRATION_TABLES <= _table_names(connection)
        assert FORESIGHT_TABLES <= _table_names(connection)
        assert FORESIGHT_GOVERNANCE_TABLES <= _table_names(connection)
    finally:
        connection.close()


def test_migration_rejects_downgrade_target() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        apply_migrations(connection)
        with pytest.raises(MigrationTargetError, match="downgrade"):
            apply_migrations(connection, target_version=1)
    finally:
        connection.close()


def test_migration_rejects_checksum_drift() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        apply_migrations(connection)
        connection.execute(
            "UPDATE schema_migrations SET checksum = 'tampered' WHERE version = 2"
        )
        connection.commit()
        with pytest.raises(MigrationChecksumMismatch, match="version 2"):
            apply_migrations(connection)
    finally:
        connection.close()


def test_dossier_schema_has_version_privacy_indexes_and_event_sequence() -> None:
    connection = sqlite3.connect(":memory:")
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        apply_migrations(connection)
        dossier_columns = {
            str(row[1]) for row in connection.execute("PRAGMA table_info(research_dossiers)")
        }
        assert {"primary_topic_id", "privacy_scope", "version", "updated_at"} <= dossier_columns

        index_names = {
            str(row[1]) for row in connection.execute("PRAGMA index_list(research_dossiers)")
        }
        assert {
            "idx_research_dossiers_status_priority",
            "idx_research_dossiers_topic",
            "idx_research_dossiers_updated",
        } <= index_names

        connection.execute(
            """
            INSERT INTO research_dossiers
              (id, slug, title, thesis, status, maturity, priority, privacy_scope,
               primary_topic_id, version, created_at, updated_at, raw_json)
            VALUES ('dossier_test', 'dossier-test', 'Dossier Test', 'Test the schema.',
                    'candidate', 'seed', 'p0', 'private', 'topic_test', 1,
                    '2026-07-10T00:00:00Z', '2026-07-10T00:00:00Z', '{}')
            """
        )
        connection.execute(
            """
            INSERT INTO dossier_events
              (id, dossier_id, sequence_no, event_type, actor_type, actor_id,
               payload_json, created_at)
            VALUES ('event_1', 'dossier_test', 1, 'dossier.created', 'system',
                    'migration-test', '{}', '2026-07-10T00:00:00Z')
            """
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                """
                INSERT INTO dossier_events
                  (id, dossier_id, sequence_no, event_type, actor_type, actor_id,
                   payload_json, created_at)
                VALUES ('event_2', 'dossier_test', 1, 'duplicate.sequence', 'system',
                        'migration-test', '{}', '2026-07-10T00:00:01Z')
                """
            )
    finally:
        connection.close()


def test_postgres_dossier_migration_path_when_configured() -> None:
    database_url = os.environ.get("GETINFO_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("GETINFO_TEST_DATABASE_URL is not configured")
    psycopg = pytest.importorskip("psycopg")
    schema_name = f"getinfo_migration_test_{uuid.uuid4().hex[:12]}"
    connection = psycopg.connect(database_url)
    try:
        with connection.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{schema_name}"')
            cursor.execute(f'SET search_path TO "{schema_name}"')
        connection.commit()

        result = apply_migrations(connection)
        assert result.current_version == 23
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = %s",
                (schema_name,),
            )
            tables = {str(row[0]) for row in cursor.fetchall()}
        assert DOSSIER_TABLES <= tables
        assert SOURCE_UNIVERSE_TABLES <= tables
        assert FORESIGHT_TABLES <= tables
        assert ANALYSIS_DERIVATION_TABLES <= tables
        assert MICROKERNEL_TABLES <= tables
        assert PAPER_ATLAS_MIGRATION_TABLES <= tables
        assert FORESIGHT_GOVERNANCE_TABLES <= tables
    finally:
        connection.rollback()
        with connection.cursor() as cursor:
            cursor.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')
        connection.commit()
        connection.close()


def test_migration_cli_initializes_sqlite_without_exposing_secrets(
    tmp_path: Path,
) -> None:
    database = tmp_path / "cli.sqlite"
    completed = subprocess.run(
        [
            sys.executable,
            "scripts/migrate_database.py",
            "--sqlite",
            str(database),
        ],
        text=True,
        capture_output=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    assert payload["backend"] == "sqlite"
    assert payload["current_version"] == 28
    assert payload["applied_versions"] == list(range(1, 29))
    assert "database_url" not in completed.stdout.lower()


def test_microkernel_schema_is_idempotent(tmp_path: Path) -> None:
    connection = sqlite3.connect(tmp_path / "runtime.sqlite")
    schema_path = Path(__file__).resolve().parents[1] / "src/getinfo/storage/schema.sql"
    schema = schema_path.read_text(encoding="utf-8")
    try:
        connection.executescript(schema)
        connection.executescript(schema)
        assert MICROKERNEL_TABLES <= _table_names(connection)
        indexes = {
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            ).fetchall()
        }
        assert MICROKERNEL_INDEXES <= indexes
        interrupt_columns = {
            str(row[1])
            for row in connection.execute(
                "PRAGMA table_info(research_interrupts)"
            ).fetchall()
        }
        assert "priority_score" in interrupt_columns
        process_columns = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(research_processes)")
        }
        assert "updated_at_epoch" in process_columns
    finally:
        connection.close()


def test_schema_sql_mirrors_latest_paper_atlas_projection(
    tmp_path: Path,
) -> None:
    connection = sqlite3.connect(tmp_path / "paper-atlas-schema.sqlite")
    schema_path = (
        Path(__file__).resolve().parents[1]
        / "src/getinfo/storage/schema.sql"
    )
    schema = schema_path.read_text(encoding="utf-8")
    try:
        connection.executescript(schema)
        connection.executescript(schema)

        assert PAPER_ATLAS_TABLES <= _table_names(connection)
        indexes = {
            str(row[0])
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            ).fetchall()
        }
        assert PAPER_ATLAS_PROJECTION_INDEXES <= indexes
    finally:
        connection.close()
