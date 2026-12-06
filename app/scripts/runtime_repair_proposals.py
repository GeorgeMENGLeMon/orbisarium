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
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.repair_proposals import run_runtime_repair_proposals


def _read_json(path: str | Path | None) -> dict:
    if not path:
        return {}
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _latest(root: Path, pattern: str) -> Path | None:
    if not root.exists():
        return None
    candidates = [path for path in root.glob(pattern) if path.is_file()]
    if not candidates:
        return None
    candidates.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return candidates[0]


def main() -> int:
    parser = argparse.ArgumentParser(description="Create proposal-first repair artifacts from runtime health/autopilot failures.")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--health-artifact", default=None, help="Path to a health-*.json artifact. Defaults to latest under GETINFO_HOME.")
    parser.add_argument("--autopilot-artifact", default=None, help="Path to an autopilot-readiness-*.json artifact. Defaults to latest under GETINFO_HOME.")
    parser.add_argument("--timestamp", default=None)
    args = parser.parse_args()
    profile = resolve_runtime_profile(profile_name=args.profile, repo_root=args.repo_root)
    health_root = profile.paths["home"] / "artifacts" / "health"
    health_path = Path(args.health_artifact) if args.health_artifact else _latest(health_root, "health-*.json")
    autopilot_path = Path(args.autopilot_artifact) if args.autopilot_artifact else _latest(health_root, "autopilot-readiness-*.json")
    result = run_runtime_repair_proposals(
        profile_name=args.profile,
        repo_root=args.repo_root,
        health_payload=_read_json(health_path),
        autopilot_payload=_read_json(autopilot_path),
        source_artifact_path=str(health_path or autopilot_path or ""),
        timestamp=args.timestamp,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] in {"proposal_created", "skipped_no_failures"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
