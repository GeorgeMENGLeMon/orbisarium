from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Callable, Protocol

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import utc_now, write_json


class ProcessLike(Protocol):
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[[list[str]], ProcessLike]


def _artifact_stamp(timestamp: str) -> str:
    return timestamp.replace("-", "").replace(":", "").replace("+00:00", "Z").replace(".", "")


def _looks_placeholder(value: str) -> bool:
    stripped = value.strip()
    return not stripped or "<" in stripped or ">" in stripped


def _default_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, text=True, capture_output=True, check=False)


def _validate_inputs(*, host: str, ssh_key: str | None = None) -> dict[str, Any]:
    blockers: list[str] = []
    if _looks_placeholder(host):
        blockers.append("placeholder_host")
    if ssh_key is not None:
        if _looks_placeholder(ssh_key):
            blockers.append("placeholder_ssh_key")
        elif not Path(ssh_key).expanduser().exists():
            blockers.append("missing_ssh_key")
    return {
        "status": "fail" if blockers else "pass",
        "blockers": blockers,
    }


def _probe_command(*, host: str, ssh_key: str | None, timeout_seconds: int, remote_command: str) -> list[str]:
    cmd = [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        f"ConnectTimeout={max(1, int(timeout_seconds))}",
        "-o",
        "StrictHostKeyChecking=accept-new",
    ]
    if ssh_key:
        cmd.extend(["-i", str(Path(ssh_key).expanduser())])
    cmd.extend([host, remote_command])
    return cmd


def run_remote_vps_probe(
    *,
    host: str,
    ssh_key: str | None = None,
    profile_name: str | None = None,
    env: dict[str, str] | None = None,
    repo_root: str | Path | None = None,
    remote_command: str = "hostname && pwd && uname -s",
    timeout_seconds: int = 8,
    runner: Runner | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo)
    created_at = timestamp or utc_now()
    artifact_path = profile.paths["home"] / "artifacts" / "deployment" / f"remote-vps-probe-{_artifact_stamp(created_at)}.json"
    validation = _validate_inputs(host=host, ssh_key=ssh_key)
    if validation["status"] != "pass":
        result = {
            "schemaVersion": 1,
            "status": "fail",
            "createdAt": created_at,
            "host": host,
            "profile": profile.name,
            "repo": str(repo),
            "validation": validation,
            "returncode": None,
            "stdoutTail": "",
            "stderrTail": "",
            "artifactPath": str(artifact_path),
        }
        write_json(artifact_path, result)
        return result

    command = _probe_command(
        host=host,
        ssh_key=ssh_key,
        timeout_seconds=timeout_seconds,
        remote_command=remote_command,
    )
    proc = (runner or _default_runner)(command)
    stdout_tail = proc.stdout[-2000:]
    stderr_tail = proc.stderr[-2000:]
    result = {
        "schemaVersion": 1,
        "status": "pass" if proc.returncode == 0 else "fail",
        "createdAt": created_at,
        "host": host,
        "profile": profile.name,
        "repo": str(repo),
        "validation": validation,
        "returncode": proc.returncode,
        "timeoutSeconds": max(1, int(timeout_seconds)),
        "remoteCommand": remote_command,
        "stdoutTail": stdout_tail,
        "stderrTail": stderr_tail,
        "artifactPath": str(artifact_path),
    }
    write_json(artifact_path, result)
    return result
