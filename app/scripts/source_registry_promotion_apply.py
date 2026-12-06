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

from getinfo.runtime.source_registry_promotion_apply import apply_source_registry_promotion


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Apply an approved source-registry promotion proposal to config/sources-registry.yaml."
    )
    parser.add_argument("--repo-root", default=str(ROOT))
    parser.add_argument("--profile", default=None)
    parser.add_argument("--proposal-path", default=None)
    parser.add_argument("--registry-path", default=None)
    parser.add_argument("--approval-note", default="")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--timestamp", default=None)
    parser.add_argument("--execute", action="store_true", help="Write config after approval checks. Default is dry-run.")
    args = parser.parse_args()
    result = apply_source_registry_promotion(
        repo_root=Path(args.repo_root).expanduser().resolve(),
        profile_name=args.profile,
        proposal_path=args.proposal_path,
        registry_path=args.registry_path,
        approval_note=args.approval_note,
        execute=args.execute,
        limit=args.limit,
        timestamp=args.timestamp,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
