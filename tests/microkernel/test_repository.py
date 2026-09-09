from __future__ import annotations

import json
import math
import os
import sqlite3
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from getinfo.microkernel.models import (
    AutonomyLease,
    CognitiveDecision,
    InterruptState,
    LeaseState,
    PriorityVector,
    ProcessBudget,
    ProcessState,
    ResearchInterrupt,
    ResearchProcess,
)
from getinfo.microkernel.repository import (
    ConcurrentProcessUpdate,
    MicrokernelRepositoryError,
    ProcessEventConflict,
    ProcessNotFound,
    SQLMicrokernelRepository,
    StoredMicrokernelDataError,
)
from getinfo.storage.migration_runner import apply_migrations
from getinfo.storage.migration_runner import discover_migrations


NOW = "2026-07-18T00:00:00Z"
LATER = "2026-07-18T01:00:00Z"


def _priority(*, information_gain: float = 0.9, cost: float = 0.2) -> PriorityVector:
    return PriorityVector(
        expected_information_gain=information_gain,
        personal_research_relevance=0.9,
        scientific_or_strategic_impact=0.9,
        urgency=0.8,
        evidence_gap_value=0.8,
        expected_cost_and_risk=cost,
    )


def _process(
    process_id: str,
    *,
    state: ProcessState = ProcessState.CANDIDATE,
    priority: PriorityVector | None = None,
    updated_at: str = NOW,
) -> ResearchProcess:
    return ResearchProcess.create(
        process_id=process_id,
        dossier_id="dossier_1",
        process_type="deep_research",
        objective=f"Research {process_id}",
        state=state,
        priority=priority or _priority(),
        budget=ProcessBudget(max_model_cost_usd=3.0, max_wall_seconds=900),
        evidence_ids=("evidence_2", "evidence_1"),
        dependencies=("dependency_1",),
        checkpoint={"step": 1, "nested": {"b": 2, "a": 1}},
        raw={"z": 1, "a": {"d": 4, "c": 3}},
        created_at=NOW,
        updated_at=updated_at,
    )


def _interrupt(
    dedupe_key: str,
    *,
    interrupt_id: str | None = None,
    priority: PriorityVector | None = None,
) -> ResearchInterrupt:
    return ResearchInterrupt(
        id=interrupt_id or f"interrupt_{dedupe_key}",
        dedupe_key=dedupe_key,
        dossier_id="dossier_1",
        interrupt_type="high_value_signal",
        source_ref="signal_42",
        state=InterruptState.CANDIDATE,
        priority=priority or _priority(),
        payload={"evidence_ids": ["evidence_1"]},
        first_seen_at=NOW,
        last_seen_at=NOW,
    )


def _insert_legacy_interrupt(
    connection: sqlite3.Connection,
    interrupt: ResearchInterrupt,
) -> None:
    connection.execute(
        """
        INSERT INTO research_interrupts
          (id, dedupe_key, dossier_id, interrupt_type, source_ref, state,
           priority_json, payload_json, first_seen_at, last_seen_at,
           occurrence_count, consumed_by_process_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            interrupt.id,
            interrupt.dedupe_key,
            interrupt.dossier_id,
            interrupt.interrupt_type,
            interrupt.source_ref,
            interrupt.state.value,
            json.dumps(
                {
                    "evidence_gap_value": interrupt.priority.evidence_gap_value,
                    "expected_cost_and_risk": interrupt.priority.expected_cost_and_risk,
                    "expected_information_gain": (
                        interrupt.priority.expected_information_gain
                    ),
                    "personal_research_relevance": (
                        interrupt.priority.personal_research_relevance
                    ),
                    "scientific_or_strategic_impact": (
                        interrupt.priority.scientific_or_strategic_impact
                    ),
                    "urgency": interrupt.priority.urgency,
                },
                sort_keys=True,
                separators=(",", ":"),
            ),
            json.dumps(dict(interrupt.payload), sort_keys=True),
            interrupt.first_seen_at,
            interrupt.last_seen_at,
            interrupt.occurrence_count,
            interrupt.consumed_by_process_id,
        ),
    )


def _decision(process_id: str, *, decision_id: str = "decision_1") -> CognitiveDecision:
    return CognitiveDecision(
        id=decision_id,
        process_id=process_id,
        operation="continue_research",
        decision_summary="One more search round has positive information value.",
        evidence_ids=("evidence_1",),
        uncertainty=0.4,
        proposed_syscalls=({"name": "search", "query": "new evidence"},),
        child_workflow_requests=({"workflow": "paper_lineage"},),
        expected_information_gain=0.7,
        stop_or_continue="continue",
        created_at=NOW,
        raw={"critic": "high"},
    )


def _connect_file_database(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=10.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    return connection


class _SpyCursor(AbstractContextManager["_SpyCursor"]):
    def __init__(self) -> None:
        self.closed = False

    def __enter__(self) -> _SpyCursor:
        return self

    def __exit__(self, *_args: Any) -> None:
        self.closed = True

    def close(self) -> None:
        self.closed = True


class _SpyTransaction(AbstractContextManager[None]):
    def __init__(self, connection: _PsycopgStyleSpyConnection) -> None:
        self.connection = connection

    def __enter__(self) -> None:
        self.connection.transaction_entries += 1
        return None

    def __exit__(self, exc_type: Any, _exc: Any, _tb: Any) -> None:
        self.connection.transaction_exits.append(exc_type)


class _PsycopgStyleSpyConnection:
    def __init__(self) -> None:
        self.transaction_entries = 0
        self.transaction_exits: list[Any] = []
        self.commit_calls = 0
        self.rollback_calls = 0
        self.cursors: list[_SpyCursor] = []

    def transaction(self) -> _SpyTransaction:
        return _SpyTransaction(self)

    def cursor(self) -> _SpyCursor:
        cursor = _SpyCursor()
        self.cursors.append(cursor)
        return cursor

    def commit(self) -> None:
        self.commit_calls += 1

    def rollback(self) -> None:
        self.rollback_calls += 1


class _FallbackSpyConnection:
    def __init__(self, *, in_transaction: bool) -> None:
        self.in_transaction = in_transaction
        self.commit_calls = 0
        self.rollback_calls = 0
        self.cursors: list[_SpyCursor] = []

    def cursor(self) -> _SpyCursor:
        cursor = _SpyCursor()
        self.cursors.append(cursor)
        return cursor

    def commit(self) -> None:
        self.commit_calls += 1

    def rollback(self) -> None:
        self.rollback_calls += 1


class _TransactionStatus:
    def __init__(self) -> None:
        self.name = "IDLE"


class _StatefulPsycopgCursor(AbstractContextManager["_StatefulPsycopgCursor"]):
    def __init__(self, connection: _StatefulPsycopgConnection) -> None:
        self.connection = connection
        self.closed = False
        self.description: tuple[tuple[str], ...] = ()
        self._rows: list[tuple[Any, ...]] = []

    def __enter__(self) -> _StatefulPsycopgCursor:
        return self

    def __exit__(self, *_args: Any) -> None:
        self.closed = True

    def execute(self, statement: str, params: tuple[Any, ...] = ()) -> _StatefulPsycopgCursor:
        if self.connection.info.transaction_status.name == "IDLE":
            self.connection.info.transaction_status.name = "INTRANS"
            self.connection.implicit_transactions += 1
        self.connection.statements.append((statement, params))
        if statement.lstrip().upper().startswith("SELECT"):
            self.description = (("id",),)
            self._rows = [("process_1",)]
        else:
            self.description = ()
            self._rows = []
        return self

    def fetchone(self) -> tuple[Any, ...] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return list(self._rows)


class _StatefulPsycopgTransaction(AbstractContextManager[None]):
    def __init__(self, connection: _StatefulPsycopgConnection) -> None:
        self.connection = connection
        self.owns_outer = False

    def __enter__(self) -> None:
        self.connection.transaction_entries += 1
        if self.connection.info.transaction_status.name == "IDLE":
            self.owns_outer = True
            self.connection.info.transaction_status.name = "INTRANS"
        else:
            self.connection.savepoint_entries += 1
        return None

    def __exit__(self, exc_type: Any, _exc: Any, _tb: Any) -> None:
        if not self.owns_outer:
            return
        if exc_type is None:
            self.connection.committed_transactions += 1
        else:
            self.connection.rolled_back_transactions += 1
        self.connection.info.transaction_status.name = "IDLE"


class _StatefulPsycopgConnection:
    def __init__(self) -> None:
        self.info = type("Info", (), {"transaction_status": _TransactionStatus()})()
        self.transaction_entries = 0
        self.savepoint_entries = 0
        self.committed_transactions = 0
        self.rolled_back_transactions = 0
        self.implicit_transactions = 0
        self.statements: list[tuple[str, tuple[Any, ...]]] = []
        self.cursors: list[_StatefulPsycopgCursor] = []

    def transaction(self) -> _StatefulPsycopgTransaction:
        return _StatefulPsycopgTransaction(self)

    def cursor(self) -> _StatefulPsycopgCursor:
        cursor = _StatefulPsycopgCursor(self)
        self.cursors.append(cursor)
        return cursor


@pytest.fixture
def connection() -> sqlite3.Connection:
    value = sqlite3.connect(":memory:")
    value.row_factory = sqlite3.Row
    value.execute("PRAGMA foreign_keys = ON")
    apply_migrations(value)
    try:
        yield value
    finally:
        value.close()


@pytest.fixture
def repository(connection: sqlite3.Connection) -> SQLMicrokernelRepository:
    return SQLMicrokernelRepository(connection, dialect="sqlite")


def test_process_round_trip_uses_sorted_json_and_created_event(
    repository: SQLMicrokernelRepository,
    connection: sqlite3.Connection,
) -> None:
    created = repository.create_process(_process("process_1"))

    assert created == _process("process_1")
    row = connection.execute(
        "SELECT evidence_ids_json, checkpoint_json, raw_json FROM research_processes WHERE id = ?",
        (created.id,),
    ).fetchone()
    assert row is not None
    assert row["evidence_ids_json"] == '["evidence_2","evidence_1"]'
    assert row["checkpoint_json"] == '{"nested":{"a":1,"b":2},"step":1}'
    assert json.loads(row["raw_json"])["raw"] == {"a": {"c": 3, "d": 4}, "z": 1}
    events = repository.list_events(created.id)
    assert [(event.sequence_no, event.event_type) for event in events] == [
        (1, "process.created")
    ]


def test_process_update_is_optimistically_locked_and_appends_event(
    repository: SQLMicrokernelRepository,
) -> None:
    process = repository.create_process(_process("process_1"))
    updated = repository.update_process(
        replace(process, state=ProcessState.QUEUED, updated_at=LATER),
        expected_version=1,
        actor_type="scheduler",
        actor_id="scheduler_1",
    )

    assert updated.version == 2
    assert updated.state is ProcessState.QUEUED
    assert [event.sequence_no for event in repository.list_events(process.id)] == [1, 2]
    with pytest.raises(ConcurrentProcessUpdate):
        repository.update_process(
            replace(process, state=ProcessState.RUNNING, updated_at=LATER),
            expected_version=1,
        )


def test_process_update_and_event_append_are_atomic(
    repository: SQLMicrokernelRepository,
) -> None:
    process = repository.create_process(_process("process_1"))
    created_event = repository.list_events(process.id)[0]

    with pytest.raises(ProcessEventConflict):
        repository.update_process(
            replace(process, state=ProcessState.QUEUED, updated_at=LATER),
            expected_version=1,
            event_id=created_event.id,
        )

    persisted = repository.get_process(process.id)
    assert persisted.version == 1
    assert persisted.state is ProcessState.CANDIDATE
    assert len(repository.list_events(process.id)) == 1


def test_sqlite_repository_transaction_uses_begin_immediate(
    repository: SQLMicrokernelRepository,
    connection: sqlite3.Connection,
) -> None:
    process = repository.create_process(_process("process_1"))
    statements: list[str] = []
    connection.set_trace_callback(statements.append)

    repository.append_event(
        process.id,
        event_type="research.checked",
        actor_type="test",
        created_at=LATER,
    )

    assert any(statement.strip().upper() == "BEGIN IMMEDIATE" for statement in statements)


def test_sqlite_rejects_caller_owned_nested_transaction(
    repository: SQLMicrokernelRepository,
    connection: sqlite3.Connection,
) -> None:
    process = repository.create_process(_process("process_1"))
    connection.execute("BEGIN")

    with pytest.raises(MicrokernelRepositoryError, match="caller-owned SQLite"):
        repository.append_event(
            process.id,
            event_type="research.checked",
            actor_type="test",
        )

    assert connection.in_transaction is True
    connection.rollback()
    assert len(repository.list_events(process.id)) == 1


def test_psycopg_transaction_context_owns_nested_boundary_without_direct_commit() -> None:
    connection = _PsycopgStyleSpyConnection()
    repository = SQLMicrokernelRepository(connection, dialect="postgres")

    with repository._transaction() as executor:
        assert executor is connection.cursors[0]

    assert connection.transaction_entries == 1
    assert connection.transaction_exits == [None]
    assert connection.commit_calls == 0
    assert connection.rollback_calls == 0
    assert connection.cursors[0].closed is True


def test_postgres_read_closes_outer_transaction_before_following_write() -> None:
    connection = _StatefulPsycopgConnection()
    repository = SQLMicrokernelRepository(connection, dialect="postgres")

    assert repository._read_one("SELECT id FROM research_processes") == {
        "id": "process_1"
    }
    assert connection.info.transaction_status.name == "IDLE"
    assert connection.committed_transactions == 1
    assert connection.implicit_transactions == 0
    assert connection.cursors[0].closed is True

    assert repository._read_all("SELECT id FROM research_processes") == [
        {"id": "process_1"}
    ]
    assert connection.info.transaction_status.name == "IDLE"
    assert connection.committed_transactions == 2
    assert connection.implicit_transactions == 0
    assert connection.cursors[1].closed is True

    with repository._transaction() as cursor:
        cursor.execute("UPDATE research_processes SET state = %s", ("queued",))

    assert connection.info.transaction_status.name == "IDLE"
    assert connection.committed_transactions == 3
    assert connection.savepoint_entries == 0
    assert all(cursor.closed for cursor in connection.cursors)


def test_postgres_fallback_rejects_caller_owned_transaction() -> None:
    connection = _FallbackSpyConnection(in_transaction=True)
    repository = SQLMicrokernelRepository(connection, dialect="postgres")

    with pytest.raises(MicrokernelRepositoryError, match="caller-owned PostgreSQL"):
        with repository._transaction():
            pass

    assert connection.commit_calls == 0
    assert connection.rollback_calls == 0
    assert connection.cursors == []


def test_postgres_fallback_commits_or_rolls_back_only_repository_owned_work() -> None:
    successful = _FallbackSpyConnection(in_transaction=False)
    with SQLMicrokernelRepository(successful, dialect="postgres")._transaction():
        pass
    assert successful.commit_calls == 1
    assert successful.rollback_calls == 0

    failing = _FallbackSpyConnection(in_transaction=False)
    with pytest.raises(RuntimeError, match="force rollback"):
        with SQLMicrokernelRepository(failing, dialect="postgres")._transaction():
            raise RuntimeError("force rollback")
    assert failing.commit_calls == 0
    assert failing.rollback_calls == 1


def test_runnable_processes_have_deterministic_priority_order(
    repository: SQLMicrokernelRepository,
) -> None:
    repository.create_process(
        _process("low", state=ProcessState.QUEUED, priority=_priority(information_gain=0.4))
    )
    repository.create_process(
        _process("high_b", state=ProcessState.QUEUED, priority=_priority())
    )
    repository.create_process(
        _process("high_a", state=ProcessState.QUEUED, priority=_priority())
    )
    repository.create_process(_process("candidate"))

    runnable = repository.list_runnable_processes(limit=10)

    assert [process.id for process in runnable] == ["high_a", "high_b", "low"]


def test_interrupt_upsert_increments_occurrence_without_duplication(
    repository: SQLMicrokernelRepository,
) -> None:
    first = repository.upsert_interrupt(_interrupt("same-key"))
    second = repository.upsert_interrupt(
        replace(_interrupt("same-key"), id="another-id", last_seen_at=LATER)
    )

    assert first.id == second.id
    assert second.occurrence_count == 2
    assert second.last_seen_at == LATER
    assert [item.id for item in repository.list_pending_interrupts(limit=10)] == [
        first.id
    ]


def test_pending_interrupts_are_ordered_and_limited_in_sql(
    repository: SQLMicrokernelRepository,
    connection: sqlite3.Connection,
) -> None:
    repository.upsert_interrupt(
        _interrupt("low", priority=_priority(information_gain=0.3))
    )
    repository.upsert_interrupt(_interrupt("high_b", priority=_priority()))
    repository.upsert_interrupt(_interrupt("high_a", priority=_priority()))
    statements: list[str] = []
    connection.set_trace_callback(statements.append)

    pending = repository.list_pending_interrupts(limit=2)

    assert [item.id for item in pending] == ["interrupt_high_a", "interrupt_high_b"]
    select = next(
        statement
        for statement in statements
        if "FROM research_interrupts" in statement
        and "WHERE state IN" in statement
    )
    normalized = " ".join(select.split())
    assert "ORDER BY priority_score DESC, first_seen_at ASC, id ASC" in normalized
    assert "LIMIT 2" in normalized
    stored = connection.execute(
        "SELECT priority_score FROM research_interrupts WHERE id = ?",
        ("interrupt_high_a",),
    ).fetchone()
    assert stored is not None
    assert stored[0] == _priority().score


def test_immutable_migrations_upgrade_legacy_interrupt_priorities() -> None:
    migrations = discover_migrations()
    assert [migration.version for migration in migrations] == list(range(1, 29))
    migration_0005 = next(migration for migration in migrations if migration.version == 5)
    migration_0006 = next(migration for migration in migrations if migration.version == 6)
    assert migration_0005.checksum == (
        "c153d6008e67c804785ba21578430da09fc237a9fcb1c0ead0806d184877eac2"
    )
    assert migration_0006.checksum == (
        "043cdb49eaab8abcf1dd184dbb1d29d74f37ebf7f8914618ec5c5714192a13d3"
    )

    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        result_0005 = apply_migrations(connection, target_version=5)
        assert result_0005.current_version == 5
        columns_0005 = {
            str(row[1])
            for row in connection.execute("PRAGMA table_info(research_interrupts)")
        }
        assert "priority_score" not in columns_0005

        for interrupt in (
            _interrupt("legacy-low", priority=_priority(information_gain=0.3)),
            _interrupt("legacy-high", priority=_priority()),
        ):
            _insert_legacy_interrupt(connection, interrupt)
        connection.commit()

        latest_result = apply_migrations(connection)
        assert latest_result.previous_version == 5
        assert latest_result.applied_versions == (
            6,
            7,
            8,
            9,
            10,
            11,
            12,
            13,
            14,
            15,
            16,
            17,
            18,
            19,
            20,
            21,
            22,
            23,
            24,
                25,
                26,
                27,
                28,
            )
        assert [
            tuple(row)
            for row in connection.execute(
                "SELECT DISTINCT priority_score FROM research_interrupts"
            ).fetchall()
        ] == [(-1.0,)]

        repository = SQLMicrokernelRepository(connection, dialect="sqlite")
        pending = repository.list_pending_interrupts(limit=10)

        assert [item.id for item in pending] == [
            "interrupt_legacy-high",
            "interrupt_legacy-low",
        ]
        stored = {
            str(row[0]): float(row[1])
            for row in connection.execute(
                "SELECT id, priority_score FROM research_interrupts ORDER BY id"
            )
        }
        assert stored == {
            "interrupt_legacy-high": _priority().score,
            "interrupt_legacy-low": _priority(information_gain=0.3).score,
        }
    finally:
        connection.close()


def test_duplicate_upsert_backfills_legacy_interrupt_before_merge() -> None:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        apply_migrations(connection, target_version=5)
        legacy = _interrupt(
            "legacy-duplicate",
            priority=_priority(information_gain=0.3),
        )
        _insert_legacy_interrupt(connection, legacy)
        connection.commit()
        apply_migrations(connection)

        incoming = replace(
            _interrupt(
                "legacy-duplicate",
                interrupt_id="replacement-id",
                priority=_priority(),
            ),
            payload={"evidence_ids": ["evidence_2"]},
            last_seen_at=LATER,
        )
        merged = SQLMicrokernelRepository(
            connection, dialect="sqlite"
        ).upsert_interrupt(incoming)

        assert merged.id == legacy.id
        assert merged.occurrence_count == 2
        assert merged.last_seen_at == LATER
        assert merged.priority == incoming.priority
        assert dict(merged.payload) == {"evidence_ids": ("evidence_2",)}
        stored = connection.execute(
            "SELECT COUNT(*), occurrence_count, priority_score "
            "FROM research_interrupts"
        ).fetchone()
        assert stored is not None
        assert tuple(stored) == (1, 2, incoming.priority.score)
    finally:
        connection.close()


def test_interrupt_backfill_probe_uses_priority_leading_index(
    connection: sqlite3.Connection,
) -> None:
    columns = [
        str(row[2])
        for row in connection.execute(
            "PRAGMA index_info(idx_research_interrupts_priority_backfill)"
        ).fetchall()
    ]
    assert columns[:1] == ["priority_score"]

    plan = " ".join(
        str(row[3])
        for row in connection.execute(
            "EXPLAIN QUERY PLAN SELECT id FROM research_interrupts "
            "WHERE priority_score = -1 LIMIT 1"
        ).fetchall()
    )
    assert "idx_research_interrupts_priority_backfill" in plan


def test_legacy_interrupt_priority_backfill_is_strict_and_atomic() -> None:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    try:
        apply_migrations(connection, target_version=5)
        connection.execute(
            """
            INSERT INTO research_interrupts
              (id, dedupe_key, dossier_id, interrupt_type, source_ref, state,
               priority_json, payload_json, first_seen_at, last_seen_at,
               occurrence_count, consumed_by_process_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "interrupt_malformed",
                "malformed",
                "dossier_1",
                "high_value_signal",
                "signal_42",
                InterruptState.CANDIDATE.value,
                "{}",
                "{}",
                NOW,
                NOW,
                1,
                None,
            ),
        )
        connection.commit()
        apply_migrations(connection)

        with pytest.raises(StoredMicrokernelDataError):
            SQLMicrokernelRepository(
                connection, dialect="sqlite"
            ).list_pending_interrupts(limit=10)

        stored_score = connection.execute(
            "SELECT priority_score FROM research_interrupts WHERE id = ?",
            ("interrupt_malformed",),
        ).fetchone()
        assert stored_score is not None
        assert float(stored_score[0]) == -1.0
    finally:
        connection.close()


def test_lease_and_decision_round_trip(
    repository: SQLMicrokernelRepository,
) -> None:
    process = repository.create_process(_process("process_1"))
    lease = AutonomyLease(
        id="lease_1",
        principal="research_director",
        purpose="Deep research",
        state=LeaseState.ACTIVE,
        dossier_ids=("dossier_1",),
        allowed_capabilities=("search", "read"),
        allowed_paths=("/tmp/worktree",),
        allowed_services=("search",),
        allowed_network_scopes=("public_web",),
        privacy_scopes=("public",),
        max_model_cost_usd=5.0,
        max_compute_cost_usd=1.0,
        max_wall_seconds=3600,
        rollback_anchor="commit_1",
        public_side_effects=False,
        issued_at=NOW,
        expires_at="2026-07-19T00:00:00Z",
        raw={"policy": "frontier"},
    )
    decision = _decision(process.id)

    assert repository.create_lease(lease) == lease
    assert repository.get_lease(lease.id) == lease
    persisted = repository.append_decision(decision)
    assert persisted == decision
    assert repository.get_decision(decision.id) == decision
    assert repository.list_decisions(process.id) == [decision]


@pytest.mark.parametrize(
    ("column", "malformed"),
    [
        ("proposed_syscalls_json", "{broken-json"),
        ("uncertainty", 1.5),
        ("stop_or_continue", ""),
    ],
)
def test_malformed_stored_decision_data_is_rejected(
    repository: SQLMicrokernelRepository,
    connection: sqlite3.Connection,
    column: str,
    malformed: Any,
) -> None:
    process = repository.create_process(_process("process_1"))
    decision = repository.append_decision(_decision(process.id))
    connection.execute(
        f"UPDATE cognitive_decisions SET {column} = ? WHERE id = ?",
        (malformed, decision.id),
    )
    connection.commit()

    with pytest.raises(StoredMicrokernelDataError):
        repository.get_decision(decision.id)


@pytest.mark.parametrize(
    ("column", "malformed"),
    [("state", "not-a-process-state"), ("budget_json", "{broken-json")],
)
def test_malformed_stored_process_data_is_rejected(
    repository: SQLMicrokernelRepository,
    connection: sqlite3.Connection,
    column: str,
    malformed: str,
) -> None:
    process = repository.create_process(_process("process_1"))
    connection.execute(
        f"UPDATE research_processes SET {column} = ? WHERE id = ?",
        (malformed, process.id),
    )
    connection.commit()

    with pytest.raises((StoredMicrokernelDataError, ValueError)):
        repository.get_process(process.id)


def test_concurrent_stale_process_updates_have_one_winner(tmp_path: Path) -> None:
    database = tmp_path / "concurrent-process.sqlite"
    with _connect_file_database(database) as connection:
        apply_migrations(connection)
        SQLMicrokernelRepository(connection, dialect="sqlite").create_process(
            _process("process_1", state=ProcessState.QUEUED)
        )
    barrier = threading.Barrier(2)

    def update(state: ProcessState) -> str:
        with _connect_file_database(database) as connection:
            repository = SQLMicrokernelRepository(connection, dialect="sqlite")
            process = repository.get_process("process_1")
            barrier.wait(timeout=5)
            try:
                repository.update_process(
                    replace(process, state=state, updated_at=LATER),
                    expected_version=1,
                )
            except ConcurrentProcessUpdate:
                return "concurrent"
            return "success"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(update, (ProcessState.QUEUED, ProcessState.RUNNING))
        )

    assert sorted(results) == ["concurrent", "success"]
    with _connect_file_database(database) as connection:
        repository = SQLMicrokernelRepository(connection, dialect="sqlite")
        assert repository.get_process("process_1").version == 2
        assert [event.sequence_no for event in repository.list_events("process_1")] == [1, 2]


def test_update_process_rejects_illegal_terminal_state_transition(
    repository: SQLMicrokernelRepository,
) -> None:
    process = repository.create_process(
        _process("terminal", state=ProcessState.COMPLETED_VALIDATED)
    )

    with pytest.raises(MicrokernelRepositoryError) as exc_info:
        repository.update_process(
            replace(process, state=ProcessState.RUNNING, updated_at=LATER),
            expected_version=process.version,
        )

    assert type(exc_info.value).__name__ == "IllegalProcessTransition"
    assert repository.get_process(process.id).state is ProcessState.COMPLETED_VALIDATED
    assert len(repository.list_events(process.id)) == 1


def test_update_process_rejects_blocked_requeue_without_clearance(
    repository: SQLMicrokernelRepository,
) -> None:
    process = repository.create_process(
        _process("blocked", state=ProcessState.BLOCKED_MISSING_EVIDENCE)
    )

    with pytest.raises(MicrokernelRepositoryError) as exc_info:
        repository.update_process(
            replace(process, state=ProcessState.QUEUED, updated_at=LATER),
            expected_version=process.version,
        )

    assert type(exc_info.value).__name__ == "IllegalProcessTransition"
    assert repository.get_process(process.id).version == 1
    assert len(repository.list_events(process.id)) == 1


def test_update_process_allows_blocked_requeue_with_clearance(
    repository: SQLMicrokernelRepository,
) -> None:
    process = repository.create_process(
        _process("cleared", state=ProcessState.BLOCKED_MISSING_EVIDENCE)
    )

    updated = repository.update_process(
        replace(process, state=ProcessState.QUEUED, updated_at=LATER),
        expected_version=process.version,
        blocker_cleared=True,
    )

    assert updated.state is ProcessState.QUEUED
    assert updated.version == 2
    assert [event.sequence_no for event in repository.list_events(process.id)] == [1, 2]


def test_update_process_allows_same_state_checkpoint_update(
    repository: SQLMicrokernelRepository,
) -> None:
    process = repository.create_process(
        _process("checkpoint", state=ProcessState.RUNNING)
    )

    updated = repository.update_process(
        replace(process, checkpoint={"round": 2}, updated_at=LATER),
        expected_version=process.version,
    )

    assert updated.state is ProcessState.RUNNING
    assert updated.checkpoint == {"round": 2}
    assert updated.version == 2


def test_oldest_queued_window_is_indexed_and_deterministic(
    repository: SQLMicrokernelRepository,
    connection: sqlite3.Connection,
) -> None:
    repository.create_process(
        _process("z_old", state=ProcessState.QUEUED, updated_at=NOW)
    )
    repository.create_process(
        _process("a_old", state=ProcessState.QUEUED, updated_at=NOW)
    )
    repository.create_process(
        _process("new", state=ProcessState.QUEUED, updated_at=LATER)
    )

    assert [
        process.id for process in repository.list_oldest_queued_processes(limit=2)
    ] == ["a_old", "z_old"]
    plan = " ".join(
        str(column)
        for row in connection.execute(
            """
            EXPLAIN QUERY PLAN
            SELECT * FROM research_processes
            WHERE state = 'queued'
            ORDER BY updated_at ASC, id ASC
            LIMIT 2
            """
        ).fetchall()
        for column in row
    )
    assert "idx_research_processes_state_oldest" in plan


def test_starved_queue_scan_is_cutoff_bounded_and_keyset_paginated(
    repository: SQLMicrokernelRepository,
) -> None:
    repository.create_process(
        _process(
            "a_oldest",
            state=ProcessState.QUEUED,
            updated_at=NOW,
        )
    )
    repository.create_process(
        _process(
            "b_oldest",
            state=ProcessState.QUEUED,
            updated_at=NOW,
        )
    )
    repository.create_process(
        _process(
            "later_old",
            state=ProcessState.QUEUED,
            updated_at="2026-07-18T00:30:00Z",
        )
    )
    repository.create_process(
        _process(
            "below_cutoff",
            state=ProcessState.QUEUED,
            updated_at="2026-07-18T02:00:00Z",
        )
    )

    first = repository.list_starved_queued_processes(
        cutoff_epoch=datetime.fromisoformat(LATER.replace("Z", "+00:00")).timestamp(),
        limit=1,
    )
    second = repository.list_starved_queued_processes(
        cutoff_epoch=datetime.fromisoformat(LATER.replace("Z", "+00:00")).timestamp(),
        limit=2,
        after_updated_epoch=first[-1].updated_at_epoch,
        after_id=first[-1].process.id,
    )

    assert [record.process.id for record in first] == ["a_oldest"]
    assert [record.process.id for record in second] == ["b_oldest", "later_old"]


def test_starved_queue_scan_requires_complete_keyset_cursor(
    repository: SQLMicrokernelRepository,
) -> None:
    with pytest.raises(ValueError, match="keyset cursor"):
        repository.list_starved_queued_processes(
            cutoff_epoch=datetime.fromisoformat(LATER.replace("Z", "+00:00")).timestamp(),
            limit=1,
            after_updated_epoch=datetime.fromisoformat(
                NOW.replace("Z", "+00:00")
            ).timestamp(),
        )


@pytest.mark.parametrize(
    ("cutoff_epoch", "after_updated_epoch", "after_id"),
    [
        (True, None, None),
        ("1", None, None),
        (math.inf, None, None),
        (1.0, "0", "cursor"),
        (1.0, math.nan, "cursor"),
        (1.0, 2.0, "cursor"),
        (1.0, 0.0, ""),
    ],
)
def test_starved_queue_scan_validates_numeric_cursor_types_and_order(
    repository: SQLMicrokernelRepository,
    cutoff_epoch: Any,
    after_updated_epoch: Any,
    after_id: Any,
) -> None:
    with pytest.raises(ValueError):
        repository.list_starved_queued_processes(
            cutoff_epoch=cutoff_epoch,
            limit=1,
            after_updated_epoch=after_updated_epoch,
            after_id=after_id,
        )


def test_concurrent_event_appends_are_contiguous(tmp_path: Path) -> None:
    database = tmp_path / "concurrent-events.sqlite"
    worker_count = 8
    with _connect_file_database(database) as connection:
        apply_migrations(connection)
        SQLMicrokernelRepository(connection, dialect="sqlite").create_process(
            _process("process_1")
        )
    barrier = threading.Barrier(worker_count)

    def append(index: int) -> int:
        with _connect_file_database(database) as connection:
            repository = SQLMicrokernelRepository(connection, dialect="sqlite")
            barrier.wait(timeout=5)
            event = repository.append_event(
                "process_1",
                event_type="research.concurrent",
                actor_type="test",
                actor_id=f"worker_{index}",
                event_id=f"event_concurrent_{index}",
                created_at=LATER,
            )
            return event.sequence_no

    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        sequences = list(executor.map(append, range(worker_count)))

    assert sorted(sequences) == list(range(2, worker_count + 2))
    with _connect_file_database(database) as connection:
        events = SQLMicrokernelRepository(connection, dialect="sqlite").list_events(
            "process_1"
        )
    assert [event.sequence_no for event in events] == list(range(1, worker_count + 2))


def test_concurrent_interrupt_upserts_merge_occurrences(tmp_path: Path) -> None:
    database = tmp_path / "concurrent-interrupts.sqlite"
    worker_count = 8
    with _connect_file_database(database) as connection:
        apply_migrations(connection)
    barrier = threading.Barrier(worker_count)

    def upsert(index: int) -> str:
        with _connect_file_database(database) as connection:
            repository = SQLMicrokernelRepository(connection, dialect="sqlite")
            barrier.wait(timeout=5)
            return repository.upsert_interrupt(
                _interrupt(
                    "same-key",
                    interrupt_id=f"interrupt_worker_{index}",
                )
            ).id

    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        result_ids = list(executor.map(upsert, range(worker_count)))

    assert len(set(result_ids)) == 1
    with _connect_file_database(database) as connection:
        row = connection.execute(
            "SELECT COUNT(*), occurrence_count FROM research_interrupts"
        ).fetchone()
    assert tuple(row) == (1, worker_count)


def test_postgres_nested_repository_transaction_rolls_back_with_caller_when_configured() -> None:
    database_url = os.environ.get("GETINFO_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("GETINFO_TEST_DATABASE_URL is not configured")
    psycopg = pytest.importorskip("psycopg")
    schema_name = f"microkernel_repository_{uuid.uuid4().hex[:12]}"
    connection = psycopg.connect(database_url)
    try:
        with connection.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{schema_name}"')
            cursor.execute(f'SET search_path TO "{schema_name}"')
        connection.commit()
        apply_migrations(connection)
        repository = SQLMicrokernelRepository(connection, dialect="postgres")

        with pytest.raises(RuntimeError, match="rollback outer"):
            with connection.transaction():
                repository.create_process(_process("process_1"))
                raise RuntimeError("rollback outer")

        with pytest.raises(ProcessNotFound):
            repository.get_process("process_1")
        connection.rollback()
    finally:
        if connection.closed:
            connection = psycopg.connect(database_url)
        connection.rollback()
        with connection.cursor() as cursor:
            cursor.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')
        connection.commit()
        connection.close()


def test_postgres_read_then_update_persists_after_reconnect_when_configured() -> None:
    database_url = os.environ.get("GETINFO_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("GETINFO_TEST_DATABASE_URL is not configured")
    psycopg = pytest.importorskip("psycopg")
    schema_name = f"microkernel_read_commit_{uuid.uuid4().hex[:12]}"
    connection = psycopg.connect(database_url)
    try:
        with connection.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{schema_name}"')
            cursor.execute(f'SET search_path TO "{schema_name}"')
        connection.commit()
        apply_migrations(connection)
        repository = SQLMicrokernelRepository(connection, dialect="postgres")
        created = repository.create_process(_process("process_1"))

        read_before_update = repository.get_process(created.id)
        updated = repository.update_process(
            replace(read_before_update, state=ProcessState.QUEUED, updated_at=LATER),
            expected_version=1,
        )
        assert updated.version == 2
        connection.close()

        connection = psycopg.connect(database_url)
        with connection.cursor() as cursor:
            cursor.execute(f'SET search_path TO "{schema_name}"')
        connection.commit()
        persisted = SQLMicrokernelRepository(
            connection, dialect="postgres"
        ).get_process(created.id)
        assert persisted.version == 2
        assert persisted.state is ProcessState.QUEUED
    finally:
        if connection.closed:
            connection = psycopg.connect(database_url)
        connection.rollback()
        with connection.cursor() as cursor:
            cursor.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')
        connection.commit()
        connection.close()
