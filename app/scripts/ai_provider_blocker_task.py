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

from getinfo.runtime.ai_provider_blocker_task import persist_ai_provider_blocker_task
from getinfo.runtime.ai_provider_handoff import create_ai_provider_handoff
from getinfo.runtime.ai_provider_readiness import run_ai_provider_readiness


def main() -> int:
    parser = argparse.ArgumentParser(description="Persist AI-provider readiness blockers into runtime tasks.")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(ROOT))
    parser.add_argument("--no-write", action="store_true")
    args = parser.parse_args()
    readiness = run_ai_provider_readiness(
        profile_name=args.profile,
        repo_root=args.repo_root,
        write_artifact=not args.no_write,
    )
    handoff = create_ai_provider_handoff(
        profile_name=args.profile,
        repo_root=args.repo_root,
        write_artifact=not args.no_write,
    )
    result = persist_ai_provider_blocker_task(
        profile_name=args.profile,
        repo_root=args.repo_root,
        readiness=readiness,
        handoff=handoff,
        write_artifact=not args.no_write,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] in {"blocked_task_persisted", "skipped_ready"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
