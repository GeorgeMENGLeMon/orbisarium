from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol

from getinfo.runtime.deployment_proof import verify_deployment_proof
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.remote_vps_acceptance import run_remote_vps_acceptance
from getinfo.runtime.remote_vps_bootstrap import run_remote_vps_bootstrap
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


def _looks_placeholder(value: str) -> bool:
    stripped = value.strip()
    return not stripped or "<" in stripped or ">" in stripped or stripped in {"<YOUR_REPO_URL>", "<repo-url>"}


def _validate_inputs(*, host: str, bundle_path: str | Path, repo_url: str, ssh_key: str | None = None) -> dict[str, Any]:
    blockers: list[str] = []
    bundle = Path(bundle_path).expanduser()
    if _looks_placeholder(host):
        blockers.append("placeholder_host")
    if _looks_placeholder(repo_url):
        blockers.append("placeholder_repo_url")
    if not bundle.exists():
        blockers.append("missing_bundle")
    if ssh_key is not None:
        if _looks_placeholder(ssh_key):
            blockers.append("placeholder_ssh_key")
        elif not Path(ssh_key).expanduser().exists():
            blockers.append("missing_ssh_key")
    return {
        "status": "fail" if blockers else "pass",
        "blockers": blockers,
    }


def run_remote_vps_deploy(
    *,
    host: str,
    bundle_path: str | Path,
    repo_url: str,
    ssh_key: str | None = None,
    remote_repo: str = "/opt/getinformation/repo",
    remote_home: str = "/opt/getinformation",
    remote_profile: str = "vps_public",
    webui_url: str = "http://127.0.0.1:8765",
    local_profile: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    include_cost_guard: bool = True,
    require_ai_secrets: bool = True,
    require_search_secrets: bool = True,
    validate_only: bool = False,
    runner: Runner | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    """Bootstrap a VPS from a runtime bundle, then run strict remote acceptance.

    This does not create production proof by itself. The goal-loop production
    gate is satisfied only if the nested remote acceptance imports validated VPS
    and WebUI acceptance artifacts and writes its own receipt.
    """

    created_at = timestamp or utc_now()
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=local_profile, env=env, repo_root=repo)
    validation = _validate_inputs(host=host, bundle_path=bundle_path, repo_url=repo_url, ssh_key=ssh_key)
    receipt_path = profile.paths["home"] / "artifacts" / "deployment" / f"remote-vps-deploy-{_artifact_stamp(created_at)}.json"
    if validate_only or validation["status"] != "pass":
        result = {
            "schemaVersion": 1,
            "status": "validation_pass" if validation["status"] == "pass" and validate_only else "fail",
            "mode": "validate_only" if validate_only else "deploy",
            "createdAt": created_at,
            "host": host,
            "remoteRepo": remote_repo,
            "remoteHome": remote_home,
            "remoteProfile": remote_profile,
            "localProfile": profile.name,
            "webuiUrl": webui_url,
            "bundlePath": str(Path(bundle_path).expanduser()),
            "validation": validation,
            "bootstrap": None,
            "acceptance": None,
            "proofVerification": None,
            "receiptPath": str(receipt_path),
        }
        write_json(receipt_path, result)
        return result
    execute = runner or _default_runner
    bootstrap = run_remote_vps_bootstrap(
        host=host,
        ssh_key=ssh_key,
        bundle_path=bundle_path,
        repo_url=repo_url,
        remote_repo=remote_repo,
        remote_home=remote_home,
        remote_profile=remote_profile,
        local_profile=profile.name,
        env=env,
        repo_root=repo,
        runner=execute,
        timestamp=created_at,
    )
    acceptance: dict[str, Any] | None = None
    proof_verification: dict[str, Any] | None = None
    status = "pass" if bootstrap.get("status") == "pass" else "fail"
    if status == "pass":
        acceptance = run_remote_vps_acceptance(
            host=host,
            ssh_key=ssh_key,
            remote_repo=remote_repo,
            remote_home=remote_home,
            remote_profile=remote_profile,
            webui_url=webui_url,
            local_profile=profile.name,
            env=env,
            repo_root=repo,
            include_cost_guard=include_cost_guard,
            require_ai_secrets=require_ai_secrets,
            require_search_secrets=require_search_secrets,
            runner=execute,
            timestamp=created_at,
        )
        if acceptance.get("status") != "pass":
            status = "fail"
        else:
            proof_verification = verify_deployment_proof(
                profile.paths["home"] / "artifacts" / "deployment",
                profile_name=profile.name,
                env=env,
                repo_root=repo,
                timestamp=created_at,
            )
            if proof_verification.get("status") != "pass":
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
        "webuiUrl": webui_url,
        "bundlePath": str(Path(bundle_path).expanduser().resolve()),
        "validation": validation,
        "bootstrap": bootstrap,
        "acceptance": acceptance,
        "proofVerification": proof_verification,
        "receiptPath": str(receipt_path),
    }
    write_json(receipt_path, result)
    return result
