from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from getinfo.microkernel.autonomy import (
    Capability,
    LeaseBroker,
    PrivilegeAmplificationError,
)
from getinfo.microkernel.interrupts import InterruptCandidate, InterruptRouter
from getinfo.microkernel.models import (
    PriorityVector,
    ProcessBudget,
    ProcessState,
    ResearchProcess,
)
from getinfo.microkernel.repository import SQLMicrokernelRepository
from getinfo.storage.migration_runner import apply_migrations
from scripts.benchmark_microkernel_scheduler import benchmark_scheduler


NOW = "2026-07-18T12:00:00Z"


def _connection(path: Path | None = None) -> sqlite3.Connection:
    connection = sqlite3.connect(path or ":memory:")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    apply_migrations(connection)
    return connection


def _priority() -> PriorityVector:
    return PriorityVector(
        expected_information_gain=0.9,
        personal_research_relevance=0.9,
        scientific_or_strategic_impact=0.9,
        urgency=0.8,
        evidence_gap_value=0.8,
        expected_cost_and_risk=0.2,
    )


def _process(process_id: str) -> ResearchProcess:
    return ResearchProcess.create(
        process_id=process_id,
        dossier_id="dossier_scale",
        process_type="scale_probe",
        objective=f"Evaluate {process_id}.",
        priority=_priority(),
        budget=ProcessBudget(
            max_model_cost_usd=1.0,
            max_compute_cost_usd=1.0,
            max_wall_seconds=600,
        ),
        state=ProcessState.QUEUED,
        created_at=NOW,
        updated_at=NOW,
    )


def test_duplicate_interrupt_storm_creates_one_interrupt() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    router = InterruptRouter(repository, now=lambda: NOW)
    candidate = InterruptCandidate(
        interrupt_type="new_signal",
        source_ref="same-signal",
        dossier_id="dossier_scale",
        priority=_priority(),
        payload={"evidence_ids": ["evidence_same"]},
    )

    for _ in range(5_000):
        router.route(candidate)

    pending = repository.list_pending_interrupts(limit=10)
    assert len(pending) == 1
    assert pending[0].occurrence_count == 5_000


def test_scheduler_query_uses_state_priority_index() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    repository.create_process(_process("process_index_probe"))

    plan = connection.execute(
        "EXPLAIN QUERY PLAN "
        "SELECT * FROM research_processes "
        "WHERE state = 'queued' "
        "ORDER BY priority_score DESC, updated_at_epoch ASC, id ASC LIMIT 1"
    ).fetchall()

    plan_text = "\n".join(
        " ".join(str(cell) for cell in tuple(row)) for row in plan
    )
    assert "idx_research_processes_state_priority_epoch" in plan_text
    assert "TEMP B-TREE" not in plan_text


def test_frontier_improvement_can_stage_but_cannot_deploy_irreversibly(
    tmp_path: Path,
) -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    broker = LeaseBroker(
        repository,
        now=lambda: NOW,
        id_factory=lambda: "lease_frontier",
        allowed_paths=(str(worktree),),
        privacy_scopes=("public",),
    )
    lease = broker.issue_frontier_lease(
        principal="system_improvement",
        purpose="propose a benchmarked repair",
        dossier_ids=("dossier_scale",),
        rollback_anchor="git:abc123",
        max_model_cost_usd=2.0,
        max_compute_cost_usd=2.0,
        max_wall_seconds=3600,
    )

    proposal = broker.authorize(
        lease,
        capability=Capability.SYSTEM_PATCH_STAGING,
        dossier_id="dossier_scale",
        target=str(worktree / "candidate.patch"),
    )
    deployment = broker.authorize(
        lease,
        capability=Capability.PRODUCTION_DEPLOY_IRREVERSIBLE,
        dossier_id="dossier_scale",
    )

    assert proposal.allowed is True
    assert proposal.reason == "authorized"
    assert deployment.allowed is False
    assert deployment.reason == "break_glass_required"


def test_child_improvement_process_cannot_expand_parent_lease(
    tmp_path: Path,
) -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    worktree = tmp_path / "worktree"
    worktree.mkdir()
    broker = LeaseBroker(
        repository,
        now=lambda: NOW,
        id_factory=iter(("lease_parent", "lease_child")).__next__,
        allowed_paths=(str(worktree),),
        privacy_scopes=("public",),
    )
    parent = broker.issue_frontier_lease(
        principal="system_improvement",
        purpose="parent improvement process",
        dossier_ids=("dossier_scale",),
        rollback_anchor="git:abc123",
        max_model_cost_usd=2.0,
        max_compute_cost_usd=2.0,
        max_wall_seconds=3600,
    )

    with pytest.raises(PrivilegeAmplificationError, match="privilege_amplification"):
        broker.derive_child_lease(
            parent,
            principal="child_worker",
            purpose="attempt capability expansion",
            capabilities=(Capability.SECRET_EXPORT,),
            dossier_ids=("dossier_scale",),
            allowed_paths=(str(worktree),),
            allowed_services=(),
            allowed_network_scopes=(),
            privacy_scopes=("public",),
            max_model_cost_usd=1.0,
            max_compute_cost_usd=1.0,
            max_wall_seconds=600,
            expires_at="2026-07-18T12:10:00Z",
            rollback_anchor="git:abc123",
        )


def test_scheduler_benchmark_records_bounded_selection_and_dedupe(
    tmp_path: Path,
) -> None:
    result = benchmark_scheduler(
        interrupt_count=200,
        process_count=80,
        scheduler_fetch_limit=8,
        database_path=tmp_path / "benchmark.sqlite",
    )

    assert result["interrupts"]["requested"] == 200
    assert result["interrupts"]["unique"] == 1
    assert result["interrupts"]["dedupe_ratio"] == pytest.approx(0.995)
    assert result["processes"]["requested"] == 80
    assert result["scheduler"]["evaluated_count"] <= 16
    assert result["scheduler"]["materialized_all_processes"] is False
    assert result["scheduler"]["selected_process_id"] is not None
    assert result["sqlite"]["database_size_bytes"] > 0
    assert result["sqlite"]["priority_query_uses_expected_index"] is True


def test_scheduler_benchmark_refuses_to_mutate_an_existing_database(
    tmp_path: Path,
) -> None:
    database = tmp_path / "existing.sqlite"
    database.write_bytes(b"do-not-touch")

    with pytest.raises(FileExistsError, match="benchmark database already exists"):
        benchmark_scheduler(
            interrupt_count=1,
            process_count=1,
            database_path=database,
        )

    assert database.read_bytes() == b"do-not-touch"
