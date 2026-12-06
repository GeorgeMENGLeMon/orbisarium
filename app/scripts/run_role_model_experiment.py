#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
from pathlib import Path

from getinfo.intelligence.role_model_experiment import DEFAULT_MODEL_SPECS, DEFAULT_ROLES, run_role_model_experiment


def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        if key and key not in os.environ:
            os.environ[key] = value


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a role/model comparison experiment against one source URL.")
    parser.add_argument("source_url")
    parser.add_argument("--run-id", default="role_model_experiment")
    parser.add_argument("--artifact-dir", type=Path, default=Path("artifacts/experiments/role-model/latest"))
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--mode", default="dynamic")
    parser.add_argument("--env-file", type=Path, action="append", default=[])
    parser.add_argument("--model", action="append", default=[], help="Model spec id or agent_id to include. Repeatable.")
    parser.add_argument("--role", action="append", default=[], help="Role id to include. Repeatable.")
    args = parser.parse_args()

    for env_path in args.env_file:
        load_env_file(env_path.expanduser())

    selected_models = None
    if args.model:
        wanted = set(args.model)
        selected_models = [item for item in DEFAULT_MODEL_SPECS if item["id"] in wanted or item["agent_id"] in wanted]
        missing = sorted(wanted - {item["id"] for item in selected_models} - {item["agent_id"] for item in selected_models})
        if missing:
            raise SystemExit(f"Unknown model id/agent_id: {', '.join(missing)}")

    selected_roles = None
    if args.role:
        wanted_roles = set(args.role)
        selected_roles = [
            item
            for item in DEFAULT_ROLES
            if item["id"] in wanted_roles or wanted_roles.intersection(set(item.get("legacy_ids", [])))
        ]
        matched = {item["id"] for item in selected_roles}
        for item in selected_roles:
            matched.update(set(item.get("legacy_ids", [])))
        missing_roles = sorted(wanted_roles - matched)
        if missing_roles:
            raise SystemExit(f"Unknown role id: {', '.join(missing_roles)}")

    summary = run_role_model_experiment(
        source_url=args.source_url,
        artifact_dir=args.artifact_dir,
        run_id=args.run_id,
        roles=selected_roles,
        model_specs=selected_models,
        rounds=args.rounds,
        mode=args.mode,
    )
    print(f"role_model_experiment: wrote {summary['transcript_count']} transcripts")
    print(f"artifact_dir={summary['artifact_dir']}")
    print(f"transcript_path={summary['transcript_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
