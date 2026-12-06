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

from getinfo.runtime.bundle import export_runtime_bundle
from getinfo.runtime.bootstrap import default_repo_root


def main() -> int:
    parser = argparse.ArgumentParser(description="Export a portable GetInformation runtime bundle.")
    parser.add_argument("--output", required=True, help="Output .tar.gz path")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--include-cache", action="store_true")
    parser.add_argument("--no-postgres-dump", action="store_true")
    args = parser.parse_args()
    result = export_runtime_bundle(
        output_path=args.output,
        profile_name=args.profile,
        repo_root=args.repo_root,
        include_cache=args.include_cache,
        include_postgres_dump=not args.no_postgres_dump,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
