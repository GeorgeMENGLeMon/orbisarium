from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
from collections.abc import Mapping
from typing import Protocol, runtime_checkable

from getinfo.harness.capabilities import (
    CapabilityRequirements,
    CostEstimate,
    ModelCapabilities,
    ModelRequest,
    ModelResponse,
    ProviderHealth,
    RoutingPolicy,
)
from getinfo.utils import load_data
from getinfo.harness.traces import ProviderHealthReceiptStore


_REASONING_RANK = {"low": 0, "mid": 1, "high": 2, "xhigh": 3}


def required_capability_proofs(
    requirements: CapabilityRequirements,
) -> frozenset[str]:
    """Return capabilities that a live receipt must have exercised.

    Static declarations remain useful for candidate filtering. Once a driver
    has a live-smoke receipt, however, routing must not let a basic JSON probe
    authorize shell, filesystem, or vision work that the probe never tested.
    """

    proofs: set[str] = set()
    if requirements.requires_structured_output:
        proofs.add("structured_output")
    proofs.update(f"tool:{tool}" for tool in requirements.requires_tools)
    if requirements.requires_multimodal:
        proofs.add("multimodal")
    if requirements.requires_vision_input:
        proofs.add("vision_input")
    if requirements.requires_image_generation:
        proofs.add("image_generation")
    return frozenset(proofs)


def load_capability_route(
    config_path: str | Path,
    route_id: str,
) -> CapabilityRequirements:
    data = load_data(config_path)
    routes = data.get("capability_routes", {})
    raw = routes.get(route_id) if isinstance(routes, dict) else None
    if not isinstance(raw, dict):
        raise KeyError(f"unknown capability route: {route_id}")
    return CapabilityRequirements(
        minimum_reasoning_tier=str(raw.get("minimum_reasoning_tier", "high")),
        requires_structured_output=bool(raw.get("requires_structured_output", True)),
        requires_tools=frozenset(str(tool) for tool in raw.get("requires_tools", [])),
        requires_multimodal=bool(raw.get("requires_multimodal", False)),
        requires_vision_input=bool(raw.get("requires_vision_input", False)),
        requires_image_generation=bool(raw.get("requires_image_generation", False)),
        minimum_context_tokens=int(raw.get("minimum_context_tokens", 0)),
    )


@runtime_checkable
class ModelDriver(Protocol):
    def capabilities(self) -> ModelCapabilities: ...

    def generate_json(self, request: ModelRequest) -> ModelResponse: ...

    def healthcheck(self) -> ProviderHealth: ...

    def estimate(self, request: ModelRequest) -> CostEstimate: ...

    def record_health(self, response: ModelResponse) -> None: ...


@dataclass(frozen=True)
class ModelRoute:
    status: str
    driver: ModelDriver | None
    capabilities: ModelCapabilities | None
    health: ProviderHealth | None
    blockers: tuple[str, ...] = ()
    deferred_capabilities: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()


def _missing_capabilities(
    capabilities: ModelCapabilities,
    requirements: CapabilityRequirements,
) -> set[str]:
    missing: set[str] = set()
    if (
        _REASONING_RANK[capabilities.reasoning_tier]
        < _REASONING_RANK[requirements.minimum_reasoning_tier]
    ):
        missing.add("reasoning_tier")
    if requirements.requires_structured_output and not capabilities.structured_output:
        missing.add("structured_output")
    if not requirements.requires_tools <= capabilities.tools:
        missing.update(requirements.requires_tools - capabilities.tools)
    if requirements.requires_multimodal and not capabilities.multimodal:
        missing.add("multimodal")
    if requirements.requires_vision_input and not capabilities.vision_input:
        missing.add("vision_input")
    if requirements.requires_image_generation and not capabilities.image_generation:
        missing.add("image_generation")
    if capabilities.context_tokens < requirements.minimum_context_tokens:
        missing.add("context_tokens")
    return missing


class ModelRegistry:
    def __init__(
        self,
        drivers: tuple[ModelDriver, ...],
        *,
        config_revision: str | None = None,
    ) -> None:
        self.drivers = drivers
        revision = str(config_revision or "").strip()
        if not revision:
            capabilities = []
            for driver in drivers:
                item = driver.capabilities()
                capabilities.append(
                    {
                        "provider": item.provider,
                        "model": item.model,
                        "reasoning_tier": item.reasoning_tier,
                        "structured_output": item.structured_output,
                        "tools": sorted(item.tools),
                        "multimodal": item.multimodal,
                        "vision_input": item.vision_input,
                        "image_generation": item.image_generation,
                        "context_tokens": item.context_tokens,
                    }
                )
            encoded = json.dumps(
                capabilities,
                ensure_ascii=True,
                separators=(",", ":"),
                sort_keys=True,
            ).encode("utf-8")
            revision = f"registry-{hashlib.sha256(encoded).hexdigest()[:16]}"
        self.config_revision = revision

    @classmethod
    def from_config(
        cls,
        config_path: str | Path,
        *,
        env: Mapping[str, str] | None = None,
        agent_id: str | None = None,
    ) -> "ModelRegistry":
        """Build strict model drivers from declarative capability records.

        Capability declarations are routing inputs, not proof that a provider is
        reachable. Each driver still reports ``configured`` or ``available`` via
        its own healthcheck, and an explicit smoke call is required before a
        configured remote provider can be treated as working.
        """

        from getinfo.harness.adapters.codex_cli import CodexCliDriver
        from getinfo.harness.adapters.cpa import CpaDriver
        from getinfo.harness.adapters.deepseek import DeepSeekDriver
        from getinfo.harness.adapters.gemini import GeminiDriver
        from getinfo.harness.adapters.siliconflow import SiliconFlowDriver

        data = load_data(config_path)
        source_env = dict(os.environ if env is None else env)
        health_path = source_env.get("GETINFO_MODEL_HEALTH_FILE")
        health_store = (
            ProviderHealthReceiptStore(health_path) if health_path else None
        )
        agent_route: dict[str, object] = {}
        if agent_id:
            agents = data.get("agents", {})
            raw_agent = agents.get(agent_id) if isinstance(agents, dict) else None
            if isinstance(raw_agent, dict):
                agent_route = raw_agent
        agent_provider = str(agent_route.get("provider") or "").strip()
        usage_policy = data.get("model_usage_policy", {})
        usage_policy = usage_policy if isinstance(usage_policy, dict) else {}
        debug_only_models = {
            str(model)
            for model in usage_policy.get("debug_only_models", [])
            if str(model).strip()
        }
        debug_agent_ids = {
            str(value)
            for value in usage_policy.get("debug_agent_ids", [])
            if str(value).strip()
        }
        explicit_agent_model = str(agent_route.get("model") or "").strip()
        if (
            agent_id
            and explicit_agent_model in debug_only_models
            and agent_id not in debug_agent_ids
        ):
            raise ValueError(
                f"debug-only model {explicit_agent_model!r} is not allowed for agent {agent_id!r}"
            )
        raw_drivers = data.get("model_drivers", {})
        if not isinstance(raw_drivers, dict):
            raise ValueError("model_drivers must be a mapping")

        drivers: list[ModelDriver] = []
        for driver_id, raw in raw_drivers.items():
            if not isinstance(raw, dict):
                raise ValueError(f"model driver {driver_id!r} must be a mapping")
            if raw.get("enabled", True) is False:
                continue
            adapter = str(raw.get("adapter", "")).strip()
            provider = str(raw.get("provider", "")).strip()
            base_model = str(raw.get("model", "")).strip()
            model = base_model
            capability_source = raw
            if provider == "siliconflow":
                model = str(
                    source_env.get("GETINFO_SILICONFLOW_MODEL")
                    or source_env.get("SILICONFLOW_MODEL")
                    or model
                ).strip()
            if agent_provider == provider and agent_route.get("model"):
                model = str(agent_route["model"])
                if model != base_model:
                    declared = agent_route.get("capabilities")
                    if not isinstance(declared, dict):
                        raise ValueError(
                            f"agent {agent_id!r} overrides model {base_model!r} "
                            "without explicit capabilities"
                        )
                    capability_source = {**raw, **declared}
            override_policies = data.get("operator_model_overrides", {})
            provider_override = (
                override_policies.get(provider)
                if isinstance(override_policies, dict)
                else None
            )
            if isinstance(provider_override, dict) and not (
                agent_provider == provider and explicit_agent_model
            ):
                env_name = str(provider_override.get("env") or "").strip()
                operator_model = str(source_env.get(env_name) or "").strip()
                if operator_model:
                    declared_models = provider_override.get("models", {})
                    declared = (
                        declared_models.get(operator_model)
                        if isinstance(declared_models, dict)
                        else None
                    )
                    if not isinstance(declared, dict):
                        raise ValueError(
                            "undeclared operator model override: "
                            f"{provider}:{operator_model}"
                        )
                    model = operator_model
                    capability_source = {**raw, **declared}
            if model in debug_only_models and agent_id not in debug_agent_ids:
                raise ValueError(
                    f"debug-only model {model!r} is not allowed for agent {agent_id!r}"
                )
            if not adapter or not provider or not model:
                raise ValueError(
                    f"model driver {driver_id!r} requires adapter, provider, and model"
                )
            tools = frozenset(
                str(tool) for tool in capability_source.get("tools", [])
            )
            common = {
                "model": model,
                "reasoning_tier": str(
                    capability_source.get("reasoning_tier", "high")
                ),
                "context_tokens": int(
                    capability_source.get("context_tokens", 0)
                ),
                "env": source_env,
                "health_store": health_store,
                "pricing": raw.get("pricing") if isinstance(raw.get("pricing"), dict) else None,
            }
            if adapter == "cpa":
                if provider != "cpa_chatgpt":
                    raise ValueError(
                        f"model driver {driver_id!r} has incompatible CPA provider"
                    )
                driver = CpaDriver(
                    **common,
                    reasoning_effort=str(
                        agent_route.get("reasoning_effort")
                        or capability_source.get("reasoning_effort")
                        or raw.get("reasoning_effort")
                        or common["reasoning_tier"]
                    ),
                    api_style=str(
                        agent_route.get("api_style")
                        or raw.get("api_style", "auto")
                    ),
                    tools=tools,
                    vision_input=bool(
                        capability_source.get("vision_input", False)
                    ),
                )
            elif adapter == "gemini":
                driver = GeminiDriver(
                    **common,
                    provider=provider,
                    tools=tools,
                    vision_input=bool(
                        capability_source.get("vision_input", False)
                    ),
                )
            elif adapter == "deepseek":
                if provider != "deepseek":
                    raise ValueError(
                        f"model driver {driver_id!r} has incompatible DeepSeek provider"
                    )
                driver = DeepSeekDriver(
                    **common,
                    reasoning_effort=str(
                        agent_route.get("reasoning_effort")
                        or capability_source.get("reasoning_effort")
                        or raw.get("reasoning_effort")
                        or common["reasoning_tier"]
                    ),
                    tools=tools,
                )
            elif adapter == "siliconflow":
                if provider != "siliconflow":
                    raise ValueError(
                        f"model driver {driver_id!r} has incompatible SiliconFlow provider"
                    )
                driver = SiliconFlowDriver(
                    **common,
                    reasoning_effort=str(
                        agent_route.get("reasoning_effort")
                        or capability_source.get("reasoning_effort")
                        or raw.get("reasoning_effort")
                        or common["reasoning_tier"]
                    ),
                    tools=tools,
                )
            elif adapter == "codex_cli":
                if provider != "codex":
                    raise ValueError(
                        f"model driver {driver_id!r} has incompatible Codex provider"
                    )
                driver = CodexCliDriver(
                    **common,
                    tools=tools,
                    vision_input=bool(
                        capability_source.get("vision_input", False)
                    ),
                )
            else:
                raise ValueError(
                    f"model driver {driver_id!r} uses unsupported adapter {adapter!r}"
                )
            drivers.append(driver)
        return cls(tuple(drivers))

    def select(
        self,
        requirements: CapabilityRequirements,
        policy: RoutingPolicy,
        *,
        request: ModelRequest | None = None,
    ) -> ModelRoute:
        candidates: list[
            tuple[int, int, float, float, ModelDriver, ModelCapabilities, ProviderHealth]
        ] = []
        blockers: set[str] = set()
        deferred: set[str] = set()
        preferred = {
            provider: index
            for index, provider in enumerate(policy.preferred_providers)
        }
        for driver in self.drivers:
            capabilities = driver.capabilities()
            if policy.max_estimated_cost_usd is not None and request is None:
                blockers.add("cost_estimate_requires_request")
                continue
            if (
                policy.preferred_providers
                and not policy.allow_escalation
                and capabilities.provider not in policy.preferred_providers
            ):
                blockers.add("escalation_disabled")
                continue
            missing = _missing_capabilities(capabilities, requirements)
            if missing:
                blockers.update(missing)
                if "image_generation" in missing:
                    deferred.add("image_generation")
                continue
            health = driver.healthcheck()
            allowed_health = {"available"}
            if policy.allow_configured_health:
                allowed_health.add("configured")
            if policy.allow_degraded_health:
                allowed_health.add("degraded")
            if health.status not in allowed_health:
                blockers.add("provider_unavailable")
                continue
            if health.details.get("source") == "live_smoke_receipt":
                verified = frozenset(
                    str(item)
                    for item in health.details.get("verified_capabilities", [])
                )
                unverified = required_capability_proofs(requirements) - verified
                if unverified:
                    blockers.update(
                        f"unverified_capability:{item}" for item in unverified
                    )
                    continue
            estimate = driver.estimate(request) if request is not None else None
            if (
                estimate is not None
                and estimate.estimated_cost_usd is None
                and policy.max_estimated_cost_usd is not None
                and not policy.allow_unknown_cost
            ):
                blockers.add("unknown_cost")
                continue
            if (
                estimate is not None
                and estimate.estimated_cost_usd is not None
                and policy.max_estimated_cost_usd is not None
                and estimate.estimated_cost_usd > policy.max_estimated_cost_usd
            ):
                blockers.add("estimated_cost_exceeds_policy")
                continue
            provider_order = preferred.get(
                capabilities.provider,
                len(preferred),
            )
            health_order = 0 if health.status == "available" else 1
            success_order = -(health.recent_success_rate or 0.0)
            cost_order = (
                estimate.estimated_cost_usd
                if estimate is not None
                and estimate.estimated_cost_usd is not None
                else float("inf")
            )
            candidates.append(
                (
                    provider_order,
                    health_order,
                    success_order,
                    cost_order,
                    driver,
                    capabilities,
                    health,
                )
            )
        if not candidates:
            return ModelRoute(
                status="blocked",
                driver=None,
                capabilities=None,
                health=None,
                blockers=tuple(sorted(blockers or {"no_compatible_model"})),
                deferred_capabilities=tuple(sorted(deferred)),
            )
        selected = min(candidates, key=lambda item: item[:4])
        return ModelRoute(
            status="selected",
            driver=selected[4],
            capabilities=selected[5],
            health=selected[6],
            reasons=("capability_and_policy_match",),
        )
