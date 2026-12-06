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
from getinfo.runtime.deployment_next_action import generate_deployment_next_action


def _parse_placeholders(values: list[str]) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for value in values:
        if "=" not in value:
            raise SystemExit(f"--placeholder must be name=value, got: {value}")
        key, replacement = value.split("=", 1)
        parsed[key] = replacement
    return parsed


def main() -> int:
    parser = argparse.ArgumentParser(description="Write the next deployment action from goal-loop missing evidence.")
    parser.add_argument("--repo-root", default=str(default_repo_root()))
    parser.add_argument("--config", default="config/goal-loop.yaml")
    parser.add_argument("--evidence-id", default=None, help="Optional missing evidence id to select explicitly.")
    parser.add_argument(
        "--placeholder",
        action="append",
        default=[],
        help="Placeholder replacement as name=value, e.g. vm-public-ip=203.0.113.10. May be repeated.",
    )
    parser.add_argument("--timestamp", default=None, help="Optional stable timestamp for artifact naming.")
    args = parser.parse_args()
    result = generate_deployment_next_action(
        repo_root=args.repo_root,
        config_path=args.config,
        evidence_id=args.evidence_id,
        placeholder_values=_parse_placeholders(args.placeholder),
        timestamp=args.timestamp,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["status"] in {"waiting_for_external_proof", "waiting_for_inputs"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
