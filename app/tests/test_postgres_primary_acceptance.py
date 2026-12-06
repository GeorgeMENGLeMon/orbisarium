from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from getinfo.runtime.postgres_primary_acceptance import run_postgres_primary_acceptance
from getinfo.storage.sqlite_capsule import init_sqlite


CORE_TABLES = (
    "raw_events",
    "normalized_events",
    "source_documents",
    "document_chunks",
    "analysis_artifacts",
    "exploration_tasks",
    "experiment_blueprints",
    "report_outputs",
)


class FakeCursor:
    def __init__(self, counts: dict[str, int]) -> None:
        self.counts = counts
        self.current = 0

    def __enter__(self) -> "FakeCursor":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def execute(self, sql: str) -> None:
        table = sql.split("FROM", 1)[1].strip().split()[0]
        self.current = self.counts.get(table, 0)

    def fetchone(self) -> tuple[int]:
        return (self.current,)


class FakeConnection:
    def __init__(self, counts: dict[str, int]) -> None:
        self.counts = counts
        self.closed = False

    def cursor(self) -> FakeCursor:
        return FakeCursor(self.counts)

    def close(self) -> None:
        self.closed = True


@dataclass
class FakeProc:
    returncode: int
    stdout: str = "-- schema dump\n"
    stderr: str = ""


def _seed_sqlite(path: Path, count: int = 1) -> None:
    init_sqlite(path)
    import sqlite3

    with sqlite3.connect(path) as conn:
        for table in CORE_TABLES:
            for index in range(count):
                if table == "raw_events":
                    conn.execute(
                        "INSERT INTO raw_events (id, fetched_at, provenance_json, raw_json) VALUES (?, 'now', '{}', '{}')",
                        (f"{table}_{index}",),
                    )
                elif table == "normalized_events":
                    conn.execute(
                        "INSERT INTO normalized_events (id, normalized_json) VALUES (?, '{}')",
                        (f"{table}_{index}",),
                    )
                elif table == "source_documents":
                    conn.execute(
                        "INSERT INTO source_documents (id, source_url, extraction_method, raw_json, created_at, updated_at) VALUES (?, 'https://example.com', 'fixture', '{}', 'now', 'now')",
                        (f"{table}_{index}",),
                    )
                elif table == "document_chunks":
                    conn.execute(
                        "INSERT INTO document_chunks (id, document_id, chunk_index, block_ids_json, text, raw_json, created_at) VALUES (?, 'doc', ?, '[]', 'text', '{}', 'now')",
                        (f"{table}_{index}", index),
                    )
                elif table == "analysis_artifacts":
                    conn.execute(
                        "INSERT INTO analysis_artifacts (id, analysis_run_id, run_id, topic_id, status, artifact_json, quality_json, source_event_ids_json, created_at, updated_at) VALUES (?, ?, 'run', ?, 'pass', '{}', '{}', '[]', 'now', 'now')",
                        (f"{table}_{index}", f"analysis_run_{index}", f"topic_{index}"),
                    )
                elif table == "exploration_tasks":
                    conn.execute(
                        "INSERT INTO exploration_tasks (id, topic_id, task_type, status, priority, privacy_scope, query, rationale, task_json, created_at, updated_at) VALUES (?, ?, 'search', 'completed', 'p1', 'public', ?, 'r', '{}', 'now', 'now')",
                        (f"{table}_{index}", f"topic_{index}", f"q_{index}"),
                    )
                elif table == "experiment_blueprints":
                    conn.execute(
                        "INSERT INTO experiment_blueprints (id, topic_id, tier, experiment_type, title, status, dataset, code_plan, compute_estimate, evaluation_metric, falsification_criteria, blueprint_json, created_at, updated_at) VALUES (?, ?, 'smoke_test', 'test', ?, 'candidate', 'data', 'code', 'cpu', 'metric', 'fail', '{}', 'now', 'now')",
                        (f"{table}_{index}", f"topic_{index}", f"title_{index}"),
                    )
                elif table == "report_outputs":
                    conn.execute(
                        "INSERT INTO report_outputs (id, product_id, title, status, source_event_ids_json, target_channels_json, created_at, updated_at, raw_json) VALUES (?, 'daily', 'title', 'ready', '[]', '[]', 'now', 'now', '{}')",
                        (f"{table}_{index}",),
                    )


def test_postgres_primary_acceptance_passes_with_populated_counts_and_dump(tmp_path: Path) -> None:
    runtime = tmp_path / "runtime"
    state_db = runtime / "data" / "runtime.sqlite"
    _seed_sqlite(state_db, count=2)
    env_file = runtime / "secrets" / "env" / "getinformation.env"
    env_file.parent.mkdir(parents=True)
    env_file.write_text('GETINFO_DATABASE_URL="postgresql:///getinformation?host=/var/run/postgresql"\n', encoding="utf-8")
    counts = {table: 2 for table in CORE_TABLES}

    def connect(_url: str) -> FakeConnection:
        return FakeConnection(counts)

    def dump_runner(_command: list[str], **kwargs: Any) -> FakeProc:
        Path(kwargs["output_path"]).write_text("-- schema dump\n", encoding="utf-8")
        return FakeProc(0)

    result = run_postgres_primary_acceptance(
        profile_name="vps_public",
        repo_root=tmp_path / "repo",
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        connection_factory=connect,
        dump_runner=dump_runner,
        timestamp="2026-06-18T01:02:03+00:00",
    )

    assert result["status"] == "pass"
    assert result["databaseUrlConfigured"] is True
    assert result["pgCounts"]["source_documents"] == 2
    assert result["sqliteCounts"]["source_documents"] == 2
    assert result["summary"]["coreTableCount"] == len(CORE_TABLES)
    assert result["summary"]["populatedCoreTableCount"] == len(CORE_TABLES)
    assert result["summary"]["totalPostgresRows"] == len(CORE_TABLES) * 2
    assert result["summary"]["pgDumpStatus"] == "pass"
    checks = {check["id"]: check for check in result["checks"]}
    assert checks["postgres.pg_dump_schema"]["status"] == "pass"


def test_postgres_primary_acceptance_fails_without_database_url(tmp_path: Path) -> None:
    result = run_postgres_primary_acceptance(
        profile_name="vps_public",
        repo_root=tmp_path / "repo",
        env={"GETINFO_HOME": str(tmp_path / "runtime"), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        require_pg_dump=False,
        timestamp="2026-06-18T01:02:03+00:00",
    )

    assert result["status"] == "fail"
    assert result["databaseUrlConfigured"] is False


def test_postgres_primary_acceptance_fails_when_postgres_lags_sqlite(tmp_path: Path) -> None:
    runtime = tmp_path / "runtime"
    state_db = runtime / "data" / "runtime.sqlite"
    _seed_sqlite(state_db, count=2)
    env_file = runtime / "secrets" / "env" / "getinformation.env"
    env_file.parent.mkdir(parents=True)
    env_file.write_text('GETINFO_DATABASE_URL="postgresql:///getinformation?host=/var/run/postgresql"\n', encoding="utf-8")
    counts = {table: 1 for table in CORE_TABLES}

    result = run_postgres_primary_acceptance(
        profile_name="vps_public",
        repo_root=tmp_path / "repo",
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        connection_factory=lambda _url: FakeConnection(counts),
        dump_runner=lambda _command, **kwargs: FakeProc(0, stdout="-- dump\n"),
        timestamp="2026-06-18T01:02:03+00:00",
    )

    checks = {check["id"]: check for check in result["checks"]}
    assert result["status"] == "fail"
    assert checks["postgres.mirrors_sqlite_runtime_state"]["status"] == "fail"
    assert "source_documents" in checks["postgres.mirrors_sqlite_runtime_state"]["laggingTables"]
