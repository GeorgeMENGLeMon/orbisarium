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
from getinfo.runtime.expert_lens_backlog_bridge import run_expert_lens_backlog_bridge


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Bridge Expert Lens depth evaluator tasks into the runtime exploration backlog."
    )
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--profile", default=None)
    parser.add_argument("--debate-path", default=None)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--timestamp", default=None)
    parser.add_argument("--topic-id", default="topic_expert_lens_depth_backlog")
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    result = run_expert_lens_backlog_bridge(
        repo_root=Path(args.repo_root).expanduser().resolve(),
        profile_name=args.profile,
        debate_path=args.debate_path,
        run_id=args.run_id,
        timestamp=args.timestamp,
        topic_id=args.topic_id,
        limit=args.limit,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
