from __future__ import annotations

import datetime as dt
import os
import shutil
from pathlib import Path
from typing import Any, Callable, Mapping

from getinfo.runtime.storage_guard import collect_runtime_path_sizes, evaluate_storage_guard
from getinfo.harness.capabilities import ModelRequest, RoutingPolicy
from getinfo.harness.drivers import ModelRegistry
from getinfo.harness.provider_errors import is_transient_provider_error
from getinfo.harness.smoke import run_model_provider_smoke
from getinfo.utils import load_data


class PreflightError(RuntimeError):
    pass


def _provider_statuses(models_path: Path) -> dict[str, str]:
    data = load_data(models_path)
    providers = data.get("providers", {})
    return {name: spec.get("status", "unknown") for name, spec in providers.items()}


def _half_open_probe_state(health, source_env: Mapping[str, str]) -> dict[str, Any]:
    enabled = str(source_env.get("GETINFO_PREFLIGHT_HALF_OPEN_PROBE", "1")).strip().lower()
    if enabled in {"0", "false", "no", "off"}:
        return {"status": "disabled"}
    if health is not None and health.status == "configured":
        return {
            "status": "probe_due",
            "error_type": "missing_live_receipt",
            "consecutive_failures": 0,
        }
    if health is None or health.status != "degraded":
        return {"status": "not_degraded"}
    error_type = str(
        health.details.get("last_error_type") or health.error_type or ""
    )
    if not is_transient_provider_error(error_type):
        return {"status": "non_transient_failure", "error_type": error_type}
    try:
        cooldown_seconds = max(
            0.0,
            float(source_env.get("GETINFO_PROVIDER_HALF_OPEN_COOLDOWN_SECONDS", "60")),
        )
    except (TypeError, ValueError):
        cooldown_seconds = 60.0
    try:
        checked_at = dt.datetime.fromisoformat(str(health.checked_at).replace("Z", "+00:00"))
        if checked_at.tzinfo is None:
            checked_at = checked_at.replace(tzinfo=dt.UTC)
    except ValueError:
        return {"status": "invalid_checked_at", "error_type": error_type}
    elapsed = max(0.0, (dt.datetime.now(dt.UTC) - checked_at).total_seconds())
    if elapsed < cooldown_seconds:
        return {
            "status": "cooldown",
            "error_type": error_type,
            "retry_after_seconds": round(cooldown_seconds - elapsed, 3),
        }
    return {
        "status": "probe_due",
        "error_type": error_type,
        "consecutive_failures": int(health.details.get("consecutive_failures") or 0),
    }


def _check_model_route(
    *,
    root: Path,
    source_env: Mapping[str, str],
    requirement: dict[str, Any],
) -> dict[str, Any]:
    from getinfo.harness.drivers import load_capability_route
    from getinfo.runtime.profile import resolve_runtime_profile

    runtime_env = dict(source_env)
    if not runtime_env.get("GETINFO_MODEL_HEALTH_FILE"):
        runtime_profile = resolve_runtime_profile(
            profile_name=runtime_env.get("GETINFO_RUNTIME_PROFILE"),
            env=runtime_env,
            repo_root=root,
            load_secret_env=False,
        )
        runtime_env["GETINFO_MODEL_HEALTH_FILE"] = str(
            runtime_profile.paths["data"] / "model-provider-health.json"
        )
    config_value = runtime_env.get(
        "GETINFO_RESEARCH_AGENTS_CONFIG",
        "config/research-agents.yaml",
    )
    config_path = Path(config_value)
    if not config_path.is_absolute():
        config_path = root / config_path
    agent_id = str(requirement.get("agent_id") or "").strip()
    provider = str(requirement.get("provider") or "cpa_chatgpt").strip()
    capability_route = str(
        requirement.get("capability_route") or "basic_json"
    ).strip()
    if not agent_id:
        return {
            "status": "blocked",
            "agent_id": "",
            "blockers": ["missing_agent_id"],
        }
    try:
        registry = ModelRegistry.from_config(
            config_path,
            env=runtime_env,
            agent_id=agent_id,
        )
        requirements = load_capability_route(config_path, capability_route)
        strict_policy = RoutingPolicy(
            preferred_providers=(provider,),
            allow_configured_health=False,
            allow_degraded_health=False,
            allow_escalation=False,
        )
        selected = registry.select(
            requirements,
            strict_policy,
        )
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return {
            "status": "blocked",
            "agent_id": agent_id,
            "provider": provider,
            "blockers": [f"{exc.__class__.__name__}:{str(exc)[:160]}"],
        }
    half_open_probe: dict[str, Any] = {"status": "not_needed"}
    if selected.driver is None or selected.capabilities is None:
        probe_policy = RoutingPolicy(
            preferred_providers=(provider,),
            allow_configured_health=True,
            allow_degraded_health=True,
            allow_escalation=False,
        )
        probe_route = registry.select(requirements, probe_policy)
        half_open_probe = _half_open_probe_state(probe_route.health, runtime_env)
        unsupported_probe_capabilities = bool(
            requirements.requires_tools
            or requirements.requires_multimodal
            or requirements.requires_vision_input
            or requirements.requires_image_generation
        )
        if half_open_probe.get("status") == "probe_due" and unsupported_probe_capabilities:
            half_open_probe = {
                **half_open_probe,
                "status": "unsupported_capability_probe",
            }
        elif (
            half_open_probe.get("status") == "probe_due"
            and probe_route.driver is not None
            and probe_route.capabilities is not None
        ):
            try:
                timeout_seconds = max(
                    10.0,
                    float(runtime_env.get("GETINFO_PREFLIGHT_HALF_OPEN_TIMEOUT_SECONDS", "120")),
                )
            except (TypeError, ValueError):
                timeout_seconds = 120.0
            request = ModelRequest(
                request_id=f"preflight-half-open-{agent_id}",
                agent_id=agent_id,
                prompt=(
                    "This is a provider recovery probe using no private data. "
                    'Return exactly one JSON object: {"status":"ok"}.'
                ),
                output_schema={
                    "type": "object",
                    "required": ["status"],
                    "properties": {"status": {"type": "string", "const": "ok"}},
                    "additionalProperties": False,
                },
                timeout_seconds=timeout_seconds,
                no_content_log=True,
            )
            health_file = Path(runtime_env["GETINFO_MODEL_HEALTH_FILE"])
            probe_result = run_model_provider_smoke(
                registry=ModelRegistry((probe_route.driver,)),
                requirements=requirements,
                policy=probe_policy,
                request=request,
                trace_path=health_file.parent / "model-provider-half-open.jsonl",
            )
            half_open_probe = {
                **half_open_probe,
                "status": str(probe_result.get("status") or "failed"),
                "provider": probe_result.get("provider"),
                "model": probe_result.get("model"),
                "error_type": probe_result.get("error_type"),
            }
            if probe_result.get("status") == "pass":
                selected = registry.select(requirements, strict_policy)
    if selected.driver is None or selected.capabilities is None:
        return {
            "status": "blocked",
            "agent_id": agent_id,
            "provider": provider,
            "blockers": list(selected.blockers),
            "half_open_probe": half_open_probe,
        }
    return {
        "status": "pass",
        "agent_id": agent_id,
        "provider": selected.capabilities.provider,
        "model": selected.capabilities.model,
        "reasoning_tier": selected.capabilities.reasoning_tier,
        "health": selected.health.status if selected.health is not None else None,
        "capability_route": capability_route,
        "half_open_probe": half_open_probe,
    }


def run_preflight(
    contract: dict[str, Any],
    *,
    project_root: str | Path = ".",
    artifact_root: str | Path = "artifacts/runs",
    dry_run: bool = False,
    env: Mapping[str, str] | None = None,
    storage_guard_fn: Callable[..., dict[str, Any]] | None = None,
    path_size_fn: Callable[[str | Path], dict[str, int]] | None = None,
    model_route_check_fn: Callable[..., dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    root = Path(project_root)
    source_env = dict(env or os.environ)
    checks: list[dict[str, Any]] = []
    spec = contract.get("preflight", {})

    if spec.get("require_writable_artifacts", True):
        target = root / artifact_root
        target.mkdir(parents=True, exist_ok=True)
        probe = target / ".preflight-write"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        checks.append({"check": "writable_artifacts", "status": "pass"})

    models_path = root / "config/models.yaml"
    if models_path.exists():
        statuses = _provider_statuses(models_path)
        for provider in spec.get("forbid_enabled_providers", []):
            if statuses.get(provider) == "active":
                raise PreflightError(f"disabled provider is active: {provider}")
        checks.append({"check": "disabled_providers", "status": "pass"})

    if spec.get("require_codex_auth", False) and dry_run:
        checks.append({"check": "codex_auth", "status": "skipped_dry_run"})
    elif spec.get("require_codex_auth", False):
        auth_file = Path(source_env.get("CODEX_AUTH_FILE", str(Path.home() / ".codex/auth.json")))
        if not auth_file.exists() and not source_env.get("CODEX_API_KEY"):
            raise PreflightError("Codex auth required but no auth.json or CODEX_API_KEY found")
        checks.append({"check": "codex_auth", "status": "pass"})

    if spec.get("require_rclone", False):
        if not shutil.which("rclone"):
            raise PreflightError("rclone required but not found in PATH")
        checks.append({"check": "rclone", "status": "pass"})

    if spec.get("require_harness_integrity_key", False):
        raw_integrity_key = str(
            source_env.get("GETINFO_HARNESS_INTEGRITY_KEY") or ""
        ).strip()
        if not raw_integrity_key:
            raise PreflightError(
                "GETINFO_HARNESS_INTEGRITY_KEY is required for governed research"
            )
        try:
            integrity_key = bytes.fromhex(raw_integrity_key)
        except ValueError:
            integrity_key = raw_integrity_key.encode("utf-8")
        if len(integrity_key) < 32:
            raise PreflightError(
                "GETINFO_HARNESS_INTEGRITY_KEY must contain at least 32 bytes"
            )
        checks.append({"check": "harness_integrity_key", "status": "pass"})

    model_routes = spec.get("require_model_routes") or []
    if model_routes and not isinstance(model_routes, list):
        raise PreflightError("require_model_routes must be a list")
    if model_routes and dry_run:
        checks.append({"check": "model_routes", "status": "skipped_dry_run"})
    elif model_routes:
        route_checker = model_route_check_fn or _check_model_route
        route_results: list[dict[str, Any]] = []
        for requirement in model_routes:
            if not isinstance(requirement, dict):
                raise PreflightError("model route requirement must be a mapping")
            result = route_checker(
                root=root,
                source_env=source_env,
                requirement=requirement,
            )
            if result.get("status") != "pass":
                agent_id = str(result.get("agent_id") or requirement.get("agent_id") or "unknown")
                blockers = ",".join(str(item) for item in result.get("blockers") or ["unavailable"])
                raise PreflightError(
                    f"required model route unavailable for {agent_id}: {blockers}"
                )
            route_results.append(result)
        checks.append(
            {"check": "model_routes", "status": "pass", "details": route_results}
        )

    if spec.get("require_storage_guard", False):
        runtime_home = Path(source_env.get("GETINFO_HOME") or root)
        size_collector = path_size_fn or collect_runtime_path_sizes
        guard = (storage_guard_fn or evaluate_storage_guard)(
            runtime_home,
            env=source_env,
            path_sizes=size_collector(runtime_home),
        )
        failed = [item for item in guard.get("checks", []) if item.get("status") == "fail"]
        if guard.get("status") != "pass" or failed:
            summary = "; ".join(
                f"{item.get('id')}: {item.get('reason') or 'failed'}" for item in failed
            )
            raise PreflightError(f"storage guard failed: {summary or 'unknown storage failure'}")
        checks.append(
            {
                "check": "storage_guard",
                "status": "pass",
                "details": guard.get("checks", []),
            }
        )

    return checks
