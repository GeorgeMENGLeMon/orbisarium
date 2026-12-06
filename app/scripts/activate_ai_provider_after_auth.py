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

from getinfo.runtime.ai_provider_activation import activate_ai_provider_after_auth


def main() -> int:
    parser = argparse.ArgumentParser(
        description="After provider auth is configured, activate and verify GetInformation dynamic research agents."
    )
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(ROOT))
    parser.add_argument("--execute", action="store_true", help="Run the activation chain instead of writing a plan only.")
    parser.add_argument("--skip-daily-heavy", action="store_true", help="Skip the long daily-heavy contract step.")
    parser.add_argument("--skip-expert-lens", action="store_true", help="Skip Expert Lens acceptance.")
    parser.add_argument("--skip-handoff-refresh", action="store_true", help="Do not refresh ai-provider-handoff after activation.")
    parser.add_argument("--timeout-seconds", type=int, default=900)
    args = parser.parse_args()
    result = activate_ai_provider_after_auth(
        profile_name=args.profile,
        repo_root=args.repo_root,
        execute=args.execute,
        skip_daily_heavy=args.skip_daily_heavy,
        skip_expert_lens=args.skip_expert_lens,
        refresh_handoff=not args.skip_handoff_refresh,
        timeout_seconds=args.timeout_seconds,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] in {"planned", "pass", "partial"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
