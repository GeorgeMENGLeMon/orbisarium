from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol
from uuid import UUID

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.storage.sqlite_capsule import init_sqlite


class ProcessResult(Protocol):
    returncode: int


Runner = Callable[..., ProcessResult]

_SOURCE_UNIVERSE_FOREIGN_KEY_COLUMNS = {
    "source_universe_channels": ("source_id",),
    "source_identity_aliases_v2": ("canonical_source_id",),
    "source_identity_evidence": ("source_id",),
    "source_quality_assessments": ("source_id",),
    "source_capture_receipts_v2": ("source_id",),
}

_RESEARCH_DOSSIER_FOREIGN_KEY_COLUMNS = {
    "analysis_artifact_derivations": ("dossier_id",),
    "dossier_evidence": ("dossier_id",),
    "dossier_questions": ("dossier_id",),
    "dossier_claims": ("dossier_id",),
    "dossier_hypotheses": ("dossier_id",),
    "dossier_forecasts": ("dossier_id",),
    "dossier_actions": ("dossier_id",),
    "dossier_events": ("dossier_id",),
    "dossier_snapshots": ("dossier_id",),
    "paper_atlases": ("dossier_id",),
    "foresight_calibration_aggregates": ("dossier_id",),
}


def _default_schema_path(repo_root: Path) -> Path:
    return repo_root / "src" / "getinfo" / "storage" / "schema.sql"


def _migration_command(repo_root: Path) -> list[str]:
    return [
        sys.executable,
        str(repo_root / "scripts" / "migrate_database.py"),
        "--database-url-env",
        "GETINFO_DATABASE_URL",
    ]


def _quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _sqlite_tables(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        """
        SELECT name
        FROM sqlite_master
        WHERE type='table'
          AND name NOT LIKE 'sqlite_%'
        ORDER BY rowid
        """
    ).fetchall()
    return [str(row[0]) for row in rows]


def _sqlite_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    rows = conn.execute(f"PRAGMA table_info({_quote_identifier(table)})").fetchall()
    return [str(row[1]) for row in rows]


def _sqlite_primary_key(conn: sqlite3.Connection, table: str) -> list[str]:
    rows = conn.execute(f"PRAGMA table_info({_quote_identifier(table)})").fetchall()
    keyed = sorted(
        ((int(row[5]), str(row[1])) for row in rows if int(row[5] or 0) > 0),
        key=lambda item: item[0],
    )
    return [name for _, name in keyed]


def _sqlite_unique_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    columns: set[str] = set()
    rows = conn.execute(f"PRAGMA index_list({_quote_identifier(table)})").fetchall()
    for row in rows:
        if not bool(row[2]):
            continue
        origin = str(row[3]) if len(row) > 3 and row[3] is not None else ""
        if origin == "pk":
            continue
        index_name = str(row[1])
        index_rows = conn.execute(
            f"PRAGMA index_info({_quote_identifier(index_name)})"
        ).fetchall()
        columns.update(str(index_row[2]) for index_row in index_rows)
    return columns


def _insert_ignore_sql(table: str, columns: list[str], primary_key: list[str]) -> str | None:
    if not columns or not primary_key:
        return None
    column_sql = ", ".join(_quote_identifier(column) for column in columns)
    placeholders = ", ".join(["%s"] * len(columns))
    return (
        f"INSERT INTO {_quote_identifier(table)} ({column_sql}) "
        f"VALUES ({placeholders}) "
        "ON CONFLICT DO NOTHING"
    )


def _update_by_primary_key_sql(
    table: str,
    columns: list[str],
    primary_key: list[str],
    *,
    immutable_columns: set[str] | None = None,
) -> tuple[str, list[str]] | None:
    immutable = set(primary_key) | set(immutable_columns or ())
    update_columns = [column for column in columns if column not in immutable]
    if not update_columns:
        return None
    assignments = ", ".join(f"{_quote_identifier(column)} = %s" for column in update_columns)
    where = " AND ".join(f"{_quote_identifier(column)} = %s" for column in primary_key)
    return (
        f"UPDATE {_quote_identifier(table)} SET {assignments} WHERE {where}",
        update_columns + primary_key,
    )


def init_runtime_database(
    profile_name: str | None = None,
    *,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    schema_path: str | Path | None = None,
    dry_run: bool = False,
    runner: Runner | None = None,
) -> dict[str, Any]:
    """Initialize the configured Postgres database without leaking secrets.

    The returned result deliberately uses `command_preview` with a redacted DB
    URL. The actual `GETINFO_DATABASE_URL` is only passed to the subprocess.
    """

    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo_root)
    schema = Path(schema_path) if schema_path is not None else _default_schema_path(profile.paths["repo"])
    result_base: dict[str, Any] = {
        "profile": profile.name,
        "schema_path": str(schema),
        "command_preview": _migration_command(profile.paths["repo"]),
    }
    if not schema.exists():
        return {**result_base, "status": "failed_missing_schema"}
    if not profile.database_url:
        return {**result_base, "status": "skipped_missing_database_url"}
    if not str(profile.database_url).strip().lower().startswith(("postgres://", "postgresql://")):
        return {**result_base, "status": "skipped_non_postgres_database_url"}
    if dry_run:
        return {**result_base, "status": "dry_run"}

    command = _migration_command(profile.paths["repo"])
    runtime_env = dict(os.environ)
    runtime_env.update(dict(env or {}))
    runtime_env["GETINFO_DATABASE_URL"] = profile.database_url
    execute = runner or (
        lambda cmd, **kwargs: subprocess.run(cmd, check=False, **kwargs)
    )
    proc = execute(command, env=runtime_env)
    return {
        **result_base,
        "status": "passed" if proc.returncode == 0 else "failed",
        "returncode": proc.returncode,
    }


def mirror_sqlite_to_postgres(
    *,
    sqlite_path: str | Path,
    database_url: str | None,
    connection_factory: Callable[[str], Any] | None = None,
    tables: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Mirror a run capsule into Postgres with idempotent primary-key upserts.

    The contract runner still executes against SQLite capsules so every run is
    portable and inspectable. When `GETINFO_DATABASE_URL` is available, this
    mirrors the capsule into the long-lived Postgres state store.
    """

    capsule = Path(sqlite_path)
    if not database_url:
        return {"status": "skipped_missing_database_url", "sqlite_path": str(capsule)}
    if not str(database_url).strip().lower().startswith(("postgres://", "postgresql://")):
        return {
            "status": "skipped_non_postgres_database_url",
            "sqlite_path": str(capsule),
        }
    if not capsule.exists():
        return {"status": "failed_missing_sqlite", "sqlite_path": str(capsule)}
    connect = connection_factory
    if connect is None:
        try:
            import psycopg  # type: ignore
        except Exception as exc:
            return {
                "status": "skipped_missing_psycopg",
                "sqlite_path": str(capsule),
                "error_type": type(exc).__name__,
            }
        connect = psycopg.connect

    copied: dict[str, int] = {}
    skipped: dict[str, str] = {}
    current_table: str | None = None
    sanitized_text_value_count = 0
    nul_byte_replacement_count = 0
    remapped_foreign_key_count = 0
    source_id_remap: dict[object, object] = {}
    dossier_id_remap: dict[object, object] = {}
    with sqlite3.connect(capsule) as src:
        src.row_factory = sqlite3.Row
        table_names = list(tables) if tables is not None else _sqlite_tables(src)
        try:
            pg = connect(database_url)
        except Exception as exc:
            return {
                "status": "failed_connection",
                "sqlite_path": str(capsule),
                "error_type": type(exc).__name__,
                "error": "Postgres connection failed during SQLite mirror.",
            }
        try:
            for table in table_names:
                current_table = table
                columns = _sqlite_columns(src, table)
                primary_key = _sqlite_primary_key(src, table)
                insert_sql = _insert_ignore_sql(table, columns, primary_key)
                if insert_sql is None:
                    skipped[table] = "missing_primary_key_or_columns"
                    continue
                update = _update_by_primary_key_sql(
                    table,
                    columns,
                    primary_key,
                    immutable_columns=_sqlite_unique_columns(src, table),
                )
                rows = src.execute(
                    f"SELECT {', '.join(_quote_identifier(column) for column in columns)} "
                    f"FROM {_quote_identifier(table)}"
                ).fetchall()
                if not rows:
                    continue
                values: list[tuple[object, ...]] = []
                for row in rows:
                    normalized: list[object] = []
                    for column in columns:
                        value = row[column]
                        if isinstance(value, str) and "\x00" in value:
                            replacement_count = value.count("\x00")
                            value = value.replace("\x00", "\ufffd")
                            sanitized_text_value_count += 1
                            nul_byte_replacement_count += replacement_count
                        normalized.append(value)
                    values.append(tuple(normalized))
                remap_rules = (
                    (source_id_remap, _SOURCE_UNIVERSE_FOREIGN_KEY_COLUMNS.get(table, ())),
                    (dossier_id_remap, _RESEARCH_DOSSIER_FOREIGN_KEY_COLUMNS.get(table, ())),
                )
                for identity_remap, remap_columns in remap_rules:
                    if not identity_remap or not remap_columns:
                        continue
                    remap_positions = [
                        columns.index(column)
                        for column in remap_columns
                        if column in columns
                    ]
                    remapped_values: list[tuple[object, ...]] = []
                    for row in values:
                        mutable = list(row)
                        for position in remap_positions:
                            original = mutable[position]
                            canonical = identity_remap.get(original, original)
                            if canonical != original:
                                mutable[position] = canonical
                                remapped_foreign_key_count += 1
                        remapped_values.append(tuple(mutable))
                    values = remapped_values
                with pg.cursor() as cur:
                    # The insert phase tolerates every unique constraint, not
                    # only the primary key. The update phase then refreshes
                    # mutable fields for rows with the same canonical PK.
                    cur.executemany(insert_sql, values)
                    if update is not None:
                        update_sql, update_order = update
                        positions = [columns.index(column) for column in update_order]
                        update_values = [
                            tuple(row[position] for position in positions)
                            for row in values
                        ]
                        cur.executemany(update_sql, update_values)
                copied[table] = len(values)
                if (
                    table == "source_universe_sources"
                    and "id" in columns
                    and "identity_key" in columns
                ):
                    id_position = columns.index("id")
                    identity_position = columns.index("identity_key")
                    source_identity = {
                        row[id_position]: row[identity_position] for row in values
                    }
                    with pg.cursor() as cur:
                        cur.execute(
                            """
                            SELECT "id", "identity_key"
                            FROM "source_universe_sources"
                            """
                        )
                        canonical_by_identity = {
                            row[1]: row[0] for row in cur.fetchall()
                        }
                    source_id_remap = {
                        source_id: canonical_by_identity.get(
                            identity_key, source_id
                        )
                        for source_id, identity_key in source_identity.items()
                    }
                if (
                    table == "research_dossiers"
                    and "id" in columns
                    and "slug" in columns
                ):
                    id_position = columns.index("id")
                    slug_position = columns.index("slug")
                    dossier_slugs = {
                        row[id_position]: row[slug_position] for row in values
                    }
                    with pg.cursor() as cur:
                        cur.execute(
                            """
                            SELECT "id", "slug"
                            FROM "research_dossiers"
                            """
                        )
                        canonical_by_slug = {
                            row[1]: row[0] for row in cur.fetchall()
                        }
                    dossier_id_remap = {
                        dossier_id: canonical_by_slug.get(slug, dossier_id)
                        for dossier_id, slug in dossier_slugs.items()
                    }
            pg.commit()
        except Exception as exc:
            rollback = getattr(pg, "rollback", None)
            if callable(rollback):
                try:
                    rollback()
                except Exception:
                    pass
            return {
                "status": "failed_mirror",
                "sqlite_path": str(capsule),
                "error_type": type(exc).__name__,
                "error": "Postgres mirror failed after connection.",
                "table_count": len(copied),
                "row_count": sum(copied.values()),
                "tables": copied,
                "skipped_tables": skipped,
                "failed_table": current_table,
                "sanitized_text_value_count": sanitized_text_value_count,
                "nul_byte_replacement_count": nul_byte_replacement_count,
                "remapped_foreign_key_count": remapped_foreign_key_count,
            }
        finally:
            close = getattr(pg, "close", None)
            if callable(close):
                close()
    return {
        "status": "pass",
        "sqlite_path": str(capsule),
        "table_count": len(copied),
        "row_count": sum(copied.values()),
        "tables": copied,
        "skipped_tables": skipped,
        "sanitized_text_value_count": sanitized_text_value_count,
        "nul_byte_replacement_count": nul_byte_replacement_count,
        "remapped_foreign_key_count": remapped_foreign_key_count,
    }


def _sqlite_compatible_value(value: object) -> object:
    if isinstance(value, bool):
        return int(value)
    if value is None or isinstance(value, (str, int, float, bytes)):
        return value
    if isinstance(value, memoryview):
        return bytes(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    return str(value)


def hydrate_sqlite_from_postgres(
    *,
    sqlite_path: str | Path,
    database_url: str | None,
    connection_factory: Callable[[str], Any] | None = None,
    tables: tuple[str, ...] | None = None,
    batch_size: int = 1_000,
) -> dict[str, Any]:
    """Atomically rebuild the long-lived SQLite cache from Postgres.

    Postgres is the durable production state. SQLite remains the portable
    execution cache used to create bounded run capsules. The target is replaced
    only after every selected table has been read and committed successfully,
    so a failed hydration cannot destroy the last usable local cache.
    """

    target = Path(sqlite_path).expanduser().resolve()
    if not database_url:
        return {"status": "skipped_missing_database_url", "sqlite_path": str(target)}
    if not str(database_url).strip().lower().startswith(("postgres://", "postgresql://")):
        return {
            "status": "skipped_non_postgres_database_url",
            "sqlite_path": str(target),
        }
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")

    connect = connection_factory
    if connect is None:
        try:
            import psycopg  # type: ignore
        except Exception as exc:
            return {
                "status": "skipped_missing_psycopg",
                "sqlite_path": str(target),
                "error_type": type(exc).__name__,
            }
        connect = psycopg.connect

    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        dir=target.parent,
        prefix=f".{target.name}.hydrate-",
        suffix=".sqlite",
    )
    os.close(fd)
    temp_path = Path(temp_name)
    pg = None
    current_table: str | None = None
    copied: dict[str, int] = {}
    skipped: dict[str, str] = {}
    try:
        init_sqlite(temp_path)
        try:
            pg = connect(database_url)
        except Exception as exc:
            return {
                "status": "failed_connection",
                "sqlite_path": str(target),
                "error_type": type(exc).__name__,
                "error": "Postgres connection failed during state hydration.",
            }

        with pg.cursor() as cur:
            cur.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                  AND table_type = 'BASE TABLE'
                """
            )
            postgres_tables = {str(row[0]) for row in cur.fetchall()}
            cur.execute(
                """
                SELECT table_name, column_name
                FROM information_schema.columns
                WHERE table_schema = 'public'
                ORDER BY table_name, ordinal_position
                """
            )
            postgres_columns: dict[str, set[str]] = {}
            for table_name, column_name in cur.fetchall():
                postgres_columns.setdefault(str(table_name), set()).add(str(column_name))

        with sqlite3.connect(temp_path) as dst:
            target_tables = list(tables) if tables is not None else _sqlite_tables(dst)
            for table in target_tables:
                current_table = table
                if table not in postgres_tables:
                    skipped[table] = "missing_postgres_table"
                    continue
                sqlite_columns = _sqlite_columns(dst, table)
                columns = [
                    column
                    for column in sqlite_columns
                    if column in postgres_columns.get(table, set())
                ]
                if not columns:
                    skipped[table] = "missing_shared_columns"
                    continue
                column_sql = ", ".join(_quote_identifier(column) for column in columns)
                placeholders = ", ".join("?" for _ in columns)
                insert_sql = (
                    f"INSERT OR REPLACE INTO {_quote_identifier(table)} "
                    f"({column_sql}) VALUES ({placeholders})"
                )
                row_count = 0
                with pg.cursor() as cur:
                    cur.execute(
                        f"SELECT {column_sql} FROM {_quote_identifier(table)}"
                    )
                    while True:
                        rows = cur.fetchmany(batch_size)
                        if not rows:
                            break
                        normalized = [
                            tuple(_sqlite_compatible_value(value) for value in row)
                            for row in rows
                        ]
                        dst.executemany(insert_sql, normalized)
                        row_count += len(normalized)
                if row_count:
                    copied[table] = row_count
            dst.commit()

        os.chmod(temp_path, 0o600)
        os.replace(temp_path, target)
        return {
            "status": "pass",
            "sqlite_path": str(target),
            "table_count": len(copied),
            "row_count": sum(copied.values()),
            "tables": copied,
            "skipped_tables": skipped,
        }
    except Exception as exc:
        return {
            "status": "failed_hydration",
            "sqlite_path": str(target),
            "error_type": type(exc).__name__,
            "error": "Postgres state hydration failed before atomic replacement.",
            "failed_table": current_table,
            "table_count": len(copied),
            "row_count": sum(copied.values()),
            "tables": copied,
            "skipped_tables": skipped,
        }
    finally:
        if pg is not None:
            close = getattr(pg, "close", None)
            if callable(close):
                close()
        if temp_path.exists():
            temp_path.unlink()


def _normalized_run_signature(row: object) -> tuple[object, object, object] | None:
    if not isinstance(row, (tuple, list)) or len(row) != 3:
        return None
    count, latest_started, latest_finished = row
    return (
        int(count or 0),
        _sqlite_compatible_value(latest_started),
        _sqlite_compatible_value(latest_finished),
    )


def ensure_sqlite_cache_from_postgres(
    *,
    sqlite_path: str | Path,
    database_url: str | None,
    connection_factory: Callable[[str], Any] | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Ensure the portable SQLite cache reflects the durable Postgres state.

    Every state-changing contract records a row in `runs`. Matching run
    signatures therefore let hot-path jobs reuse the synchronized cache without
    rewriting hundreds of megabytes. A missing, divergent, or explicitly
    forced cache is rebuilt atomically from Postgres.
    """

    target = Path(sqlite_path).expanduser().resolve()

    def rehydrate(reason: str) -> dict[str, Any]:
        result = hydrate_sqlite_from_postgres(
            sqlite_path=target,
            database_url=database_url,
            connection_factory=connection_factory,
        )
        return {
            **result,
            "mode": "cache_rehydrated" if result.get("status") == "pass" else "cache_rehydration_failed",
            "hydrated": result.get("status") == "pass",
            "reason": reason,
        }

    if force:
        return rehydrate("forced")
    if not target.exists():
        return rehydrate("missing_cache")
    if not database_url:
        return {"status": "skipped_missing_database_url", "sqlite_path": str(target)}
    if not str(database_url).strip().lower().startswith(("postgres://", "postgresql://")):
        return {
            "status": "skipped_non_postgres_database_url",
            "sqlite_path": str(target),
        }

    connect = connection_factory
    if connect is None:
        try:
            import psycopg  # type: ignore
        except Exception as exc:
            return {
                "status": "skipped_missing_psycopg",
                "sqlite_path": str(target),
                "error_type": type(exc).__name__,
            }
        connect = psycopg.connect

    pg = None
    try:
        pg = connect(database_url)
        with pg.cursor() as cur:
            cur.execute(
                """
                SELECT COUNT(*), MAX(started_at), MAX(finished_at)
                FROM "runs"
                """
            )
            postgres_signature = _normalized_run_signature(cur.fetchone())
        with sqlite3.connect(target) as conn:
            sqlite_signature = _normalized_run_signature(
                conn.execute(
                    """
                    SELECT COUNT(*), MAX(started_at), MAX(finished_at)
                    FROM runs
                    """
                ).fetchone()
            )
    except Exception:
        return rehydrate("freshness_check_failed")
    finally:
        if pg is not None:
            close = getattr(pg, "close", None)
            if callable(close):
                close()

    if postgres_signature is not None and postgres_signature == sqlite_signature:
        return {
            "status": "pass",
            "mode": "cache_current",
            "hydrated": False,
            "sqlite_path": str(target),
            "run_count": postgres_signature[0],
        }
    return rehydrate("run_signature_mismatch")
