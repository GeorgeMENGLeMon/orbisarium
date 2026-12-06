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
from getinfo.runtime.restore_acceptance import run_restore_acceptance


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify a runtime bundle restore without mutating the current runtime.")
    parser.add_argument("--bundle", required=True, help="Input getinformation-runtime-*.tar.gz bundle")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--timestamp", default=None)
    args = parser.parse_args()
    result = run_restore_acceptance(
        bundle_path=args.bundle,
        profile_name=args.profile,
        repo_root=args.repo_root,
        timestamp=args.timestamp,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
