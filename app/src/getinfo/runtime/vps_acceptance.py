from __future__ import annotations

import json
import platform
import re
from pathlib import Path
from typing import Any, Callable, Mapping

from getinfo.runtime.azure_cost_guard import PriceProvider
from getinfo.runtime.deployment_acceptance import run_deployment_acceptance
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.readiness import CommandResolver
from getinfo.runtime.webui_remote_acceptance import run_webui_remote_acceptance
from getinfo.utils import utc_now, write_json

HostProbe = Callable[[], dict[str, Any]]


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _status(checks: list[dict[str, Any]], deployment: dict[str, Any], webui_remote: dict[str, Any] | None = None) -> str:
    if deployment.get("status") == "fail":
        return "fail"
    if webui_remote is not None and webui_remote.get("status") == "fail":
        return "fail"
    return "fail" if any(check.get("status") == "fail" for check in checks) else "pass"


def _check_vps_profile(profile) -> dict[str, Any]:
    ok = profile.name.startswith("vps_") and bool(profile.capabilities.get("systemd_timers"))
    return {
        "id": "vps.profile",
        "status": "pass" if ok else "fail",
        "profile": profile.name,
        "systemdTimers": bool(profile.capabilities.get("systemd_timers")),
        "home": str(profile.paths["home"]),
        "reason": "" if ok else "VPS acceptance requires a vps_* profile with systemd_timers enabled",
    }


def _check_systemd_capability(profile) -> dict[str, Any]:
    runtime_state = profile.runtime_state_db or ""
    ok = bool(profile.capabilities.get("systemd_timers")) and bool(runtime_state)
    return {
        "id": "vps.systemd_capability",
        "status": "pass" if ok else "fail",
        "runtimeStateDb": runtime_state,
        "reason": "" if ok else "systemd runtime needs GETINFO_RUNTIME_STATE_DB or profile default runtime state DB",
    }


def _default_host_probe() -> dict[str, Any]:
    return {
        "system": platform.system(),
        "hasSystemdRuntime": Path("/run/systemd/system").exists(),
        "machineIdPresent": Path("/etc/machine-id").exists(),
    }


def _check_host_identity(host: dict[str, Any]) -> dict[str, Any]:
    system = str(host.get("system") or "")
    has_systemd = bool(host.get("hasSystemdRuntime"))
    machine_id_present = bool(host.get("machineIdPresent"))
    ok = system == "Linux" and has_systemd and machine_id_present
    return {
        "id": "vps.host_identity",
        "status": "pass" if ok else "fail",
        "system": system,
        "hasSystemdRuntime": has_systemd,
        "machineIdPresent": machine_id_present,
        "reason": "" if ok else "VPS production acceptance requires a Linux systemd host with machine identity",
    }


def _stage_status(deployment: dict[str, Any]) -> dict[str, str]:
    return {str(stage.get("id")): str(stage.get("status")) for stage in deployment.get("stages", [])}


def _check_health_artifacts(deployment: dict[str, Any]) -> dict[str, Any]:
    stages = _stage_status(deployment)
    expected = {
        "runtime_readiness": "pass",
        "runtime_doctor": "pass",
        "post_deploy_smoke": "pass",
    }
    failures = [
        f"{stage_id}={stages.get(stage_id, 'missing')}"
        for stage_id, expected_status in expected.items()
        if stages.get(stage_id) != expected_status
    ]
    include_health = bool(deployment.get("includeHealth"))
    if not include_health:
        failures.append("includeHealth=false")
    return {
        "id": "vps.health_artifacts",
        "status": "fail" if failures else "pass",
        "stageStatus": stages,
        "includeHealth": include_health,
        "reason": "; ".join(failures),
    }


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return payload if isinstance(payload, dict) else None


def _check_public_source_coverage(profile) -> dict[str, Any]:
    root = profile.paths["home"] / "artifacts" / "runs"
    candidates = sorted(root.glob("*/*/source-coverage.json"), reverse=True)
    failures: list[str] = []
    for path in candidates:
        payload = _load_json(path)
        if payload is None:
            failures.append(f"{path.name}:invalid_json")
            continue
        checks = {
            "status": payload.get("status") == "pass",
            "dry_run": payload.get("dry_run") is False,
            "source_count": int(payload.get("source_count") or 0) >= 1,
            "source_type_count": int(payload.get("source_type_count") or 0) >= 1,
            "event_count": int(payload.get("event_count") or 0) >= 1,
            "event_source_count": int(payload.get("event_source_count") or 0) >= 1,
        }
        missing = [name for name, ok in checks.items() if not ok]
        if not missing:
            return {
                "id": "vps.public_source_coverage",
                "status": "pass",
                "artifactPath": str(path),
                "sourceCount": int(payload.get("source_count") or 0),
                "sourceTypeCount": int(payload.get("source_type_count") or 0),
                "eventCount": int(payload.get("event_count") or 0),
                "eventSourceCount": int(payload.get("event_source_count") or 0),
            }
        failures.append(f"{path}:{','.join(missing)}")
    return {
        "id": "vps.public_source_coverage",
        "status": "fail",
        "artifactPath": "",
        "candidateCount": len(candidates),
        "reason": "missing passing non-dry-run source-coverage.json with collected events"
        if not failures
        else "; ".join(failures[:3]),
    }


def run_vps_acceptance(
    *,
    profile_name: str | None = "vps_public",
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    command_resolver: CommandResolver | None = None,
    require_rclone: bool = False,
    require_postgres_client: bool = False,
    include_secrets_inventory: bool = False,
    require_ai_secrets: bool = False,
    require_search_secrets: bool = False,
    require_notification_secrets: bool = False,
    require_database_secrets: bool = False,
    require_archive_secrets: bool = False,
    require_gemini_secrets: bool = False,
    require_vertex_secrets: bool = False,
    include_cost_guard: bool = False,
    cost_price_provider: PriceProvider | None = None,
    azure_region: str = "eastus2",
    azure_vm_sku: str = "Standard_B2ats_v2",
    azure_include_managed_postgres: bool = False,
    azure_include_public_ip: bool = True,
    azure_disk_gib: int = 64,
    azure_blob_gib: int = 20,
    azure_monthly_cap_usd: float = 10.0,
    webui_url: str | None = None,
    require_webui: bool = False,
    host_probe: HostProbe | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo)
    created_at = timestamp or utc_now()
    deployment = run_deployment_acceptance(
        profile_name=profile.name,
        env=env,
        repo_root=repo,
        command_resolver=command_resolver,
        require_rclone=require_rclone,
        require_postgres_client=require_postgres_client,
        include_secrets_inventory=include_secrets_inventory,
        require_ai_secrets=require_ai_secrets,
        require_search_secrets=require_search_secrets,
        require_notification_secrets=require_notification_secrets,
        require_database_secrets=require_database_secrets,
        require_archive_secrets=require_archive_secrets,
        require_gemini_secrets=require_gemini_secrets,
        require_vertex_secrets=require_vertex_secrets,
        include_cost_guard=include_cost_guard,
        cost_price_provider=cost_price_provider,
        azure_region=azure_region,
        azure_vm_sku=azure_vm_sku,
        azure_include_managed_postgres=azure_include_managed_postgres,
        azure_include_public_ip=azure_include_public_ip,
        azure_disk_gib=azure_disk_gib,
        azure_blob_gib=azure_blob_gib,
        azure_monthly_cap_usd=azure_monthly_cap_usd,
        include_health=True,
        webui_url=webui_url,
        require_webui=require_webui,
        timestamp=created_at,
    )
    webui_remote: dict[str, Any] | None = None
    if webui_url:
        webui_remote = run_webui_remote_acceptance(
            profile_name=profile.name,
            env=env,
            repo_root=repo,
            webui_url=webui_url,
            allow_loopback=True,
            timestamp=created_at,
        )
    checks = [
        _check_vps_profile(profile),
        _check_systemd_capability(profile),
        _check_host_identity((host_probe or _default_host_probe)()),
        _check_health_artifacts(deployment),
        _check_public_source_coverage(profile),
    ]
    artifact_path = profile.paths["home"] / "artifacts" / "deployment" / f"vps-acceptance-{_artifact_stamp(created_at)}.json"
    result = {
        "schemaVersion": 1,
        "status": _status(checks, deployment, webui_remote),
        "createdAt": created_at,
        "profile": profile.name,
        "repo": str(repo),
        "home": str(profile.paths["home"]),
        "webuiUrl": webui_url,
        "requireWebui": require_webui,
        "checks": checks,
        "deployment": {
            "status": deployment.get("status"),
            "artifactPath": deployment.get("artifactPath"),
            "stages": deployment.get("stages", []),
            "includeHealth": deployment.get("includeHealth"),
        },
        "webuiRemoteAcceptance": {
            "status": webui_remote.get("status"),
            "artifactPath": webui_remote.get("artifactPath"),
            "endpointSummary": webui_remote.get("endpointSummary"),
        } if webui_remote is not None else None,
        "artifactPath": str(artifact_path),
    }
    write_json(artifact_path, result)
    return result
