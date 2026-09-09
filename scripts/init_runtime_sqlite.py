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

from getinfo.storage.sqlite_capsule import init_sqlite


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialize the local SQLite runtime state DB with the full GetInformation schema.")
    parser.add_argument("--db", default="data/runtime.sqlite")
    args = parser.parse_args()

    path = init_sqlite(args.db)
    print(json.dumps({"status": "ok", "db": str(path.resolve())}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
