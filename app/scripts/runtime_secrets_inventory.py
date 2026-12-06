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
from getinfo.runtime.secrets_inventory import run_secrets_inventory


def main() -> int:
    parser = argparse.ArgumentParser(description="Write a redacted GetInformation secrets inventory.")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--env-file", default=None)
    parser.add_argument("--require-ai", action="store_true")
    parser.add_argument("--require-search", action="store_true")
    parser.add_argument("--require-notifications", action="store_true")
    parser.add_argument("--require-database", action="store_true")
    parser.add_argument("--require-archive", action="store_true")
    parser.add_argument("--require-gemini", action="store_true")
    parser.add_argument("--require-vertex", action="store_true")
    parser.add_argument("--timestamp", default=None, help="Optional stable timestamp for artifact naming.")
    args = parser.parse_args()
    result = run_secrets_inventory(
        profile_name=args.profile,
        repo_root=args.repo_root,
        env_file=args.env_file,
        require_ai=args.require_ai,
        require_search=args.require_search,
        require_notifications=args.require_notifications,
        require_database=args.require_database,
        require_archive=args.require_archive,
        require_gemini=args.require_gemini,
        require_vertex=args.require_vertex,
        timestamp=args.timestamp,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
