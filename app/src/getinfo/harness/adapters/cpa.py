from __future__ import annotations

import os
import base64
import json
import mimetypes
from pathlib import Path
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any

from getinfo.harness.adapters.common import (
    chat_completion_output_text,
    classify_provider_error,
    extract_json_object,
    heuristic_estimate,
    openai_output_text,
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
from getinfo.utils import utc_now
from getinfo.harness.traces import ProviderHealthReceiptStore, provider_binding_hash
from getinfo.harness.reasoning_policy import enforce_model_reasoning_effort


CpaTransport = Callable[..., dict[str, Any]]
_REASONING_EFFORTS = {"none", "minimal", "low", "medium", "high", "xhigh", "max"}
def call_cpa_transport(
    prompt: str,
    *,
    timeout: float,
    model: str,
    api_style: str = "auto",
    reasoning_effort: str | None = None,
    output_schema: dict[str, Any] | None = None,
    strict_output_schema: bool = False,
    image_paths: tuple[str, ...] = (),
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    values = dict(os.environ if env is None else env)
    test_runtime = values.get("GETINFO_ENV", "").strip().lower() == "test"
    test_network_allowed = values.get(
        "GETINFO_ALLOW_TEST_PROVIDER_NETWORK", ""
    ).strip().lower() in {"1", "true", "yes", "on"}
    if test_runtime and not test_network_allowed:
        raise RuntimeError("test_network_disabled")
    api_key = values.get("GETINFO_CPA_API_KEY") or values.get("CPA_API_KEY")
    base_url = (
        values.get("GETINFO_CPA_BASE_URL") or values.get("CPA_BASE_URL") or ""
    ).rstrip("/")
    if not api_key:
        raise RuntimeError("missing_credentials")
    if not base_url:
        raise RuntimeError("missing_base_url")

    image_data_urls: list[str] = []
    for raw_path in image_paths:
        path = Path(raw_path)
        mime_type = mimetypes.guess_type(path.name)[0] or "image/png"
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        image_data_urls.append(f"data:{mime_type};base64,{encoded}")

    def request(endpoint: str, body: dict[str, Any]) -> dict[str, Any]:
        http_request = urllib.request.Request(
            f"{base_url}/{endpoint}",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(http_request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8", errors="ignore"))
        return payload if isinstance(payload, dict) else {}

    def responses() -> dict[str, Any]:
        input_content: list[dict[str, Any]] = [
            {"type": "input_text", "text": prompt}
        ]
        input_content.extend(
            {"type": "input_image", "image_url": data_url}
            for data_url in image_data_urls
        )
        body: dict[str, Any] = {
            "model": model,
            "input": [{"role": "user", "content": input_content}],
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "getinfo_agent_output",
                    "schema": output_schema,
                    "strict": strict_output_schema,
                }
                if output_schema
                else {"type": "json_object"}
            },
        }
        if reasoning_effort:
            body["reasoning"] = {"effort": reasoning_effort}
        payload = request("responses", body)
        text = openai_output_text(payload)
        return {
            "provider": "cpa_chatgpt",
            "model": model,
            "api_style": "responses",
            "raw_text": text,
            "json": extract_json_object(text),
            "request_id": payload.get("id"),
            "usage": payload.get("usage"),
        }

    def chat_completions() -> dict[str, Any]:
        content: str | list[dict[str, Any]] = prompt
        if image_data_urls:
            content = [{"type": "text", "text": prompt}]
            content.extend(
                {
                    "type": "image_url",
                    "image_url": {"url": data_url},
                }
                for data_url in image_data_urls
            )
        body: dict[str, Any] = {
            "model": model,
            "messages": [{"role": "user", "content": content}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "getinfo_agent_output",
                    "schema": output_schema,
                    "strict": strict_output_schema,
                },
            }
            if output_schema
            else {"type": "json_object"},
        }
        if reasoning_effort:
            body["reasoning_effort"] = reasoning_effort
        payload = request("chat/completions", body)
        text = chat_completion_output_text(payload)
        return {
            "provider": "cpa_chatgpt",
            "model": model,
            "api_style": "chat_completions",
            "raw_text": text,
            "json": extract_json_object(text),
            "request_id": payload.get("id"),
            "usage": payload.get("usage"),
        }

    normalized_style = str(api_style or "auto").strip().lower()
    if normalized_style == "responses":
        return responses()
    if normalized_style in {"chat", "chat_completions", "chat-completions"}:
        return chat_completions()
    try:
        return responses()
    except urllib.error.HTTPError as exc:
        if exc.code not in {400, 404}:
            raise
    return chat_completions()


class CpaDriver:
    def __init__(
        self,
        *,
        model: str,
        api_style: str = "auto",
        reasoning_tier: ReasoningTier = "xhigh",
        reasoning_effort: str | None = None,
        context_tokens: int = 200_000,
        tools: frozenset[str] = frozenset(),
        vision_input: bool = False,
        strict_output_schema: bool = False,
        env: Mapping[str, str] | None = None,
        transport: CpaTransport | None = None,
        health_store: ProviderHealthReceiptStore | None = None,
        pricing: Mapping[str, Any] | None = None,
    ) -> None:
        self.model = model
        self.api_style = api_style
        self.reasoning_tier = reasoning_tier
        self.reasoning_effort = str(reasoning_effort or reasoning_tier).strip().lower()
        if self.reasoning_effort == "mid":
            self.reasoning_effort = "medium"
        if self.reasoning_effort not in _REASONING_EFFORTS:
            raise ValueError(f"unsupported CPA reasoning effort: {self.reasoning_effort}")
        self.reasoning_effort = enforce_model_reasoning_effort(
            self.model,
            self.reasoning_effort,
        )
        self.context_tokens = context_tokens
        self.tools = tools
        self.vision_input = vision_input
        self.strict_output_schema = bool(strict_output_schema)
        self.env = dict(os.environ if env is None else env)
        self.transport = transport or call_cpa_transport
        self.health_store = health_store
        self.pricing = dict(pricing or {})
        self.health_binding = provider_binding_hash(
            {
                "provider": "cpa_chatgpt",
                "model": self.model,
                "endpoint": self.env.get("GETINFO_CPA_BASE_URL")
                or self.env.get("CPA_BASE_URL")
                or "",
                "runtime_profile": self.env.get("GETINFO_RUNTIME_PROFILE", ""),
                "api_style": self.api_style,
                "reasoning_tier": self.reasoning_tier,
                "reasoning_effort": self.reasoning_effort,
                "context_tokens": self.context_tokens,
                "tools": sorted(self.tools),
                "vision_input": self.vision_input,
                "strict_output_schema": self.strict_output_schema,
            }
        )

    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            provider="cpa_chatgpt",
            model=self.model,
            reasoning_tier=self.reasoning_tier,
            structured_output=True,
            tools=self.tools,
            multimodal=self.vision_input,
            vision_input=self.vision_input,
            image_generation=False,
            context_tokens=self.context_tokens,
        )

    def healthcheck(self) -> ProviderHealth:
        has_key = bool(
            self.env.get("GETINFO_CPA_API_KEY")
            or self.env.get("CPA_API_KEY")
        )
        has_base_url = bool(
            self.env.get("GETINFO_CPA_BASE_URL")
            or self.env.get("CPA_BASE_URL")
        )
        configured = has_key and has_base_url
        error_type = None
        if not has_key:
            error_type = "missing_credentials"
        elif not has_base_url:
            error_type = "missing_base_url"
        if configured and self.health_store is not None:
            receipt = self.health_store.lookup(
                "cpa_chatgpt",
                self.model,
                binding=self.health_binding,
            )
            if receipt is not None:
                return receipt
        return ProviderHealth(
            provider="cpa_chatgpt",
            model=self.model,
            status="configured" if configured else "unavailable",
            checked_at=utc_now(),
            error_type=error_type,
        )

    def record_health(self, response: ModelResponse) -> None:
        if self.health_store is not None:
            self.health_store.record(response, binding=self.health_binding)

    def estimate(self, request: ModelRequest) -> CostEstimate:
        return heuristic_estimate(
            provider="cpa_chatgpt",
            model=self.model,
            request=request,
            pricing=self.pricing,
        )

    def generate_json(self, request: ModelRequest) -> ModelResponse:
        health = self.healthcheck()
        if health.status == "unavailable":
            return ModelResponse(
                status="blocked",
                provider="cpa_chatgpt",
                model=self.model,
                error_type=health.error_type,
            )
        try:
            transport_options: dict[str, Any] = {
                "timeout": request.timeout_seconds,
                "model": self.model,
                "api_style": self.api_style,
                "reasoning_effort": self.reasoning_effort,
                "output_schema": request.output_schema,
                "image_paths": request.image_paths,
                "env": self.env,
            }
            if self.strict_output_schema:
                transport_options["strict_output_schema"] = True
            response = self.transport(request.prompt, **transport_options)
        except Exception as exc:
            return ModelResponse(
                status="failed",
                provider="cpa_chatgpt",
                model=self.model,
                error_type=classify_provider_error(exc),
            )
        response["reasoning_effort"] = self.reasoning_effort
        return response_from_transport(
            provider="cpa_chatgpt",
            model=self.model,
            request=request,
            transport_response=response,
            pricing=self.pricing,
        )
