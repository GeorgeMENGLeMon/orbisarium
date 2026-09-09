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
from getinfo.runtime.restore import run_runtime_restore


def main() -> int:
    parser = argparse.ArgumentParser(description="Restore a portable GetInformation runtime backup bundle.")
    parser.add_argument("bundle", help="Input getinformation-runtime-*.tar.gz bundle")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--restore-postgres", action="store_true")
    parser.add_argument("--timestamp", default=None)
    args = parser.parse_args()
    try:
        result = run_runtime_restore(
            bundle_path=args.bundle,
            profile_name=args.profile,
            repo_root=args.repo_root,
            restore_postgres=args.restore_postgres,
            timestamp=args.timestamp,
        )
    except Exception as exc:
        print(f"restore_runtime failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
