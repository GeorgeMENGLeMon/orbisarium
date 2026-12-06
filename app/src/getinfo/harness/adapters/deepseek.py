from __future__ import annotations

import json
import os
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any

from getinfo.harness.adapters.common import (
    chat_completion_output_text,
    classify_provider_error,
    extract_json_object,
    heuristic_estimate,
    response_from_transport,
)
from getinfo.harness.capabilities import (
    CostEstimate,
    ModelCapabilities,
    ModelRequest,
    ModelResponse,
    ProviderHealth,
    ReasoningTier,
)
from getinfo.harness.traces import ProviderHealthReceiptStore, provider_binding_hash
from getinfo.harness.reasoning_policy import deepseek_reasoning_effort
from getinfo.utils import utc_now


DeepSeekTransport = Callable[..., dict[str, Any]]
_REASONING_EFFORTS = {"none", "minimal", "low", "medium", "high", "xhigh", "max"}


def call_deepseek_transport(
    prompt: str,
    *,
    timeout: float,
    model: str,
    reasoning_effort: str | None = None,
    output_schema: dict[str, Any] | None = None,
    image_paths: tuple[str, ...] = (),
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    values = dict(os.environ if env is None else env)
    if image_paths:
        raise RuntimeError("deepseek_text_route_does_not_accept_images")
    test_runtime = values.get("GETINFO_ENV", "").strip().lower() == "test"
    test_network_allowed = values.get(
        "GETINFO_ALLOW_TEST_PROVIDER_NETWORK", ""
    ).strip().lower() in {"1", "true", "yes", "on"}
    if test_runtime and not test_network_allowed:
        raise RuntimeError("test_network_disabled")
    api_key = values.get("GETINFO_DEEPSEEK_API_KEY") or values.get("DEEPSEEK_API_KEY")
    if not api_key:
        raise RuntimeError("missing_credentials")
    base_url = (
        values.get("GETINFO_DEEPSEEK_BASE_URL")
        or values.get("DEEPSEEK_BASE_URL")
        or "https://api.deepseek.com"
    ).rstrip("/")
    body: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {"type": "json_object"},
        "thinking": {"type": "enabled"},
        "stream": False,
    }
    if reasoning_effort:
        body["reasoning_effort"] = reasoning_effort
    request = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8", errors="ignore"))
    text = chat_completion_output_text(payload)
    return {
        "provider": "deepseek",
        "model": model,
        "api_style": "chat_completions",
        "raw_text": text,
        "json": extract_json_object(text),
        "request_id": payload.get("id"),
        "usage": payload.get("usage"),
        "output_schema_requested": bool(output_schema),
    }


class DeepSeekDriver:
    def __init__(
        self,
        *,
        model: str,
        reasoning_tier: ReasoningTier = "high",
        reasoning_effort: str | None = None,
        context_tokens: int = 1_000_000,
        tools: frozenset[str] = frozenset(),
        env: Mapping[str, str] | None = None,
        transport: DeepSeekTransport | None = None,
        health_store: ProviderHealthReceiptStore | None = None,
        pricing: Mapping[str, Any] | None = None,
    ) -> None:
        self.model = model
        self.reasoning_tier = reasoning_tier
        self.reasoning_effort = str(reasoning_effort or reasoning_tier).strip().lower()
        if self.reasoning_effort == "mid":
            self.reasoning_effort = "medium"
        if self.reasoning_effort not in _REASONING_EFFORTS:
            raise ValueError(f"unsupported DeepSeek reasoning effort: {self.reasoning_effort}")
        self.reasoning_effort = deepseek_reasoning_effort(
            self.model,
            self.reasoning_effort,
        )
        self.reasoning_tier = "xhigh" if self.reasoning_effort == "max" else "high"
        self.context_tokens = context_tokens
        self.tools = tools
        self.env = dict(os.environ if env is None else env)
        self.transport = transport or call_deepseek_transport
        self.health_store = health_store
        self.pricing = dict(pricing or {})
        self.health_binding = provider_binding_hash(
            {
                "provider": "deepseek",
                "model": self.model,
                "endpoint": self.env.get("GETINFO_DEEPSEEK_BASE_URL")
                or self.env.get("DEEPSEEK_BASE_URL")
                or "https://api.deepseek.com",
                "runtime_profile": self.env.get("GETINFO_RUNTIME_PROFILE", ""),
                "reasoning_tier": self.reasoning_tier,
                "reasoning_effort": self.reasoning_effort,
            }
        )

    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            provider="deepseek",
            model=self.model,
            reasoning_tier=self.reasoning_tier,
            structured_output=True,
            tools=self.tools,
            multimodal=False,
            vision_input=False,
            image_generation=False,
            context_tokens=self.context_tokens,
        )

    def healthcheck(self) -> ProviderHealth:
        configured = bool(
            self.env.get("GETINFO_DEEPSEEK_API_KEY")
            or self.env.get("DEEPSEEK_API_KEY")
        )
        if configured and self.health_store is not None:
            receipt = self.health_store.lookup(
                "deepseek", self.model, binding=self.health_binding
            )
            if receipt is not None:
                return receipt
        return ProviderHealth(
            provider="deepseek",
            model=self.model,
            status="configured" if configured else "unavailable",
            checked_at=utc_now(),
            error_type=None if configured else "missing_credentials",
        )

    def record_health(self, response: ModelResponse) -> None:
        if self.health_store is not None:
            self.health_store.record(response, binding=self.health_binding)

    def estimate(self, request: ModelRequest) -> CostEstimate:
        return heuristic_estimate(
            provider="deepseek",
            model=self.model,
            request=request,
            pricing=self.pricing,
        )

    def generate_json(self, request: ModelRequest) -> ModelResponse:
        health = self.healthcheck()
        if health.status == "unavailable":
            return ModelResponse(
                status="blocked",
                provider="deepseek",
                model=self.model,
                error_type=health.error_type,
            )
        try:
            response = self.transport(
                request.prompt,
                timeout=request.timeout_seconds,
                model=self.model,
                reasoning_effort=self.reasoning_effort,
                output_schema=request.output_schema,
                image_paths=request.image_paths,
                env=self.env,
            )
        except Exception as exc:
            return ModelResponse(
                status="failed",
                provider="deepseek",
                model=self.model,
                error_type=classify_provider_error(exc),
            )
        response["reasoning_effort"] = self.reasoning_effort
        return response_from_transport(
            provider="deepseek",
            model=self.model,
            request=request,
            transport_response=response,
            pricing=self.pricing,
        )
