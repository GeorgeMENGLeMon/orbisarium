#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from getinfo.microkernel.interrupts import InterruptCandidate, InterruptRouter
from getinfo.microkernel.models import (
    PriorityVector,
    ProcessBudget,
    ProcessState,
    ResearchProcess,
)
from getinfo.microkernel.repository import SQLMicrokernelRepository
from getinfo.microkernel.scheduler import ResearchScheduler, SchedulerPolicy
from getinfo.storage.migration_runner import apply_migrations
from getinfo.utils import utc_now


NOW = "2026-07-18T12:00:00Z"
EXPECTED_PRIORITY_INDEXES = (
    "idx_research_processes_state_priority_epoch",
)


def _positive_integer(name: str, value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _priority(index: int = 0) -> PriorityVector:
    # Preserve deterministic variation without introducing random benchmark noise.
    urgency = 0.55 + (index % 10) * 0.04
    return PriorityVector(
        expected_information_gain=0.9,
        personal_research_relevance=0.85,
        scientific_or_strategic_impact=0.8,
        urgency=min(0.95, urgency),
        evidence_gap_value=0.75,
        expected_cost_and_risk=0.4,
    )


def _process(index: int) -> ResearchProcess:
    return ResearchProcess.create(
        process_id=f"benchmark_process_{index:08d}",
        dossier_id="benchmark_dossier",
        process_type="scheduler_benchmark",
        objective=f"Measure bounded scheduler selection for process {index}.",
        priority=_priority(index),
        budget=ProcessBudget(
            max_model_cost_usd=1.0,
            max_compute_cost_usd=1.0,
            max_wall_seconds=600,
        ),
        state=ProcessState.QUEUED,
        created_at=NOW,
        updated_at=NOW,
    )


def _percentile(values: Sequence[float], quantile: float) -> float:
    if not values:
        raise ValueError("cannot calculate a percentile from no observations")
    ordered = sorted(values)
    position = (len(ordered) - 1) * quantile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def _sqlite_query_plan(connection: sqlite3.Connection) -> list[list[Any]]:
    rows = connection.execute(
        "EXPLAIN QUERY PLAN "
        "SELECT * FROM research_processes "
        "WHERE state = 'queued' "
        "ORDER BY priority_score DESC, updated_at_epoch ASC, id ASC LIMIT 1"
    ).fetchall()
    return [list(tuple(row)) for row in rows]


def _postgres_query_plan(dsn: str | None) -> dict[str, Any]:
    if not dsn:
        return {"status": "not_configured", "plan": None}
    try:
        import psycopg  # type: ignore[import-not-found]
    except ImportError:
        return {"status": "driver_unavailable", "plan": None}
    try:
        with psycopg.connect(dsn, autocommit=True) as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "EXPLAIN (FORMAT JSON) "
                    "SELECT * FROM research_processes "
                    "WHERE state = 'queued' "
                    "ORDER BY priority_score DESC, updated_at_epoch ASC, id ASC LIMIT 1"
                )
                row = cursor.fetchone()
    except Exception as exc:  # pragma: no cover - environment-specific evidence
        return {
            "status": "error",
            "error_type": type(exc).__name__,
            "plan": None,
        }
    return {"status": "observed", "plan": row[0] if row else None}


def _run_benchmark(
    *,
    interrupt_count: int,
    process_count: int,
    scheduler_fetch_limit: int,
    database_path: Path,
    scheduler_samples: int,
    postgres_dsn: str | None,
) -> dict[str, Any]:
    if database_path.exists():
        raise FileExistsError(f"benchmark database already exists: {database_path}")
    database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA synchronous = NORMAL")
    apply_migrations(connection)
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")

    router = InterruptRouter(repository, now=lambda: NOW)
    duplicate = InterruptCandidate(
        interrupt_type="benchmark_signal",
        source_ref="benchmark:same-signal",
        dossier_id="benchmark_dossier",
        priority=_priority(),
        payload={"evidence_ids": ["benchmark_evidence"]},
    )
    interrupt_started = time.perf_counter()
    for _ in range(interrupt_count):
        router.route(duplicate)
    interrupt_elapsed = time.perf_counter() - interrupt_started

    process_started = time.perf_counter()
    for index in range(process_count):
        repository.create_process(_process(index))
    process_elapsed = time.perf_counter() - process_started

    scheduler = ResearchScheduler(
        repository,
        policy=SchedulerPolicy(fetch_limit=scheduler_fetch_limit),
        now=lambda: NOW,
    )
    scheduler_latencies_ms: list[float] = []
    decision = None
    for _ in range(scheduler_samples):
        started = time.perf_counter()
        decision = scheduler.next_process(now=NOW)
        scheduler_latencies_ms.append((time.perf_counter() - started) * 1000.0)
    assert decision is not None

    unique_interrupts = int(
        connection.execute("SELECT COUNT(*) FROM research_interrupts").fetchone()[0]
    )
    stored_processes = int(
        connection.execute("SELECT COUNT(*) FROM research_processes").fetchone()[0]
    )
    query_plan = _sqlite_query_plan(connection)
    plan_text = json.dumps(query_plan, ensure_ascii=True)
    priority_index_used = any(name in plan_text for name in EXPECTED_PRIORITY_INDEXES)
    temporary_priority_sort = "TEMP B-TREE" in plan_text.upper()
    materialized_all = (
        process_count > scheduler_fetch_limit * 2
        and decision.evaluated_count >= process_count
    )
    connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    connection.close()

    database_size = database_path.stat().st_size
    result = {
        "schema_version": 1,
        "benchmark": "research_microkernel_scheduler",
        "observed_at": utc_now(),
        "interrupts": {
            "requested": interrupt_count,
            "unique": unique_interrupts,
            "dedupe_ratio": round(
                1.0 - unique_interrupts / float(interrupt_count), 9
            ),
            "elapsed_seconds": round(interrupt_elapsed, 6),
            "rows_per_second": round(interrupt_count / interrupt_elapsed, 3),
        },
        "processes": {
            "requested": process_count,
            "stored": stored_processes,
            "elapsed_seconds": round(process_elapsed, 6),
            "rows_per_second": round(process_count / process_elapsed, 3),
        },
        "scheduler": {
            "fetch_limit": scheduler_fetch_limit,
            "sample_count": scheduler_samples,
            "evaluated_count": decision.evaluated_count,
            "window_semantics": decision.window_semantics,
            "selected_process_id": (
                decision.process.id if decision.process is not None else None
            ),
            "materialized_all_processes": materialized_all,
            "latency_ms": {
                "p50": round(_percentile(scheduler_latencies_ms, 0.50), 6),
                "p95": round(_percentile(scheduler_latencies_ms, 0.95), 6),
                "p99": round(_percentile(scheduler_latencies_ms, 0.99), 6),
                "max": round(max(scheduler_latencies_ms), 6),
            },
        },
        "sqlite": {
            "database_size_bytes": database_size,
            "priority_query_plan": query_plan,
            "priority_query_uses_expected_index": priority_index_used,
            "priority_query_uses_temporary_sort": temporary_priority_sort,
        },
        "postgres": _postgres_query_plan(postgres_dsn),
    }
    if not priority_index_used:
        raise RuntimeError("scheduler priority query did not use an expected index")
    if temporary_priority_sort:
        raise RuntimeError("scheduler priority query used a temporary sort")
    if materialized_all:
        raise RuntimeError("scheduler materialized all process rows")
    return result


def benchmark_scheduler(
    interrupt_count: int = 100_000,
    process_count: int = 10_000,
    *,
    scheduler_fetch_limit: int = 1_000,
    database_path: Path | None = None,
    scheduler_samples: int = 100,
    postgres_dsn: str | None = None,
) -> dict[str, Any]:
    interrupt_count = _positive_integer("interrupt_count", interrupt_count)
    process_count = _positive_integer("process_count", process_count)
    scheduler_fetch_limit = _positive_integer(
        "scheduler_fetch_limit", scheduler_fetch_limit
    )
    scheduler_samples = _positive_integer("scheduler_samples", scheduler_samples)
    if database_path is not None:
        return _run_benchmark(
            interrupt_count=interrupt_count,
            process_count=process_count,
            scheduler_fetch_limit=scheduler_fetch_limit,
            database_path=Path(database_path),
            scheduler_samples=scheduler_samples,
            postgres_dsn=postgres_dsn,
        )
    with tempfile.TemporaryDirectory(prefix="getinfo-microkernel-benchmark-") as tmp:
        return _run_benchmark(
            interrupt_count=interrupt_count,
            process_count=process_count,
            scheduler_fetch_limit=scheduler_fetch_limit,
            database_path=Path(tmp) / "benchmark.sqlite",
            scheduler_samples=scheduler_samples,
            postgres_dsn=postgres_dsn,
        )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Observe research microkernel scheduler scale boundaries."
    )
    parser.add_argument("--interrupt-count", type=int, default=100_000)
    parser.add_argument("--process-count", type=int, default=10_000)
    parser.add_argument("--scheduler-fetch-limit", type=int, default=1_000)
    parser.add_argument("--scheduler-samples", type=int, default=100)
    parser.add_argument("--database", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    result = benchmark_scheduler(
        interrupt_count=args.interrupt_count,
        process_count=args.process_count,
        scheduler_fetch_limit=args.scheduler_fetch_limit,
        database_path=args.database,
        scheduler_samples=args.scheduler_samples,
        postgres_dsn=os.environ.get("GETINFO_TEST_DATABASE_URL"),
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"status=observed\nartifact={args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
