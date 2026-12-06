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
from getinfo.runtime.goal_autopilot import run_goal_autopilot


def main() -> int:
    parser = argparse.ArgumentParser(description="Safely advance the next GetInformation goal-loop gate.")
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--config", default="config/goal-loop.yaml")
    parser.add_argument("--timestamp", default=None, help="Optional stable timestamp for artifact naming.")
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Execute only allowlisted local Python validation commands. Manual/auth/secret/system commands are never executed.",
    )
    parser.add_argument(
        "--strict-exit",
        action="store_true",
        help="Exit non-zero when an allowlisted remediation command fails. Default is artifact-first for timers.",
    )
    args = parser.parse_args()
    result = run_goal_autopilot(
        repo_root=args.repo_root,
        config_path=args.config,
        execute=args.execute,
        timestamp=args.timestamp,
        timeout=args.timeout,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    if args.strict_exit and result.get("status") in {"executed_fail"}:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
