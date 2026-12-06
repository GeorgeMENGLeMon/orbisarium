from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.state import runtime_state_db_path
from getinfo.utils import utc_now, write_json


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


class ProcessResult(Protocol):
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[..., ProcessResult]
ConnectionFactory = Callable[[str], Any]


def _stamp(value: str) -> str:
    return value.replace("-", "").replace(":", "").replace("+00:00", "Z").replace(".", "")


def _status(checks: list[dict[str, Any]]) -> str:
    return "fail" if any(check.get("status") == "fail" for check in checks) else "pass"


def _connect(database_url: str, connection_factory: ConnectionFactory | None) -> Any:
    if connection_factory is not None:
        return connection_factory(database_url)
    import psycopg  # type: ignore

    return psycopg.connect(database_url)


def _pg_counts(conn: Any, tables: tuple[str, ...]) -> dict[str, int]:
    counts: dict[str, int] = {}
    with conn.cursor() as cur:
        for table in tables:
            cur.execute(f"SELECT COUNT(*) FROM {table}")
            counts[table] = int(cur.fetchone()[0] or 0)
    return counts


def _sqlite_counts(path: Path, tables: tuple[str, ...]) -> dict[str, int]:
    if not path.exists():
        return {}
    counts: dict[str, int] = {}
    with sqlite3.connect(path) as conn:
        for table in tables:
            try:
                counts[table] = int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] or 0)
            except sqlite3.Error:
                counts[table] = -1
    return counts


def _summarize_counts(counts: Mapping[str, int]) -> dict[str, Any]:
    populated = {table: count for table, count in counts.items() if count > 0}
    return {
        "coreTableCount": len(counts),
        "populatedCoreTableCount": len(populated),
        "totalRows": sum(count for count in counts.values() if count > 0),
        "emptyTables": [table for table, count in counts.items() if count == 0],
        "missingTables": [table for table, count in counts.items() if count < 0],
    }


def _run_pg_dump(
    database_url: str,
    output_path: Path,
    *,
    runner: Runner | None = None,
    schema_only: bool = True,
) -> dict[str, Any]:
    if shutil.which("pg_dump") is None and runner is None:
        return {"status": "fail", "reason": "pg_dump_missing", "path": str(output_path)}
    output_path.parent.mkdir(parents=True, exist_ok=True)
    command = ["pg_dump", database_url]
    if schema_only:
        command.insert(1, "--schema-only")
    if runner is not None:
        proc = runner(command, output_path=output_path)
        if proc.returncode == 0 and not output_path.exists():
            output_path.write_text(proc.stdout or "-- fake dump\n", encoding="utf-8")
    else:
        with output_path.open("w", encoding="utf-8") as fh:
            proc = subprocess.run(command, text=True, stdout=fh, stderr=subprocess.PIPE, check=False)
    size = output_path.stat().st_size if output_path.exists() else 0
    return {
        "status": "pass" if proc.returncode == 0 and size > 0 else "fail",
        "path": str(output_path),
        "sizeBytes": size,
        "schemaOnly": schema_only,
        **({"errorType": "pg_dump_failed"} if proc.returncode != 0 else {}),
    }


def run_postgres_primary_acceptance(
    *,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    min_core_rows: int = 1,
    compare_sqlite: bool = True,
    require_pg_dump: bool = True,
    timestamp: str | None = None,
    connection_factory: ConnectionFactory | None = None,
    dump_runner: Runner | None = None,
) -> dict[str, Any]:
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo)
    created_at = timestamp or utc_now()
    deployment_dir = profile.paths["home"] / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True, exist_ok=True)
    artifact_path = deployment_dir / f"postgres-primary-acceptance-{_stamp(created_at)}.json"
    dump_path = deployment_dir / f"postgres-primary-schema-{_stamp(created_at)}.sql"
    checks: list[dict[str, Any]] = []

    if not profile.database_url:
        checks.append({"id": "postgres.database_url_configured", "status": "fail"})
        result = {
            "schemaVersion": 1,
            "status": "fail",
            "createdAt": created_at,
            "profile": profile.name,
            "repo": str(repo),
            "databaseUrlConfigured": False,
            "checks": checks,
            "artifactPath": str(artifact_path),
        }
        write_json(artifact_path, result)
        return result

    checks.append({"id": "postgres.database_url_configured", "status": "pass"})
    pg_counts: dict[str, int] = {}
    sqlite_counts: dict[str, int] = {}
    try:
        conn = _connect(profile.database_url, connection_factory)
        try:
            pg_counts = _pg_counts(conn, CORE_TABLES)
        finally:
            close = getattr(conn, "close", None)
            if callable(close):
                close()
        checks.append({"id": "postgres.connection", "status": "pass"})
    except Exception as exc:
        checks.append({"id": "postgres.connection", "status": "fail", "errorType": exc.__class__.__name__})

    low_tables = [table for table, count in pg_counts.items() if count < min_core_rows]
    checks.append(
        {
            "id": "postgres.core_tables_populated",
            "status": "pass" if pg_counts and not low_tables else "fail",
            "minCoreRows": min_core_rows,
            "lowTables": low_tables,
        }
    )
    runtime_state = runtime_state_db_path(profile)
    if compare_sqlite and runtime_state is not None:
        sqlite_counts = _sqlite_counts(runtime_state, CORE_TABLES)
        lagging = [
            table
            for table, sqlite_count in sqlite_counts.items()
            if sqlite_count > 0 and pg_counts.get(table, 0) < sqlite_count
        ]
        checks.append(
            {
                "id": "postgres.mirrors_sqlite_runtime_state",
                "status": "pass" if sqlite_counts and not lagging else "fail",
                "runtimeStateDb": str(runtime_state),
                "laggingTables": lagging,
            }
        )
    if require_pg_dump:
        dump = _run_pg_dump(profile.database_url, dump_path, runner=dump_runner, schema_only=True)
        checks.append({"id": "postgres.pg_dump_schema", **dump})

    pg_summary = _summarize_counts(pg_counts)
    sqlite_summary = _summarize_counts(sqlite_counts)
    pg_dump_check = next((check for check in checks if check.get("id") == "postgres.pg_dump_schema"), {})

    result = {
        "schemaVersion": 1,
        "status": _status(checks),
        "createdAt": created_at,
        "profile": profile.name,
        "repo": str(repo),
        "databaseUrlConfigured": True,
        "runtimeStateDb": str(runtime_state) if runtime_state else "",
        "pgCounts": pg_counts,
        "sqliteCounts": sqlite_counts,
        "summary": {
            "coreTableCount": pg_summary["coreTableCount"],
            "populatedCoreTableCount": pg_summary["populatedCoreTableCount"],
            "totalPostgresRows": pg_summary["totalRows"],
            "totalSqliteRows": sqlite_summary["totalRows"],
            "pgDumpStatus": pg_dump_check.get("status", "skipped"),
            "pgDumpSizeBytes": pg_dump_check.get("sizeBytes", 0),
        },
        "checks": checks,
        "artifactPath": str(artifact_path),
    }
    write_json(artifact_path, result)
    return result
