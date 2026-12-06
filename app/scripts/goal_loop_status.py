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
from getinfo.runtime.goal_loop import run_goal_loop_status


def main() -> int:
    parser = argparse.ArgumentParser(description="Write GetInformation private research OS goal-loop progress artifacts.")
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--config", default="config/goal-loop.yaml")
    parser.add_argument("--timestamp", default=None, help="Optional stable timestamp for artifact naming.")
    args = parser.parse_args()
    result = run_goal_loop_status(
        repo_root=args.repo_root,
        config_path=args.config,
        timestamp=args.timestamp,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
