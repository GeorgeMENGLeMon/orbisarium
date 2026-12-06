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

from getinfo.runtime.ai_provider_tools import install_ai_provider_tool
from getinfo.runtime.bootstrap import default_repo_root


def main() -> int:
    parser = argparse.ArgumentParser(description="Install optional AI provider CLI tooling for GetInformation.")
    parser.add_argument("--tool", choices=["gcloud", "google-cloud-cli", "vertex"], default="gcloud")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--execute", action="store_true", help="Actually install the tool. Without this flag, only writes a plan artifact.")
    args = parser.parse_args()
    result = install_ai_provider_tool(
        tool=args.tool,
        profile_name=args.profile,
        repo_root=args.repo_root,
        execute=args.execute,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] in {"planned", "already_installed", "pass"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
