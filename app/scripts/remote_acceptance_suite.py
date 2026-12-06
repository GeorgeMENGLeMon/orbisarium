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
from getinfo.runtime.remote_acceptance_suite import run_remote_acceptance_suite


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the full GetInformation remote deployment/WebUI proof suite.")
    parser.add_argument("--host", required=True, help="SSH target, e.g. azureuser@<vm-ip>")
    parser.add_argument("--bundle", default=None, help="Local getinformation-runtime-*.tar.gz bundle to upload")
    parser.add_argument("--repo-url", default="", help="Git URL for the GetInformation repo on the VPS")
    parser.add_argument("--ssh-key", default=None, help="Optional SSH private key path")
    parser.add_argument("--remote-repo", default="/opt/getinformation/repo")
    parser.add_argument("--remote-home", default="/opt/getinformation")
    parser.add_argument("--remote-profile", default="vps_public")
    parser.add_argument("--webui-url", default="http://127.0.0.1:8765")
    parser.add_argument("--local-profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--validate-only", action="store_true", help="Validate local inputs and write a suite receipt.")
    parser.add_argument(
        "--existing-remote",
        action="store_true",
        help="Validate an already deployed remote runtime without uploading a bundle or cloning a repo.",
    )
    parser.add_argument("--no-cost-guard", action="store_true")
    parser.add_argument("--no-require-ai-secrets", action="store_true")
    parser.add_argument("--no-require-search-secrets", action="store_true")
    args = parser.parse_args()
    result = run_remote_acceptance_suite(
        host=args.host,
        bundle_path=args.bundle,
        repo_url=args.repo_url,
        ssh_key=args.ssh_key,
        remote_repo=args.remote_repo,
        remote_home=args.remote_home,
        remote_profile=args.remote_profile,
        webui_url=args.webui_url,
        local_profile=args.local_profile,
        repo_root=args.repo_root,
        include_cost_guard=not args.no_cost_guard,
        require_ai_secrets=not args.no_require_ai_secrets,
        require_search_secrets=not args.no_require_search_secrets,
        validate_only=args.validate_only,
        existing_remote=args.existing_remote,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] in {"pass", "waiting_for_remote_proof"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
