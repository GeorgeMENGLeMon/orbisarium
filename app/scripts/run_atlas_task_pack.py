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

from getinfo.runtime.atlas_task_runner import run_atlas_task_pack
from getinfo.runtime.bootstrap import default_repo_root


def main() -> int:
    parser = argparse.ArgumentParser(description="Preview or run one Atlas handoff operator task-pack step.")
    parser.add_argument("--handoff", required=True, help="Path to atlas-handoff-*.json.")
    parser.add_argument("--runtime-home", default=None, help="Runtime home for atlas-task-runner artifacts.")
    parser.add_argument("--step-id", default=None, help="Specific operatorTaskPack step id. Defaults to the first step.")
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--timestamp", default=None)
    parser.add_argument("--dry-run", action="store_true", help="Preview the selected step without executing it.")
    parser.add_argument(
        "--execute-local-step",
        action="store_true",
        help="Execute the selected step only when runOn=local_mac. Never executes Azure/manual steps.",
    )
    args = parser.parse_args()
    runtime_home = Path(args.runtime_home) if args.runtime_home else Path(args.repo_root)
    receipt = run_atlas_task_pack(
        handoff_path=args.handoff,
        runtime_home=runtime_home,
        step_id=args.step_id,
        dry_run=not args.execute_local_step or args.dry_run,
        repo_root=args.repo_root,
        timestamp=args.timestamp,
    )
    print(json.dumps(receipt, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if receipt["status"] in {"dry_run", "pass", "refused"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
