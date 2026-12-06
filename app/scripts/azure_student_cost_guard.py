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

from getinfo.runtime.azure_cost_guard import run_azure_student_cost_guard
from getinfo.runtime.bootstrap import default_repo_root


def main() -> int:
    parser = argparse.ArgumentParser(description="Estimate Azure Student monthly runtime cost and enforce a cap.")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--region", default="eastus2")
    parser.add_argument("--vm-sku", default="Standard_B2ats_v2")
    parser.add_argument("--include-managed-postgres", action="store_true")
    parser.add_argument("--no-public-ip", action="store_true", help="Do not include a Standard static public IPv4 line item.")
    parser.add_argument("--disk-gib", type=int, default=64)
    parser.add_argument("--blob-gib", type=int, default=20)
    parser.add_argument("--monthly-cap-usd", type=float, default=10.0)
    parser.add_argument("--timestamp", default=None, help="Optional stable timestamp for artifact naming.")
    args = parser.parse_args()
    result = run_azure_student_cost_guard(
        profile_name=args.profile,
        repo_root=args.repo_root,
        region=args.region,
        vm_sku=args.vm_sku,
        include_managed_postgres=args.include_managed_postgres,
        include_public_ip=not args.no_public_ip,
        disk_gib=args.disk_gib,
        blob_gib=args.blob_gib,
        monthly_cap_usd=args.monthly_cap_usd,
        timestamp=args.timestamp,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
