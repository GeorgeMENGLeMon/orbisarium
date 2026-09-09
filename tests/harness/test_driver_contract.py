from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path

import pytest

from getinfo.harness.capabilities import (
    CapabilityRequirements,
    CostEstimate,
    ModelCapabilities,
    ModelRequest,
    ModelResponse,
    ProviderHealth,
    RoutingPolicy,
)
from getinfo.harness.drivers import ModelRegistry, load_capability_route


@dataclass
class _FakeDriver:
    declared_capabilities: ModelCapabilities
    health: ProviderHealth
    cost: CostEstimate

    def capabilities(self) -> ModelCapabilities:
        return self.declared_capabilities

    def generate_json(self, request: ModelRequest) -> ModelResponse:
        return ModelResponse(
            status="completed",
            provider=self.declared_capabilities.provider,
            model=self.declared_capabilities.model,
            output={"answer": "ok"},
        )

    def healthcheck(self) -> ProviderHealth:
        return self.health

    def estimate(self, request: ModelRequest) -> CostEstimate:
        return self.cost


def _capabilities(
    *,
    provider: str,
    model: str,
    reasoning: str,
    tools: frozenset[str] = frozenset(),
    vision: bool = False,
    image_generation: bool = False,
) -> ModelCapabilities:
    return ModelCapabilities(
        provider=provider,
        model=model,
        reasoning_tier=reasoning,
        structured_output=True,
        tools=tools,
        multimodal=vision,
        vision_input=vision,
        image_generation=image_generation,
        context_tokens=200_000,
    )


def _health(provider: str, model: str, *, status: str = "available") -> ProviderHealth:
    return ProviderHealth(
        provider=provider,
        model=model,
        status=status,
        checked_at="2026-07-11T00:00:00+00:00",
        recent_success_rate=1.0 if status == "available" else None,
    )


def _cost(provider: str, model: str, amount: float | None = 0.1) -> CostEstimate:
    return CostEstimate(
        provider=provider,
        model=model,
        estimated_input_tokens=100,
        estimated_output_tokens=100,
        estimated_cost_usd=amount,
        confidence="estimate",
        basis="test",
    )


def test_completed_response_cannot_claim_deterministic_fallback() -> None:
    with pytest.raises(ValueError, match="fallback"):
        ModelResponse(
            status="completed",
            provider="fake",
            model="fake-model",
            output={"answer": "fallback prose"},
            fallback_used=True,
        )


def test_single_strong_model_route_satisfies_cognitive_workflow() -> None:
    weak = _FakeDriver(
        _capabilities(
            provider="cheap",
            model="cheap-model",
            reasoning="mid",
        ),
        _health("cheap", "cheap-model"),
        _cost("cheap", "cheap-model", 0.01),
    )
    strong = _FakeDriver(
        _capabilities(
            provider="strong",
            model="frontier-model",
            reasoning="xhigh",
            tools=frozenset({"web_search", "filesystem", "shell"}),
            vision=True,
        ),
        _health("strong", "frontier-model"),
        _cost("strong", "frontier-model", 0.5),
    )
    registry = ModelRegistry((weak, strong))

    route = registry.select(
        CapabilityRequirements(
            minimum_reasoning_tier="high",
            requires_structured_output=True,
            requires_tools=frozenset({"web_search", "filesystem"}),
            requires_multimodal=True,
            requires_vision_input=True,
            minimum_context_tokens=128_000,
        ),
        RoutingPolicy(
            preferred_providers=("strong", "cheap"),
            allow_configured_health=False,
        ),
    )

    assert route.status == "selected"
    assert route.driver is strong
    assert route.capabilities == strong.declared_capabilities
    assert route.blockers == ()


def test_router_never_silently_substitutes_incompatible_model() -> None:
    registry = ModelRegistry(
        (
            _FakeDriver(
                _capabilities(
                    provider="text_only",
                    model="text-model",
                    reasoning="high",
                ),
                _health("text_only", "text-model"),
                _cost("text_only", "text-model"),
            ),
        )
    )

    route = registry.select(
        CapabilityRequirements(
            minimum_reasoning_tier="high",
            requires_vision_input=True,
            requires_image_generation=True,
        ),
        RoutingPolicy(preferred_providers=("text_only",)),
    )

    assert route.status == "blocked"
    assert route.driver is None
    assert "vision_input" in route.blockers
    assert "image_generation" in route.deferred_capabilities


def test_router_rejects_unavailable_and_over_budget_drivers() -> None:
    unavailable = _FakeDriver(
        _capabilities(
            provider="unavailable",
            model="model-a",
            reasoning="xhigh",
        ),
        _health("unavailable", "model-a", status="unavailable"),
        _cost("unavailable", "model-a", 0.1),
    )
    expensive = _FakeDriver(
        _capabilities(
            provider="expensive",
            model="model-b",
            reasoning="xhigh",
        ),
        _health("expensive", "model-b"),
        _cost("expensive", "model-b", 10.0),
    )
    registry = ModelRegistry((unavailable, expensive))

    route = registry.select(
        CapabilityRequirements(minimum_reasoning_tier="high"),
        RoutingPolicy(
            preferred_providers=("unavailable", "expensive"),
            max_estimated_cost_usd=1.0,
        ),
        request=ModelRequest(
            request_id="request_budget",
            agent_id="critic",
            prompt="Return JSON.",
            output_schema={"type": "object"},
        ),
    )

    assert route.status == "blocked"
    assert route.driver is None
    assert "provider_unavailable" in route.blockers
    assert "estimated_cost_exceeds_policy" in route.blockers


def test_router_rejects_unknown_cost_when_budget_is_strict() -> None:
    driver = _FakeDriver(
        _capabilities(provider="unknown_cost", model="model-a", reasoning="xhigh"),
        _health("unknown_cost", "model-a"),
        _cost("unknown_cost", "model-a", None),
    )

    route = ModelRegistry((driver,)).select(
        CapabilityRequirements(minimum_reasoning_tier="high"),
        RoutingPolicy(max_estimated_cost_usd=1.0),
        request=ModelRequest(
            request_id="unknown_cost",
            agent_id="critic",
            prompt="Return JSON.",
            output_schema={"type": "object"},
        ),
    )

    assert route.status == "blocked"
    assert "unknown_cost" in route.blockers


def test_strict_budget_cannot_be_bypassed_by_omitting_request() -> None:
    driver = _FakeDriver(
        _capabilities(provider="budgeted", model="model-a", reasoning="xhigh"),
        _health("budgeted", "model-a"),
        _cost("budgeted", "model-a", 0.1),
    )

    route = ModelRegistry((driver,)).select(
        CapabilityRequirements(minimum_reasoning_tier="high"),
        RoutingPolicy(max_estimated_cost_usd=1.0),
        request=None,
    )

    assert route.status == "blocked"
    assert "cost_estimate_requires_request" in route.blockers


def test_no_escalation_policy_does_not_use_unlisted_provider() -> None:
    unavailable = _FakeDriver(
        _capabilities(provider="preferred", model="model-a", reasoning="xhigh"),
        _health("preferred", "model-a", status="unavailable"),
        _cost("preferred", "model-a"),
    )
    fallback = _FakeDriver(
        _capabilities(provider="fallback", model="model-b", reasoning="xhigh"),
        _health("fallback", "model-b"),
        _cost("fallback", "model-b"),
    )

    route = ModelRegistry((unavailable, fallback)).select(
        CapabilityRequirements(minimum_reasoning_tier="high"),
        RoutingPolicy(
            preferred_providers=("preferred",),
            allow_escalation=False,
        ),
    )

    assert route.status == "blocked"
    assert "escalation_disabled" in route.blockers


def test_registry_loads_declared_driver_capabilities_from_config(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "agents.json"
    config_path.write_text(
        json.dumps(
            {
                "model_drivers": {
                    "cpa_primary": {
                        "adapter": "cpa",
                        "provider": "cpa_chatgpt",
                        "model": "gpt-frontier",
                        "api_style": "auto",
                        "reasoning_tier": "xhigh",
                        "context_tokens": 300000,
                        "tools": ["web_search"],
                        "vision_input": True,
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    registry = ModelRegistry.from_config(
        config_path,
        env={"CPA_API_KEY": "test-key"},
    )

    assert len(registry.drivers) == 1
    capabilities = registry.drivers[0].capabilities()
    assert capabilities.provider == "cpa_chatgpt"
    assert capabilities.reasoning_tier == "xhigh"
    assert capabilities.tools == frozenset({"web_search"})
    assert capabilities.vision_input is True


def test_registry_applies_agent_specific_model_route(tmp_path: Path) -> None:
    config_path = tmp_path / "agents.json"
    config_path.write_text(
        json.dumps(
            {
                "model_drivers": {
                    "cpa_primary": {
                        "adapter": "cpa",
                        "provider": "cpa_chatgpt",
                        "model": "base-model",
                        "reasoning_tier": "high",
                        "context_tokens": 200000,
                    }
                },
                "agents": {
                    "critic": {
                        "provider": "cpa_chatgpt",
                        "model": "critic-model",
                        "api_style": "chat_completions",
                        "capabilities": {
                            "reasoning_tier": "mid",
                            "context_tokens": 120000,
                            "tools": [],
                            "vision_input": False,
                        },
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    registry = ModelRegistry.from_config(
        config_path,
        env={
            "CPA_API_KEY": "test-key",
            "CPA_BASE_URL": "https://cpa.example/v1",
        },
        agent_id="critic",
    )

    assert len(registry.drivers) == 1
    capabilities = registry.drivers[0].capabilities()
    assert capabilities.model == "critic-model"
    assert capabilities.reasoning_tier == "mid"
    assert capabilities.context_tokens == 120000


def test_registry_rejects_model_override_without_capability_declaration(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "agents.json"
    config_path.write_text(
        json.dumps(
            {
                "model_drivers": {
                    "cpa_primary": {
                        "adapter": "cpa",
                        "provider": "cpa_chatgpt",
                        "model": "base-model",
                        "reasoning_tier": "xhigh",
                        "context_tokens": 200000,
                    }
                },
                "agents": {
                    "mid_worker": {
                        "provider": "cpa_chatgpt",
                        "model": "different-model",
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="explicit capabilities"):
        ModelRegistry.from_config(
            config_path,
            env={
                "CPA_API_KEY": "test-key",
                "CPA_BASE_URL": "https://cpa.example/v1",
            },
            agent_id="mid_worker",
        )


def test_registry_applies_only_declared_operator_model_override(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "agents.json"
    config_path.write_text(
        json.dumps(
            {
                "model_drivers": {
                    "cpa_primary": {
                        "adapter": "cpa",
                        "provider": "cpa_chatgpt",
                        "model": "base-model",
                        "reasoning_tier": "xhigh",
                        "context_tokens": 200000,
                    }
                },
                "operator_model_overrides": {
                    "cpa_chatgpt": {
                        "env": "GETINFO_CPA_MODEL",
                        "models": {
                            "operator-model": {
                                "reasoning_tier": "mid",
                                "context_tokens": 120000,
                                "tools": [],
                                "vision_input": False,
                            }
                        },
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    registry = ModelRegistry.from_config(
        config_path,
        env={
            "CPA_API_KEY": "test-key",
            "CPA_BASE_URL": "https://cpa.example/v1",
            "GETINFO_CPA_MODEL": "operator-model",
        },
    )

    capabilities = registry.drivers[0].capabilities()
    assert capabilities.model == "operator-model"
    assert capabilities.reasoning_tier == "mid"
    assert capabilities.context_tokens == 120000


def test_registry_rejects_undeclared_operator_model_override(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "agents.json"
    config_path.write_text(
        json.dumps(
            {
                "model_drivers": {
                    "cpa_primary": {
                        "adapter": "cpa",
                        "provider": "cpa_chatgpt",
                        "model": "base-model",
                        "reasoning_tier": "xhigh",
                        "context_tokens": 200000,
                    }
                },
                "operator_model_overrides": {
                    "cpa_chatgpt": {
                        "env": "GETINFO_CPA_MODEL",
                        "models": {},
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="undeclared operator model override"):
        ModelRegistry.from_config(
            config_path,
            env={
                "CPA_API_KEY": "test-key",
                "CPA_BASE_URL": "https://cpa.example/v1",
                "GETINFO_CPA_MODEL": "unknown-model",
            },
        )


def test_agent_route_wins_over_global_debug_model_and_keeps_max_effort(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "agents.json"
    config_path.write_text(
        json.dumps(
            {
                "model_drivers": {
                    "cpa_primary": {
                        "adapter": "cpa",
                        "provider": "cpa_chatgpt",
                        "model": "gpt-5.6-sol",
                        "reasoning_tier": "xhigh",
                        "reasoning_effort": "xhigh",
                        "context_tokens": 200000,
                    }
                },
                "model_usage_policy": {
                    "debug_only_models": ["gpt-5.3-codex-spark"],
                    "debug_agent_ids": ["runtime_debug_agent"],
                },
                "operator_model_overrides": {
                    "cpa_chatgpt": {
                        "env": "GETINFO_CPA_MODEL",
                        "models": {
                            "gpt-5.3-codex-spark": {
                                "reasoning_tier": "mid",
                                "reasoning_effort": "high",
                                "context_tokens": 200000,
                                "tools": [],
                                "vision_input": False,
                            }
                        },
                    }
                },
                "agents": {
                    "final_synthesis_critic": {
                        "provider": "cpa_chatgpt",
                        "model": "gpt-5.6-sol",
                        "reasoning_effort": "max",
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    registry = ModelRegistry.from_config(
        config_path,
        env={
            "CPA_API_KEY": "test-key",
            "CPA_BASE_URL": "https://cpa.example/v1",
            "GETINFO_CPA_MODEL": "gpt-5.3-codex-spark",
        },
        agent_id="final_synthesis_critic",
    )

    driver = registry.drivers[0]
    assert driver.capabilities().model == "gpt-5.6-sol"
    assert driver.capabilities().reasoning_tier == "xhigh"
    assert driver.reasoning_effort == "max"


def test_registry_rejects_debug_only_model_for_research_agent(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "agents.json"
    config_path.write_text(
        json.dumps(
            {
                "model_drivers": {
                    "cpa_primary": {
                        "adapter": "cpa",
                        "provider": "cpa_chatgpt",
                        "model": "gpt-5.6-sol",
                        "reasoning_tier": "xhigh",
                        "context_tokens": 200000,
                    }
                },
                "model_usage_policy": {
                    "debug_only_models": ["gpt-5.3-codex-spark"],
                    "debug_agent_ids": ["runtime_debug_agent"],
                },
                "agents": {
                    "paper_research_agent": {
                        "provider": "cpa_chatgpt",
                        "model": "gpt-5.3-codex-spark",
                        "capabilities": {
                            "reasoning_tier": "mid",
                            "context_tokens": 200000,
                        },
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="debug-only model"):
        ModelRegistry.from_config(
            config_path,
            env={
                "CPA_API_KEY": "test-key",
                "CPA_BASE_URL": "https://cpa.example/v1",
            },
            agent_id="paper_research_agent",
        )


def test_registry_rejects_debug_only_operator_override_without_debug_agent(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "agents.json"
    config_path.write_text(
        json.dumps(
            {
                "model_drivers": {
                    "cpa_primary": {
                        "adapter": "cpa",
                        "provider": "cpa_chatgpt",
                        "model": "gpt-5.6-sol",
                        "reasoning_tier": "xhigh",
                        "context_tokens": 200000,
                    }
                },
                "model_usage_policy": {
                    "debug_only_models": ["gpt-5.3-codex-spark"],
                    "debug_agent_ids": ["runtime_debug_agent"],
                },
                "operator_model_overrides": {
                    "cpa_chatgpt": {
                        "env": "GETINFO_CPA_MODEL",
                        "models": {
                            "gpt-5.3-codex-spark": {
                                "reasoning_tier": "mid",
                                "context_tokens": 200000,
                            }
                        },
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="debug-only model"):
        ModelRegistry.from_config(
            config_path,
            env={
                "CPA_API_KEY": "test-key",
                "CPA_BASE_URL": "https://cpa.example/v1",
                "GETINFO_CPA_MODEL": "gpt-5.3-codex-spark",
            },
        )


def test_production_research_agents_keep_spark_debug_only() -> None:
    config = json.loads(Path("config/research-agents.yaml").read_text(encoding="utf-8"))
    policy = config["model_usage_policy"]
    debug_models = set(policy["debug_only_models"])
    debug_agents = set(policy["debug_agent_ids"])
    agents = config["agents"]

    assert {agents[agent_id]["model"] for agent_id in debug_agents} == {
        "gpt-5.3-codex-spark"
    }
    for agent_id, route in agents.items():
        if agent_id not in debug_agents:
            assert route.get("model") not in debug_models
    for agent_id in (
        "critic_orchestrator_agent",
        "final_synthesis_critic",
        "expert_lens_cross_debate_critic",
        "research_do_orchestrator_agent",
    ):
        assert agents[agent_id]["model"] == "gpt-5.6-sol"
        assert agents[agent_id]["reasoning_effort"] == "max"


def test_declared_single_strong_route_is_executable_by_real_driver_config(
    tmp_path: Path,
) -> None:
    config_path = Path("config/research-agents.yaml")
    requirements = load_capability_route(config_path, "single_strong_model")
    registry = ModelRegistry.from_config(
        config_path,
        env={"GETINFO_CODEX_READY": "1", "PATH": "/usr/local/bin"},
    )

    route = registry.select(
        requirements,
        RoutingPolicy(
            preferred_providers=("codex",),
            allow_configured_health=True,
        ),
    )

    assert route.status == "selected"
    assert route.capabilities is not None
    assert route.capabilities.provider == "codex"
    image_path = tmp_path / "synthetic.png"
    image_path.write_bytes(b"synthetic-image-fixture")
    calls: list[dict[str, object]] = []

    def transport(
        prompt,
        *,
        timeout,
        model,
        output_schema,
        reasoning_tier,
        image_paths,
        env,
    ):
        calls.append(
            {
                "model": model,
                "reasoning_tier": reasoning_tier,
                "image_paths": image_paths,
            }
        )
        return {
            "provider": "codex",
            "model": model,
            "json": {"status": "ok"},
        }

    assert route.driver is not None
    route.driver.transport = transport
    response = route.driver.generate_json(
        ModelRequest(
            request_id="single_strong_execution",
            agent_id="critic",
            prompt="Read the supplied public fixture and return JSON.",
            output_schema={
                "type": "object",
                "required": ["status"],
                "properties": {"status": {"const": "ok"}},
            },
            tools=frozenset({"filesystem", "shell"}),
            image_paths=(str(image_path),),
        )
    )

    assert response.status == "completed"
    assert calls == [
        {
            "model": "gpt-5.6-sol",
            "reasoning_tier": "xhigh",
            "image_paths": (str(image_path),),
        }
    ]


def test_basic_json_receipt_cannot_authorize_unverified_strong_capabilities(
    tmp_path: Path,
) -> None:
    from getinfo.harness.adapters.cpa import CpaDriver
    from getinfo.harness.traces import ProviderHealthReceiptStore

    store = ProviderHealthReceiptStore(tmp_path / "health.json")
    driver = CpaDriver(
        model="frontier",
        reasoning_tier="xhigh",
        tools=frozenset({"filesystem", "shell"}),
        vision_input=True,
        env={
            "CPA_API_KEY": "test-key",
            "CPA_BASE_URL": "https://cpa.example/v1",
        },
        health_store=store,
    )
    store.record(
        ModelResponse(
            status="completed",
            provider="cpa_chatgpt",
            model="frontier",
            output={"status": "ok"},
        ),
        binding=driver.health_binding,
    )

    route = ModelRegistry((driver,)).select(
        CapabilityRequirements(
            minimum_reasoning_tier="high",
            requires_tools=frozenset({"filesystem", "shell"}),
            requires_vision_input=True,
        ),
        RoutingPolicy(preferred_providers=("cpa_chatgpt",)),
    )

    assert route.status == "blocked"
    assert "unverified_capability:vision_input" in route.blockers
    assert "unverified_capability:tool:filesystem" in route.blockers


def test_explicit_synthetic_probe_can_revalidate_unverified_capabilities(
    tmp_path: Path,
) -> None:
    from getinfo.harness.adapters.cpa import CpaDriver
    from getinfo.harness.traces import ProviderHealthReceiptStore

    store = ProviderHealthReceiptStore(tmp_path / "health.json")
    driver = CpaDriver(
        model="frontier",
        reasoning_tier="xhigh",
        tools=frozenset({"filesystem", "shell"}),
        vision_input=True,
        env={
            "CPA_API_KEY": "test-key",
            "CPA_BASE_URL": "https://cpa.example/v1",
        },
        health_store=store,
    )
    store.record(
        ModelResponse(
            status="failed",
            provider="cpa_chatgpt",
            model="frontier",
            error_type="conformance_proof_failed",
        ),
        binding=driver.health_binding,
    )
    requirements = CapabilityRequirements(
        minimum_reasoning_tier="high",
        requires_tools=frozenset({"filesystem", "shell"}),
        requires_vision_input=True,
    )
    policy = RoutingPolicy(
        preferred_providers=("cpa_chatgpt",),
        allow_degraded_health=True,
        allow_unverified_capability_probe=True,
    )
    ordinary_request = ModelRequest(
        request_id="ordinary",
        agent_id="critic",
        prompt="Analyze production evidence.",
        output_schema={"type": "object"},
    )
    synthetic_request = ModelRequest(
        request_id="synthetic",
        agent_id="provider_smoke",
        prompt="Inspect a synthetic fixture.",
        output_schema={"type": "object"},
        metadata={
            "synthetic_input": True,
            "conformance_proof": {"expected_output": {"status": "ok"}},
        },
    )

    ordinary = ModelRegistry((driver,)).select(
        requirements,
        policy,
        request=ordinary_request,
    )
    synthetic = ModelRegistry((driver,)).select(
        requirements,
        policy,
        request=synthetic_request,
    )

    assert ordinary.status == "blocked"
    assert "unverified_capability:vision_input" in ordinary.blockers
    assert synthetic.status == "selected"
    assert synthetic.driver is driver


def test_sub2api_catalog_separates_discovery_from_live_capability() -> None:
    config = json.loads(Path("config/models.yaml").read_text(encoding="utf-8"))
    catalog = config["sub2api_openai_oauth_catalog"]
    text_models = {
        item["model"]: item["probe_status"]
        for item in catalog["text_generation"]
    }

    assert text_models["gpt-5.6-sol"] == "live_generation_passed"
    assert text_models["gpt-5.3-codex-spark"] == "live_generation_passed"
    assert text_models["codex-auto-review"] == "live_generation_passed"
    assert catalog["image_generation"] == [
        {
            "model": "gpt-image-2",
            "discovery_status": "listed_by_models_endpoint",
            "probe_status": "blocked_group_capability",
            "blocker": "Image generation is not enabled for this group",
            "routing_rule": (
                "Do not advertise or route image generation until a live image "
                "payload probe succeeds."
            ),
        }
    ]
