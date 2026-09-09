from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.azure_cost_guard import PriceProvider, run_azure_student_cost_guard
from getinfo.runtime.doctor import run_runtime_doctor
from getinfo.runtime.post_deploy import run_post_deploy_smoke
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.readiness import CommandResolver, run_runtime_readiness
from getinfo.runtime.secrets_inventory import run_secrets_inventory
from getinfo.utils import utc_now, write_json


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _status(stages: list[dict[str, Any]]) -> str:
    return "fail" if any(stage.get("status") == "fail" for stage in stages) else "pass"


def _stage(stage_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": stage_id,
        "status": payload.get("status", "unknown"),
        "artifactPath": payload.get("artifactPath", ""),
        "checkCount": len(payload.get("checks", [])),
    }


def run_deployment_acceptance(
    *,
    profile_name: str | None = None,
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
    include_health: bool = False,
    webui_url: str | None = None,
    require_webui: bool = False,
    timestamp: str | None = None,
) -> dict[str, Any]:
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo)
    created_at = timestamp or utc_now()
    readiness = run_runtime_readiness(
        profile_name=profile.name,
        env=env,
        repo_root=repo,
        command_resolver=command_resolver,
        require_rclone=require_rclone,
        require_postgres_client=require_postgres_client,
        timestamp=created_at,
    )
    doctor = run_runtime_doctor(
        profile_name=profile.name,
        env=env,
        repo_root=repo,
        include_health=include_health,
    )
    secrets_inventory: dict[str, Any] | None = None
    if include_secrets_inventory:
        secrets_inventory = run_secrets_inventory(
            profile_name=profile.name,
            env=env,
            repo_root=repo,
            require_ai=require_ai_secrets,
            require_search=require_search_secrets,
            require_notifications=require_notification_secrets,
            require_database=require_database_secrets,
            require_archive=require_archive_secrets,
            require_gemini=require_gemini_secrets,
            require_vertex=require_vertex_secrets,
            timestamp=created_at,
        )
    cost_guard: dict[str, Any] | None = None
    if include_cost_guard:
        cost_guard = run_azure_student_cost_guard(
            profile_name=profile.name,
            env=env,
            repo_root=repo,
            price_provider=cost_price_provider,
            region=azure_region,
            vm_sku=azure_vm_sku,
            include_managed_postgres=azure_include_managed_postgres,
            include_public_ip=azure_include_public_ip,
            disk_gib=azure_disk_gib,
            blob_gib=azure_blob_gib,
            monthly_cap_usd=azure_monthly_cap_usd,
            timestamp=created_at,
        )
    smoke = run_post_deploy_smoke(
        profile_name=profile.name,
        env=env,
        repo_root=repo,
        include_health=include_health,
        webui_url=webui_url,
        require_webui=require_webui,
        timestamp=created_at,
    )
    stages = [
        _stage("runtime_readiness", readiness),
        _stage("runtime_doctor", doctor),
    ]
    if secrets_inventory is not None:
        stages.append(_stage("secrets_inventory", secrets_inventory))
    if cost_guard is not None:
        stages.append(_stage("azure_cost_guard", cost_guard))
    stages.append(_stage("post_deploy_smoke", smoke))
    artifact_path = profile.paths["home"] / "artifacts" / "deployment" / f"acceptance-{_artifact_stamp(created_at)}.json"
    result = {
        "schemaVersion": 1,
        "status": _status(stages),
        "createdAt": created_at,
        "profile": profile.name,
        "repo": str(repo),
        "home": str(profile.paths["home"]),
        "includeHealth": include_health,
        "includeSecretsInventory": include_secrets_inventory,
        "includeCostGuard": include_cost_guard,
        "webuiUrl": webui_url,
        "requireWebui": require_webui,
        "stages": stages,
        "artifactPath": str(artifact_path),
    }
    write_json(artifact_path, result)
    return result
