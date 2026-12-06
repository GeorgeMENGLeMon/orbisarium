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
from getinfo.runtime.post_deploy import run_post_deploy_smoke


def main() -> int:
    parser = argparse.ArgumentParser(description="Run GetInformation post-deployment smoke checks.")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--include-health", action="store_true", help="Require runtime state, run traces, reports, and backups.")
    parser.add_argument("--webui-url", default=None, help="Optional local/tunnel WebUI URL, e.g. http://127.0.0.1:8765.")
    parser.add_argument("--require-webui", action="store_true", help="Fail if WebUI endpoints are unreachable or unhealthy.")
    parser.add_argument("--timestamp", default=None, help="Optional stable timestamp for artifact naming.")
    args = parser.parse_args()
    result = run_post_deploy_smoke(
        profile_name=args.profile,
        repo_root=args.repo_root,
        include_health=args.include_health,
        webui_url=args.webui_url,
        require_webui=args.require_webui,
        timestamp=args.timestamp,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
