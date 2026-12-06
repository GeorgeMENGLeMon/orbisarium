from __future__ import annotations

import os
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from getinfo.utils import load_data


DEFAULT_PROFILE_CONFIG: dict[str, object] = {
    "default_profile": "local_dev",
    "profiles": {
        "local_dev": {
            "home": "{repo}",
            "runtime_state_db": "{home}/data/runtime.sqlite",
            "capabilities": {
                "private_browser_sources": True,
                "macos_automation": True,
                "systemd_timers": False,
                "headless_browser": True,
            },
        },
        "vps_public": {
            "home": "/opt/getinformation",
            "service_user": "azureuser",
            "service_group": "azureuser",
            "runtime_state_db": "{home}/data/runtime.sqlite",
            "capabilities": {
                "private_browser_sources": False,
                "macos_automation": False,
                "systemd_timers": True,
                "headless_browser": True,
            },
        },
        "vps_full": {
            "home": "/opt/getinformation",
            "service_user": "azureuser",
            "service_group": "azureuser",
            "runtime_state_db": "{home}/data/runtime.sqlite",
            "capabilities": {
                "private_browser_sources": True,
                "macos_automation": False,
                "systemd_timers": True,
                "headless_browser": True,
            },
        },
        "portable_pc": {
            "home": "{repo}",
            "runtime_state_db": "{home}/data/runtime.sqlite",
            "capabilities": {
                "private_browser_sources": False,
                "macos_automation": False,
                "systemd_timers": False,
                "headless_browser": True,
            },
        },
        "test": {
            "home": "{repo}/.getinfo-test-runtime",
            "runtime_state_db": "{home}/data/runtime.sqlite",
            "capabilities": {
                "private_browser_sources": False,
                "macos_automation": False,
                "systemd_timers": False,
                "headless_browser": False,
            },
        },
        "capsule": {
            "home": "{repo}/.getinfo-capsule-runtime",
            "runtime_state_db": "{home}/data/runtime.sqlite",
            "capabilities": {
                "private_browser_sources": False,
                "macos_automation": False,
                "systemd_timers": False,
                "headless_browser": False,
            },
        },
    },
    "paths": {
        "repo": "{repo}",
        "artifacts": "{home}/artifacts/runs",
        "reports": "{home}/artifacts/reports",
        "cache": "{home}/data/cache",
        "data": "{home}/data",
        "secrets": "{home}/secrets",
        "browser_profiles": "{home}/secrets/browser-profiles",
        "backups": "{home}/backups",
        "logs": "{home}/logs",
    },
}

PATH_ENV_OVERRIDES = {
    "home": "GETINFO_HOME",
    "repo": "GETINFO_REPO",
    "artifacts": "GETINFO_ARTIFACT_ROOT",
    "reports": "GETINFO_REPORT_ROOT",
    "cache": "GETINFO_CACHE_ROOT",
    "data": "GETINFO_DATA_ROOT",
    "secrets": "GETINFO_SECRET_ROOT",
    "browser_profiles": "GETINFO_BROWSER_PROFILE_ROOT",
    "backups": "GETINFO_BACKUP_ROOT",
    "logs": "GETINFO_LOG_ROOT",
}

MACHINE_PATH_ENV_KEYS = set(PATH_ENV_OVERRIDES.values()) | {
    "GETINFO_RUNTIME_PROFILE",
    "GETINFO_RUNTIME_STATE_DB",
}


@dataclass(frozen=True)
class RuntimeProfile:
    name: str
    paths: dict[str, Path]
    capabilities: dict[str, bool]
    database_url: str | None = None
    rclone_remote: str | None = None
    runtime_state_db: str | None = None
    service_user: str | None = None
    service_group: str | None = None

    def safe_env(self) -> dict[str, str]:
        """Return non-secret environment exports for subprocesses/services."""

        env = {
            "GETINFO_RUNTIME_PROFILE": self.name,
            "GETINFO_HOME": str(self.paths["home"]),
            "GETINFO_REPO": str(self.paths["repo"]),
            "GETINFO_ARTIFACT_ROOT": str(self.paths["artifacts"]),
            "GETINFO_REPORT_ROOT": str(self.paths["reports"]),
            "GETINFO_CACHE_ROOT": str(self.paths["cache"]),
            "GETINFO_DATA_ROOT": str(self.paths["data"]),
            "GETINFO_SECRET_ROOT": str(self.paths["secrets"]),
            "GETINFO_BROWSER_PROFILE_ROOT": str(self.paths["browser_profiles"]),
            "GETINFO_BACKUP_ROOT": str(self.paths["backups"]),
            "GETINFO_LOG_ROOT": str(self.paths["logs"]),
        }
        if self.rclone_remote:
            env["GETINFO_RCLONE_REMOTE"] = self.rclone_remote
        if self.runtime_state_db:
            env["GETINFO_RUNTIME_STATE_DB"] = self.runtime_state_db
        return env


def _repo_root(repo_root: str | Path | None) -> Path:
    if repo_root is not None:
        return Path(repo_root).expanduser().resolve()
    return Path(__file__).resolve().parents[3]


def _load_profile_config(config_path: str | Path | None, *, repo: Path) -> dict[str, object]:
    path = Path(config_path) if config_path is not None else repo / "config" / "runtime-profiles.yaml"
    if path.exists():
        return load_data(path)
    return DEFAULT_PROFILE_CONFIG


def _format_template(value: object, *, home: Path, repo: Path) -> str:
    return str(value or "").format(home=str(home), repo=str(repo))


def _resolve_path(value: str, *, home: Path) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = home / path
    return path.resolve()


def _bool_map(value: object) -> dict[str, bool]:
    if not isinstance(value, dict):
        return {}
    return {str(key): bool(item) for key, item in value.items()}


def _parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return values
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        if stripped.startswith("export "):
            stripped = stripped[len("export ") :].strip()
        key, raw_value = stripped.split("=", 1)
        key = key.strip()
        if not key:
            continue
        raw_value = raw_value.strip()
        try:
            parts = shlex.split(raw_value, comments=False, posix=True)
        except ValueError:
            parts = [raw_value.strip().strip("\"'")]
        values[key] = parts[0] if parts else ""
    return values


def _merge_secret_env_files(source_env: Mapping[str, str], *, home: Path) -> dict[str, str]:
    """Return an env mapping enriched from protected local env files.

    Systemd units load `/opt/getinformation/secrets/env/getinformation.env`
    directly, but many operator/acceptance CLIs are run from an SSH shell. They
    need to see the same runtime secrets without committing them to config or
    writing them into artifacts. Explicit process env always wins.
    """

    merged = dict(source_env)
    candidates: list[Path] = []
    if merged.get("GETINFO_ENV_FILE"):
        candidates.append(Path(merged["GETINFO_ENV_FILE"]).expanduser())
    if merged.get("GETINFO_SECRET_ROOT"):
        candidates.append(Path(merged["GETINFO_SECRET_ROOT"]).expanduser() / "env" / "getinformation.env")
    candidates.append(home / "secrets" / "env" / "getinformation.env")
    seen: set[Path] = set()
    for candidate in candidates:
        path = candidate.expanduser()
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        if resolved in seen:
            continue
        seen.add(resolved)
        if not path.exists() or not path.is_file():
            continue
        for key, value in _parse_env_file(path).items():
            if key in MACHINE_PATH_ENV_KEYS:
                continue
            merged.setdefault(key, value)
    return merged


def resolve_runtime_profile(
    profile_name: str | None = None,
    *,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    config_path: str | Path | None = None,
    load_secret_env: bool = True,
) -> RuntimeProfile:
    source_env = env if env is not None else os.environ
    repo = _repo_root(repo_root or source_env.get("GETINFO_REPO"))
    config = _load_profile_config(config_path, repo=repo)
    profiles = config.get("profiles") if isinstance(config.get("profiles"), dict) else {}
    default_name = str(config.get("default_profile") or "local_dev")
    name = profile_name or source_env.get("GETINFO_RUNTIME_PROFILE") or default_name
    if name not in profiles:
        raise ValueError(f"Unknown GetInformation runtime profile: {name}")
    profile = profiles[name] if isinstance(profiles[name], dict) else {}
    test_root = source_env.get("GETINFO_TEST_ROOT") if str(name) == "test" else None
    home_template = source_env.get("GETINFO_HOME") or test_root or str(profile.get("home") or "{repo}")
    home = _resolve_path(_format_template(home_template, home=repo, repo=repo), home=repo)
    if load_secret_env:
        source_env = _merge_secret_env_files(source_env, home=home)
    paths_config = config.get("paths") if isinstance(config.get("paths"), dict) else {}
    paths: dict[str, Path] = {"home": home, "repo": repo}
    for key, template in paths_config.items():
        if key in {"home", "repo"}:
            continue
        override = source_env.get(PATH_ENV_OVERRIDES.get(str(key), ""))
        raw = override if override else _format_template(template, home=home, repo=repo)
        paths[str(key)] = _resolve_path(str(raw), home=home)
    for key, env_name in PATH_ENV_OVERRIDES.items():
        if key in paths or key in {"home", "repo"}:
            continue
        if source_env.get(env_name):
            paths[key] = _resolve_path(str(source_env[env_name]), home=home)
    capabilities = _bool_map(profile.get("capabilities"))
    database_url = source_env.get("GETINFO_DATABASE_URL") or str(profile.get("database_url") or "")
    rclone_remote = source_env.get("GETINFO_RCLONE_REMOTE") or str(profile.get("rclone_remote") or "")
    service_user = source_env.get("GETINFO_SERVICE_USER") or str(profile.get("service_user") or "")
    service_group = source_env.get("GETINFO_SERVICE_GROUP") or str(profile.get("service_group") or "")
    runtime_state_template = str(profile.get("runtime_state_db") or "")
    runtime_state_db = source_env.get("GETINFO_RUNTIME_STATE_DB") or (
        _format_template(runtime_state_template, home=home, repo=repo) if runtime_state_template else ""
    )
    if not runtime_state_db and capabilities.get("systemd_timers", False):
        runtime_state_db = str((paths["data"] / "runtime.sqlite").resolve())
    return RuntimeProfile(
        name=str(name),
        paths=paths,
        capabilities=capabilities,
        database_url=database_url or None,
        rclone_remote=rclone_remote or None,
        runtime_state_db=runtime_state_db or None,
        service_user=service_user or None,
        service_group=service_group or None,
    )
