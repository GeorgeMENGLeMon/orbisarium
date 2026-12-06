"""Opt-in CPA/Agents SDK boundary for acceptance, not production model routing."""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Callable, Mapping
from urllib.parse import urlsplit

from agents import ModelSettings, OpenAIChatCompletionsModel, OpenAIResponsesModel
from openai import AsyncOpenAI, DefaultAsyncHttpxClient
from openai.types.shared import Reasoning


_PRIVATE_KEYS = {"authorization", "api_key", "apikey", "headers", "reasoning",
                 "reasoning_content", "chain_of_thought", "encrypted_content"}


def sanitize(value, *, secrets: tuple[str, ...] = ()):
    if isinstance(value, dict):
        return {k: sanitize(v, secrets=secrets) for k, v in value.items()
                if k.lower() not in _PRIVATE_KEYS}
    if isinstance(value, (list, tuple)):
        return [sanitize(v, secrets=secrets) for v in value]
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, "[REDACTED]")
    return value


def usage_metadata(usage):
    if usage is None:
        return None
    names = (("input_tokens", "output_tokens", "total_tokens") if hasattr(usage, "input_tokens")
             else ("prompt_tokens", "completion_tokens", "total_tokens"))
    values = [getattr(usage, name, None) for name in names]
    if any(type(value) is not int or value < 0 for value in values):
        return None
    return dict(zip(("inputTokens", "outputTokens", "totalTokens"), values),
                source="gateway_response", costUsd=None)


def proposal_verdict(proposals: list[dict], *, canonical_unchanged: bool):
    kinds = {proposal["kind"] for proposal in proposals}
    pending = all(p["state"] == "pending_approval" and not p["canonicalMutation"] for p in proposals)
    status = ("FAIL" if not pending or not canonical_unchanged else
              "PASS" if "research_connection" in kinds else "PARTIAL")
    return {"status": status, "proposalKinds": sorted(kinds), "allPending": pending,
            "canonicalStateUnchanged": canonical_unchanged}


@dataclass(frozen=True)
class CpaRuntimeConfig:
    model: str
    base_url: str = field(repr=False)
    api_key: str = field(repr=False)
    api_style: str = "chat_completions"
    reasoning_effort: str = "xhigh"

    def __post_init__(self):
        if self.api_style not in {"responses", "chat_completions"}:
            raise ValueError("unsupported CPA API style")
        if self.model in {"gpt-6.1-sol", "gpt-6-sol", "gpt-6-luna", "gpt-6-astra"} and self.api_style != "responses":
            raise ValueError("current reasoning models require Responses for native tools")
        if self.reasoning_effort not in {"high", "xhigh", "max"}:
            raise ValueError("acceptance requires high or greater requested reasoning")
        if self.model == "gpt-6-luna" and self.reasoning_effort != "max":
            raise ValueError("configured Luna policy requires max reasoning")

    @classmethod
    def from_environment(cls, env: Mapping[str, str]):
        model = env.get("GETINFO_CPA_MODEL", "").strip()
        key = env.get("GETINFO_CPA_API_KEY") or env.get("CPA_API_KEY", "")
        url = (env.get("GETINFO_CPA_BASE_URL") or env.get("CPA_BASE_URL", "")).rstrip("/")
        style = env.get("GETINFO_CPA_API_STYLE", "responses")
        effort = env.get("GETINFO_CPA_REASONING_EFFORT", "max" if model == "gpt-6-luna" else "xhigh")
        if not model or not key or not url:
            raise ValueError("CPA model, endpoint and existing credentials are required")
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.query or parts.fragment:
            raise ValueError("invalid CPA endpoint")
        return cls(model, url, key, style, effort)

    def metadata(self):
        url = urlsplit(self.base_url)
        return {"provider": "cpa", "requestedModel": self.model,
                "endpointOrigin": f"{url.scheme}://{url.netloc}", "apiStyle": self.api_style,
                "reasoningEffortRequested": self.reasoning_effort,
                "identityAttestation": "gateway-reported model ID only; upstream routing not attested"}


class CpaSdkRuntime:
    """Use the SDK's native protocol adapter and allowlisted transport receipts.

    No response dumps, reasoning items, headers or credentials enter the receipt.
    The client is explicit, has no provider fallback/retries, and bypasses ambient proxies.
    """

    def __init__(self, config: CpaRuntimeConfig, *, max_requests: int = 32, timeout_seconds: float = 90,
                 on_receipt: Callable[[list[dict]], None] | None = None,
                 stream_responses: bool = False):
        if stream_responses and config.api_style != "responses":
            raise ValueError("buffered SSE requires Responses")
        self.config = config
        self.calls: list[dict] = []
        self.phase = "capability_probe"
        self.max_requests = max_requests
        self.on_receipt = on_receipt
        self.client = AsyncOpenAI(api_key=config.api_key, base_url=config.base_url,
                                  max_retries=0, timeout=timeout_seconds,
                                  http_client=DefaultAsyncHttpxClient(trust_env=False))
        responses = config.api_style == "responses"
        resource = self.client.responses if responses else self.client.chat.completions
        original = resource.create

        async def create(**kwargs):
            if len(self.calls) >= self.max_requests:
                raise RuntimeError("acceptance request budget exhausted")
            buffered = stream_responses and responses and kwargs.get("stream") is not True
            if buffered:
                kwargs = {**kwargs, "stream": True}
            messages = kwargs.get("input" if responses else "messages", [])
            if not isinstance(messages, list):
                messages = []
            tools = kwargs.get("tools", [])
            reasoning = kwargs.get("reasoning")
            receipt = {"index": len(self.calls) + 1, "phase": self.phase,
                       "apiStyle": config.api_style,
                       "requestedModel": kwargs.get("model"),
                       "reasoningEffortRequested": ((reasoning.get("effort") if isinstance(reasoning, dict) else getattr(reasoning, "effort", None))
                                                    if responses else kwargs.get("reasoning_effort")),
                       "stream": kwargs.get("stream") is True,
                       "offeredTools": [t.get("name") if responses else t.get("function", {}).get("name") for t in tools] if isinstance(tools, list) else [],
                       "messageRoles": [m.get("role") for m in messages if "role" in m],
                       "toolResultCount": sum(m.get("type") == "function_call_output" if responses else m.get("role") == "tool" for m in messages),
                       "status": "started"}
            if buffered:
                receipt["streamMode"] = "buffered_sse"
                receipt["streamEvents"] = {}
            self.calls.append(receipt)
            start = time.monotonic()
            try:
                if buffered:
                    # Keep native continuation in memory; only a completed response
                    # may enter the SDK tool loop. Never export incremental reasoning.
                    async with asyncio.timeout(timeout_seconds):
                        stream = await original(**kwargs)
                        response = None
                        async with stream:
                            async for event in stream:
                                counts = receipt["streamEvents"]
                                counts[event.type] = counts.get(event.type, 0) + 1
                                if "firstEventMs" not in receipt:
                                    receipt["firstEventMs"] = round((time.monotonic() - start) * 1000, 3)
                                if event.type == "response.completed":
                                    response = event.response
                                elif event.type in {"error", "response.failed", "response.incomplete"}:
                                    raise RuntimeError("Responses stream failed or incomplete")
                        if response is None or response.status != "completed":
                            raise RuntimeError("Responses stream ended without valid completion")
                    receipt.update(self.response_summary(response), status="completed")
                else:
                    response = await original(**kwargs)
                if receipt["stream"] and not buffered:
                    receipt["status"] = "stream_opened"
                elif not buffered:
                    receipt.update(self.response_summary(response), status="completed")
                return response
            except BaseException as exc:
                receipt.update(status="failed", error=self.error_summary(exc))
                raise
            finally:
                receipt["latencyMs"] = round((time.monotonic() - start) * 1000, 3)
                self.flush()

        resource.create = create
        model_type = OpenAIResponsesModel if responses else OpenAIChatCompletionsModel
        self.model = model_type(model=config.model, openai_client=self.client)

    def settings(self, max_tokens: int = 4000):
        return ModelSettings(parallel_tool_calls=False, max_tokens=max_tokens, store=False,
                             response_include=["reasoning.encrypted_content"] if self.config.api_style == "responses" else None,
                             reasoning=Reasoning(effort=self.config.reasoning_effort))

    def response_summary(self, response):
        calls = []
        text = []
        if self.config.api_style == "responses":
            for item in response.output:
                if item.type == "function_call":
                    try:
                        arguments = json.loads(item.arguments)
                    except ValueError:
                        arguments = {"invalidJSON": True}
                    calls.append({"callId": item.call_id, "name": item.name, "arguments": arguments})
                elif item.type == "message":
                    text.extend(c.text for c in item.content if c.type == "output_text")
            details = getattr(response, "incomplete_details", None)
            return sanitize({"responseId": response.id, "returnedModel": response.model,
                             "nativeToolCalls": calls, "visibleText": "\n".join(text),
                             "responseStatus": response.status,
                             "incompleteReason": getattr(details, "reason", None),
                             "usage": usage_metadata(response.usage)}, secrets=(self.config.api_key,))
        for choice in response.choices:
            message = choice.message
            if isinstance(message.content, str):
                text.append(message.content)
            for call in message.tool_calls or []:
                if call.type != "function":
                    continue
                try:
                    arguments = json.loads(call.function.arguments)
                except ValueError:
                    arguments = {"invalidJSON": True}
                calls.append({"callId": call.id, "name": call.function.name, "arguments": arguments})
        return sanitize({"responseId": response.id, "returnedModel": response.model,
                         "nativeToolCalls": calls, "visibleText": "\n".join(text),
                         "finishReasons": [getattr(choice, "finish_reason", None) for choice in response.choices],
                         "usage": usage_metadata(response.usage)}, secrets=(self.config.api_key,))

    def error_summary(self, exc):
        body = getattr(exc, "body", None)
        error = body.get("error", body) if isinstance(body, dict) else {}
        # Provider messages can echo request contents. Retain only the concrete
        # routing failure we need to diagnose; other failures retain type/code.
        message = error.get("message", "")
        allowed = {f"unknown provider for model {self.config.model}", "unexpected EOF"}
        return {"type": type(exc).__name__, "httpStatus": getattr(exc, "status_code", None),
                "code": error.get("code"), "message": message if message in allowed else None}

    def flush(self):
        if self.on_receipt:
            self.on_receipt(sanitize(self.calls, secrets=(self.config.api_key,)))

    async def close(self):
        await self.client.close()
