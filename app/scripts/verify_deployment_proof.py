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
from getinfo.runtime.deployment_proof import verify_deployment_proof


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify returned VPS deployment proof artifacts.")
    parser.add_argument("source", help="Source directory or .tar.gz bundle containing returned deployment proof JSON artifacts")
    parser.add_argument("--profile", default=None, help="Target runtime profile for writing the verification receipt")
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--timestamp", default=None, help="Optional stable timestamp for artifact naming")
    args = parser.parse_args()
    result = verify_deployment_proof(
        args.source,
        profile_name=args.profile,
        repo_root=args.repo_root,
        timestamp=args.timestamp,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
