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
from getinfo.runtime.report_notifier import notify_latest_report


def main() -> int:
    parser = argparse.ArgumentParser(description="Notify a configured channel about the latest GetInformation report.")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--webhook-url", default=None, help="Optional Feishu webhook URL. Defaults to FEISHU_WEBHOOK_URL.")
    parser.add_argument("--webui-url", default=None, help="Optional externally reachable WebUI URL or tunnel URL.")
    parser.add_argument("--allow-no-report", action="store_true", help="Return success even when no report exists yet.")
    parser.add_argument("--force-notify", action="store_true", help="Bypass duplicate-delivery state and send again.")
    args = parser.parse_args()
    result = notify_latest_report(
        profile_name=args.profile,
        repo_root=args.repo_root,
        webhook_url=args.webhook_url,
        webui_url=args.webui_url,
        force_notify=args.force_notify,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    if result["status"] == "ready" or args.allow_no_report:
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
