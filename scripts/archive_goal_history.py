#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from getinfo.runtime.goal_history import (
    build_goal_history_archive,
    execute_goal_history_archive,
    verify_goal_history_archive,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Create and verify a checksum-bound goal-history archive. "
            "Loose sources are removed only with --execute."
        )
    )
    parser.add_argument("--repo-root", default=str(ROOT))
    parser.add_argument(
        "--output-dir",
        default="backups/goal-history",
    )
    parser.add_argument("--before-date", required=True)
    parser.add_argument("--timestamp", default=None)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()

    repo = Path(args.repo_root).expanduser().resolve()
    output_dir = Path(args.output_dir).expanduser()
    if not output_dir.is_absolute():
        output_dir = repo / output_dir
    summary_path = build_goal_history_archive(
        repo_root=repo,
        output_dir=output_dir,
        before_date=date.fromisoformat(args.before_date),
        timestamp=args.timestamp,
    )
    if args.execute:
        result = execute_goal_history_archive(summary_path)
        result["mode"] = "verified_archive_and_compact"
    else:
        result = verify_goal_history_archive(summary_path)
        result["summary"] = str(summary_path)
        result["mode"] = "verified_archive_only"
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
