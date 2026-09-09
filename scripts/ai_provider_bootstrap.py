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

from getinfo.runtime.ai_provider_bootstrap import bootstrap_ai_provider_env
from getinfo.runtime.bootstrap import default_repo_root


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Install AI provider environment markers into a local or VPS GetInformation secret env file without printing secrets."
    )
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--host", default=None, help="Optional SSH host alias for remote VPS installation.")
    parser.add_argument(
        "--provider",
        action="append",
        choices=["all", "vertex", "gemini", "cpa", "notifications"],
        help="Provider group to install. Can be repeated. Defaults to all known groups.",
    )
    parser.add_argument(
        "--env-file",
        default=None,
        help="Optional dotenv-style source file to read provider values from. Environment variables still take precedence.",
    )
    parser.add_argument(
        "--json-file",
        default=None,
        help="Optional JSON source file to read CPA/OpenAI-compatible provider values from. Env file and environment variables override it.",
    )
    parser.add_argument("--include-secrets", action="store_true", help="Also copy secret API keys from the current process environment.")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    result = bootstrap_ai_provider_env(
        profile_name=args.profile,
        repo_root=args.repo_root,
        host=args.host,
        providers=args.provider,
        include_secrets=args.include_secrets,
        source_env_file=args.env_file,
        source_json_file=args.json_file,
        dry_run=args.dry_run,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] in {"pass", "dry_run", "skipped_no_updates"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
