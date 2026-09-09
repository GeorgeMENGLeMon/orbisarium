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

from getinfo.runtime.db import init_runtime_database


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialize GetInformation's configured runtime database.")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(ROOT))
    parser.add_argument("--schema-path", default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--allow-missing-url", action="store_true")
    args = parser.parse_args()

    result = init_runtime_database(
        profile_name=args.profile,
        repo_root=Path(args.repo_root),
        schema_path=args.schema_path,
        dry_run=args.dry_run,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["status"] in {"passed", "dry_run"}:
        return 0
    if result["status"] == "skipped_missing_database_url" and args.allow_missing_url:
        return 0
    return 2 if result["status"].startswith("skipped") or result["status"].startswith("failed_missing") else 1


if __name__ == "__main__":
    raise SystemExit(main())
