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
from getinfo.runtime.vps_acceptance import run_vps_acceptance


def main() -> int:
    parser = argparse.ArgumentParser(description="Run VPS production acceptance for GetInformation.")
    parser.add_argument("--profile", default="vps_public")
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--require-rclone", action="store_true")
    parser.add_argument("--require-postgres-client", action="store_true")
    parser.add_argument("--include-secrets-inventory", action="store_true")
    parser.add_argument("--require-ai-secrets", action="store_true")
    parser.add_argument("--require-search-secrets", action="store_true")
    parser.add_argument("--require-notification-secrets", action="store_true")
    parser.add_argument("--require-database-secrets", action="store_true")
    parser.add_argument("--require-archive-secrets", action="store_true")
    parser.add_argument("--require-gemini-secrets", action="store_true")
    parser.add_argument("--require-vertex-secrets", action="store_true")
    parser.add_argument("--include-cost-guard", action="store_true")
    parser.add_argument("--azure-region", default="eastus2")
    parser.add_argument("--azure-vm-sku", default="Standard_B2ats_v2")
    parser.add_argument("--azure-include-managed-postgres", action="store_true")
    parser.add_argument("--azure-no-public-ip", action="store_true")
    parser.add_argument("--azure-disk-gib", type=int, default=64)
    parser.add_argument("--azure-blob-gib", type=int, default=20)
    parser.add_argument("--azure-monthly-cap-usd", type=float, default=10.0)
    parser.add_argument("--webui-url", default=None)
    parser.add_argument("--require-webui", action="store_true")
    parser.add_argument("--timestamp", default=None)
    args = parser.parse_args()
    result = run_vps_acceptance(
        profile_name=args.profile,
        repo_root=args.repo_root,
        require_rclone=args.require_rclone,
        require_postgres_client=args.require_postgres_client,
        include_secrets_inventory=args.include_secrets_inventory,
        require_ai_secrets=args.require_ai_secrets,
        require_search_secrets=args.require_search_secrets,
        require_notification_secrets=args.require_notification_secrets,
        require_database_secrets=args.require_database_secrets,
        require_archive_secrets=args.require_archive_secrets,
        require_gemini_secrets=args.require_gemini_secrets,
        require_vertex_secrets=args.require_vertex_secrets,
        include_cost_guard=args.include_cost_guard,
        azure_region=args.azure_region,
        azure_vm_sku=args.azure_vm_sku,
        azure_include_managed_postgres=args.azure_include_managed_postgres,
        azure_include_public_ip=not args.azure_no_public_ip,
        azure_disk_gib=args.azure_disk_gib,
        azure_blob_gib=args.azure_blob_gib,
        azure_monthly_cap_usd=args.azure_monthly_cap_usd,
        webui_url=args.webui_url,
        require_webui=args.require_webui,
        timestamp=args.timestamp,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
