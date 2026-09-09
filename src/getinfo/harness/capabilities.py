from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


ReasoningTier = Literal["low", "mid", "high", "xhigh"]
ResponseStatus = Literal["completed", "blocked", "failed"]
HealthStatus = Literal["available", "configured", "degraded", "unavailable"]


@dataclass(frozen=True)
class ModelCapabilities:
    provider: str
    model: str
    reasoning_tier: ReasoningTier
    structured_output: bool
    tools: frozenset[str] = frozenset()
    multimodal: bool = False
    vision_input: bool = False
    image_generation: bool = False
    context_tokens: int = 0

    def __post_init__(self) -> None:
        if not self.provider.strip() or not self.model.strip():
            raise ValueError("model capabilities require provider and model")
        if self.reasoning_tier not in {"low", "mid", "high", "xhigh"}:
            raise ValueError("invalid reasoning tier")
        if self.context_tokens < 0:
            raise ValueError("context tokens cannot be negative")
        if self.vision_input and not self.multimodal:
            raise ValueError("vision input capability requires multimodal support")


@dataclass(frozen=True)
class CapabilityRequirements:
    minimum_reasoning_tier: ReasoningTier
    requires_structured_output: bool = True
    requires_tools: frozenset[str] = frozenset()
    requires_multimodal: bool = False
    requires_vision_input: bool = False
    requires_image_generation: bool = False
    minimum_context_tokens: int = 0

    def __post_init__(self) -> None:
        if self.minimum_reasoning_tier not in {"low", "mid", "high", "xhigh"}:
            raise ValueError("invalid minimum reasoning tier")
        if self.minimum_context_tokens < 0:
            raise ValueError("minimum context tokens cannot be negative")


@dataclass(frozen=True)
class ModelRequest:
    request_id: str
    agent_id: str
    prompt: str
    output_schema: dict[str, Any]
    timeout_seconds: float = 120.0
    tools: frozenset[str] = frozenset()
    image_paths: tuple[str, ...] = ()
    no_content_log: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.request_id.strip() or not self.agent_id.strip():
            raise ValueError("model request requires request_id and agent_id")
        if not self.prompt.strip():
            raise ValueError("model request prompt cannot be empty")
        if self.timeout_seconds <= 0:
            raise ValueError("model request timeout must be positive")


@dataclass(frozen=True)
class ProviderUsage:
    request_id: str | None
    input_tokens: int
    output_tokens: int
    provider_reported_cost_usd: float | None = None
    configured_token_rate_estimate_usd: float | None = None

    def __post_init__(self) -> None:
        if self.input_tokens < 0 or self.output_tokens < 0:
            raise ValueError("provider usage token counts cannot be negative")
        for value in (
            self.provider_reported_cost_usd,
            self.configured_token_rate_estimate_usd,
        ):
            if value is not None and value < 0:
                raise ValueError("provider usage cost cannot be negative")


@dataclass(frozen=True)
class ModelResponse:
    status: ResponseStatus
    provider: str
    model: str
    output: dict[str, Any] | None = None
    fallback_used: bool = False
    error_type: str | None = None
    trace_id: str | None = None
    raw_content: None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    usage: ProviderUsage | None = None

    def __post_init__(self) -> None:
        if self.status == "completed":
            if self.fallback_used:
                raise ValueError("completed response cannot use fallback")
            if not isinstance(self.output, dict) or not self.output:
                raise ValueError("completed response requires structured output")
        elif self.output is not None:
            raise ValueError("blocked or failed response cannot carry output")


@dataclass(frozen=True)
class ProviderHealth:
    provider: str
    model: str
    status: HealthStatus
    checked_at: str
    error_type: str | None = None
    recent_success_rate: float | None = None
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class CostEstimate:
    provider: str
    model: str
    estimated_input_tokens: int
    estimated_output_tokens: int
    estimated_cost_usd: float | None
    confidence: Literal["exact", "estimate", "unknown"]
    basis: str


@dataclass(frozen=True)
class RoutingPolicy:
    preferred_providers: tuple[str, ...] = ()
    allow_configured_health: bool = False
    allow_degraded_health: bool = False
    allow_unverified_capability_probe: bool = False
    max_estimated_cost_usd: float | None = None
    allow_escalation: bool = True
    allow_unknown_cost: bool = False

    def __post_init__(self) -> None:
        if self.max_estimated_cost_usd is not None and self.max_estimated_cost_usd < 0:
            raise ValueError("maximum estimated cost cannot be negative")
