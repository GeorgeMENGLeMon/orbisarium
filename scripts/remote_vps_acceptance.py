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
from getinfo.runtime.remote_vps_acceptance import run_remote_vps_acceptance


def main() -> int:
    parser = argparse.ArgumentParser(description="Run VPS acceptance over SSH, fetch artifacts, and import local proof.")
    parser.add_argument("--host", required=True, help="SSH target, e.g. azureuser@<vm-ip>")
    parser.add_argument("--ssh-key", default=None, help="Optional SSH private key path")
    parser.add_argument("--remote-repo", default="/opt/getinformation/repo")
    parser.add_argument("--remote-home", default="/opt/getinformation")
    parser.add_argument("--remote-profile", default="vps_public")
    parser.add_argument("--webui-url", default="http://127.0.0.1:8765")
    parser.add_argument("--local-profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--no-cost-guard", action="store_true")
    parser.add_argument("--azure-region", default="eastus2")
    parser.add_argument("--azure-vm-sku", default="Standard_B2ats_v2")
    parser.add_argument("--azure-include-managed-postgres", action="store_true")
    parser.add_argument("--azure-no-public-ip", action="store_true")
    parser.add_argument("--azure-disk-gib", type=int, default=64)
    parser.add_argument("--azure-blob-gib", type=int, default=20)
    parser.add_argument("--azure-monthly-cap-usd", type=float, default=10.0)
    parser.add_argument("--no-require-ai-secrets", action="store_true")
    parser.add_argument("--no-require-search-secrets", action="store_true")
    parser.add_argument("--skip-preflight", action="store_true", help="Skip the remote repo/script/artifact-dir preflight.")
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Validate local host/key inputs and write a non-production receipt without SSH/scp.",
    )
    args = parser.parse_args()
    result = run_remote_vps_acceptance(
        host=args.host,
        ssh_key=args.ssh_key,
        remote_repo=args.remote_repo,
        remote_home=args.remote_home,
        remote_profile=args.remote_profile,
        webui_url=args.webui_url,
        local_profile=args.local_profile,
        repo_root=args.repo_root,
        include_cost_guard=not args.no_cost_guard,
        azure_region=args.azure_region,
        azure_vm_sku=args.azure_vm_sku,
        azure_include_managed_postgres=args.azure_include_managed_postgres,
        azure_include_public_ip=not args.azure_no_public_ip,
        azure_disk_gib=args.azure_disk_gib,
        azure_blob_gib=args.azure_blob_gib,
        azure_monthly_cap_usd=args.azure_monthly_cap_usd,
        require_ai_secrets=not args.no_require_ai_secrets,
        require_search_secrets=not args.no_require_search_secrets,
        run_preflight=not args.skip_preflight,
        validate_only=args.validate_only,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] in {"pass", "validation_pass"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
