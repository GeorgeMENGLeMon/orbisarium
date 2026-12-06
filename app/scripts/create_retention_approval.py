#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from getinfo.runtime.retention_approval import create_approval_receipt


def main() -> int:
    parser = argparse.ArgumentParser(description="Create an exact, short-lived retention approval.")
    parser.add_argument("--plan", required=True)
    parser.add_argument("--recovery-proof", required=True)
    parser.add_argument("--action-id", action="append", required=True)
    parser.add_argument("--confirmed-plan-sha", required=True)
    parser.add_argument("--approved-by", required=True)
    parser.add_argument("--expires-minutes", type=int, default=120)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    if not 1 <= args.expires_minutes <= 120:
        parser.error("--expires-minutes must be between 1 and 120")
    now = datetime.now(UTC)
    receipt = create_approval_receipt(
        Path(args.plan),
        Path(args.recovery_proof),
        approved_action_ids=args.action_id,
        approved_by=args.approved_by,
        confirmed_plan_sha=args.confirmed_plan_sha,
        now=now,
        expires_at=now + timedelta(minutes=args.expires_minutes),
    )
    output = Path(args.output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    temporary.write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(output)
    print(
        json.dumps(
            {
                "status": "pass",
                "output": str(output),
                "planSha256": receipt["planSha256"],
                "approvedActionIds": receipt["approvedActionIds"],
                "expiresAt": receipt["expiresAt"],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
