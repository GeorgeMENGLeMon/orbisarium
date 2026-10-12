#!/usr/bin/env python3
"""One explicit local collector pilot; never installs or starts a scheduler."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"src"))

from getinfo.collectors.source_expansion_inventory import load_inventory
from getinfo.collectors.source_expansion_pilot import run_pilot


def protected_hashes():
    paths = {
        "live_workbench_database": Path.home()/".local/share/getinformation/workbench/data/runtime.sqlite",
        "frozen_read_contract": ROOT/"docs/contracts/ui-read-model-v0.1.ts",
        "frozen_design_packet": ROOT/"docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json",
        "active_source_registry": ROOT/"config/sources-registry.yaml",
        "people_registry": ROOT/"config/people-registry.yaml",
    }
    values = {key: hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None for key, path in paths.items()}
    ui = sorted((ROOT/"webui/src").rglob("*"))
    values["frontend_source_tree"] = hashlib.sha256(b"".join(
        str(path.relative_to(ROOT)).encode()+b"\0"+path.read_bytes() for path in ui if path.is_file())).hexdigest()
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--derived-output", type=Path, help="Re-derive into separate state from existing verified transport receipts")
    parser.add_argument("--end", type=date.fromisoformat, required=True, help="Explicit Asia/Shanghai final publication day")
    parser.add_argument("--lookback-days", type=int, default=90)
    parser.add_argument("--max-requests", type=int, default=48)
    parser.add_argument("--max-bytes", type=int, default=30_000_000)
    parser.add_argument("--min-interval", type=float, default=1.5)
    parser.add_argument("--dns-mode", choices=["system", "google"], default="system")
    parser.add_argument("--inventory", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--replay", action="store_true")
    mode.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.lookback_days <= 366 or not 1 <= args.max_requests <= 100 or not 1 <= args.max_bytes <= 50_000_000:
        parser.error("Pilot bounds exceeded")
    before = protected_hashes()
    result = run_pilot(args.output, start=args.end-timedelta(days=args.lookback_days), end=args.end,
                       inventory=load_inventory(args.inventory), max_requests=args.max_requests,
                       max_bytes=args.max_bytes, min_interval=args.min_interval, dns_mode=args.dns_mode,
                       replay=args.replay, resume=args.resume, derived_output=args.derived_output,
                       progress=lambda row: print(json.dumps(row, ensure_ascii=False), flush=True))
    after = protected_hashes()
    validation = {"protected_before": before, "protected_after": after, "protected_unchanged": before == after,
                  "status": "PASS_SCOPED" if before == after else "PROTECTED_STATE_CHANGED"}
    ((args.derived_output or args.output)/"protected-state.json").write_text(json.dumps(validation, indent=2, sort_keys=True)+"\n")
    data = result["data"]
    print(json.dumps({"network_requests": result["run"]["network_requests_this_invocation"],
                      "successful_captures": len(data["successful_captures"]), "failed_captures": len(data["failed_captures"]),
                      "events": len(data["events"]), "profiles": len(data["person_source_discovery"]),
                      "candidate_signals": len(data["candidate_signals"]), "new_verified_signals": 0,
                      "protected_unchanged": before == after, "cash_api_cost_estimate_usd": 0}, ensure_ascii=False), flush=True)
    if before != after:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
