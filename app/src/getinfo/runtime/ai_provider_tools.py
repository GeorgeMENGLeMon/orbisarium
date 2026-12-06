from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Sequence

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import utc_now, write_json


CommandRunner = Callable[..., subprocess.CompletedProcess[str]]

GCLOUD_APT_SOURCE = "https://packages.cloud.google.com/apt"
GCLOUD_APT_KEY_URL = "https://packages.cloud.google.com/apt/doc/apt-key.gpg"
GCLOUD_DOC_URL = "https://docs.cloud.google.com/sdk/docs/install-sdk"


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _default_runner(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
    return subprocess.run(*args, **kwargs)


def _sudo() -> str:
    return "" if hasattr(os, "geteuid") and os.geteuid() == 0 else "sudo "


def _gcloud_install_commands() -> list[dict[str, Any]]:
    sudo = _sudo()
    return [
        {
            "id": "apt_update_before_gcloud",
            "command": f"{sudo}apt-get update",
            "reason": "Refresh package metadata before adding the Google Cloud CLI apt source.",
        },
        {
            "id": "install_gcloud_prerequisites",
            "command": f"DEBIAN_FRONTEND=noninteractive {sudo}apt-get install -y ca-certificates gnupg curl",
            "reason": "Install Google Cloud CLI apt prerequisites.",
        },
        {
            "id": "install_gcloud_keyring_dir",
            "command": f"{sudo}install -d -m 0755 /usr/share/keyrings",
            "reason": "Ensure the keyring directory exists.",
        },
        {
            "id": "install_gcloud_apt_key",
            "command": f"curl -fsSL {GCLOUD_APT_KEY_URL} | {sudo}gpg --dearmor --yes -o /usr/share/keyrings/cloud.google.gpg",
            "reason": "Install the Google Cloud apt signing key.",
        },
        {
            "id": "install_gcloud_apt_source",
            "command": (
                f"echo 'deb [signed-by=/usr/share/keyrings/cloud.google.gpg] {GCLOUD_APT_SOURCE} cloud-sdk main' "
                f"| {sudo}tee /etc/apt/sources.list.d/google-cloud-sdk.list >/dev/null"
            ),
            "reason": "Register the Google Cloud CLI apt repository.",
        },
        {
            "id": "apt_update_after_gcloud_source",
            "command": f"{sudo}apt-get update",
            "reason": "Refresh package metadata after adding the Google Cloud CLI apt source.",
        },
        {
            "id": "install_google_cloud_cli",
            "command": f"DEBIAN_FRONTEND=noninteractive CLOUDSDK_SKIP_PY_COMPILATION=1 {sudo}apt-get install -y google-cloud-cli",
            "reason": "Install the gcloud CLI package.",
        },
        {
            "id": "verify_gcloud_version",
            "command": "gcloud --version",
            "reason": "Verify that gcloud is now available on PATH.",
        },
    ]


def _tool_commands(tool: str) -> list[dict[str, Any]]:
    normalized = tool.strip().lower()
    if normalized in {"gcloud", "google-cloud-cli", "vertex"}:
        return _gcloud_install_commands()
    raise ValueError(f"Unsupported AI provider tool: {tool}")


def _is_installed(tool: str) -> bool:
    if tool in {"gcloud", "google-cloud-cli", "vertex"}:
        return bool(shutil.which("gcloud"))
    return False


def install_ai_provider_tool(
    *,
    tool: str,
    profile_name: str | None = None,
    repo_root: str | Path | None = None,
    execute: bool = False,
    timestamp: str | None = None,
    command_runner: CommandRunner | None = None,
    write_artifact: bool = True,
) -> dict[str, Any]:
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, repo_root=repo)
    created_at = timestamp or utc_now()
    commands = _tool_commands(tool)
    already_installed = _is_installed(tool)
    runner = command_runner or _default_runner
    results: list[dict[str, Any]] = []
    status = "already_installed" if already_installed else "planned"

    if execute and not already_installed:
        status = "pass"
        for step in commands:
            completed = runner(
                step["command"],
                shell=True,
                text=True,
                capture_output=True,
                check=False,
                timeout=240,
            )
            row = {
                "id": step["id"],
                "returncode": completed.returncode,
                "stdout": (completed.stdout or "")[-2000:],
                "stderr": (completed.stderr or "")[-2000:],
            }
            results.append(row)
            if completed.returncode != 0:
                status = "fail"
                break
        if status == "pass" and not _is_installed(tool):
            status = "fail"
            results.append({"id": "post_install_path_check", "returncode": 1, "stderr": "gcloud was not found on PATH after install"})
    elif not execute:
        results.append({"id": "dry_plan", "returncode": 0, "stdout": "Set --execute to install.", "stderr": ""})

    result = {
        "schemaVersion": 1,
        "status": status,
        "createdAt": created_at,
        "profile": profile.name,
        "repo": str(repo),
        "home": str(profile.paths["home"]),
        "tool": tool,
        "execute": execute,
        "alreadyInstalled": already_installed,
        "commands": commands,
        "results": results,
        "docs": {
            "googleCloudCliInstall": GCLOUD_DOC_URL,
        },
        "nextSteps": [
            "Run gcloud auth application-default login on the target host after gcloud is installed.",
            "Then rerun python3 scripts/ai_provider_readiness.py --profile vps_public.",
        ]
        if tool in {"gcloud", "google-cloud-cli", "vertex"}
        else [],
    }
    if write_artifact:
        artifact = profile.paths["home"] / "artifacts" / "deployment" / f"ai-provider-tool-{tool}-{_artifact_stamp(created_at)}.json"
        write_json(artifact, result)
        result["artifactPath"] = str(artifact)
    return result
