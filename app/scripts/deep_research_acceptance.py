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
from getinfo.runtime.deep_research_acceptance import run_deep_research_acceptance


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate the latest GetInformation deep-research run.")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--run-id", default=None, help="Validate a specific run artifact directory by run id.")
    parser.add_argument("--timestamp", default=None, help="Optional stable timestamp for artifact naming.")
    parser.add_argument("--min-rounds", type=int, default=2)
    parser.add_argument("--min-inserted-events", type=int, default=1)
    parser.add_argument("--min-completed-tasks", type=int, default=1)
    args = parser.parse_args()
    result = run_deep_research_acceptance(
        profile_name=args.profile,
        repo_root=args.repo_root,
        run_id=args.run_id,
        timestamp=args.timestamp,
        min_rounds=args.min_rounds,
        min_inserted_events=args.min_inserted_events,
        min_completed_tasks=args.min_completed_tasks,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
