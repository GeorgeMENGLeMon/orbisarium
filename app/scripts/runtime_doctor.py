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
from getinfo.runtime.doctor import run_runtime_doctor


def main() -> int:
    parser = argparse.ArgumentParser(description="Check GetInformation deployment/runtime readiness.")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--include-health", action="store_true", help="Also require recent runtime outputs, reports, state, and backup bundles.")
    args = parser.parse_args()
    result = run_runtime_doctor(
        profile_name=args.profile,
        repo_root=args.repo_root,
        include_health=args.include_health,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
