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

from getinfo.runtime.atlas_handoff import generate_atlas_handoff
from getinfo.runtime.bootstrap import default_repo_root


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Atlas handoff JSON/Markdown for Azure Student deployment.")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--vm-sku", default="Standard_B2ats_v2")
    parser.add_argument("--monthly-cap-usd", type=float, default=10.0)
    parser.add_argument("--include-managed-postgres", action="store_true")
    parser.add_argument("--no-public-ip", action="store_true")
    parser.add_argument(
        "--runtime-bundle",
        default="backups/runtime-bundles/getinformation-runtime-<timestamp>.tar.gz",
        help="Local runtime bundle path to embed in the remote_vps_deploy handoff command.",
    )
    parser.add_argument(
        "--repo-url",
        default="<YOUR_REPO_URL>",
        help="Git repository URL to embed in the remote_vps_deploy handoff command.",
    )
    parser.add_argument(
        "--ssh-host",
        default="azureuser@<vm-public-ip>",
        help="SSH target to embed in the remote_vps_deploy handoff command.",
    )
    parser.add_argument(
        "--ssh-key",
        default="~/.ssh/getinfo_azure_ed25519",
        help="SSH private key path to embed in the remote_vps_deploy handoff command.",
    )
    parser.add_argument("--timestamp", default=None, help="Optional stable timestamp for artifact naming.")
    args = parser.parse_args()
    result = generate_atlas_handoff(
        profile_name=args.profile,
        repo_root=args.repo_root,
        vm_sku=args.vm_sku,
        monthly_cap_usd=args.monthly_cap_usd,
        include_managed_postgres=args.include_managed_postgres,
        include_public_ip=not args.no_public_ip,
        runtime_bundle=args.runtime_bundle,
        repo_url=args.repo_url,
        ssh_host=args.ssh_host,
        ssh_key=args.ssh_key,
        timestamp=args.timestamp,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
