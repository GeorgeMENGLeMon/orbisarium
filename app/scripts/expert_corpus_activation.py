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

from getinfo.runtime.expert_corpus_activation import run_expert_corpus_activation


def main() -> int:
    parser = argparse.ArgumentParser(description="Activate Expert Lens corpus sources and backfill tasks.")
    parser.add_argument("--repo-root", default=str(ROOT))
    parser.add_argument("--profile", default=None)
    parser.add_argument("--expert-profiles-path", default=None)
    parser.add_argument("--people-registry-path", default=None)
    parser.add_argument("--sources-registry-path", default=None)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--timestamp", default=None)
    args = parser.parse_args()
    result = run_expert_corpus_activation(
        repo_root=Path(args.repo_root).expanduser().resolve(),
        profile_name=args.profile,
        expert_profiles_path=args.expert_profiles_path,
        people_registry_path=args.people_registry_path,
        sources_registry_path=args.sources_registry_path,
        run_id=args.run_id,
        timestamp=args.timestamp,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
