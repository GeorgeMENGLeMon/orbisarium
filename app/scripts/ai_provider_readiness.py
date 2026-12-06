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

from getinfo.runtime.ai_provider_readiness import run_ai_provider_readiness


def main() -> int:
    parser = argparse.ArgumentParser(description="Check GetInformation AI provider readiness without exposing secrets.")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(ROOT))
    parser.add_argument("--agent-id", action="append", default=[])
    parser.add_argument("--no-write", action="store_true")
    args = parser.parse_args()
    result = run_ai_provider_readiness(
        profile_name=args.profile,
        repo_root=args.repo_root,
        agent_ids=args.agent_id or None,
        write_artifact=not args.no_write,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
