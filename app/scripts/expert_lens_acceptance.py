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
from getinfo.runtime.expert_lens_acceptance import run_expert_lens_acceptance


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate Expert Lens RAG + Debate artifacts for GetInformation.")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--timestamp", default=None)
    parser.add_argument("--min-lenses", type=int, default=3)
    parser.add_argument("--min-combined-experiments", type=int, default=3)
    parser.add_argument("--min-overall-score", type=float, default=9.5)
    args = parser.parse_args()
    result = run_expert_lens_acceptance(
        profile_name=args.profile,
        repo_root=args.repo_root,
        run_id=args.run_id,
        timestamp=args.timestamp,
        min_lenses=args.min_lenses,
        min_combined_experiments=args.min_combined_experiments,
        min_overall_score=args.min_overall_score,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
