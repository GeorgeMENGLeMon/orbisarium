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

from getinfo.runtime.autopilot import run_autopilot_readiness
from getinfo.runtime.bootstrap import default_repo_root


def main() -> int:
    parser = argparse.ArgumentParser(description="Check GetInformation schedule -> systemd autopilot readiness.")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--schedules-path", default="config/schedules.yaml")
    parser.add_argument("--systemd-dir", default="systemd")
    parser.add_argument("--schedule-id", action="append", default=[], help="Only check the named schedule id. Repeatable.")
    parser.add_argument("--timestamp", default=None, help="Optional stable timestamp for artifact naming.")
    parser.add_argument(
        "--check-systemd-runtime",
        action="store_true",
        help="Also require timers to be enabled/active on the current host.",
    )
    args = parser.parse_args()
    result = run_autopilot_readiness(
        profile_name=args.profile,
        repo_root=args.repo_root,
        schedules_path=args.schedules_path,
        systemd_dir=args.systemd_dir,
        schedule_ids=args.schedule_id or None,
        timestamp=args.timestamp,
        check_systemd_runtime=args.check_systemd_runtime,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
