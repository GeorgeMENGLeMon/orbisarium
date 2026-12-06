from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urljoin

from getinfo.runtime.doctor import run_runtime_doctor
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import utc_now, write_json


def _artifact_stamp(timestamp: str) -> str:
    compact = re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z")
    compact = compact.replace(".", "")
    return compact


def _status(checks: list[dict[str, Any]]) -> str:
    return "fail" if any(check.get("status") == "fail" for check in checks) else "pass"


def _compact_doctor_check(check_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    failed = [
        {
            "id": str(check.get("id", "")),
            "reason": str(check.get("reason") or check.get("error") or ""),
            "path": str(check.get("path") or ""),
        }
        for check in payload.get("checks", [])
        if check.get("status") == "fail"
    ]
    return {
        "id": check_id,
        "status": payload.get("status", "unknown"),
        "checkCount": len(payload.get("checks", [])),
        "failedChecks": failed,
    }


def _skipped(check_id: str, reason: str) -> dict[str, Any]:
    return {"id": check_id, "status": "skipped", "reason": reason}


def _fetch_json(url: str, *, timeout_seconds: float = 5.0) -> tuple[dict[str, Any] | None, int | None, str | None]:
    try:
        with urllib.request.urlopen(url, timeout=timeout_seconds) as response:
            body = response.read().decode("utf-8", errors="replace")
            return json.loads(body), int(response.status), None
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            payload = None
        return payload, int(exc.code), f"http_{exc.code}"
    except Exception as exc:
        return None, None, exc.__class__.__name__


def _webui_endpoint_check(
    check_id: str,
    base_url: str,
    endpoint: str,
    *,
    required: bool,
    accept_statuses: set[int] | None = None,
) -> dict[str, Any]:
    accept = accept_statuses or {200}
    url = urljoin(base_url.rstrip("/") + "/", endpoint.lstrip("/"))
    payload, status_code, error_type = _fetch_json(url)
    if status_code in accept and payload is not None:
        return {
            "id": check_id,
            "status": "pass",
            "url": url,
            "httpStatus": status_code,
            "payloadStatus": payload.get("status") or payload.get("deployment") or "ready",
        }
    status = "fail" if required else "warn"
    return {
        "id": check_id,
        "status": status,
        "url": url,
        "httpStatus": status_code,
        "errorType": error_type,
        "reason": "required WebUI endpoint is not healthy" if required else "optional WebUI endpoint is not healthy",
    }


def _webui_checks(
    *,
    webui_url: str | None,
    require_webui: bool,
    include_health: bool,
) -> list[dict[str, Any]]:
    ids = [
        "webui.runtime_doctor",
        "webui.ops_feed",
        "webui.latest_report",
        "webui.healthz",
    ]
    if not webui_url:
        return [_skipped(check_id, "webui_url was not provided") for check_id in ids]
    healthz_endpoint = "/healthz?include_health=1" if include_health else "/healthz"
    return [
        _webui_endpoint_check("webui.runtime_doctor", webui_url, "/api/runtime-doctor", required=require_webui),
        _webui_endpoint_check("webui.ops_feed", webui_url, "/api/ops-feed", required=require_webui),
        _webui_endpoint_check("webui.latest_report", webui_url, "/api/latest-report", required=require_webui),
        _webui_endpoint_check("webui.healthz", webui_url, healthz_endpoint, required=require_webui),
    ]


def run_post_deploy_smoke(
    *,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    include_health: bool = False,
    webui_url: str | None = None,
    require_webui: bool = False,
    timestamp: str | None = None,
) -> dict[str, Any]:
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo)
    created_at = timestamp or utc_now()
    deployment = run_runtime_doctor(
        profile_name=profile.name,
        env=env,
        repo_root=repo,
        include_health=False,
    )
    checks: list[dict[str, Any]] = [_compact_doctor_check("deployment.doctor", deployment)]
    if include_health:
        health = run_runtime_doctor(
            profile_name=profile.name,
            env=env,
            repo_root=repo,
            include_health=True,
        )
        checks.append(_compact_doctor_check("runtime.health", health))
    else:
        checks.append(_skipped("runtime.health", "include_health was not requested"))
    checks.extend(_webui_checks(webui_url=webui_url, require_webui=require_webui, include_health=include_health))
    artifact_dir = profile.paths["home"] / "artifacts" / "deployment"
    artifact_path = artifact_dir / f"post-deploy-{_artifact_stamp(created_at)}.json"
    result = {
        "schemaVersion": 1,
        "status": _status(checks),
        "createdAt": created_at,
        "profile": profile.name,
        "repo": str(repo),
        "home": str(profile.paths["home"]),
        "includeHealth": include_health,
        "webuiUrl": webui_url,
        "requireWebui": require_webui,
        "checks": checks,
        "artifactPath": str(artifact_path),
    }
    write_json(artifact_path, result)
    return result
