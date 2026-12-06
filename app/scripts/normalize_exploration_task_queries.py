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

from getinfo.runtime.exploration_task_hygiene import normalize_exploration_task_queries
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.state import runtime_state_db_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Normalize noisy generated exploration task queries.")
    parser.add_argument("--repo-root", default=str(ROOT))
    parser.add_argument("--profile", default=None)
    parser.add_argument("--db", default=None)
    parser.add_argument("--limit", type=int, default=1000)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()

    profile = resolve_runtime_profile(profile_name=args.profile, repo_root=args.repo_root)
    db_path = Path(args.db).expanduser().resolve() if args.db else runtime_state_db_path(profile)
    if db_path is None:
        raise SystemExit("No runtime state DB is configured for this profile.")
    result = normalize_exploration_task_queries(db_path, execute=args.execute, limit=args.limit)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
