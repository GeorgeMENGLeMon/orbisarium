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
from getinfo.runtime.webui_remote_acceptance import run_webui_remote_acceptance


def main() -> int:
    parser = argparse.ArgumentParser(description="Run remote WebUI acceptance checks for GetInformation.")
    parser.add_argument("--profile", default="vps_public")
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--webui-url", required=True)
    parser.add_argument("--allow-loopback", action="store_true", help="Allow localhost URL for SSH tunnels or on-box VPS checks.")
    parser.add_argument("--timeout-seconds", type=float, default=5.0)
    parser.add_argument("--timestamp", default=None)
    args = parser.parse_args()
    result = run_webui_remote_acceptance(
        profile_name=args.profile,
        repo_root=args.repo_root,
        webui_url=args.webui_url,
        allow_loopback=args.allow_loopback,
        timeout_seconds=args.timeout_seconds,
        timestamp=args.timestamp,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
