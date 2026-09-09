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

from getinfo.runtime.release import archive_runtime_release, build_runtime_release


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a minimal, checksummed GetInformation runtime release.")
    parser.add_argument("--repo-root", default=str(ROOT))
    parser.add_argument("--output", required=True)
    parser.add_argument("--release-id", required=True)
    parser.add_argument("--archive", default=None)
    args = parser.parse_args()
    result = build_runtime_release(
        args.repo_root,
        args.output,
        release_id=args.release_id,
    )
    if args.archive:
        result["archive"] = archive_runtime_release(args.output, args.archive)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
