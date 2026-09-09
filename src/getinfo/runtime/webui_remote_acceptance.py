from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import utc_now, write_json


ENDPOINTS = (
    ("webui_remote.runtime_doctor", "/api/runtime-doctor"),
    ("webui_remote.ops_feed", "/api/ops-feed"),
    ("webui_remote.latest_report", "/api/latest-report"),
    ("webui_remote.source_monitor", "/api/source-monitor"),
    ("webui_remote.healthz", "/healthz?include_health=1"),
)


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _status(checks: list[dict[str, Any]]) -> str:
    return "fail" if any(check.get("status") == "fail" for check in checks) else "pass"


def _pass(check_id: str, **payload: Any) -> dict[str, Any]:
    return {"id": check_id, "status": "pass", **payload}


def _fail(check_id: str, reason: str, **payload: Any) -> dict[str, Any]:
    return {"id": check_id, "status": "fail", "reason": reason, **payload}


def _check_profile(profile) -> dict[str, Any]:
    if profile.name.startswith("vps_"):
        return _pass(
            "webui_remote.profile",
            profile=profile.name,
            systemdTimers=bool(profile.capabilities.get("systemd_timers")),
        )
    return _fail(
        "webui_remote.profile",
        "remote WebUI acceptance should be run with a vps_* runtime profile",
        profile=profile.name,
    )


def _is_loopback(hostname: str | None) -> bool:
    lowered = (hostname or "").strip().lower()
    return lowered in {"127.0.0.1", "localhost", "::1"} or lowered.startswith("127.")


def _check_url_scope(webui_url: str | None, *, allow_loopback: bool) -> dict[str, Any]:
    if not webui_url:
        return _fail("webui_remote.url_scope", "webui_url is required")
    parsed = urllib.parse.urlparse(webui_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return _fail("webui_remote.url_scope", "webui_url must be an http(s) URL", webuiUrl=webui_url)
    loopback = _is_loopback(parsed.hostname)
    if loopback and not allow_loopback:
        return _fail(
            "webui_remote.url_scope",
            "loopback URL requires allow_loopback=true; use it only for an SSH tunnel or on the VPS itself",
            webuiUrl=webui_url,
            loopback=True,
        )
    return _pass(
        "webui_remote.url_scope",
        webuiUrl=webui_url,
        scheme=parsed.scheme,
        host=parsed.hostname or "",
        loopback=loopback,
        allowLoopback=allow_loopback,
    )


def _read_json(url: str, *, timeout_seconds: float) -> tuple[dict[str, Any] | None, int | None, str | None]:
    try:
        with urllib.request.urlopen(url, timeout=timeout_seconds) as response:
            body = response.read().decode("utf-8", errors="replace")
            payload = json.loads(body)
            return payload if isinstance(payload, dict) else {}, int(response.status), None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = None
        return payload if isinstance(payload, dict) else None, int(exc.code), f"http_{exc.code}"
    except Exception as exc:
        return None, None, exc.__class__.__name__


def _endpoint_payload_status(endpoint_id: str, payload: dict[str, Any] | None, http_status: int | None) -> tuple[bool, str]:
    if payload is None or http_status != 200:
        return False, "http_or_json_failure"
    if endpoint_id == "webui_remote.runtime_doctor":
        deployment = payload.get("deployment") if isinstance(payload.get("deployment"), dict) else {}
        return deployment.get("status") == "pass", str(deployment.get("status") or "unknown")
    if endpoint_id == "webui_remote.ops_feed":
        return isinstance(payload.get("items"), list) and isinstance(payload.get("count"), int), "ready"
    if endpoint_id == "webui_remote.latest_report":
        return payload.get("status") == "ready" and isinstance(payload.get("report"), dict), str(payload.get("status") or "unknown")
    if endpoint_id == "webui_remote.source_monitor":
        coverage = payload.get("coverage") if isinstance(payload.get("coverage"), dict) else {}
        source_count = int(coverage.get("source_count") or 0)
        event_count = int(coverage.get("event_count") or 0)
        return source_count >= 1 and event_count >= 1, f"sources={source_count};events={event_count}"
    if endpoint_id == "webui_remote.healthz":
        return payload.get("status") == "pass", str(payload.get("status") or "unknown")
    return True, "ready"


def _endpoint_check(
    check_id: str,
    base_url: str | None,
    endpoint: str,
    *,
    timeout_seconds: float,
) -> dict[str, Any]:
    if not base_url:
        return _fail(check_id, "webui_url is required")
    url = urllib.parse.urljoin(base_url.rstrip("/") + "/", endpoint.lstrip("/"))
    payload, http_status, error_type = _read_json(url, timeout_seconds=timeout_seconds)
    ok, payload_status = _endpoint_payload_status(check_id, payload, http_status)
    if ok:
        return _pass(
            check_id,
            url=url,
            httpStatus=http_status,
            payloadStatus=payload_status,
        )
    return _fail(
        check_id,
        "required WebUI endpoint is not healthy",
        url=url,
        httpStatus=http_status,
        payloadStatus=payload_status,
        errorType=error_type,
    )


def run_webui_remote_acceptance(
    *,
    profile_name: str | None = "vps_public",
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    webui_url: str | None = None,
    allow_loopback: bool = False,
    timeout_seconds: float = 5.0,
    timestamp: str | None = None,
) -> dict[str, Any]:
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo)
    created_at = timestamp or utc_now()
    checks = [
        _check_profile(profile),
        _check_url_scope(webui_url, allow_loopback=allow_loopback),
    ]
    checks.extend(
        _endpoint_check(
            check_id,
            webui_url,
            endpoint,
            timeout_seconds=timeout_seconds,
        )
        for check_id, endpoint in ENDPOINTS
    )
    passed_endpoints = sum(1 for check in checks if check["id"].startswith("webui_remote.") and check["id"] not in {"webui_remote.profile", "webui_remote.url_scope"} and check["status"] == "pass")
    failed_endpoints = sum(1 for check in checks if check["id"].startswith("webui_remote.") and check["id"] not in {"webui_remote.profile", "webui_remote.url_scope"} and check["status"] == "fail")
    artifact_path = (
        profile.paths["home"]
        / "artifacts"
        / "deployment"
        / f"webui-remote-acceptance-{_artifact_stamp(created_at)}.json"
    )
    result = {
        "schemaVersion": 1,
        "status": _status(checks),
        "createdAt": created_at,
        "profile": profile.name,
        "repo": str(repo),
        "home": str(profile.paths["home"]),
        "webuiUrl": webui_url,
        "allowLoopback": allow_loopback,
        "checks": checks,
        "endpointSummary": {
            "passed": passed_endpoints,
            "failed": failed_endpoints,
            "total": len(ENDPOINTS),
        },
        "artifactPath": str(artifact_path),
    }
    write_json(artifact_path, result)
    return result
