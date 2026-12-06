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

from getinfo.runtime.bootstrap import bootstrap_runtime, default_repo_root


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialize a portable GetInformation runtime directory.")
    parser.add_argument("--profile", default=None, help="Runtime profile: local_dev, vps_public, vps_full, portable_pc")
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--env-output", default=None, help="Path for generated non-secret env file")
    parser.add_argument("--no-create-dirs", action="store_true")
    args = parser.parse_args()

    result = bootstrap_runtime(
        profile_name=args.profile,
        repo_root=Path(args.repo_root),
        env_output_path=args.env_output,
        create_dirs=not args.no_create_dirs,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
