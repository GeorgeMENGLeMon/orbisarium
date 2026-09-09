#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from getinfo.pipeline.contract_runner import run_contract
from getinfo.runtime.contract_checkpoint import ContractCheckpointStore
from getinfo.runtime.context import RuntimeContext
from getinfo.runtime.env import load_runtime_env_files
from getinfo.utils import load_data


def _safe_resume_key(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", value).strip("-._") or "contract"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a GetInformation contract and write inspectable run artifacts.")
    parser.add_argument("--contract", required=True)
    parser.add_argument("--project-root", default=str(ROOT))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--run-id", default=None)
    parser.add_argument(
        "--resume-from-step",
        type=int,
        default=0,
        help=(
            "Explicitly resume at this zero-based step after verifying all earlier "
            "receipt result hashes; intended for an operator-approved code upgrade."
        ),
    )
    parser.add_argument(
        "--resume-key",
        default=None,
        help="Persist and reuse one run id across supervised retries.",
    )
    parser.add_argument(
        "--max-resume-attempts",
        type=int,
        default=12,
        help="Stop supervised retries after this many attempts (default: 12).",
    )
    parser.add_argument(
        "--checkpoint-path",
        default=None,
        help="Override the protected contract checkpoint path.",
    )
    parser.add_argument("--env-file", default=None, help="Explicit protected env file to load at this entry point.")
    args = parser.parse_args()
    project_root = Path(args.project_root).expanduser().resolve()
    base_env = dict(os.environ)
    if args.env_file:
        os.environ["GETINFO_ENV_FILE"] = str(Path(args.env_file).expanduser().resolve())
        base_env["GETINFO_ENV_FILE"] = os.environ["GETINFO_ENV_FILE"]
    if base_env.get("GETINFO_ENV", "").lower() == "test" and not args.env_file:
        runtime_env = base_env
    else:
        load_runtime_env_files(repo_root=project_root)
        runtime_env = dict(os.environ)
    context = RuntimeContext.from_environment(project_root, env=runtime_env)
    # Bind provider health receipts and all child stages to the same resolved
    # runtime profile. These values are paths/capabilities only; secrets remain
    # in the protected environment loaded above.
    os.environ.update(context.profile.safe_env())
    checkpoint_store: ContractCheckpointStore | None = None
    checkpoint: dict[str, object] | None = None
    selected_run_id = args.run_id
    if args.resume_key:
        contract = load_data(Path(args.contract).expanduser().resolve())
        contract_id = str(contract.get("id") or Path(args.contract).stem)
        resume_key = _safe_resume_key(args.resume_key)
        checkpoint_path = (
            Path(args.checkpoint_path).expanduser().resolve()
            if args.checkpoint_path
            else context.profile.paths["data"]
            / "contract-checkpoints"
            / f"{resume_key}.json"
        )
        checkpoint_store = ContractCheckpointStore(
            checkpoint_path,
            contract_id=contract_id,
            resume_key=resume_key,
            max_attempts=args.max_resume_attempts,
        )
        checkpoint = checkpoint_store.begin(explicit_run_id=args.run_id)
        if not checkpoint.get("should_run", True):
            payload = {
                "run_id": checkpoint.get("run_id"),
                "status": checkpoint.get("status"),
                "checkpoint_path": str(checkpoint_path),
                "attempt": checkpoint.get("attempt"),
            }
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return checkpoint_store.exit_code(checkpoint)
        selected_run_id = str(checkpoint["run_id"])
    result = run_contract(
        args.contract,
        project_root=project_root,
        dry_run=args.dry_run,
        run_id=selected_run_id,
        runtime_context=context,
        resume_from_step=args.resume_from_step,
    )
    if checkpoint_store is not None:
        checkpoint = checkpoint_store.finish(result)
        result = {
            **result,
            "checkpoint": {
                "status": checkpoint.get("status"),
                "attempt": checkpoint.get("attempt"),
                "max_attempts": checkpoint.get("max_attempts"),
                "resume_key": checkpoint.get("resume_key"),
                "path": str(checkpoint_store.path),
            },
        }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if checkpoint_store is not None and checkpoint is not None:
        return checkpoint_store.exit_code(checkpoint)
    return 0 if result["status"] in {"passed", "skipped"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
