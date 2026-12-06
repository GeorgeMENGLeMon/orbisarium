#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from getinfo.runtime.bootstrap import default_repo_root
from getinfo.runtime.readiness import run_runtime_readiness


def main() -> int:
    parser = argparse.ArgumentParser(description="Check machine-level readiness for GetInformation runtime deployment.")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--require-rclone", action="store_true", help="Fail when rclone is unavailable.")
    parser.add_argument("--require-postgres-client", action="store_true", help="Fail when pg_dump or psql is unavailable.")
    parser.add_argument("--require-database-url", action="store_true", help="Fail when GETINFO_DATABASE_URL is unavailable to the resolved runtime profile.")
    parser.add_argument("--timestamp", default=None, help="Optional stable timestamp for artifact naming.")
    args = parser.parse_args()
    result = run_runtime_readiness(
        profile_name=args.profile,
        repo_root=args.repo_root,
        require_rclone=args.require_rclone,
        require_postgres_client=args.require_postgres_client,
        require_database_url=args.require_database_url,
        timestamp=args.timestamp,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
