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

from getinfo.runtime.ai_provider_activation_watcher import run_ai_provider_activation_watcher
from getinfo.runtime.bootstrap import default_repo_root


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Watch AI-provider readiness and automatically resume activation after credentials are configured."
    )
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--profile", default=None)
    parser.add_argument("--timestamp", default=None)
    parser.add_argument("--execute", action="store_true", help="Run activation when readiness passes.")
    parser.add_argument("--force", action="store_true", help="Run activation even if a previous pass exists.")
    parser.add_argument("--skip-daily-heavy", action="store_true")
    parser.add_argument("--skip-expert-lens", action="store_true")
    parser.add_argument("--timeout-seconds", type=int, default=900)
    args = parser.parse_args()
    result = run_ai_provider_activation_watcher(
        repo_root=Path(args.repo_root).expanduser().resolve(),
        profile_name=args.profile,
        timestamp=args.timestamp,
        execute=args.execute,
        force=args.force,
        skip_daily_heavy=args.skip_daily_heavy,
        skip_expert_lens=args.skip_expert_lens,
        timeout_seconds=args.timeout_seconds,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] in {"pass", "planned", "blocked"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
