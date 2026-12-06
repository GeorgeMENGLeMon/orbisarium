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
from getinfo.runtime.remote_vps_bootstrap import run_remote_vps_bootstrap


def main() -> int:
    parser = argparse.ArgumentParser(description="Bootstrap a VPS runtime over SSH with a portable GetInformation bundle.")
    parser.add_argument("--host", required=True, help="SSH target, e.g. azureuser@<vm-ip>")
    parser.add_argument("--bundle", required=True, help="Local getinformation-runtime-*.tar.gz bundle to upload")
    parser.add_argument("--repo-url", required=True, help="Git URL for the GetInformation repo on the VPS")
    parser.add_argument("--ssh-key", default=None, help="Optional SSH private key path")
    parser.add_argument("--remote-repo", default="/opt/getinformation/repo")
    parser.add_argument("--remote-home", default="/opt/getinformation")
    parser.add_argument("--remote-profile", default="vps_public")
    parser.add_argument("--local-profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    args = parser.parse_args()
    result = run_remote_vps_bootstrap(
        host=args.host,
        bundle_path=args.bundle,
        repo_url=args.repo_url,
        ssh_key=args.ssh_key,
        remote_repo=args.remote_repo,
        remote_home=args.remote_home,
        remote_profile=args.remote_profile,
        local_profile=args.local_profile,
        repo_root=args.repo_root,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
