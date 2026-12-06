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
from getinfo.runtime.bundle import import_runtime_bundle


def main() -> int:
    parser = argparse.ArgumentParser(description="Import a portable GetInformation runtime bundle.")
    parser.add_argument("bundle", help="Input .tar.gz bundle")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--restore-postgres", action="store_true")
    args = parser.parse_args()
    result = import_runtime_bundle(
        args.bundle,
        profile_name=args.profile,
        repo_root=args.repo_root,
        restore_postgres=args.restore_postgres,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
