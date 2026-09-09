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

from getinfo.runtime.postgres_primary_acceptance import run_postgres_primary_acceptance


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify Postgres is a populated GetInformation primary runtime store.")
    parser.add_argument("--profile", default="vps_public")
    parser.add_argument("--repo-root", default=str(ROOT))
    parser.add_argument("--min-core-rows", type=int, default=1)
    parser.add_argument("--no-compare-sqlite", action="store_true")
    parser.add_argument("--no-pg-dump", action="store_true")
    parser.add_argument("--timestamp", default=None)
    args = parser.parse_args()
    result = run_postgres_primary_acceptance(
        profile_name=args.profile,
        repo_root=Path(args.repo_root),
        min_core_rows=args.min_core_rows,
        compare_sqlite=not args.no_compare_sqlite,
        require_pg_dump=not args.no_pg_dump,
        timestamp=args.timestamp,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
