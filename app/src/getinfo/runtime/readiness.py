from __future__ import annotations

import os
import platform
import re
import shutil
import stat
from pathlib import Path
from typing import Any, Callable, Mapping

from getinfo.runtime.profile import RuntimeProfile, resolve_runtime_profile
from getinfo.utils import utc_now, write_json

CommandResolver = Callable[[str], str | None]

BASE_REQUIRED_COMMANDS = ("python3", "git", "curl", "sqlite3")
BASE_OPTIONAL_COMMANDS = ("rclone", "pg_dump", "psql", "jq")


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _status(checks: list[dict[str, Any]]) -> str:
    return "fail" if any(check.get("status") == "fail" for check in checks) else "pass"


def _nearest_existing_parent(path: Path) -> Path | None:
    current = path if path.exists() else path.parent
    while True:
        if current.exists():
            return current
        if current.parent == current:
            return None
        current = current.parent


def _is_writable_or_creatable(path: Path) -> bool:
    if path.exists():
        return os.access(path, os.W_OK | os.X_OK)
    parent = _nearest_existing_parent(path)
    return bool(parent and os.access(parent, os.W_OK | os.X_OK))


def _check_profile(profile: RuntimeProfile, repo: Path) -> dict[str, Any]:
    return {
        "id": "profile.resolved",
        "status": "pass",
        "profile": profile.name,
        "home": str(profile.paths["home"]),
        "repo": str(repo),
        "systemdTimers": bool(profile.capabilities.get("systemd_timers")),
    }


def _check_python_version() -> dict[str, Any]:
    major, minor, patch = platform.python_version_tuple()
    version = f"{major}.{minor}.{patch}"
    ok = (int(major), int(minor)) >= (3, 11)
    return {
        "id": "python.version",
        "status": "pass" if ok else "fail",
        "version": version,
        "reason": "" if ok else "Python 3.11+ is required",
    }


def _check_command(command: str, *, required: bool, resolver: CommandResolver) -> dict[str, Any]:
    resolved = resolver(command)
    if resolved:
        return {"id": f"command.{command}", "status": "pass", "path": resolved, "required": required}
    return {
        "id": f"command.{command}",
        "status": "fail" if required else "warn",
        "required": required,
        "reason": f"{command} is not available on PATH",
    }


def _check_paths(profile: RuntimeProfile) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    for key in ["home", "data", "artifacts", "reports", "cache", "backups", "logs", "secrets"]:
        path = profile.paths[key]
        checks.append(
            {
                "id": f"path.{key}.writable",
                "status": "pass" if _is_writable_or_creatable(path) else "fail",
                "path": str(path),
                "exists": path.exists(),
                "reason": "" if _is_writable_or_creatable(path) else "path does not exist and nearest parent is not writable",
            }
        )
    return checks


def _check_env_permissions(profile: RuntimeProfile) -> dict[str, Any]:
    env_file = profile.paths["secrets"] / "env" / "getinformation.env"
    if not env_file.exists():
        return {
            "id": "secrets.env_file_permissions",
            "status": "warn",
            "path": str(env_file),
            "reason": "env file does not exist yet; run bootstrap_runtime.py before enabling systemd",
        }
    mode = stat.S_IMODE(env_file.stat().st_mode)
    unsafe = bool(mode & 0o077)
    return {
        "id": "secrets.env_file_permissions",
        "status": "fail" if unsafe else "pass",
        "path": str(env_file),
        "mode": oct(mode),
        "reason": "env file is group/other readable or writable; use chmod 600" if unsafe else "",
    }


def _check_database_url(profile: RuntimeProfile, *, required: bool) -> dict[str, Any]:
    configured = bool(profile.database_url)
    if configured:
        return {
            "id": "database.url_configured",
            "status": "pass",
            "configured": True,
            "reason": "",
        }
    return {
        "id": "database.url_configured",
        "status": "fail" if required else "warn",
        "configured": False,
        "reason": (
            "GETINFO_DATABASE_URL is required for Postgres-primary production mode"
            if required
            else "GETINFO_DATABASE_URL is missing; runtime will use SQLite/capsule mode"
        ),
    }


def run_runtime_readiness(
    *,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    command_resolver: CommandResolver | None = None,
    require_rclone: bool = False,
    require_postgres_client: bool = False,
    require_database_url: bool = False,
    timestamp: str | None = None,
) -> dict[str, Any]:
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo)
    resolver = command_resolver or shutil.which
    required = list(BASE_REQUIRED_COMMANDS)
    if profile.capabilities.get("systemd_timers"):
        required.append("systemctl")
    if require_rclone:
        required.append("rclone")
    if require_postgres_client:
        required.extend(["pg_dump", "psql"])
    optional = [item for item in BASE_OPTIONAL_COMMANDS if item not in set(required)]
    checks: list[dict[str, Any]] = [
        _check_profile(profile, repo),
        _check_python_version(),
        *[_check_command(command, required=True, resolver=resolver) for command in required],
        *[_check_command(command, required=False, resolver=resolver) for command in optional],
        *_check_paths(profile),
        _check_env_permissions(profile),
        _check_database_url(profile, required=require_database_url),
    ]
    created_at = timestamp or utc_now()
    artifact_path = (
        profile.paths["home"]
        / "artifacts"
        / "readiness"
        / f"runtime-readiness-{_artifact_stamp(created_at)}.json"
    )
    result = {
        "schemaVersion": 1,
        "status": _status(checks),
        "createdAt": created_at,
        "profile": profile.name,
        "repo": str(repo),
        "home": str(profile.paths["home"]),
        "databaseUrlConfigured": bool(profile.database_url),
        "databaseUrlRequired": bool(require_database_url),
        "checks": checks,
        "artifactPath": str(artifact_path),
    }
    write_json(artifact_path, result)
    return result
