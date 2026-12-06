from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol

from getinfo.runtime.profile import resolve_runtime_profile


class ProcessResult(Protocol):
    returncode: int


Runner = Callable[..., ProcessResult]


NATURAL_CONFLICT_KEYS: dict[str, tuple[str, ...]] = {
    # These tables have generated IDs, while the schema also enforces a stable
    # domain identity. Historical generator changes must reconcile on that
    # natural key instead of failing before the current snapshot can project.
    "analysis_artifact_derivations": (
        "source_artifact_id",
        "dossier_id",
        "derivation_type",
        "derived_artifact_sha256",
        "dossier_snapshot_sha256",
    ),
    "dossier_evidence": ("dossier_id", "evidence_id", "relation_type"),
    "dossier_events": ("dossier_id", "sequence_no"),
    "dossier_snapshots": ("dossier_id", "dossier_version"),
    "document_chunks": ("document_id", "chunk_index"),
    "entity_profile_channels_v2": ("entity_id", "channel_type", "url"),
    "exploration_tasks": ("topic_id", "task_type", "query"),
    "paper_identity_hard_id_ownership": (
        "dossier_id",
        "privacy_scope",
        "paper_id",
        "hard_id_kind",
    ),
    "paper_source_chunk_versions": ("document_chunk_id", "stored_content_hash"),
    "paper_source_extractions": (
        "dossier_id",
        "privacy_scope",
        "purpose",
        "subject_id",
        "object_id",
        "predicate",
        "source_evidence_id",
        "claim_payload_sha256",
    ),
    "research_dossiers": ("slug",),
    "source_document_representations_v2": (
        "original_version_id",
        "representation_type",
        "cleaner_version",
        "representation_sha256",
    ),
    "source_document_versions_v2": ("document_id", "version_number"),
    "source_passage_anchors_v2": ("version_id", "anchor_key"),
    "source_quality_assessments": ("source_id", "policy_version", "assessed_at"),
    "source_universe_channels": ("source_id", "channel_type", "canonical_url"),
    "source_universe_sources": ("identity_key",),
    "topic_evidence": ("topic_id", "evidence_type", "ref_id"),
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


def _sqlite_id_foreign_keys(
    conn: sqlite3.Connection,
    table: str,
) -> dict[str, str]:
    rows = conn.execute(
        f"PRAGMA foreign_key_list({_quote_identifier(table)})"
    ).fetchall()
    return {
        str(row[3]): str(row[2])
        for row in rows
        if str(row[4] or "") == "id"
    }


def _upsert_sql(
    table: str,
    columns: list[str],
    primary_key: list[str],
    *,
    conflict_key: tuple[str, ...] | None = None,
) -> str | None:
    if not columns or not primary_key:
        return None
    column_sql = ", ".join(_quote_identifier(column) for column in columns)
    placeholders = ", ".join(["%s"] * len(columns))
    identity_key = list(conflict_key or tuple(primary_key))
    conflict_sql = ", ".join(_quote_identifier(column) for column in identity_key)
    immutable_columns = set(identity_key) | set(primary_key)
    update_columns = [column for column in columns if column not in immutable_columns]
    if update_columns:
        update_sql = ", ".join(
            f"{_quote_identifier(column)} = EXCLUDED.{_quote_identifier(column)}"
            for column in update_columns
        )
        conflict_action = f"DO UPDATE SET {update_sql}"
    else:
        conflict_action = "DO NOTHING"
    return (
        f"INSERT INTO {_quote_identifier(table)} ({column_sql}) "
        f"VALUES ({placeholders}) "
        f"ON CONFLICT ({conflict_sql}) {conflict_action}"
    )


def _postgres_identity_remap(
    connection: Any,
    *,
    table: str,
    natural_key: tuple[str, ...] | None,
    primary_key: list[str],
    columns: list[str],
    rows: list[sqlite3.Row],
    foreign_keys: dict[str, str],
    identity_remaps: dict[str, dict[object, object]],
) -> dict[object, object]:
    if not natural_key or primary_key != ["id"] or "id" not in columns:
        return {}
    selected_columns = ("id", *natural_key)
    column_sql = ", ".join(_quote_identifier(column) for column in selected_columns)
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT {column_sql} FROM {_quote_identifier(table)}"
        )
        existing_rows = cursor.fetchall()
    existing_by_natural_key = {
        tuple(row[index] for index in range(1, len(selected_columns))): row[0]
        for row in existing_rows
    }
    remap: dict[object, object] = {}
    for row in rows:
        sqlite_id = row["id"]
        key = tuple(
            identity_remaps.get(foreign_keys.get(column, ""), {}).get(
                row[column], row[column]
            )
            for column in natural_key
        )
        postgres_id = existing_by_natural_key.get(key)
        if postgres_id is not None and postgres_id != sqlite_id:
            remap[sqlite_id] = postgres_id
    return remap


def _normalized_natural_key(
    row: sqlite3.Row,
    *,
    natural_key: tuple[str, ...],
    foreign_keys: dict[str, str],
    identity_remaps: dict[str, dict[object, object]],
) -> tuple[object, ...]:
    return tuple(
        identity_remaps.get(foreign_keys.get(column, ""), {}).get(
            row[column], row[column]
        )
        for column in natural_key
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
    identity_remaps: dict[str, dict[object, object]] = {}
    current_table: str | None = None
    sanitized_text_value_count = 0
    nul_byte_replacement_count = 0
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
                natural_key = NATURAL_CONFLICT_KEYS.get(table)
                primary_sql = _upsert_sql(table, columns, primary_key)
                if primary_sql is None:
                    skipped[table] = "missing_primary_key_or_columns"
                    continue
                rows = src.execute(
                    f"SELECT {', '.join(_quote_identifier(column) for column in columns)} "
                    f"FROM {_quote_identifier(table)}"
                ).fetchall()
                if not rows:
                    continue
                foreign_keys = _sqlite_id_foreign_keys(src, table)
                remap = _postgres_identity_remap(
                    pg,
                    table=table,
                    natural_key=natural_key,
                    primary_key=primary_key,
                    columns=columns,
                    rows=rows,
                    foreign_keys=foreign_keys,
                    identity_remaps=identity_remaps,
                )
                if remap:
                    identity_remaps[table] = remap
                normalized_natural_keys = (
                    [
                        _normalized_natural_key(
                            row,
                            natural_key=natural_key,
                            foreign_keys=foreign_keys,
                            identity_remaps=identity_remaps,
                        )
                        for row in rows
                    ]
                    if natural_key
                    else []
                )
                natural_key_counts: dict[tuple[object, ...], int] = {}
                for key in normalized_natural_keys:
                    natural_key_counts[key] = natural_key_counts.get(key, 0) + 1
                colliding_natural_keys = {
                    key for key, count in natural_key_counts.items() if count > 1
                }
                natural_sql = (
                    _upsert_sql(
                        table,
                        columns,
                        primary_key,
                        conflict_key=natural_key,
                    )
                    if remap or colliding_natural_keys
                    else None
                )
                primary_values: list[tuple[object, ...]] = []
                natural_values: list[tuple[object, ...]] = []
                for row_index, row in enumerate(rows):
                    normalized: list[object] = []
                    for column in columns:
                        value = row[column]
                        parent_table = foreign_keys.get(column)
                        if parent_table:
                            value = identity_remaps.get(parent_table, {}).get(value, value)
                        if isinstance(value, str) and "\x00" in value:
                            replacement_count = value.count("\x00")
                            value = value.replace("\x00", "\ufffd")
                            sanitized_text_value_count += 1
                            nul_byte_replacement_count += replacement_count
                        normalized.append(value)
                    destination = (
                        natural_values
                        if (
                            ("id" in columns and row["id"] in remap)
                            or (
                                normalized_natural_keys
                                and normalized_natural_keys[row_index]
                                in colliding_natural_keys
                            )
                        )
                        else primary_values
                    )
                    destination.append(tuple(normalized))
                with pg.cursor() as cur:
                    if primary_values:
                        cur.executemany(primary_sql, primary_values)
                    if natural_values and natural_sql:
                        cur.executemany(natural_sql, natural_values)
                copied[table] = len(primary_values) + len(natural_values)
            pg.commit()
        except Exception as exc:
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
                "identity_remap_count": sum(
                    len(remap) for remap in identity_remaps.values()
                ),
                "identity_remap_tables": {
                    table: len(remap) for table, remap in identity_remaps.items()
                },
                "sanitized_text_value_count": sanitized_text_value_count,
                "nul_byte_replacement_count": nul_byte_replacement_count,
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
        "identity_remap_count": sum(
            len(remap) for remap in identity_remaps.values()
        ),
        "identity_remap_tables": {
            table: len(remap) for table, remap in identity_remaps.items()
        },
        "sanitized_text_value_count": sanitized_text_value_count,
        "nul_byte_replacement_count": nul_byte_replacement_count,
    }
