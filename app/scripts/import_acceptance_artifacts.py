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

from getinfo.runtime.acceptance_artifact_import import import_acceptance_artifacts
from getinfo.runtime.bootstrap import default_repo_root


def main() -> int:
    parser = argparse.ArgumentParser(description="Import VPS/WebUI acceptance artifacts into this runtime.")
    parser.add_argument("source", help="Source directory or .tar.gz bundle containing deployment acceptance JSON artifacts")
    parser.add_argument("--profile", default=None, help="Target runtime profile, usually local_dev when importing to this machine")
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    args = parser.parse_args()
    result = import_acceptance_artifacts(
        args.source,
        profile_name=args.profile,
        repo_root=args.repo_root,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
