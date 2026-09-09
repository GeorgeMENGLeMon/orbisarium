from __future__ import annotations

import json
import shlex
import subprocess
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import utc_now, write_json


class ProcessLike(Protocol):
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[[list[str]], ProcessLike]


def _artifact_stamp(timestamp: str) -> str:
    return timestamp.replace("-", "").replace(":", "").replace("+00:00", "Z").replace(".", "")


def _default_runner(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, text=True, capture_output=True, check=False)


def _ssh_prefix(host: str, ssh_key: str | None = None) -> list[str]:
    cmd = ["ssh"]
    if ssh_key:
        cmd.extend(["-i", ssh_key])
    cmd.append(host)
    return cmd


def _scp_prefix(ssh_key: str | None = None) -> list[str]:
    cmd = ["scp"]
    if ssh_key:
        cmd.extend(["-i", ssh_key])
    return cmd


def _parse_json(stdout: str) -> dict[str, Any] | None:
    text = stdout.strip()
    if not text:
        return None
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def _prepare_command(*, remote_repo: str, remote_home: str) -> str:
    return " && ".join(
        [
            f"mkdir -p {shlex.quote(remote_home.rstrip('/') + '/incoming')} {shlex.quote(str(Path(remote_repo).parent))}",
            f"test -w {shlex.quote(remote_home.rstrip('/') + '/incoming')}",
        ]
    )


def _bootstrap_command(
    *,
    repo_url: str,
    remote_repo: str,
    remote_profile: str,
    remote_bundle_path: str,
) -> str:
    quoted_repo = shlex.quote(remote_repo)
    quoted_url = shlex.quote(repo_url)
    quoted_bundle = shlex.quote(remote_bundle_path)
    return " && ".join(
        [
            f"if [ ! -d {quoted_repo}/.git ]; then git clone {quoted_url} {quoted_repo}; fi",
            f"cd {quoted_repo}",
            "python3 -m venv .venv",
            ".venv/bin/pip install -e .",
            f".venv/bin/python scripts/bootstrap_runtime.py --profile {shlex.quote(remote_profile)} --repo-root {quoted_repo}",
            f".venv/bin/python scripts/restore_acceptance.py --bundle {quoted_bundle} --profile {shlex.quote(remote_profile)} --repo-root {quoted_repo}",
        ]
    )


def run_remote_vps_bootstrap(
    *,
    host: str,
    bundle_path: str | Path,
    repo_url: str,
    ssh_key: str | None = None,
    remote_repo: str = "/opt/getinformation/repo",
    remote_home: str = "/opt/getinformation",
    remote_profile: str = "vps_public",
    local_profile: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    runner: Runner | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    created_at = timestamp or utc_now()
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=local_profile, env=env, repo_root=repo)
    bundle = Path(bundle_path).expanduser().resolve()
    receipt_path = profile.paths["home"] / "artifacts" / "deployment" / f"remote-vps-bootstrap-{_artifact_stamp(created_at)}.json"
    if not bundle.exists():
        result = {
            "schemaVersion": 1,
            "status": "fail",
            "createdAt": created_at,
            "host": host,
            "remoteRepo": remote_repo,
            "remoteHome": remote_home,
            "remoteProfile": remote_profile,
            "localProfile": profile.name,
            "upload": {"status": "skipped_missing_bundle", "bundlePath": str(bundle)},
            "remote": None,
            "restoreAcceptance": None,
            "receiptPath": str(receipt_path),
        }
        write_json(receipt_path, result)
        return result
    execute = runner or _default_runner
    remote_bundle_path = f"{remote_home.rstrip('/')}/incoming/{bundle.name}"
    prepare_proc = execute([*_ssh_prefix(host, ssh_key), _prepare_command(remote_repo=remote_repo, remote_home=remote_home)])
    upload: dict[str, Any] = {
        "status": "skipped",
        "bundlePath": str(bundle),
        "remoteBundlePath": remote_bundle_path,
        "prepare": {
            "returncode": prepare_proc.returncode,
            "stderr": prepare_proc.stderr[-2000:],
        },
    }
    remote: dict[str, Any] | None = None
    restore_acceptance: dict[str, Any] | None = None
    status = "pass"
    if prepare_proc.returncode != 0:
        status = "fail"
        upload["status"] = "failed_prepare"
    else:
        scp_proc = execute([*_scp_prefix(ssh_key), str(bundle), f"{host}:{remote_bundle_path}"])
        upload.update(
            {
                "status": "pass" if scp_proc.returncode == 0 else "fail",
                "returncode": scp_proc.returncode,
                "stderr": scp_proc.stderr[-2000:],
            }
        )
        if scp_proc.returncode != 0:
            status = "fail"
        else:
            remote_proc = execute(
                [
                    *_ssh_prefix(host, ssh_key),
                    _bootstrap_command(
                        repo_url=repo_url,
                        remote_repo=remote_repo,
                        remote_profile=remote_profile,
                        remote_bundle_path=remote_bundle_path,
                    ),
                ]
            )
            payload = _parse_json(remote_proc.stdout)
            restore_acceptance = payload
            remote = {
                "returncode": remote_proc.returncode,
                "status": payload.get("status") if payload else "unknown",
                "stdoutBytes": len(remote_proc.stdout.encode("utf-8")),
                "stderr": remote_proc.stderr[-2000:],
                "payload": payload,
            }
            if remote_proc.returncode != 0 or not payload or payload.get("status") != "pass":
                status = "fail"
    result = {
        "schemaVersion": 1,
        "status": status,
        "createdAt": created_at,
        "host": host,
        "remoteRepo": remote_repo,
        "remoteHome": remote_home,
        "remoteProfile": remote_profile,
        "localProfile": profile.name,
        "repoUrl": repo_url,
        "upload": upload,
        "remote": remote,
        "restoreAcceptance": restore_acceptance,
        "receiptPath": str(receipt_path),
    }
    write_json(receipt_path, result)
    return result
