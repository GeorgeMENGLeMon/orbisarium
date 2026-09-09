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

from getinfo.runtime.release import activate_runtime_release


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify and atomically activate a GetInformation runtime release.")
    parser.add_argument("--release", required=True)
    parser.add_argument("--runtime-link", default="/opt/getinformation/repo")
    parser.add_argument("--shared-venv", default="/opt/getinformation/shared/venv")
    args = parser.parse_args()
    result = activate_runtime_release(
        args.release,
        runtime_link=args.runtime_link,
        shared_venv=args.shared_venv,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
