from __future__ import annotations

import sqlite3
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest

from getinfo.microkernel.models import (
    PriorityVector,
    ProcessBudget,
    ProcessState,
    ResearchProcess,
)
from getinfo.microkernel.repository import (
    SQLMicrokernelRepository,
    StoredMicrokernelDataError,
)
from getinfo.storage.migration_runner import apply_migrations, discover_migrations


SENTINEL = -1.0
PRIOR_MIGRATION_CHECKSUMS = {
    5: "c153d6008e67c804785ba21578430da09fc237a9fcb1c0ead0806d184877eac2",
    6: "043cdb49eaab8abcf1dd184dbb1d29d74f37ebf7f8914618ec5c5714192a13d3",
    7: "8f63862a87ff70fe50200ed4130bdec2fb387f789a9d2433cc22393f6c08a60c",
    8: "7dc37fbeb8f8329dd24a7743b861665e4acd9484d4e78483c2200fa6b1dfbd08",
}


def _epoch(value: str) -> float:
    normalized = f"{value[:-1]}+00:00" if value.endswith("Z") else value
    return datetime.fromisoformat(normalized).timestamp()


def _process(process_id: str, timestamp: str) -> ResearchProcess:
    return ResearchProcess.create(
        process_id=process_id,
        dossier_id="dossier_1",
        process_type="deep_research",
        objective=f"Research {process_id}",
        priority=PriorityVector.unit(),
        budget=ProcessBudget(max_model_cost_usd=3.0, max_wall_seconds=900),
        state=ProcessState.QUEUED,
        created_at=timestamp,
        updated_at=timestamp,
    )


def _insert_v8_process(
    connection: sqlite3.Connection,
    process: ResearchProcess,
) -> None:
    values = SQLMicrokernelRepository._process_values(process)
    if len(values) == 23:
        values = values[:21] + values[22:]
    assert len(values) == 22
    connection.execute(
        """
        INSERT INTO research_processes
          (id, dossier_id, parent_process_id, process_type, objective, state,
           priority_score, priority_tier, autonomy_lease_id, context_snapshot_id,
           evidence_ids_json, dependencies_json, budget_json, deadline,
           checkpoint_json, attempts, blockers_json, result_refs_json, version,
           created_at, updated_at, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        values,
    )


def test_epoch_migration_0009_and_prior_files_are_immutable() -> None:
    migrations = discover_migrations()

    assert [migration.version for migration in migrations[:9]] == list(range(1, 10))
    for migration in migrations[:9]:
        if migration.version in PRIOR_MIGRATION_CHECKSUMS:
            assert migration.checksum == PRIOR_MIGRATION_CHECKSUMS[migration.version]
    assert migrations[8].path.name == "0009_research_process_updated_epoch.sql"


def test_v8_upgrade_adds_sentinel_and_backfills_chronological_offsets() -> None:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        apply_migrations(connection, target_version=8)
        plus_fourteen = _process("plus_fourteen", "2026-07-18T00:30:00+14:00")
        later_z = _process("later_z", "2026-07-17T23:00:00Z")
        _insert_v8_process(connection, plus_fourteen)
        _insert_v8_process(connection, later_z)
        connection.commit()

        result = apply_migrations(connection, target_version=9)

        assert result.previous_version == 8
        assert result.applied_versions == (9,)
        epoch_column = next(
            row
            for row in connection.execute("PRAGMA table_info(research_processes)")
            if str(row[1]) == "updated_at_epoch"
        )
        assert str(epoch_column[2]).upper() == "DOUBLE PRECISION"
        assert [
            float(row[0])
            for row in connection.execute(
                "SELECT updated_at_epoch FROM research_processes ORDER BY id"
            )
        ] == [SENTINEL, SENTINEL]

        repository = SQLMicrokernelRepository(connection, dialect="sqlite")
        ordered = repository.list_oldest_queued_processes(limit=10)

        assert [process.id for process in ordered] == ["plus_fourteen", "later_z"]
        epochs = {
            str(row[0]): float(row[1])
            for row in connection.execute(
                "SELECT id, updated_at_epoch FROM research_processes ORDER BY id"
            )
        }
        assert epochs == {
            "later_z": _epoch(later_z.updated_at),
            "plus_fourteen": _epoch(plus_fourteen.updated_at),
        }
    finally:
        connection.close()


def test_legacy_backfill_rolls_back_all_rows_on_malformed_timestamp() -> None:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        apply_migrations(connection, target_version=8)
        _insert_v8_process(connection, _process("a_valid", "2026-07-18T00:00:00Z"))
        _insert_v8_process(
            connection,
            _process("z_malformed", "2026-07-18T01:00:00Z"),
        )
        connection.execute(
            "UPDATE research_processes SET updated_at = 'not-a-timestamp' "
            "WHERE id = 'z_malformed'"
        )
        connection.commit()
        apply_migrations(connection)
        repository = SQLMicrokernelRepository(connection, dialect="sqlite")

        with pytest.raises(
            StoredMicrokernelDataError,
            match="z_malformed.*updated_at",
        ):
            repository.list_oldest_queued_processes(limit=10)

        assert [
            float(row[0])
            for row in connection.execute(
                "SELECT updated_at_epoch FROM research_processes ORDER BY id"
            )
        ] == [SENTINEL, SENTINEL]
    finally:
        connection.close()


def test_new_writes_and_updates_preserve_text_and_persist_epoch() -> None:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        apply_migrations(connection)
        repository = SQLMicrokernelRepository(connection, dialect="sqlite")
        negative_offset = repository.create_process(
            _process("negative_offset", "2026-07-18T01:00:00-05:00")
        )
        canonical_z = repository.create_process(
            _process("canonical_z", "2026-07-18T06:00:00Z")
        )

        rows = {
            str(row[0]): (str(row[1]), float(row[2]))
            for row in connection.execute(
                "SELECT id, updated_at, updated_at_epoch FROM research_processes"
            )
        }
        assert rows["negative_offset"] == (
            negative_offset.updated_at,
            _epoch(negative_offset.updated_at),
        )
        assert rows["canonical_z"] == (
            canonical_z.updated_at,
            _epoch(canonical_z.updated_at),
        )
        assert rows["negative_offset"][1] == rows["canonical_z"][1]

        updated_text = "2026-07-18T08:30:00Z"
        repository.update_process(
            replace(negative_offset, updated_at=updated_text),
            expected_version=negative_offset.version,
        )
        row = connection.execute(
            "SELECT updated_at, updated_at_epoch FROM research_processes WHERE id = ?",
            (negative_offset.id,),
        ).fetchone()
        assert row is not None
        assert (str(row[0]), float(row[1])) == (updated_text, _epoch(updated_text))
    finally:
        connection.close()


def test_epoch_oldest_query_uses_new_index() -> None:
    connection = sqlite3.connect(":memory:")
    try:
        apply_migrations(connection)
        plan = " ".join(
            str(column)
            for row in connection.execute(
                """
                EXPLAIN QUERY PLAN
                SELECT * FROM research_processes
                WHERE state = 'queued' AND updated_at_epoch <= 100.0
                ORDER BY updated_at_epoch ASC, id ASC
                LIMIT 2
                """
            ).fetchall()
            for column in row
        )
        assert "idx_research_processes_state_updated_epoch" in plan
    finally:
        connection.close()


def test_canonical_schema_contains_epoch_column_and_index() -> None:
    schema_path = (
        Path(__file__).resolve().parents[2] / "src/getinfo/storage/schema.sql"
    )
    connection = sqlite3.connect(":memory:")
    try:
        connection.executescript(schema_path.read_text(encoding="utf-8"))
        columns = {
            str(row[1]): str(row[2]).upper()
            for row in connection.execute("PRAGMA table_info(research_processes)")
        }
        indexes = {
            str(row[1])
            for row in connection.execute("PRAGMA index_list(research_processes)")
        }
        assert columns["updated_at_epoch"] == "DOUBLE PRECISION"
        assert "idx_research_processes_state_updated_epoch" in indexes
    finally:
        connection.close()
