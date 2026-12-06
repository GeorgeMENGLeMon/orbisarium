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
from getinfo.runtime.remote_vps_probe import run_remote_vps_probe


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe live SSH reachability for the GetInformation VPS.")
    parser.add_argument("--host", required=True, help="SSH target or alias, e.g. info or azureuser@<vm-ip>")
    parser.add_argument("--ssh-key", default=None, help="Optional SSH private key path")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--timeout-seconds", type=int, default=8)
    parser.add_argument("--remote-command", default="hostname && pwd && uname -s")
    args = parser.parse_args()
    result = run_remote_vps_probe(
        host=args.host,
        ssh_key=args.ssh_key,
        profile_name=args.profile,
        repo_root=args.repo_root,
        timeout_seconds=args.timeout_seconds,
        remote_command=args.remote_command,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
