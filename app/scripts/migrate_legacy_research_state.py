#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from getinfo.dossiers.migration import migrate_legacy_state  # noqa: E402
from getinfo.dossiers.postgres_repository import (  # noqa: E402
    PostgresDossierRepository,
)
from getinfo.dossiers.sqlite_repository import SQLiteDossierRepository  # noqa: E402
from getinfo.storage.migration_runner import apply_migrations  # noqa: E402
from getinfo.storage.sqlite_capsule import init_sqlite  # noqa: E402


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Migrate legacy GetInformation research state into Dossiers."
    )
    parser.add_argument("--source", type=Path, required=True)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--target", type=Path, help="SQLite dossier database")
    target.add_argument(
        "--target-database-url-env",
        help="Environment variable containing a PostgreSQL URL",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", default=True)
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--report", type=Path)
    return parser


def _source_connection(path: Path) -> sqlite3.Connection:
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"legacy source database does not exist: {resolved}")
    connection = sqlite3.connect(f"file:{resolved}?mode=ro", uri=True, timeout=30)
    connection.execute("PRAGMA query_only = ON")
    connection.execute("BEGIN")
    return connection


def _temporary_sqlite_target(
    stack: ExitStack,
    target: Path,
) -> sqlite3.Connection:
    temporary_directory = Path(stack.enter_context(tempfile.TemporaryDirectory()))
    preview = temporary_directory / "dossier-preview.sqlite"
    resolved = target.expanduser().resolve()
    if resolved.exists():
        source = sqlite3.connect(f"file:{resolved}?mode=ro", uri=True, timeout=30)
        try:
            preview_connection = sqlite3.connect(preview)
            source.backup(preview_connection)
            preview_connection.close()
        finally:
            source.close()
    database = init_sqlite(preview)
    return sqlite3.connect(database)


def _sqlite_target(
    stack: ExitStack,
    target: Path,
    *,
    dry_run: bool,
) -> sqlite3.Connection:
    if dry_run:
        connection = _temporary_sqlite_target(stack, target)
    else:
        database = init_sqlite(target.expanduser().resolve())
        connection = sqlite3.connect(database)
    stack.callback(connection.close)
    return connection


def _postgres_target(
    stack: ExitStack,
    env_name: str,
    *,
    dry_run: bool,
) -> Any:
    database_url = os.environ.get(env_name)
    if not database_url:
        raise RuntimeError(f"{env_name} is not configured")
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError("psycopg is required for a PostgreSQL target") from exc
    connection = psycopg.connect(database_url)
    stack.callback(connection.close)
    if not dry_run:
        apply_migrations(connection)
    return connection


def _default_report_path(*, dry_run: bool) -> Path:
    mode = "dry-run" if dry_run else "apply"
    return ROOT / "artifacts" / "migration" / f"legacy-dossier-{mode}.json"


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    dry_run = not args.apply
    source_path = args.source.expanduser().resolve()
    if args.target is not None:
        target_path = args.target.expanduser().resolve()
        if target_path == source_path:
            raise ValueError("source and target database paths must be different")

    with ExitStack() as stack:
        source = _source_connection(source_path)
        stack.callback(source.close)
        if args.target is not None:
            target_connection = _sqlite_target(
                stack,
                args.target,
                dry_run=dry_run,
            )
            repository = SQLiteDossierRepository(target_connection)
        else:
            target_connection = _postgres_target(
                stack,
                args.target_database_url_env,
                dry_run=dry_run,
            )
            repository = PostgresDossierRepository(target_connection)

        report = migrate_legacy_state(source, repository, dry_run=dry_run)

    report_path = (args.report or _default_report_path(dry_run=dry_run)).resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    summary = {
        "dry_run": report.dry_run,
        "planned_dossiers": report.planned_dossiers,
        "planned_imports": report.planned_imports,
        "planned_skipped": report.planned_skipped,
        "migrated_dossiers": report.migrated_dossiers,
        "existing_dossiers": report.existing_dossiers,
        "imported": report.imported,
        "deduplicated": report.deduplicated,
        "quarantined": report.quarantined,
        "skipped": report.skipped,
        "failed": report.failed,
        "report_path": str(report_path),
    }
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return 2 if report.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
