from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from getinfo.runtime.db import (
    ensure_sqlite_cache_from_postgres,
    hydrate_sqlite_from_postgres,
    init_runtime_database,
    mirror_sqlite_to_postgres,
)
from getinfo.storage.sqlite_capsule import init_sqlite


def test_runtime_db_init_dry_run_redacts_database_url(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    schema = repo / "src" / "getinfo" / "storage" / "schema.sql"
    schema.parent.mkdir(parents=True)
    schema.write_text("SELECT 1;\n", encoding="utf-8")

    result = init_runtime_database(
        "vps_public",
        repo_root=repo,
        env={
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "GETINFO_HOME": str(tmp_path / "runtime"),
            "GETINFO_DATABASE_URL": "postgresql://user:secret@example.test/db",
        },
        dry_run=True,
    )

    assert result["status"] == "dry_run"
    assert result["command_preview"] == [
        sys.executable,
        str(repo / "scripts" / "migrate_database.py"),
        "--database-url-env",
        "GETINFO_DATABASE_URL",
    ]
    assert "secret" not in str(result)


def test_runtime_db_init_invokes_psql_with_profile_database_url(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    schema = repo / "src" / "getinfo" / "storage" / "schema.sql"
    schema.parent.mkdir(parents=True)
    schema.write_text("SELECT 1;\n", encoding="utf-8")
    calls: list[tuple[list[str], dict[str, str]]] = []

    class Completed:
        returncode = 0

    def fake_runner(command: list[str], **kwargs):
        calls.append((command, kwargs["env"]))
        return Completed()

    result = init_runtime_database(
        "vps_public",
        repo_root=repo,
        env={
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "GETINFO_HOME": str(tmp_path / "runtime"),
            "GETINFO_DATABASE_URL": "postgresql://user:secret@example.test/db",
        },
        runner=fake_runner,
    )

    assert result["status"] == "passed"
    assert calls[0][0] == [
        sys.executable,
        str(repo / "scripts" / "migrate_database.py"),
        "--database-url-env",
        "GETINFO_DATABASE_URL",
    ]
    assert calls[0][1]["GETINFO_DATABASE_URL"] == "postgresql://user:secret@example.test/db"
    assert "secret" not in str(result)


def test_runtime_db_init_skips_without_database_url(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    schema = repo / "src" / "getinfo" / "storage" / "schema.sql"
    schema.parent.mkdir(parents=True)
    schema.write_text("SELECT 1;\n", encoding="utf-8")

    result = init_runtime_database(
        "vps_public",
        repo_root=repo,
        env={"GETINFO_RUNTIME_PROFILE": "vps_public", "GETINFO_HOME": str(tmp_path / "runtime")},
    )

    assert result["status"] == "skipped_missing_database_url"
    assert result["command_preview"] == [
        sys.executable,
        str(repo / "scripts" / "migrate_database.py"),
        "--database-url-env",
        "GETINFO_DATABASE_URL",
    ]


def test_runtime_db_init_skips_non_postgres_database_url(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    schema = repo / "src" / "getinfo" / "storage" / "schema.sql"
    schema.parent.mkdir(parents=True)
    schema.write_text("SELECT 1;\n", encoding="utf-8")
    migration_invoked = False

    def fail_if_called(*_args, **_kwargs):
        nonlocal migration_invoked
        migration_invoked = True
        raise AssertionError("SQLite URL must not invoke the Postgres migration")

    result = init_runtime_database(
        "vps_public",
        repo_root=repo,
        env={
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "GETINFO_HOME": str(tmp_path / "runtime"),
            "GETINFO_DATABASE_URL": "sqlite:///runtime.db",
        },
        runner=fail_if_called,
    )

    assert result["status"] == "skipped_non_postgres_database_url"
    assert migration_invoked is False


def test_mirror_sqlite_to_postgres_skips_non_postgres_database_url(
    tmp_path: Path,
) -> None:
    db_path = init_sqlite(tmp_path / "run.sqlite")
    connection_attempted = False

    def fail_if_called(_database_url: str):
        nonlocal connection_attempted
        connection_attempted = True
        raise AssertionError("SQLite URL must not be sent to a Postgres driver")

    result = mirror_sqlite_to_postgres(
        sqlite_path=db_path,
        database_url=f"sqlite:///{db_path}",
        connection_factory=fail_if_called,
    )

    assert result == {
        "status": "skipped_non_postgres_database_url",
        "sqlite_path": str(db_path),
    }
    assert connection_attempted is False


def test_mirror_sqlite_to_postgres_upserts_primary_key_tables(tmp_path: Path) -> None:
    db_path = init_sqlite(tmp_path / "run.sqlite")
    with __import__("sqlite3").connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO runs (id, contract_id, status, started_at, artifact_dir)
            VALUES ('run_pg', 'contract_pg', 'passed', '2026-06-15T00:00:00Z', '/tmp/run')
            """
        )
        conn.commit()
    calls: list[tuple[str, list[tuple[object, ...]]]] = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def executemany(self, sql: str, values: list[tuple[object, ...]]) -> None:
            calls.append((sql, values))

    class Connection:
        def cursor(self):
            return Cursor()

        def commit(self) -> None:
            pass

        def close(self) -> None:
            pass

    result = mirror_sqlite_to_postgres(
        sqlite_path=db_path,
        database_url="postgresql://user:secret@example.test/db",
        connection_factory=lambda _: Connection(),
        tables=("runs",),
    )

    assert result["status"] == "pass"
    assert result["tables"]["runs"] == 1
    assert len(calls) == 2
    assert "ON CONFLICT DO NOTHING" in calls[0][0]
    assert calls[1][0].startswith('UPDATE "runs" SET ')
    assert 'WHERE "id" = %s' in calls[1][0]
    assert "secret" not in str(result)


def test_mirror_sqlite_to_postgres_tolerates_secondary_unique_conflicts(
    tmp_path: Path,
) -> None:
    db_path = init_sqlite(tmp_path / "secondary-unique.sqlite")
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, task_type, status, priority, privacy_scope,
               query, rationale, task_json, created_at, updated_at)
            VALUES
              ('task_new_alias', 'topic_a', 'search', 'paused', 'p1', 'public',
               'same natural task', 'duplicate alias', '{}', 'now', 'now')
            """
        )
        conn.commit()

    calls: list[str] = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def executemany(self, sql: str, values: list[tuple[object, ...]]) -> None:
            calls.append(sql)
            if 'ON CONFLICT ("id") DO UPDATE' in sql:
                raise RuntimeError("secondary unique conflict")

    class Connection:
        def cursor(self):
            return Cursor()

        def commit(self) -> None:
            pass

        def close(self) -> None:
            pass

    result = mirror_sqlite_to_postgres(
        sqlite_path=db_path,
        database_url="postgresql://example.test/db",
        connection_factory=lambda _: Connection(),
        tables=("exploration_tasks",),
    )

    assert result["status"] == "pass"
    assert len(calls) == 2
    assert "ON CONFLICT DO NOTHING" in calls[0]
    assert calls[1].startswith('UPDATE "exploration_tasks" SET ')


def test_mirror_sqlite_to_postgres_inserts_parent_before_child(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "dependency-order.sqlite"
    with sqlite3.connect(db_path) as conn:
        conn.execute("CREATE TABLE z_parent (id TEXT PRIMARY KEY)")
        conn.execute(
            """
            CREATE TABLE a_child (
                id TEXT PRIMARY KEY,
                parent_id TEXT NOT NULL REFERENCES z_parent(id)
            )
            """
        )
        conn.execute("INSERT INTO z_parent (id) VALUES ('parent')")
        conn.execute(
            "INSERT INTO a_child (id, parent_id) VALUES ('child', 'parent')"
        )
        conn.commit()

    inserted_tables: list[str] = []

    class ForeignKeyViolation(RuntimeError):
        pass

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def executemany(self, sql: str, values: list[tuple[object, ...]]) -> None:
            table = "z_parent" if '"z_parent"' in sql else "a_child"
            if table == "a_child" and "z_parent" not in inserted_tables:
                raise ForeignKeyViolation("parent row is not available")
            inserted_tables.append(table)

    class Connection:
        def cursor(self):
            return Cursor()

        def commit(self) -> None:
            pass

        def close(self) -> None:
            pass

    result = mirror_sqlite_to_postgres(
        sqlite_path=db_path,
        database_url="postgresql://example.test/db",
        connection_factory=lambda _: Connection(),
    )

    assert result["status"] == "pass"
    assert inserted_tables == ["z_parent", "a_child", "a_child"]


def test_mirror_sqlite_to_postgres_remaps_source_alias_foreign_keys(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "source-alias.sqlite"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE source_universe_sources (
                id TEXT PRIMARY KEY,
                identity_key TEXT NOT NULL UNIQUE
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE source_universe_channels (
                id TEXT PRIMARY KEY,
                source_id TEXT NOT NULL
                  REFERENCES source_universe_sources(id),
                channel_type TEXT NOT NULL,
                canonical_url TEXT NOT NULL,
                UNIQUE(source_id, channel_type, canonical_url)
            )
            """
        )
        conn.execute(
            """
            INSERT INTO source_universe_sources (id, identity_key)
            VALUES ('alias_source', 'identity:canonical')
            """
        )
        conn.execute(
            """
            INSERT INTO source_universe_channels
              (id, source_id, channel_type, canonical_url)
            VALUES
              ('alias_channel', 'alias_source', 'blog', 'https://example.test/blog')
            """
        )
        conn.commit()

    child_values: list[tuple[object, ...]] = []

    class Cursor:
        def __init__(self) -> None:
            self.rows: list[tuple[object, ...]] = []

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, sql: str, _params=None) -> None:
            if (
                '"identity_key"' in sql
                and 'FROM "source_universe_sources"' in sql
            ):
                self.rows = [("canonical_source", "identity:canonical")]
                return
            raise AssertionError(f"unexpected query: {sql}")

        def fetchall(self):
            return self.rows

        def executemany(self, sql: str, values: list[tuple[object, ...]]) -> None:
            if '"source_universe_channels"' in sql and sql.startswith("INSERT"):
                child_values.extend(values)
                if any(row[1] == "alias_source" for row in values):
                    raise RuntimeError("foreign key still points to alias")

    class Connection:
        def cursor(self):
            return Cursor()

        def commit(self) -> None:
            pass

        def close(self) -> None:
            pass

    result = mirror_sqlite_to_postgres(
        sqlite_path=db_path,
        database_url="postgresql://example.test/db",
        connection_factory=lambda _: Connection(),
    )

    assert result["status"] == "pass"
    assert result["remapped_foreign_key_count"] == 1
    assert child_values[0][1] == "canonical_source"


def test_mirror_sqlite_to_postgres_remaps_dossier_slug_alias_foreign_keys(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "dossier-alias.sqlite"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE research_dossiers (
                id TEXT PRIMARY KEY,
                slug TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE dossier_evidence (
                id TEXT PRIMARY KEY,
                dossier_id TEXT NOT NULL REFERENCES research_dossiers(id),
                evidence_id TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO research_dossiers (id, slug, title)
            VALUES ('alias_dossier', 'stable-slug', 'Alias dossier')
            """
        )
        conn.execute(
            """
            INSERT INTO dossier_evidence (id, dossier_id, evidence_id)
            VALUES ('evidence_row', 'alias_dossier', 'evidence_1')
            """
        )
        conn.commit()

    child_values: list[tuple[object, ...]] = []

    class Cursor:
        def __init__(self) -> None:
            self.rows: list[tuple[object, ...]] = []

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, sql: str, _params=None) -> None:
            if '"slug"' in sql and 'FROM "research_dossiers"' in sql:
                self.rows = [("canonical_dossier", "stable-slug")]
                return
            raise AssertionError(f"unexpected query: {sql}")

        def fetchall(self):
            return self.rows

        def executemany(self, sql: str, values: list[tuple[object, ...]]) -> None:
            if '"dossier_evidence"' in sql and sql.startswith("INSERT"):
                child_values.extend(values)
                if any(row[1] == "alias_dossier" for row in values):
                    raise RuntimeError("foreign key still points to dossier alias")

    class Connection:
        def cursor(self):
            return Cursor()

        def commit(self) -> None:
            pass

        def close(self) -> None:
            pass

    result = mirror_sqlite_to_postgres(
        sqlite_path=db_path,
        database_url="postgresql://example.test/db",
        connection_factory=lambda _: Connection(),
    )

    assert result["status"] == "pass"
    assert result["remapped_foreign_key_count"] == 1
    assert child_values[0][1] == "canonical_dossier"


def test_mirror_sqlite_to_postgres_reports_connection_failure_without_leaking_url(tmp_path: Path) -> None:
    db_path = init_sqlite(tmp_path / "run.sqlite")

    def failing_connect(_database_url: str):
        raise RuntimeError("could not connect with secret-password")

    result = mirror_sqlite_to_postgres(
        sqlite_path=db_path,
        database_url="postgresql://user:secret-password@example.test/db",
        connection_factory=failing_connect,
        tables=("runs",),
    )

    assert result["status"] == "failed_connection"
    assert result["error_type"] == "RuntimeError"
    assert "secret-password" not in str(result)


def test_mirror_sqlite_to_postgres_replaces_nul_bytes_in_text_values(
    tmp_path: Path,
) -> None:
    db_path = init_sqlite(tmp_path / "nul-chunk.sqlite")
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO document_chunks
              (id, document_id, chunk_index, block_ids_json, text, char_count,
               content_hash, raw_json, created_at)
            VALUES ('chunk_nul', 'doc_nul', 0, '[]', ?, 14, NULL, '{}',
                    '2026-07-22T00:00:00Z')
            """,
            ("alpha\x00beta\x00gamma",),
        )
        conn.commit()

    captured_values: list[tuple[object, ...]] = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def executemany(self, sql: str, values: list[tuple[object, ...]]) -> None:
            captured_values.extend(values)

    class Connection:
        def cursor(self):
            return Cursor()

        def commit(self) -> None:
            pass

        def close(self) -> None:
            pass

    result = mirror_sqlite_to_postgres(
        sqlite_path=db_path,
        database_url="postgresql://example.test/db",
        connection_factory=lambda _: Connection(),
        tables=("document_chunks",),
    )

    assert result["status"] == "pass"
    assert result["sanitized_text_value_count"] == 1
    assert result["nul_byte_replacement_count"] == 2
    assert all("\x00" not in value for row in captured_values for value in row if isinstance(value, str))
    assert any("alpha\ufffdbeta\ufffdgamma" == value for row in captured_values for value in row)


def test_hydrate_sqlite_from_postgres_atomically_replaces_stale_state(
    tmp_path: Path,
) -> None:
    runtime_db = init_sqlite(tmp_path / "runtime.sqlite")
    with sqlite3.connect(runtime_db) as conn:
        conn.execute(
            """
            INSERT INTO runs (id, contract_id, status, started_at, artifact_dir)
            VALUES ('stale_run', 'old_contract', 'passed', '2026-01-01T00:00:00Z', '/old')
            """
        )
        conn.commit()

    run_columns = [
        "id",
        "contract_id",
        "status",
        "started_at",
        "finished_at",
        "artifact_dir",
    ]

    class Cursor:
        def __init__(self) -> None:
            self.rows: list[tuple[object, ...]] = []

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, sql: str, _params=None) -> None:
            if "information_schema.tables" in sql:
                self.rows = [("runs",)]
            elif "information_schema.columns" in sql:
                self.rows = [("runs", column) for column in run_columns]
            elif 'FROM "runs"' in sql:
                self.rows = [
                    (
                        "pg_run",
                        "fresh_contract",
                        "passed",
                        datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc),
                        None,
                        "/fresh",
                    )
                ]
            else:
                raise AssertionError(f"unexpected query: {sql}")

        def fetchall(self):
            rows = self.rows
            self.rows = []
            return rows

        def fetchmany(self, _size: int):
            rows = self.rows
            self.rows = []
            return rows

    class Connection:
        def cursor(self):
            return Cursor()

        def close(self) -> None:
            pass

    result = hydrate_sqlite_from_postgres(
        sqlite_path=runtime_db,
        database_url="postgresql://user:secret@example.test/db",
        connection_factory=lambda _: Connection(),
        tables=("runs",),
    )

    assert result["status"] == "pass"
    assert result["tables"] == {"runs": 1}
    assert "secret" not in str(result)
    with sqlite3.connect(runtime_db) as conn:
        rows = conn.execute(
            "SELECT id, contract_id, started_at, artifact_dir FROM runs"
        ).fetchall()
    assert rows == [
        (
            "pg_run",
            "fresh_contract",
            "2026-07-29T12:00:00+00:00",
            "/fresh",
        )
    ]


def test_hydrate_sqlite_from_postgres_preserves_existing_state_on_failure(
    tmp_path: Path,
) -> None:
    runtime_db = init_sqlite(tmp_path / "runtime.sqlite")
    with sqlite3.connect(runtime_db) as conn:
        conn.execute(
            """
            INSERT INTO runs (id, contract_id, status, started_at, artifact_dir)
            VALUES ('preserved_run', 'old_contract', 'passed', '2026-01-01T00:00:00Z', '/old')
            """
        )
        conn.commit()

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, sql: str, _params=None) -> None:
            if "information_schema.tables" in sql:
                self.rows = [("runs",)]
                return
            if "information_schema.columns" in sql:
                self.rows = [
                    ("runs", column)
                    for column in (
                        "id",
                        "contract_id",
                        "status",
                        "started_at",
                        "finished_at",
                        "artifact_dir",
                    )
                ]
                return
            raise RuntimeError("read failed with secret-password")

        def fetchall(self):
            return self.rows

        def fetchmany(self, _size: int):
            return []

    class Connection:
        def cursor(self):
            return Cursor()

        def close(self) -> None:
            pass

    result = hydrate_sqlite_from_postgres(
        sqlite_path=runtime_db,
        database_url="postgresql://user:secret-password@example.test/db",
        connection_factory=lambda _: Connection(),
        tables=("runs",),
    )

    assert result["status"] == "failed_hydration"
    assert "secret-password" not in str(result)
    with sqlite3.connect(runtime_db) as conn:
        row = conn.execute("SELECT id FROM runs").fetchone()
    assert row == ("preserved_run",)


def test_ensure_sqlite_cache_skips_full_hydration_when_run_signatures_match(
    tmp_path: Path,
    monkeypatch,
) -> None:
    runtime_db = init_sqlite(tmp_path / "runtime.sqlite")
    with sqlite3.connect(runtime_db) as conn:
        conn.execute(
            """
            INSERT INTO runs
              (id, contract_id, status, started_at, finished_at, artifact_dir)
            VALUES
              ('run_current', 'contract', 'passed',
               '2026-07-29T12:00:00+00:00',
               '2026-07-29T12:05:00+00:00', '/run')
            """
        )
        conn.commit()

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, sql: str, _params=None) -> None:
            assert 'FROM "runs"' in sql

        def fetchone(self):
            return (
                1,
                "2026-07-29T12:00:00+00:00",
                "2026-07-29T12:05:00+00:00",
            )

    class Connection:
        def cursor(self):
            return Cursor()

        def close(self) -> None:
            pass

    monkeypatch.setattr(
        "getinfo.runtime.db.hydrate_sqlite_from_postgres",
        lambda **kwargs: (_ for _ in ()).throw(
            AssertionError("current cache must not be fully hydrated")
        ),
    )

    result = ensure_sqlite_cache_from_postgres(
        sqlite_path=runtime_db,
        database_url="postgresql://example.test/db",
        connection_factory=lambda _: Connection(),
    )

    assert result["status"] == "pass"
    assert result["mode"] == "cache_current"
    assert result["hydrated"] is False


def test_ensure_sqlite_cache_hydrates_when_run_signatures_differ(
    tmp_path: Path,
    monkeypatch,
) -> None:
    runtime_db = init_sqlite(tmp_path / "runtime.sqlite")
    calls: list[dict[str, object]] = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, sql: str, _params=None) -> None:
            assert 'FROM "runs"' in sql

        def fetchone(self):
            return (1, "2026-07-29T12:00:00Z", "2026-07-29T12:05:00Z")

    class Connection:
        def cursor(self):
            return Cursor()

        def close(self) -> None:
            pass

    def fake_hydrate(**kwargs):
        calls.append(kwargs)
        return {
            "status": "pass",
            "sqlite_path": str(runtime_db),
            "table_count": 82,
            "row_count": 479_784,
        }

    monkeypatch.setattr(
        "getinfo.runtime.db.hydrate_sqlite_from_postgres",
        fake_hydrate,
    )

    result = ensure_sqlite_cache_from_postgres(
        sqlite_path=runtime_db,
        database_url="postgresql://example.test/db",
        connection_factory=lambda _: Connection(),
    )

    assert result["status"] == "pass"
    assert result["mode"] == "cache_rehydrated"
    assert result["hydrated"] is True
    assert len(calls) == 1
