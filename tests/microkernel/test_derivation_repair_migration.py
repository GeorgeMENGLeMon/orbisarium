from __future__ import annotations

import sqlite3

from getinfo.storage.migration_runner import (
    MIGRATION_TABLE_SQL,
    apply_migrations,
    discover_migrations,
)


PRIOR_MIGRATION_CHECKSUMS = {
    1: "40174281f08d5dba84322cc2a34b2ff45e2fa0ff5f9d80798c5d20377ee20f05",
    2: "216fb6af9aca1f458afc3162d42301cc95ad7dfc950b586e98b64ba10177850f",
    3: "ce7bc998e6e6ed1dac90852fde0788b004ffd3b3666566e8ec775000acc3b231",
    4: "9bd67d3affe379e9727bb8b0359bdb6e1d362884b363ea16180f1572d55934e6",
    5: "c153d6008e67c804785ba21578430da09fc237a9fcb1c0ead0806d184877eac2",
    6: "043cdb49eaab8abcf1dd184dbb1d29d74f37ebf7f8914618ec5c5714192a13d3",
    7: "8f63862a87ff70fe50200ed4130bdec2fb387f789a9d2433cc22393f6c08a60c",
    8: "7dc37fbeb8f8329dd24a7743b861665e4acd9484d4e78483c2200fa6b1dfbd08",
    9: "b94e9f73ec0368b1b8292ab761da6b4ed0378e50c3c69ec127164333de61b7f0",
    10: "9bd67d3affe379e9727bb8b0359bdb6e1d362884b363ea16180f1572d55934e6",
    11: "1d197437a6aa25c124cc5a55c19733d495745d6232aee77388ed0ea3628a7bda",
    12: "bcbb024f96d942321823a5dec16bc721cf9bd86053a446aabd2c53d2d3cf2c90",
    13: "35a663a703d1abf40295b81c0a437520d98f22c604ccfb7be253682fa97f959f",
}
DERIVATION_TABLE = "analysis_artifact_derivations"
DERIVATION_INDEXES = {
    "idx_analysis_artifact_derivations_source",
    "idx_analysis_artifact_derivations_dossier",
}


def _table_exists(connection: sqlite3.Connection, name: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (name,),
    ).fetchone()
    return row is not None


def _derivation_indexes(connection: sqlite3.Connection) -> set[str]:
    return {
        str(row[1])
        for row in connection.execute(f"PRAGMA index_list({DERIVATION_TABLE})")
    }


def _apply_historical_ledger_without_0004(
    connection: sqlite3.Connection,
) -> None:
    connection.execute(MIGRATION_TABLE_SQL)
    migrations = {migration.version: migration for migration in discover_migrations()}
    for version in (1, 2, 3, 5, 6, 7, 8, 9):
        migration = migrations[version]
        connection.executescript(migration.sql)
        connection.execute(
            """
            INSERT INTO schema_migrations (version, name, checksum, applied_at)
            VALUES (?, ?, ?, ?)
            """,
            (
                migration.version,
                migration.name,
                migration.checksum,
                "2026-07-18T00:00:00Z",
            ),
        )
    connection.execute(
        """
        INSERT INTO sources (id, name, status, raw_json)
        VALUES ('historical_source', 'Historical Source', 'active', '{}')
        """
    )
    connection.commit()


def test_migrations_are_contiguous_and_prior_checksums_hold() -> None:
    migrations = discover_migrations()

    assert [migration.version for migration in migrations] == list(range(1, 29))
    for migration in migrations[:13]:
        assert migration.checksum == PRIOR_MIGRATION_CHECKSUMS[migration.version]
    assert migrations[9].path.name == "0010_repair_analysis_artifact_derivations.sql"
    by_version = {migration.version: migration for migration in migrations}
    assert by_version[11].path.name == "0011_research_process_priority_epoch_index.sql"
    assert by_version[12].path.name == "0012_paper_atlas.sql"
    assert by_version[13].path.name == "0013_task12_foresight_calibration.sql"
    assert by_version[14].path.name == "0014_paper_atlas_generated_assets.sql"
    assert by_version[15].path.name == "0015_task12_governed_foresight_operations.sql"
    assert by_version[16].path.name == "0016_paper_atlas_authority.sql"
    assert by_version[17].path.name == "0017_paper_atlas_analysis_outputs.sql"
    assert by_version[18].path.name == "0018_paper_atlas_task23_producer_receipts.sql"
    assert by_version[19].path.name == "0019_paper_atlas_task23_execution_journal.sql"
    assert by_version[20].path.name == (
        "0020_paper_atlas_versioned_task23_persistence.sql"
    )
    assert by_version[21].path.name == (
        "0021_task12_governed_operation_integrity.sql"
    )
    assert by_version[24].path.name == "0024_opportunity_event_lifecycle.sql"
    assert by_version[25].path.name == "0025_daily_edition_manifest.sql"
    assert by_version[26].path.name == "0026_source_interactions.sql"
    assert by_version[27].path.name == "0027_adaptive_source_dispatch.sql"
    assert by_version[28].path.name == "0028_versioned_daily_editions.sql"


def test_0010_repairs_historical_ledger_gap_without_data_loss() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        _apply_historical_ledger_without_0004(connection)
        assert not _table_exists(connection, DERIVATION_TABLE)
        assert [
            int(row[0])
            for row in connection.execute(
                "SELECT version FROM schema_migrations ORDER BY version"
            )
        ] == [1, 2, 3, 5, 6, 7, 8, 9]

        repaired = apply_migrations(connection, target_version=10)

        assert repaired.previous_version == 9
        assert repaired.applied_versions == (10,)
        assert repaired.current_version == 10
        assert _table_exists(connection, DERIVATION_TABLE)
        assert DERIVATION_INDEXES <= _derivation_indexes(connection)
        assert connection.execute(
            "SELECT name FROM sources WHERE id = 'historical_source'"
        ).fetchone() == ("Historical Source",)

        rerun = apply_migrations(connection, target_version=10)
        assert rerun.previous_version == 10
        assert rerun.current_version == 10
        assert rerun.applied_versions == ()
    finally:
        connection.close()


def test_clean_migration_applies_1_through_10_and_rerun_is_idempotent() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        first = apply_migrations(connection, target_version=10)
        second = apply_migrations(connection, target_version=10)

        assert first.previous_version == 0
        assert first.applied_versions == tuple(range(1, 11))
        assert first.current_version == 10
        assert second.previous_version == 10
        assert second.current_version == 10
        assert second.applied_versions == ()
        assert _table_exists(connection, DERIVATION_TABLE)
        assert DERIVATION_INDEXES <= _derivation_indexes(connection)
    finally:
        connection.close()
