#!/usr/bin/env python3
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from getinfo.runtime.db import init_runtime_database


def main() -> int:
    result = init_runtime_database(repo_root=ROOT)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if result["status"] == "passed":
        return 0
    if result["status"] == "skipped_missing_database_url":
        print("GETINFO_DATABASE_URL is required", file=sys.stderr)
        return 2
    if result["status"] == "failed_missing_schema":
        print(f"missing schema: {result['schema_path']}", file=sys.stderr)
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
