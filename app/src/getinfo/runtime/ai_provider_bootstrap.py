from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import utc_now, write_json


CommandRunner = Callable[..., subprocess.CompletedProcess[str]]

SECRET_KEYS = {
    "CPA_API_KEY",
    "GETINFO_CPA_API_KEY",
    "CPA_BASE_URL",
    "GETINFO_CPA_BASE_URL",
    "GEMINI_API_KEY",
    "GETINFO_GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "GOOGLE_GENERATIVE_AI_API_KEY",
    "OPENAI_API_KEY",
}

NON_SECRET_KEYS = {
    "GCP_PROJECT_ID",
    "GCP_LOCATION",
    "GETINFO_VERTEX_GEMINI_MODEL",
    "GETINFO_GEMINI_API_MODEL",
    "GETINFO_CPA_MODEL",
    "GETINFO_CPA_API_STYLE",
    "GETINFO_REPORT_NOTIFY_CHANNEL",
}

PROVIDER_KEY_MAP = {
    "cpa": ["CPA_API_KEY", "GETINFO_CPA_API_KEY", "CPA_BASE_URL", "GETINFO_CPA_BASE_URL", "GETINFO_CPA_MODEL", "GETINFO_CPA_API_STYLE"],
    "gemini": ["GEMINI_API_KEY", "GETINFO_GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GENERATIVE_AI_API_KEY", "GETINFO_GEMINI_API_MODEL"],
    "vertex": ["GCP_PROJECT_ID", "GCP_LOCATION", "GETINFO_VERTEX_GEMINI_MODEL"],
    "notifications": ["GETINFO_REPORT_NOTIFY_CHANNEL"],
}


REMOTE_INSTALL_SCRIPT = r"""
import json, os, stat, sys
payload = json.loads(PAYLOAD_JSON) if "PAYLOAD_JSON" in globals() else json.load(sys.stdin)
path = payload["env_path"]
updates = payload.get("updates") or {}
if not isinstance(updates, dict):
    raise SystemExit("updates must be a mapping")
os.makedirs(os.path.dirname(path), exist_ok=True)
existing = []
if os.path.exists(path):
    with open(path, "r", encoding="utf-8") as fh:
        existing = fh.read().splitlines()
seen = set()
out = []
for line in existing:
    stripped = line.strip()
    if not stripped or stripped.startswith("#") or "=" not in stripped:
        out.append(line)
        continue
    key = stripped.split("=", 1)[0].strip()
    if key in updates:
        out.append(f"{key}={updates[key]}")
        seen.add(key)
    else:
        out.append(line)
for key in sorted(updates):
    if key not in seen:
        out.append(f"{key}={updates[key]}")
with open(path, "w", encoding="utf-8") as fh:
    fh.write("\n".join(out).rstrip() + "\n")
os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
print(json.dumps({"status": "pass", "updated_keys": sorted(updates), "env_path": path}))
"""


def _artifact_stamp(timestamp: str | None = None) -> str:
    value = (timestamp or utc_now()).strip()
    return value.replace("-", "").replace(":", "").replace("+00:00", "Z").replace(".", "")


def _normalize_providers(providers: Sequence[str] | None) -> list[str]:
    raw = list(providers or ["vertex", "gemini", "cpa", "notifications"])
    normalized: list[str] = []
    for provider in raw:
        value = provider.strip().lower()
        if value == "all":
            for item in ["vertex", "gemini", "cpa", "notifications"]:
                if item not in normalized:
                    normalized.append(item)
        elif value in PROVIDER_KEY_MAP and value not in normalized:
            normalized.append(value)
    return normalized


def _parse_env_file(path: str | Path | None) -> dict[str, str]:
    if not path:
        return {}
    env_path = Path(path).expanduser()
    if not env_path.exists():
        return {}
    values: dict[str, str] = {}
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        key, value = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        values[key] = value
    return values


def _string_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value).strip()


def _direct_env_keys_from_mapping(raw: Mapping[str, Any]) -> dict[str, str]:
    allowed = set().union(*PROVIDER_KEY_MAP.values())
    values: dict[str, str] = {}
    for key, value in raw.items():
        key_s = str(key).strip()
        if key_s in allowed:
            value_s = _string_value(value)
            if value_s:
                values[key_s] = value_s
    return values


def _cpa_alias_keys_from_mapping(raw: Mapping[str, Any]) -> dict[str, str]:
    aliases = {
        "api_key": "CPA_API_KEY",
        "apikey": "CPA_API_KEY",
        "key": "CPA_API_KEY",
        "token": "CPA_API_KEY",
        "access_token": "CPA_API_KEY",
        "base_url": "CPA_BASE_URL",
        "baseurl": "CPA_BASE_URL",
        "url": "CPA_BASE_URL",
        "endpoint": "CPA_BASE_URL",
        "api_base": "CPA_BASE_URL",
        "model": "GETINFO_CPA_MODEL",
        "default_model": "GETINFO_CPA_MODEL",
        "api_style": "GETINFO_CPA_API_STYLE",
        "style": "GETINFO_CPA_API_STYLE",
    }
    values: dict[str, str] = {}
    for key, value in raw.items():
        target = aliases.get(str(key).strip().lower().replace("-", "_"))
        if not target:
            continue
        value_s = _string_value(value)
        if value_s:
            values[target] = value_s
    return values


def _collect_json_provider_values(raw: Any) -> dict[str, str]:
    if not isinstance(raw, Mapping):
        return {}
    values = _direct_env_keys_from_mapping(raw)
    values.update(_cpa_alias_keys_from_mapping(raw))
    for nested_key in ["cpa", "openai", "chatgpt", "cpa_chatgpt", "cpa_chatgpt_api"]:
        nested = raw.get(nested_key)
        if isinstance(nested, Mapping):
            values.update(_direct_env_keys_from_mapping(nested))
            values.update(_cpa_alias_keys_from_mapping(nested))
    providers = raw.get("providers")
    if isinstance(providers, Mapping):
        for nested_key in ["cpa", "openai", "chatgpt", "cpa_chatgpt", "cpa_chatgpt_api"]:
            nested = providers.get(nested_key)
            if isinstance(nested, Mapping):
                values.update(_direct_env_keys_from_mapping(nested))
                values.update(_cpa_alias_keys_from_mapping(nested))
    return values


def _parse_json_file(path: str | Path | None) -> dict[str, str]:
    if not path:
        return {}
    json_path = Path(path).expanduser()
    if not json_path.exists():
        return {}
    try:
        raw = json.loads(json_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return _collect_json_provider_values(raw)


def _merge_source_env(
    source_env: Mapping[str, str],
    env_file_values: Mapping[str, str],
    json_file_values: Mapping[str, str],
) -> dict[str, str]:
    merged = {key: str(value) for key, value in json_file_values.items()}
    merged.update({key: str(value) for key, value in env_file_values.items()})
    for key, value in source_env.items():
        if str(value).strip():
            merged[str(key)] = str(value)
    return merged


def _collect_updates(
    *,
    source_env: Mapping[str, str],
    providers: Sequence[str] | None = None,
    include_secrets: bool = False,
) -> tuple[dict[str, str], dict[str, Any]]:
    provider_list = _normalize_providers(providers)
    wanted: set[str] = set()
    for provider in provider_list:
        wanted.update(PROVIDER_KEY_MAP[provider])
    updates: dict[str, str] = {}
    skipped_secrets: list[str] = []
    missing: list[str] = []
    for key in sorted(wanted):
        value = str(source_env.get(key) or "").strip()
        if not value:
            missing.append(key)
            continue
        if key in SECRET_KEYS and not include_secrets:
            skipped_secrets.append(key)
            continue
        updates[key] = value
    summary = {
        "providers": provider_list,
        "update_keys": sorted(updates),
        "skipped_secret_keys": sorted(skipped_secrets),
        "missing_keys": sorted(missing),
        "secret_key_count": sum(1 for key in updates if key in SECRET_KEYS),
        "non_secret_key_count": sum(1 for key in updates if key not in SECRET_KEYS),
    }
    return updates, summary


def _redacted_updates(updates: Mapping[str, str]) -> dict[str, str]:
    return {key: ("<redacted>" if key in SECRET_KEYS else value) for key, value in sorted(updates.items())}


def _write_env_file(path: Path, updates: Mapping[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    seen: set[str] = set()
    out: list[str] = []
    for line in existing:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            out.append(line)
            continue
        key = stripped.split("=", 1)[0].strip()
        if key in updates:
            out.append(f"{key}={updates[key]}")
            seen.add(key)
        else:
            out.append(line)
    for key in sorted(updates):
        if key not in seen:
            out.append(f"{key}={updates[key]}")
    path.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")
    path.chmod(0o600)


def _default_runner(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
    return subprocess.run(*args, **kwargs)


def bootstrap_ai_provider_env(
    *,
    profile_name: str | None = None,
    repo_root: str | Path | None = None,
    host: str | None = None,
    providers: Sequence[str] | None = None,
    include_secrets: bool = False,
    dry_run: bool = False,
    source_env: Mapping[str, str] | None = None,
    source_env_file: str | Path | None = None,
    source_json_file: str | Path | None = None,
    timestamp: str | None = None,
    command_runner: CommandRunner | None = None,
    write_artifact: bool = True,
) -> dict[str, Any]:
    repo = Path(repo_root or ".").expanduser().resolve()
    raw_source = source_env if source_env is not None else os.environ
    env_file_values = _parse_env_file(source_env_file)
    json_file_values = _parse_json_file(source_json_file)
    source = _merge_source_env(raw_source, env_file_values, json_file_values)
    profile = resolve_runtime_profile(profile_name=profile_name, env=source, repo_root=repo)
    env_path = profile.paths["secrets"] / "env" / "getinformation.env"
    updates, summary = _collect_updates(source_env=source, providers=providers, include_secrets=include_secrets)
    created_at = timestamp or utc_now()
    actions: list[dict[str, Any]] = []
    status = "skipped_no_updates"

    if updates and not dry_run:
        if host:
            payload = json.dumps({"env_path": str(env_path), "updates": dict(updates)}, ensure_ascii=False)
            remote_program = f"PAYLOAD_JSON = {payload!r}\n" + REMOTE_INSTALL_SCRIPT
            runner = command_runner or _default_runner
            completed = runner(
                ["ssh", host, "sudo", "python3", "-"],
                input=remote_program,
                text=True,
                capture_output=True,
                check=False,
                timeout=30,
            )
            actions.append(
                {
                    "type": "remote_env_update",
                    "host": host,
                    "returncode": completed.returncode,
                    "stdout": (completed.stdout or "")[:500],
                    "stderr": (completed.stderr or "")[:500],
                }
            )
            status = "pass" if completed.returncode == 0 else "fail"
        else:
            _write_env_file(env_path, updates)
            actions.append({"type": "local_env_update", "path": str(env_path), "updated_keys": sorted(updates)})
            status = "pass"
    elif updates and dry_run:
        status = "dry_run"
        actions.append({"type": "dry_run", "updated_keys": sorted(updates), "target": str(env_path), "host": host or ""})
    else:
        actions.append({"type": "no_updates", "target": str(env_path), "host": host or ""})

    manual_steps: list[str] = []
    if "vertex" in summary["providers"]:
        manual_steps.append("Vertex still requires gcloud CLI and application-default credentials on the target host.")
    if summary["skipped_secret_keys"]:
        manual_steps.append("Secret keys were detected but not copied; rerun with --include-secrets only if you intend to install them on the target host.")
    if not updates:
        manual_steps.append("No provider environment values were available in the source environment.")

    result = {
        "schemaVersion": 1,
        "status": status,
        "createdAt": created_at,
        "profile": profile.name,
        "host": host or "",
        "envPath": str(env_path),
        "sourceEnvFile": str(Path(source_env_file).expanduser()) if source_env_file else "",
        "sourceEnvFileKeyCount": len(env_file_values),
        "sourceJsonFile": str(Path(source_json_file).expanduser()) if source_json_file else "",
        "sourceJsonFileKeyCount": len(json_file_values),
        "includeSecrets": include_secrets,
        "dryRun": dry_run,
        "summary": summary,
        "updates": _redacted_updates(updates),
        "actions": actions,
        "manualSteps": manual_steps,
    }
    if write_artifact:
        artifact_root = repo / "artifacts" / "deployment" if host else profile.paths["home"] / "artifacts" / "deployment"
        artifact = artifact_root / f"ai-provider-bootstrap-{_artifact_stamp(created_at)}.json"
        if host:
            result["targetArtifactRoot"] = str(profile.paths["home"] / "artifacts" / "deployment")
        write_json(artifact, result)
        result["artifactPath"] = str(artifact)
    return result
