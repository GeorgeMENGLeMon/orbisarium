from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

from getinfo.runtime.db import init_runtime_database, mirror_sqlite_to_postgres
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
        result: list[tuple[object, ...]] = []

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
    assert "ON CONFLICT" in calls[0][0]
    assert "secret" not in str(result)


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
    assert inserted_tables == ["z_parent", "a_child"]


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
    captured_sql: list[str] = []

    class Cursor:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, sql: str) -> None:
            self.result = (
                [("postgres_chunk_id", "doc_nul", 0)]
                if 'FROM "document_chunks"' in sql
                else []
            )

        def fetchall(self) -> list[tuple[object, ...]]:
            return self.result

        def executemany(self, sql: str, values: list[tuple[object, ...]]) -> None:
            captured_sql.append(sql)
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
    assert 'ON CONFLICT ("document_id", "chunk_index")' in captured_sql[0]
    assert '"id" = EXCLUDED."id"' not in captured_sql[0]
    assert all("\x00" not in value for row in captured_values for value in row if isinstance(value, str))
    assert any("alpha\ufffdbeta\ufffdgamma" == value for row in captured_values for value in row)


def test_mirror_sqlite_to_postgres_remaps_generated_parent_ids_to_stable_natural_identity(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "identity-remap.sqlite"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE research_dossiers "
            "(id TEXT PRIMARY KEY, slug TEXT NOT NULL UNIQUE, title TEXT NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE dossier_events "
            "(id TEXT PRIMARY KEY, dossier_id TEXT NOT NULL REFERENCES research_dossiers(id), "
            "sequence_no INTEGER NOT NULL)"
        )
        conn.execute(
            "INSERT INTO research_dossiers VALUES "
            "('sqlite_new_id', 'stable-dossier', 'Current title')"
        )
        conn.execute(
            "INSERT INTO dossier_events VALUES ('event_1', 'sqlite_new_id', 1)"
        )
        conn.commit()

    captured: dict[str, tuple[str, list[tuple[object, ...]]]] = {}

    class Cursor:
        result: list[tuple[object, ...]] = []

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, sql: str) -> None:
            if 'FROM "research_dossiers"' in sql:
                self.result = [("postgres_stable_id", "stable-dossier")]
            elif 'FROM "dossier_events"' in sql:
                self.result = [("postgres_event_id", "postgres_stable_id", 1)]
            else:
                self.result = []

        def fetchall(self) -> list[tuple[object, ...]]:
            return self.result

        def executemany(self, sql: str, values: list[tuple[object, ...]]) -> None:
            table = "research_dossiers" if '"research_dossiers"' in sql else "dossier_events"
            captured[table] = (sql, values)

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
    assert result["identity_remap_count"] == 2
    assert result["identity_remap_tables"] == {
        "research_dossiers": 1,
        "dossier_events": 1,
    }
    assert 'ON CONFLICT ("slug")' in captured["research_dossiers"][0]
    assert 'ON CONFLICT ("dossier_id", "sequence_no")' in captured["dossier_events"][0]
    assert captured["dossier_events"][1][0][1] == "postgres_stable_id"


def test_mirror_routes_post_remap_natural_key_collisions_through_natural_upsert(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "post-remap-collision.sqlite"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE research_dossiers "
            "(id TEXT PRIMARY KEY, slug TEXT NOT NULL UNIQUE, title TEXT NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE dossier_snapshots "
            "(id TEXT PRIMARY KEY, dossier_id TEXT NOT NULL REFERENCES research_dossiers(id), "
            "dossier_version INTEGER NOT NULL, snapshot_json TEXT NOT NULL, "
            "UNIQUE(dossier_id, dossier_version))"
        )
        conn.execute(
            "INSERT INTO research_dossiers VALUES "
            "('sqlite_generated_id', 'stable-dossier', 'Current'), "
            "('postgres_stable_id', 'legacy-local-copy', 'Legacy')"
        )
        conn.execute(
            "INSERT INTO dossier_snapshots VALUES "
            "('snapshot_generated', 'sqlite_generated_id', 2, '{}'), "
            "('snapshot_stable', 'postgres_stable_id', 2, '{}')"
        )
        conn.commit()

    captured: dict[str, list[tuple[str, list[tuple[object, ...]]]]] = {}

    class Cursor:
        result: list[tuple[object, ...]] = []

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, sql: str) -> None:
            if 'FROM "research_dossiers"' in sql:
                self.result = [("postgres_stable_id", "stable-dossier")]
            elif 'FROM "dossier_snapshots"' in sql:
                self.result = []
            else:
                self.result = []

        def fetchall(self) -> list[tuple[object, ...]]:
            return self.result

        def executemany(self, sql: str, values: list[tuple[object, ...]]) -> None:
            table = (
                "research_dossiers"
                if '"research_dossiers"' in sql
                else "dossier_snapshots"
            )
            captured.setdefault(table, []).append((sql, values))
            if table == "dossier_snapshots" and 'ON CONFLICT ("id")' in sql:
                normalized_keys = [(row[1], row[2]) for row in values]
                if len(normalized_keys) != len(set(normalized_keys)):
                    raise RuntimeError("duplicate normalized natural key")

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
    snapshot_calls = captured["dossier_snapshots"]
    assert len(snapshot_calls) == 1
    assert 'ON CONFLICT ("dossier_id", "dossier_version")' in snapshot_calls[0][0]
    assert len(snapshot_calls[0][1]) == 2
    assert {row[1] for row in snapshot_calls[0][1]} == {"postgres_stable_id"}
