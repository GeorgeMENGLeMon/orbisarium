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
from getinfo.runtime.expert_lens_backlog_executor import run_expert_lens_backlog_executor


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Execute Expert Lens depth bridge exploration tasks and ground new evidence."
    )
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--profile", default=None)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--timestamp", default=None)
    parser.add_argument("--budget-points", type=int, default=12)
    parser.add_argument("--limit", type=int, default=12)
    parser.add_argument("--max-rounds", type=int, default=2)
    parser.add_argument("--max-results-per-provider", type=int, default=3)
    parser.add_argument("--ai-mode", default="off")
    parser.add_argument("--execute-private", action="store_true")
    args = parser.parse_args()
    result = run_expert_lens_backlog_executor(
        repo_root=Path(args.repo_root).expanduser().resolve(),
        profile_name=args.profile,
        run_id=args.run_id,
        timestamp=args.timestamp,
        budget_points=args.budget_points,
        limit=args.limit,
        max_rounds=args.max_rounds,
        max_results_per_provider=args.max_results_per_provider,
        ai_mode=args.ai_mode,
        execute_private=args.execute_private,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
