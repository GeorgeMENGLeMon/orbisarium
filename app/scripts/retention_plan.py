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

from getinfo.runtime.recovery_manifest import build_recovery_manifest
from getinfo.runtime.remote_retention import collect_remote_recovery_manifest
from getinfo.runtime.retention import RetentionPolicy, build_retention_plan, write_retention_plan


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a read-only, manifest-driven retention plan.")
    parser.add_argument("--runtime-root", required=True)
    parser.add_argument("--manifest", default=None, help="Existing recovery manifest JSON")
    parser.add_argument("--remote", default=None, help="SSH alias to inventory without remote writes")
    parser.add_argument("--output", required=True)
    parser.add_argument("--keep-daily-runs-days", type=int, default=7)
    parser.add_argument("--keep-weekly-capsules", type=int, default=8)
    parser.add_argument("--keep-runtime-bundles", type=int, default=2)
    parser.add_argument("--keep-monthly-bundles", type=int, default=6)
    parser.add_argument("--timeout", type=int, default=None)
    args = parser.parse_args()
    runtime_root = Path(args.runtime_root)
    if args.manifest and args.remote:
        parser.error("--manifest and --remote are mutually exclusive")
    if args.manifest:
        manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    elif args.remote:
        manifest = collect_remote_recovery_manifest(
            args.remote,
            runtime_root,
            timeout=args.timeout,
        )
    else:
        manifest = build_recovery_manifest(runtime_root, runtime_root)
    policy = RetentionPolicy(
        keep_daily_runs_days=args.keep_daily_runs_days,
        keep_weekly_capsules=args.keep_weekly_capsules,
        keep_runtime_bundles=args.keep_runtime_bundles,
        keep_monthly_bundles=args.keep_monthly_bundles,
    )
    plan = build_retention_plan(runtime_root, policy, manifest=manifest)
    output = write_retention_plan(plan, Path(args.output))
    print(
        json.dumps(
            {
                "status": "pass",
                "mode": "read_only_plan",
                "remote": args.remote,
                "output": str(output),
                "planSha256": plan.plan_sha256,
                "manifestSha256": plan.manifest_sha256,
                "actionCount": len(plan.items),
                "deleteAfterApprovalCount": sum(
                    item.action == "delete_after_approval" for item in plan.items
                ),
                "reclaimableBytes": plan.reclaimable_bytes,
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
