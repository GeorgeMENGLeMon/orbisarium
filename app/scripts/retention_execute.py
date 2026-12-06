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

from getinfo.runtime.remote_retention import execute_remote_retention
from getinfo.runtime.retention import (
    execute_retention_plan,
    load_approved_retention_actions,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Execute only explicitly approved retention actions.")
    parser.add_argument("--plan", required=True)
    parser.add_argument("--approval-receipt", required=True)
    parser.add_argument("--remote", default=None)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--receipt-output", default=None)
    args = parser.parse_args()
    plan, items = load_approved_retention_actions(
        Path(args.plan),
        Path(args.approval_receipt),
    )
    if not args.execute:
        result = {
            "status": "pass",
            "mode": "approval_validated_dry_run",
            "planSha256": plan.plan_sha256,
            "approvedActionIds": [item.id for item in items],
            "approvedActionCount": len(items),
            "approvedReclaimableBytes": sum(item.size_bytes for item in items),
        }
    elif args.remote:
        result = execute_remote_retention(args.remote, Path(plan.runtime_root), items)
        result["planSha256"] = plan.plan_sha256
    else:
        result = execute_retention_plan(
            Path(args.plan),
            Path(args.approval_receipt),
        )
    if args.receipt_output:
        output = Path(args.receipt_output).expanduser().resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        temporary = output.with_name(f".{output.name}.tmp")
        temporary.write_text(
            json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        temporary.replace(output)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
