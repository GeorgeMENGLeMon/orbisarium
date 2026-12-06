from __future__ import annotations

import os
import re
import shlex
from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import utc_now, write_json


SECRET_ITEMS = [
    {"key": "CPA_API_KEY", "group": "ai_runtime", "label": "CPA / ChatGPT-compatible model API key"},
    {"key": "GETINFO_CPA_API_KEY", "group": "ai_runtime", "label": "CPA key alias"},
    {"key": "OPENAI_API_KEY", "group": "ai_runtime", "label": "OpenAI API key fallback"},
    {"key": "BRAVE_SEARCH_API_KEY", "group": "search", "label": "Brave Search API key"},
    {"key": "FEISHU_WEBHOOK_URL", "group": "notifications", "label": "Feishu webhook for report/health notifications"},
    {"key": "GETINFO_DATABASE_URL", "group": "database", "label": "PostgreSQL database URL"},
    {"key": "GETINFO_RCLONE_REMOTE", "group": "archive", "label": "rclone remote name"},
    {"key": "GETINFO_GEMINI_API_KEY", "group": "gemini", "label": "Gemini API key"},
    {"key": "GEMINI_API_KEY", "group": "gemini", "label": "Gemini API key alias"},
    {"key": "GOOGLE_API_KEY", "group": "gemini", "label": "Google API key alias"},
    {"key": "GCP_PROJECT_ID", "group": "vertex", "label": "Vertex AI project id"},
    {"key": "GCP_LOCATION", "group": "vertex", "label": "Vertex AI location"},
    {"key": "GOOGLE_APPLICATION_CREDENTIALS", "group": "vertex", "label": "Vertex service account credential file path"},
]


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _parse_env_file(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    parsed: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, raw_value = line.split("=", 1)
        key = key.strip().removeprefix("export ").strip()
        if not key:
            continue
        try:
            parts = shlex.split(raw_value, comments=False, posix=True)
            value = parts[0] if parts else ""
        except ValueError:
            value = raw_value.strip().strip('"').strip("'")
        parsed[key] = value
    return parsed


def _is_present(key: str, *, env: Mapping[str, str], file_values: Mapping[str, str]) -> tuple[bool, str]:
    if env.get(key):
        return True, "environment"
    if file_values.get(key):
        return True, "env_file"
    return False, ""


def _required_groups(
    *,
    require_ai: bool,
    require_search: bool,
    require_notifications: bool,
    require_database: bool,
    require_archive: bool,
    require_gemini: bool,
    require_vertex: bool,
) -> set[str]:
    groups: set[str] = set()
    if require_ai:
        groups.add("ai_runtime")
    if require_search:
        groups.add("search")
    if require_notifications:
        groups.add("notifications")
    if require_database:
        groups.add("database")
    if require_archive:
        groups.add("archive")
    if require_gemini:
        groups.add("gemini")
    if require_vertex:
        groups.add("vertex")
    return groups


def _group_status(group: str, items: list[dict[str, Any]], required: bool) -> dict[str, Any]:
    group_items = [item for item in items if item["group"] == group]
    present = [item["key"] for item in group_items if item["present"]]
    missing = [item["key"] for item in group_items if not item["present"]]
    status = "pass" if present else ("fail" if required else "warn")
    return {
        "id": group,
        "required": required,
        "status": status,
        "presentKeys": present,
        "missingKeys": missing,
    }


def run_secrets_inventory(
    *,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    env_file: str | Path | None = None,
    require_ai: bool = False,
    require_search: bool = False,
    require_notifications: bool = False,
    require_database: bool = False,
    require_archive: bool = False,
    require_gemini: bool = False,
    require_vertex: bool = False,
    timestamp: str | None = None,
) -> dict[str, Any]:
    repo = Path(repo_root or ".").expanduser().resolve()
    source_env = env if env is not None else os.environ
    profile = resolve_runtime_profile(profile_name=profile_name, env=source_env, repo_root=repo)
    env_path = Path(env_file).expanduser().resolve() if env_file else profile.paths["secrets"] / "env" / "getinformation.env"
    file_values = _parse_env_file(env_path)
    required = _required_groups(
        require_ai=require_ai,
        require_search=require_search,
        require_notifications=require_notifications,
        require_database=require_database,
        require_archive=require_archive,
        require_gemini=require_gemini,
        require_vertex=require_vertex,
    )
    items: list[dict[str, Any]] = []
    for spec in SECRET_ITEMS:
        present, source = _is_present(spec["key"], env=source_env, file_values=file_values)
        items.append(
            {
                "key": spec["key"],
                "group": spec["group"],
                "label": spec["label"],
                "present": present,
                "source": source,
            }
        )
    groups = sorted({item["group"] for item in items})
    group_results = [_group_status(group, items, group in required) for group in groups]
    status = "fail" if any(group["status"] == "fail" for group in group_results) else "pass"
    created_at = timestamp or utc_now()
    artifact_path = profile.paths["home"] / "artifacts" / "security" / f"secrets-inventory-{_artifact_stamp(created_at)}.json"
    result = {
        "schemaVersion": 1,
        "status": status,
        "createdAt": created_at,
        "profile": profile.name,
        "repo": str(repo),
        "home": str(profile.paths["home"]),
        "envFile": str(env_path),
        "items": items,
        "requiredGroups": group_results,
        "artifactPath": str(artifact_path),
        "redactionPolicy": "Only key names and presence are written. Secret values are never written to artifacts.",
    }
    write_json(artifact_path, result)
    return result
