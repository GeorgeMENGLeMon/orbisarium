from __future__ import annotations

import hashlib
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Sequence


MIGRATIONS_DIR = Path(__file__).with_name("migrations")
MIGRATION_NAME = re.compile(r"^(?P<version>\d{4})_(?P<name>[a-z0-9_]+)\.sql$")
MIGRATION_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
  version INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  checksum TEXT NOT NULL,
  applied_at TEXT NOT NULL
)
"""


class MigrationError(RuntimeError):
    pass


class MigrationChecksumMismatch(MigrationError):
    pass


class MigrationTargetError(MigrationError):
    pass


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    path: Path
    sql: str
    checksum: str


@dataclass(frozen=True)
class MigrationResult:
    backend: str
    previous_version: int
    current_version: int
    target_version: int
    applied_versions: tuple[int, ...]
    checksums: tuple[str, ...]


def _utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _is_sqlite(connection: Any) -> bool:
    return isinstance(connection, sqlite3.Connection)


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def discover_migrations(migrations_dir: str | Path | None = None) -> tuple[Migration, ...]:
    root = Path(migrations_dir or MIGRATIONS_DIR)
    migrations: list[Migration] = []
    for path in sorted(root.glob("[0-9][0-9][0-9][0-9]_*.sql")):
        match = MIGRATION_NAME.fullmatch(path.name)
        if not match:
            continue
        sql = path.read_text(encoding="utf-8")
        migrations.append(
            Migration(
                version=int(match.group("version")),
                name=match.group("name"),
                path=path,
                sql=sql,
                checksum=hashlib.sha256(sql.encode("utf-8")).hexdigest(),
            )
        )
    versions = [migration.version for migration in migrations]
    if not migrations:
        raise MigrationError(f"No migrations found under {root}")
    if len(set(versions)) != len(versions):
        raise MigrationError("Duplicate migration version")
    expected = list(range(1, max(versions) + 1))
    if versions != expected:
        raise MigrationError(
            f"Migration versions must be contiguous from 1; found {versions}"
        )
    return tuple(migrations)


def _sqlite_applied(connection: sqlite3.Connection) -> dict[int, tuple[str, str]]:
    rows = connection.execute(
        "SELECT version, name, checksum FROM schema_migrations ORDER BY version"
    ).fetchall()
    return {int(row[0]): (str(row[1]), str(row[2])) for row in rows}


def _postgres_applied(cursor: Any) -> dict[int, tuple[str, str]]:
    cursor.execute(
        "SELECT version, name, checksum FROM schema_migrations ORDER BY version"
    )
    return {
        int(row[0]): (str(row[1]), str(row[2]))
        for row in cursor.fetchall()
    }


def _validate_applied(
    applied: dict[int, tuple[str, str]],
    migrations: Sequence[Migration],
) -> None:
    known = {migration.version: migration for migration in migrations}
    for version, (stored_name, stored_checksum) in applied.items():
        migration = known.get(version)
        if migration is None:
            raise MigrationTargetError(
                f"Database has unknown migration version {version}"
            )
        if stored_name != migration.name or stored_checksum != migration.checksum:
            raise MigrationChecksumMismatch(
                f"Migration checksum mismatch for version {version}"
            )


def _resolve_target(
    *,
    current_version: int,
    latest_version: int,
    target_version: int | None,
) -> int:
    target = latest_version if target_version is None else int(target_version)
    if target < current_version:
        raise MigrationTargetError(
            f"Migration downgrade from {current_version} to {target} is not supported"
        )
    if target < 0 or target > latest_version:
        raise MigrationTargetError(
            f"Target migration {target} is outside available range 0..{latest_version}"
        )
    return target


def _apply_sqlite(
    connection: sqlite3.Connection,
    migrations: Sequence[Migration],
    target_version: int | None,
) -> MigrationResult:
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute(MIGRATION_TABLE_SQL)
    connection.commit()
    applied = _sqlite_applied(connection)
    _validate_applied(applied, migrations)
    previous = max(applied, default=0)
    target = _resolve_target(
        current_version=previous,
        latest_version=migrations[-1].version,
        target_version=target_version,
    )
    pending = [
        migration
        for migration in migrations
        if previous < migration.version <= target
    ]
    if pending:
        statements = ["BEGIN IMMEDIATE;"]
        for migration in pending:
            statements.append(migration.sql.rstrip())
            statements.append(
                "INSERT INTO schema_migrations (version, name, checksum, applied_at) "
                f"VALUES ({migration.version}, {_sql_literal(migration.name)}, "
                f"{_sql_literal(migration.checksum)}, {_sql_literal(_utc_now())});"
            )
        statements.append("COMMIT;")
        try:
            connection.executescript("\n".join(statements))
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
    current = max(_sqlite_applied(connection), default=0)
    return MigrationResult(
        backend="sqlite",
        previous_version=previous,
        current_version=current,
        target_version=target,
        applied_versions=tuple(migration.version for migration in pending),
        checksums=tuple(migration.checksum for migration in pending),
    )


def _apply_postgres(
    connection: Any,
    migrations: Sequence[Migration],
    target_version: int | None,
) -> MigrationResult:
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtext('getinformation-schema-migrations')::bigint)"
            )
            cursor.execute(MIGRATION_TABLE_SQL)
            applied = _postgres_applied(cursor)
            _validate_applied(applied, migrations)
            previous = max(applied, default=0)
            target = _resolve_target(
                current_version=previous,
                latest_version=migrations[-1].version,
                target_version=target_version,
            )
            pending = [
                migration
                for migration in migrations
                if previous < migration.version <= target
            ]
            for migration in pending:
                cursor.execute(migration.sql)
                cursor.execute(
                    """
                    INSERT INTO schema_migrations (version, name, checksum, applied_at)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (
                        migration.version,
                        migration.name,
                        migration.checksum,
                        _utc_now(),
                    ),
                )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return MigrationResult(
        backend="postgres",
        previous_version=previous,
        current_version=target,
        target_version=target,
        applied_versions=tuple(migration.version for migration in pending),
        checksums=tuple(migration.checksum for migration in pending),
    )


def apply_migrations(
    connection: Any,
    target_version: int | None = None,
    *,
    migrations_dir: str | Path | None = None,
) -> MigrationResult:
    """Apply immutable migrations to a SQLite or PostgreSQL connection."""

    migrations = discover_migrations(migrations_dir)
    if _is_sqlite(connection):
        return _apply_sqlite(connection, migrations, target_version)
    return _apply_postgres(connection, migrations, target_version)
