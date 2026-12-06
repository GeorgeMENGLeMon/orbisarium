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
from getinfo.runtime.health_monitor import run_runtime_health_monitor


def main() -> int:
    parser = argparse.ArgumentParser(description="Run GetInformation runtime health monitor and optional failure notification.")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--include-health", action="store_true", default=True, help="Require recent runtime outputs, reports, state, and backups.")
    parser.add_argument("--deployment-only", action="store_true", help="Only check deployment readiness.")
    parser.add_argument("--no-autopilot", action="store_true", help="Skip schedule -> systemd autopilot readiness checks.")
    parser.add_argument("--check-systemd-runtime", action="store_true", help="Require timers to be enabled and active on the current host.")
    parser.add_argument("--check-host-runtime", action="store_true", help="Probe disk, PostgreSQL, failed units, WebUI, and backup freshness.")
    parser.add_argument("--no-repair-proposals", action="store_true", help="Do not create proposal-first repair artifacts when checks fail.")
    parser.add_argument("--webhook-url", default=None, help="Optional Feishu webhook URL. Defaults to FEISHU_WEBHOOK_URL.")
    parser.add_argument("--cooldown-seconds", type=int, default=6 * 60 * 60, help="Suppress repeated identical failure notifications within this window.")
    parser.add_argument("--force-notify", action="store_true", help="Bypass duplicate/cooldown state and send again.")
    parser.add_argument("--timestamp", default=None, help="Optional stable timestamp for artifact naming and tests.")
    args = parser.parse_args()
    result = run_runtime_health_monitor(
        profile_name=args.profile,
        repo_root=args.repo_root,
        include_health=False if args.deployment_only else args.include_health,
        include_autopilot=not args.no_autopilot,
        check_systemd_runtime=args.check_systemd_runtime,
        check_host_runtime=args.check_host_runtime,
        include_repair_proposals=not args.no_repair_proposals,
        webhook_url=args.webhook_url,
        timestamp=args.timestamp,
        cooldown_seconds=args.cooldown_seconds,
        force_notify=args.force_notify,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
