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

from getinfo.runtime.source_registry_promotion_smoke import run_source_registry_promotion_smoke


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Smoke-test source-registry promotion proposals without activating sources."
    )
    parser.add_argument("--repo-root", default=str(ROOT))
    parser.add_argument("--profile", default=None)
    parser.add_argument("--proposal-path", default=None)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--timestamp", default=None)
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--min-sources", type=int, default=1)
    parser.add_argument("--execute", action="store_true", help="Perform real collection. Default is dry-run.")
    args = parser.parse_args()
    result = run_source_registry_promotion_smoke(
        repo_root=Path(args.repo_root).expanduser().resolve(),
        profile_name=args.profile,
        proposal_path=args.proposal_path,
        run_id=args.run_id,
        timestamp=args.timestamp,
        limit=args.limit,
        execute=args.execute,
        min_sources=args.min_sources,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
