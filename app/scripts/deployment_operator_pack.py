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
from getinfo.runtime.deployment_operator_pack import create_deployment_operator_pack


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a safe operator handoff pack from deployment-next-action.")
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--next-action", default=None, help="Optional deployment-next-action JSON path. Defaults to latest.")
    parser.add_argument("--timestamp", default=None, help="Optional stable timestamp for artifact naming.")
    args = parser.parse_args()
    result = create_deployment_operator_pack(
        repo_root=args.repo_root,
        next_action_path=args.next_action,
        timestamp=args.timestamp,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "ready_for_operator" else 1


if __name__ == "__main__":
    raise SystemExit(main())
