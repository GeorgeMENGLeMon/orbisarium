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

from getinfo.runtime.source_universe_activation import run_source_universe_activation


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Materialize source-universe coverage and queue public exploration backlog."
    )
    parser.add_argument("--repo-root", default=str(ROOT))
    parser.add_argument("--profile", default=None)
    parser.add_argument("--config-path", default=None)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--timestamp", default=None)
    parser.add_argument("--limit-per-family", type=int, default=3)
    parser.add_argument("--schedule-limit", type=int, default=40)
    parser.add_argument("--budget-points", type=int, default=16)
    parser.add_argument("--execute-private", action="store_true")
    args = parser.parse_args()
    result = run_source_universe_activation(
        repo_root=Path(args.repo_root).expanduser().resolve(),
        profile_name=args.profile,
        config_path=args.config_path,
        run_id=args.run_id,
        timestamp=args.timestamp,
        limit_per_family=args.limit_per_family,
        schedule_limit=args.schedule_limit,
        budget_points=args.budget_points,
        execute_private=args.execute_private,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
