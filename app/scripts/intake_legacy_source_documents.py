#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import tempfile
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from getinfo.source_documents.legacy_intake import (  # noqa: E402
    intake_legacy_documents,
)
from getinfo.source_documents.repository import SourceDocumentRepository  # noqa: E402
from getinfo.storage.migration_runner import apply_migrations  # noqa: E402
from getinfo.storage.sqlite_capsule import init_sqlite  # noqa: E402


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Intake legacy source-document payloads into the v2 object store."
    )
    parser.add_argument("--source", type=Path, required=True)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--target", type=Path)
    target.add_argument("--target-database-url-env")
    parser.add_argument("--object-root", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", default=True)
    mode.add_argument("--apply", action="store_true")
    parser.add_argument("--path-rewrite", action="append", default=[])
    parser.add_argument("--report", type=Path)
    return parser


def _rewrites(values: list[str]) -> tuple[tuple[str, str], ...]:
    result: list[tuple[str, str]] = []
    for value in values:
        if "=" not in value:
            raise ValueError("--path-rewrite must use OLD_ROOT=NEW_ROOT")
        old_root, new_root = value.split("=", 1)
        if not old_root or not new_root:
            raise ValueError("path rewrite roots cannot be empty")
        result.append((old_root, new_root))
    return tuple(result)


def _readonly_source(path: Path) -> sqlite3.Connection:
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise FileNotFoundError(resolved)
    connection = sqlite3.connect(f"file:{resolved}?mode=ro", uri=True, timeout=30)
    connection.execute("PRAGMA query_only = ON")
    connection.execute("BEGIN")
    return connection


def _sqlite_target(
    stack: ExitStack,
    path: Path,
    *,
    dry_run: bool,
) -> sqlite3.Connection:
    resolved = path.expanduser().resolve()
    if dry_run:
        temporary = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        preview = temporary / "document-intake-preview.sqlite"
        if resolved.exists():
            source = sqlite3.connect(f"file:{resolved}?mode=ro", uri=True)
            try:
                destination = sqlite3.connect(preview)
                source.backup(destination)
                destination.close()
            finally:
                source.close()
        resolved = init_sqlite(preview)
    else:
        resolved = init_sqlite(resolved)
    connection = sqlite3.connect(resolved)
    stack.callback(connection.close)
    return connection


def _postgres_target(stack: ExitStack, env_name: str, *, dry_run: bool):
    database_url = os.environ.get(env_name)
    if not database_url:
        raise RuntimeError(f"{env_name} is not configured")
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError("psycopg is required for PostgreSQL intake") from exc
    connection = psycopg.connect(database_url)
    stack.callback(connection.close)
    if not dry_run:
        apply_migrations(connection)
    return connection


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    dry_run = not args.apply
    source_path = args.source.expanduser().resolve()
    if args.target is not None and args.target.expanduser().resolve() == source_path:
        raise ValueError("source and target databases must differ")
    with ExitStack() as stack:
        source = _readonly_source(source_path)
        stack.callback(source.close)
        if args.target is not None:
            target = _sqlite_target(stack, args.target, dry_run=dry_run)
            dialect = "sqlite"
        else:
            target = _postgres_target(
                stack,
                args.target_database_url_env,
                dry_run=dry_run,
            )
            dialect = "postgres"
        repository = SourceDocumentRepository(
            target,
            object_root=args.object_root,
            dialect=dialect,
        )
        report = intake_legacy_documents(
            source,
            repository,
            dry_run=dry_run,
            path_rewrites=_rewrites(args.path_rewrite),
        )

    report_path = (
        args.report
        or ROOT
        / "artifacts"
        / "migration"
        / f"legacy-document-intake-{'dry-run' if dry_run else 'apply'}.json"
    ).resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(asdict(report), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    summary = {
        key: getattr(report, key)
        for key in (
            "dry_run",
            "scanned_documents",
            "located_payloads",
            "resolved_payloads",
            "planned_imports",
            "imported_versions",
            "deduplicated_versions",
            "duplicate_source_payloads",
            "missing_payloads",
            "hash_conflicts",
            "failed",
        )
    }
    summary["report_path"] = str(report_path)
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return 2 if report.failed or report.hash_conflicts or report.missing_payloads else 0


if __name__ == "__main__":
    raise SystemExit(main())
