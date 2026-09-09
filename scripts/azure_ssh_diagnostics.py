#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from getinfo.runtime.azure_ssh_diagnostics import run_azure_ssh_diagnostics
from getinfo.runtime.bootstrap import default_repo_root


def main() -> int:
    parser = argparse.ArgumentParser(description="Diagnose Azure VM SSH reachability for GetInformation.")
    parser.add_argument("--resource-group", default=os.environ.get("GETINFO_AZURE_RESOURCE_GROUP", ""))
    parser.add_argument("--vm-name", default=os.environ.get("GETINFO_AZURE_VM_NAME", ""))
    parser.add_argument("--expected-public-ip", default=os.environ.get("GETINFO_VM_PUBLIC_IP", ""))
    parser.add_argument("--source-cidr", default=os.environ.get("GETINFO_SSH_SOURCE_CIDR", ""))
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--no-require-ssh-rule", action="store_true")
    parser.add_argument("--timestamp", default=None)
    args = parser.parse_args()
    if not args.resource_group or not args.vm_name:
        print(
            json.dumps(
                {
                    "status": "fail",
                    "error": "--resource-group and --vm-name are required, or set GETINFO_AZURE_RESOURCE_GROUP / GETINFO_AZURE_VM_NAME",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2
    result = run_azure_ssh_diagnostics(
        resource_group=args.resource_group,
        vm_name=args.vm_name,
        expected_public_ip=args.expected_public_ip or None,
        source_cidr=args.source_cidr or None,
        require_ssh_rule=not args.no_require_ssh_rule,
        profile_name=args.profile,
        repo_root=args.repo_root,
        timestamp=args.timestamp,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
