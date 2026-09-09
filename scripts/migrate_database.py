#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from dataclasses import asdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from getinfo.runtime.env import read_runtime_env_files
from getinfo.storage.migration_runner import apply_migrations


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Apply immutable GetInformation database migrations."
    )
    parser.add_argument("--sqlite", type=Path, help="SQLite database path")
    parser.add_argument(
        "--database-url-env",
        default="GETINFO_DATABASE_URL",
        help="Environment variable containing the PostgreSQL URL",
    )
    parser.add_argument("--env-file", type=Path, help="Explicit protected env file")
    parser.add_argument("--target-version", type=int, default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.sqlite is not None:
        database = args.sqlite.expanduser().resolve()
        database.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(database) as connection:
            result = apply_migrations(
                connection,
                target_version=args.target_version,
            )
    else:
        base_env = dict(os.environ)
        if args.env_file is not None:
            base_env["GETINFO_ENV_FILE"] = str(args.env_file.expanduser().resolve())
        runtime_env = read_runtime_env_files(
            repo_root=ROOT,
            base_env=base_env,
        )["environment"]
        database_url = runtime_env.get(args.database_url_env)
        if not database_url:
            print(
                json.dumps(
                    {
                        "status": "blocked_missing_database_url",
                        "databaseUrlEnvironment": args.database_url_env,
                    },
                    sort_keys=True,
                )
            )
            return 2
        try:
            import psycopg  # type: ignore
        except ImportError:
            print(json.dumps({"status": "blocked_missing_psycopg"}, sort_keys=True))
            return 2
        with psycopg.connect(database_url) as connection:
            result = apply_migrations(
                connection,
                target_version=args.target_version,
            )
    print(json.dumps(asdict(result), ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
