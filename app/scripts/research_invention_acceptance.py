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
from getinfo.runtime.research_invention_acceptance import run_research_invention_acceptance


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate research invention artifacts for GetInformation.")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--timestamp", default=None)
    parser.add_argument("--min-ideas", type=int, default=1)
    parser.add_argument("--min-blueprints", type=int, default=2)
    parser.add_argument("--min-method-patterns", type=int, default=1)
    args = parser.parse_args()
    result = run_research_invention_acceptance(
        profile_name=args.profile,
        repo_root=args.repo_root,
        run_id=args.run_id,
        timestamp=args.timestamp,
        min_ideas=args.min_ideas,
        min_blueprints=args.min_blueprints,
        min_method_patterns=args.min_method_patterns,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
