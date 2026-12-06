from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

from getinfo.utils import utc_now


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _read_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _select_step(task_pack: dict[str, Any], step_id: str | None) -> dict[str, Any]:
    steps = task_pack.get("steps") if isinstance(task_pack.get("steps"), list) else []
    if not steps:
        return {}
    if not step_id:
        first = steps[0]
        return first if isinstance(first, dict) else {}
    for step in steps:
        if isinstance(step, dict) and step.get("id") == step_id:
            return step
    return {}


def run_atlas_task_pack(
    *,
    handoff_path: str | Path,
    runtime_home: str | Path,
    step_id: str | None = None,
    dry_run: bool = True,
    repo_root: str | Path | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    """Run or preview one Atlas handoff task-pack step.

    The runner deliberately does not create deployment proof. It only records what
    it selected, whether it executed a local command, and what external proof
    command must still pass.
    """

    handoff = _read_json(Path(handoff_path))
    task_pack = handoff.get("operatorTaskPack") if isinstance(handoff.get("operatorTaskPack"), dict) else {}
    selected_step = _select_step(task_pack, step_id)
    created_at = timestamp or utc_now()
    artifact_path = (
        Path(runtime_home)
        / "artifacts"
        / "deployment"
        / f"atlas-task-runner-{_artifact_stamp(created_at)}.json"
    )
    completion_gate = task_pack.get("completionGate") if isinstance(task_pack.get("completionGate"), dict) else {}
    readiness = handoff.get("executionReadiness") if isinstance(handoff.get("executionReadiness"), dict) else {}
    status = "dry_run" if dry_run else "ready"
    reason = ""
    command_result: dict[str, Any] = {}

    if not selected_step:
        status = "failed"
        reason = "step_not_found"
    elif selected_step.get("runOn") != "local_mac" and not dry_run:
        status = "refused"
        reason = "non_local_step_requires_external_operator"
    elif not dry_run:
        command = str(selected_step.get("command") or "")
        if not command:
            status = "failed"
            reason = "missing_command"
        else:
            result = subprocess.run(
                command,
                cwd=Path(repo_root or ".").expanduser().resolve(),
                shell=True,
                text=True,
                capture_output=True,
                check=False,
            )
            command_result = {
                "returncode": result.returncode,
                "stdout": result.stdout[-4000:],
                "stderr": result.stderr[-4000:],
            }
            status = "pass" if result.returncode == 0 else "fail"

    receipt = {
        "schemaVersion": 1,
        "status": status,
        "reason": reason,
        "createdAt": created_at,
        "handoffPath": str(Path(handoff_path)),
        "proofStatus": "not_proof",
        "executionMode": str(task_pack.get("executionMode") or ""),
        "sharedContext": task_pack.get("sharedContext") if isinstance(task_pack.get("sharedContext"), dict) else {},
        "selectedStep": {
            "id": str(selected_step.get("id") or "") if selected_step else "",
            "runOn": str(selected_step.get("runOn") or "") if selected_step else "",
            "command": str(selected_step.get("command") or "") if selected_step else "",
            "successCriteria": [
                str(item) for item in (selected_step.get("successCriteria") or []) if selected_step
            ],
            "expectedArtifacts": [
                str(item) for item in (selected_step.get("expectedArtifacts") or []) if selected_step
            ],
        },
        "executionReadiness": {
            "readyForExecution": bool(readiness.get("readyForExecution")),
            "blockers": [str(item) for item in readiness.get("blockers", [])]
            if isinstance(readiness.get("blockers"), list)
            else [],
        },
        "completionGate": {
            "command": str(completion_gate.get("command") or ""),
            "requiresCompleteProof": bool(completion_gate.get("requiresCompleteProof")),
            "forbiddenSubstitutes": [
                str(item)
                for item in completion_gate.get("forbiddenSubstitutes", [])
                if isinstance(completion_gate.get("forbiddenSubstitutes"), list)
            ],
        },
        "commandResult": command_result,
        "artifactPath": str(artifact_path),
    }
    _write_json(artifact_path, receipt)
    return receipt
