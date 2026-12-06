from __future__ import annotations

import json
import shlex
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable, Mapping, Protocol

from getinfo.runtime.acceptance_artifact_import import import_acceptance_artifacts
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


def _looks_placeholder(value: str) -> bool:
    stripped = value.strip()
    return not stripped or "<" in stripped or ">" in stripped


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


def _remote_acceptance_command(
    *,
    remote_repo: str,
    remote_profile: str,
    webui_url: str,
    include_cost_guard: bool,
    require_ai_secrets: bool,
    require_search_secrets: bool,
    azure_region: str = "eastus2",
    azure_vm_sku: str = "Standard_B2ats_v2",
    azure_include_managed_postgres: bool = False,
    azure_include_public_ip: bool = True,
    azure_disk_gib: int = 64,
    azure_blob_gib: int = 20,
    azure_monthly_cap_usd: float = 10.0,
) -> str:
    python_bin = f"{shlex.quote(remote_repo)}/.venv/bin/python"
    parts = [
        "cd",
        shlex.quote(remote_repo),
        "&&",
        python_bin,
        "scripts/run_contract.py",
        "--contract",
        "contracts/public-source-coverage.yaml",
        "--run-id",
        "remote_public_source_coverage_acceptance",
        ">/dev/null",
        "&&",
        python_bin,
        "scripts/vps_acceptance.py",
        "--profile",
        shlex.quote(remote_profile),
        "--repo-root",
        shlex.quote(remote_repo),
        "--include-secrets-inventory",
        "--webui-url",
        shlex.quote(webui_url),
        "--require-webui",
    ]
    if include_cost_guard:
        parts.extend(
            [
                "--include-cost-guard",
                "--azure-region",
                shlex.quote(azure_region),
                "--azure-vm-sku",
                shlex.quote(azure_vm_sku),
                "--azure-disk-gib",
                str(azure_disk_gib),
                "--azure-blob-gib",
                str(azure_blob_gib),
                "--azure-monthly-cap-usd",
                f"{azure_monthly_cap_usd:g}",
            ]
        )
        if azure_include_managed_postgres:
            parts.append("--azure-include-managed-postgres")
        if not azure_include_public_ip:
            parts.append("--azure-no-public-ip")
    if require_ai_secrets:
        parts.append("--require-ai-secrets")
    if require_search_secrets:
        parts.append("--require-search-secrets")
    return " ".join(parts)


def _remote_preflight_command(*, remote_repo: str, remote_home: str) -> str:
    deployment_dir = f"{remote_home.rstrip('/')}/artifacts/deployment"
    python_bin = f"{shlex.quote(remote_repo)}/.venv/bin/python"
    parts = [
        "cd",
        shlex.quote(remote_repo),
        "&&",
        "test",
        "-f",
        "scripts/run_contract.py",
        "&&",
        "test",
        "-f",
        "contracts/public-source-coverage.yaml",
        "&&",
        "test",
        "-f",
        "scripts/vps_acceptance.py",
        "&&",
        "test",
        "-f",
        "scripts/webui_remote_acceptance.py",
        "&&",
        python_bin,
        "scripts/run_contract.py",
        "--help",
        ">/dev/null",
        "&&",
        python_bin,
        "scripts/vps_acceptance.py",
        "--help",
        ">/dev/null",
        "&&",
        python_bin,
        "scripts/webui_remote_acceptance.py",
        "--help",
        ">/dev/null",
        "&&",
        "mkdir",
        "-p",
        shlex.quote(deployment_dir),
        "&&",
        "test",
        "-w",
        shlex.quote(deployment_dir),
    ]
    return " ".join(parts)


def _remote_bootstrap_remediation(*, remote_repo: str, remote_home: str, remote_profile: str) -> dict[str, Any]:
    repo_parent = str(Path(remote_repo).parent)
    bundle_path = f"{remote_home.rstrip('/')}/incoming/getinformation-runtime-<timestamp>.tar.gz"
    return {
        "kind": "remote_bootstrap_required",
        "reason": "Remote preflight failed before strict VPS acceptance; bootstrap or repair the target runtime first.",
        "localBootstrapCommand": (
            "python3 scripts/remote_vps_bootstrap.py "
            "--host <user@vps-host> "
            "--ssh-key <ssh-key> "
            "--bundle <getinformation-runtime-bundle.tar.gz> "
            "--repo-url <YOUR_REPO_URL> "
            f"--remote-repo {shlex.quote(remote_repo)} "
            f"--remote-home {shlex.quote(remote_home)} "
            f"--remote-profile {shlex.quote(remote_profile)}"
        ),
        "bootstrapCommands": [
            f"sudo mkdir -p {shlex.quote(repo_parent)} {shlex.quote(remote_home.rstrip('/') + '/incoming')}",
            f"sudo chown -R $USER:$USER {shlex.quote(remote_home.rstrip('/'))}",
            f"git clone <YOUR_REPO_URL> {shlex.quote(remote_repo)}",
            f"cd {shlex.quote(remote_repo)} && python3 -m venv .venv && .venv/bin/pip install -e .",
            f"cd {shlex.quote(remote_repo)} && .venv/bin/python scripts/bootstrap_runtime.py --profile {shlex.quote(remote_profile)} --repo-root {shlex.quote(remote_repo)}",
            f"cd {shlex.quote(remote_repo)} && .venv/bin/python scripts/restore_acceptance.py --bundle {shlex.quote(bundle_path)} --profile {shlex.quote(remote_profile)} --repo-root {shlex.quote(remote_repo)}",
            f"cd {shlex.quote(remote_repo)} && .venv/bin/python scripts/vps_acceptance.py --profile {shlex.quote(remote_profile)} --repo-root {shlex.quote(remote_repo)} --webui-url http://127.0.0.1:8765 --require-webui",
        ],
        "notes": [
            "Upload a current runtime bundle to the bundle path before running restore_acceptance.",
            "Provision secrets manually in the target env file; bundles intentionally exclude secrets and browser profiles.",
            "Do not use this remediation output as production proof; rerun remote_vps_acceptance after bootstrap succeeds.",
        ],
    }


def _parse_remote_json(stdout: str) -> dict[str, Any] | None:
    stripped = stdout.strip()
    if not stripped:
        return None
    try:
        payload = json.loads(stripped)
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def _remote_deployment_glob(remote_home: str) -> str:
    return f"{remote_home.rstrip('/')}/artifacts/deployment/*acceptance-*.json"


def _remote_acceptance_artifact_paths(remote_payload: dict[str, Any] | None, *, remote_home: str) -> list[str]:
    if not remote_payload:
        return [_remote_deployment_glob(remote_home)]
    paths: list[str] = []

    def add_path(value: object) -> None:
        if isinstance(value, str) and value.strip() and value.strip() not in paths:
            paths.append(value.strip())

    artifact_path = remote_payload.get("artifactPath")
    add_path(artifact_path)
    webui = remote_payload.get("webuiRemoteAcceptance")
    if isinstance(webui, dict):
        add_path(webui.get("artifactPath"))
    checks = remote_payload.get("checks")
    if isinstance(checks, list):
        for check in checks:
            if not isinstance(check, dict):
                continue
            if check.get("id") == "vps.public_source_coverage" and check.get("status") == "pass":
                add_path(check.get("artifactPath"))
    return paths or [_remote_deployment_glob(remote_home)]


def run_remote_vps_acceptance(
    *,
    host: str,
    ssh_key: str | None = None,
    remote_repo: str = "/opt/getinformation/repo",
    remote_home: str = "/opt/getinformation",
    remote_profile: str = "vps_public",
    webui_url: str = "http://127.0.0.1:8765",
    local_profile: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    include_cost_guard: bool = True,
    azure_region: str = "eastus2",
    azure_vm_sku: str = "Standard_B2ats_v2",
    azure_include_managed_postgres: bool = False,
    azure_include_public_ip: bool = True,
    azure_disk_gib: int = 64,
    azure_blob_gib: int = 20,
    azure_monthly_cap_usd: float = 10.0,
    require_ai_secrets: bool = True,
    require_search_secrets: bool = True,
    run_preflight: bool = True,
    validate_only: bool = False,
    runner: Runner | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    created_at = timestamp or utc_now()
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=local_profile, env=env, repo_root=repo)
    receipt_path = profile.paths["home"] / "artifacts" / "deployment" / f"remote-vps-acceptance-{_artifact_stamp(created_at)}.json"
    validation = _validate_inputs(host=host, ssh_key=ssh_key)
    if validate_only or validation["status"] != "pass":
        result = {
            "schemaVersion": 1,
            "status": "validation_pass" if validation["status"] == "pass" and validate_only else "fail",
            "mode": "validate_only" if validate_only else "acceptance",
            "createdAt": created_at,
            "host": host,
            "remoteRepo": remote_repo,
            "remoteHome": remote_home,
            "remoteProfile": remote_profile,
            "localProfile": profile.name,
            "webuiUrl": webui_url,
            "validation": validation,
            "preflight": None,
            "remote": None,
            "fetch": None,
            "import": None,
            "receiptPath": str(receipt_path),
        }
        write_json(receipt_path, result)
        return result
    execute = runner or _default_runner
    preflight: dict[str, Any] | None = None
    if run_preflight:
        preflight_cmd = [
            *_ssh_prefix(host, ssh_key),
            _remote_preflight_command(remote_repo=remote_repo, remote_home=remote_home),
        ]
        preflight_proc = execute(preflight_cmd)
        preflight = {
            "returncode": preflight_proc.returncode,
            "status": "pass" if preflight_proc.returncode == 0 else "fail",
            "stdoutBytes": len(preflight_proc.stdout.encode("utf-8")),
            "stderr": preflight_proc.stderr[-2000:],
        }
        if preflight_proc.returncode != 0:
            result = {
                "schemaVersion": 1,
                "status": "fail",
                "createdAt": created_at,
                "host": host,
                "remoteRepo": remote_repo,
                "remoteHome": remote_home,
                "remoteProfile": remote_profile,
                "localProfile": profile.name,
                "webuiUrl": webui_url,
                "preflight": preflight,
                "remote": None,
                "fetch": None,
                "import": None,
                "remediation": _remote_bootstrap_remediation(
                    remote_repo=remote_repo,
                    remote_home=remote_home,
                    remote_profile=remote_profile,
                ),
            }
            result["receiptPath"] = str(receipt_path)
            write_json(receipt_path, result)
            return result
    remote_command = _remote_acceptance_command(
        remote_repo=remote_repo,
        remote_profile=remote_profile,
        webui_url=webui_url,
        include_cost_guard=include_cost_guard,
        require_ai_secrets=require_ai_secrets,
        require_search_secrets=require_search_secrets,
        azure_region=azure_region,
        azure_vm_sku=azure_vm_sku,
        azure_include_managed_postgres=azure_include_managed_postgres,
        azure_include_public_ip=azure_include_public_ip,
        azure_disk_gib=azure_disk_gib,
        azure_blob_gib=azure_blob_gib,
        azure_monthly_cap_usd=azure_monthly_cap_usd,
    )
    ssh_cmd = [*_ssh_prefix(host, ssh_key), remote_command]
    remote_proc = execute(ssh_cmd)
    remote_payload = _parse_remote_json(remote_proc.stdout)
    remote = {
        "returncode": remote_proc.returncode,
        "status": remote_payload.get("status") if remote_payload else "unknown",
        "stdoutBytes": len(remote_proc.stdout.encode("utf-8")),
        "stderr": remote_proc.stderr[-2000:],
        "payload": remote_payload,
    }
    imported: dict[str, Any] | None = None
    fetch: dict[str, Any] | None = None
    status = "pass"
    if remote_proc.returncode != 0 or not remote_payload or remote_payload.get("status") != "pass":
        status = "fail"
    else:
        with tempfile.TemporaryDirectory(prefix="getinfo-remote-acceptance-") as tmp:
            download_dir = Path(tmp) / "deployment"
            download_dir.mkdir()
            remote_artifact_sources = _remote_acceptance_artifact_paths(remote_payload, remote_home=remote_home)
            scp_cmd = [
                *_scp_prefix(ssh_key),
                *[f"{host}:{path}" for path in remote_artifact_sources],
                str(download_dir),
            ]
            scp_proc = execute(scp_cmd)
            fetch = {
                "returncode": scp_proc.returncode,
                "stderr": scp_proc.stderr[-2000:],
                "downloadDir": str(download_dir),
                "remoteArtifactSources": remote_artifact_sources,
            }
            if scp_proc.returncode != 0:
                status = "fail"
            else:
                try:
                    imported = import_acceptance_artifacts(
                        download_dir,
                        profile_name=profile.name,
                        env=env,
                        repo_root=repo,
                        timestamp=created_at,
                    )
                except Exception as exc:
                    status = "fail"
                    imported = {
                        "status": "fail",
                        "errorType": exc.__class__.__name__,
                        "error": str(exc),
                    }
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
        "preflight": preflight or {"status": "skipped"},
        "remote": remote,
        "fetch": fetch,
        "import": imported,
    }
    result["receiptPath"] = str(receipt_path)
    write_json(receipt_path, result)
    return result
