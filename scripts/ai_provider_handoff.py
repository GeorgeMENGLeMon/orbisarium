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

from getinfo.runtime.ai_provider_handoff import create_ai_provider_handoff
from getinfo.runtime.bootstrap import default_repo_root


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a safe AI provider handoff for VPS dynamic research activation.")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--no-write", action="store_true")
    args = parser.parse_args()
    result = create_ai_provider_handoff(
        profile_name=args.profile,
        repo_root=args.repo_root,
        write_artifact=not args.no_write,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] in {"ready", "blocked"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
