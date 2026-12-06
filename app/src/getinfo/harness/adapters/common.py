from __future__ import annotations

from collections.abc import Mapping
from typing import Any
import hashlib
import http.client
import urllib.error
import json
import re
import subprocess

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError

from getinfo.harness.capabilities import CostEstimate, ModelRequest, ModelResponse, ProviderUsage


def extract_json_object(text: str) -> dict[str, Any]:
    stripped = text.strip()
    if not stripped:
        return {}
    candidates = [stripped]
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", stripped, re.DOTALL)
    if fenced:
        candidates.append(fenced.group(1))
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end > start:
        candidates.append(stripped[start : end + 1])
    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    return {}


def openai_output_text(payload: dict[str, Any]) -> str:
    direct = payload.get("output_text")
    if isinstance(direct, str) and direct.strip():
        return direct
    parts: list[str] = []
    for item in payload.get("output") or []:
        if not isinstance(item, dict):
            continue
        for chunk in item.get("content") or []:
            if isinstance(chunk, dict) and isinstance(chunk.get("text"), str):
                parts.append(chunk["text"])
    return "\n".join(parts)


def chat_completion_output_text(payload: dict[str, Any]) -> str:
    parts: list[str] = []
    for choice in payload.get("choices") or []:
        if not isinstance(choice, dict):
            continue
        message = choice.get("message")
        if isinstance(message, dict) and isinstance(message.get("content"), str):
            parts.append(message["content"])
    return "\n".join(parts)


def gemini_output_text(payload: dict[str, Any]) -> str:
    parts: list[str] = []
    for candidate in payload.get("candidates") or []:
        if not isinstance(candidate, dict):
            continue
        content = candidate.get("content")
        if not isinstance(content, dict):
            continue
        for part in content.get("parts") or []:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
    return "\n".join(parts)


def classify_provider_error(exc: Exception) -> str:
    """Return a safe, actionable error class without serializing error bodies."""

    if isinstance(exc, urllib.error.HTTPError):
        return f"http_{exc.code}"
    if isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)):
        return "timeout"
    if isinstance(
        exc,
        (
            urllib.error.URLError,
            http.client.RemoteDisconnected,
            ConnectionError,
        ),
    ):
        return "network_error"
    return type(exc).__name__


def heuristic_estimate(
    *,
    provider: str,
    model: str,
    request: ModelRequest,
    pricing: dict[str, Any] | None = None,
) -> CostEstimate:
    input_tokens = max(1, len(request.prompt) // 4)
    output_tokens = max(256, input_tokens // 2)
    rates = pricing or {}
    incremental = rates.get("incremental_cost_usd")
    input_rate = rates.get("input_usd_per_million")
    output_rate = rates.get("output_usd_per_million")
    if isinstance(incremental, (int, float)):
        estimated_cost = float(incremental)
        confidence = "exact"
        basis = str(rates.get("billing_mode") or "configured_incremental_cost")
    elif isinstance(input_rate, (int, float)) and isinstance(
        output_rate, (int, float)
    ):
        estimated_cost = (
            input_tokens * float(input_rate)
            + output_tokens * float(output_rate)
        ) / 1_000_000
        confidence = "estimate"
        basis = "configured_token_rates"
    else:
        estimated_cost = None
        confidence = "unknown"
        basis = "character_count_only; provider pricing not configured"
    return CostEstimate(
        provider=provider,
        model=model,
        estimated_input_tokens=input_tokens,
        estimated_output_tokens=output_tokens,
        estimated_cost_usd=estimated_cost,
        confidence=confidence,
        basis=basis,
    )


def validate_structured_output(
    payload: object,
    schema: dict[str, Any],
) -> dict[str, Any] | None:
    if not isinstance(payload, dict) or not payload:
        return None
    try:
        Draft202012Validator.check_schema(schema)
        Draft202012Validator(schema).validate(payload)
    except (SchemaError, ValidationError):
        return None
    return payload


def structured_output_diagnostics(
    payload: object,
    schema: dict[str, Any],
) -> dict[str, Any]:
    """Describe schema failures without retaining model-generated content."""

    observed = payload if isinstance(payload, dict) else {}
    required = schema.get("required")
    required_fields = (
        sorted({str(item) for item in required})
        if isinstance(required, list)
        else []
    )
    present_required_fields = sorted(
        field for field in required_fields if field in observed
    )
    missing_required_fields = sorted(
        field for field in required_fields if field not in observed
    )
    invalid_fields: set[tuple[str, str]] = set()
    try:
        validator = Draft202012Validator(schema)
        for error in validator.iter_errors(observed):
            if error.validator == "required":
                continue
            path = list(error.absolute_path)
            field = str(path[0]) if path else "<root>"
            invalid_fields.add((field, str(error.validator or "unknown")))
    except SchemaError:
        invalid_fields.add(("<schema>", "schema"))
    encoded = json.dumps(
        observed,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return {
        "missing_required_fields": missing_required_fields,
        "present_required_fields": present_required_fields,
        "invalid_fields": [
            {"field": field, "validator": validator}
            for field, validator in sorted(invalid_fields)
        ],
        "observed_json_sha256": hashlib.sha256(encoded).hexdigest(),
        "observed_json_bytes": len(encoded),
    }


def response_from_transport(
    *,
    provider: str,
    model: str,
    request: ModelRequest,
    transport_response: dict[str, Any],
    pricing: Mapping[str, Any] | None = None,
) -> ModelResponse:
    usage = sanitized_provider_usage(transport_response, pricing=pricing)
    output = validate_structured_output(
        transport_response.get("json"),
        request.output_schema,
    )
    if output is None:
        raw_text = transport_response.get("raw_text")
        raw_text_bytes = (
            raw_text.encode("utf-8") if isinstance(raw_text, str) else b""
        )
        return ModelResponse(
            status="failed",
            provider=provider,
            model=model,
            error_type="invalid_structured_output",
            metadata={
                "provider_request_id": transport_response.get("request_id"),
                "structured_output_diagnostics": structured_output_diagnostics(
                    transport_response.get("json"),
                    request.output_schema,
                ),
                "raw_text_sha256": hashlib.sha256(raw_text_bytes).hexdigest(),
                "raw_text_bytes": len(raw_text_bytes),
            },
            usage=usage,
        )
    return ModelResponse(
        status="completed",
        provider=str(transport_response.get("provider") or provider),
        model=str(transport_response.get("model") or model),
        output=output,
        metadata={
            "api_style": transport_response.get("api_style"),
            "requested_model": transport_response.get("requested_model"),
            "compatibility_repair": transport_response.get("compatibility_repair"),
            "reasoning_effort": transport_response.get("reasoning_effort"),
        },
        usage=usage,
    )


def sanitized_provider_usage(
    transport_response: Mapping[str, Any],
    *,
    pricing: Mapping[str, Any] | None = None,
) -> ProviderUsage | None:
    raw = transport_response.get("usage") or transport_response.get("usage_metadata")
    if not isinstance(raw, Mapping):
        return None

    def integer(*names: str) -> int:
        for name in names:
            value = raw.get(name)
            if isinstance(value, int) and value >= 0:
                return value
        return 0

    input_tokens = integer("input_tokens", "prompt_tokens", "promptTokenCount")
    output_tokens = integer("output_tokens", "completion_tokens", "candidatesTokenCount")
    if input_tokens == 0 and output_tokens == 0:
        return None
    request_id = transport_response.get("request_id") or transport_response.get("provider_request_id")
    request_id = str(request_id) if request_id else None
    actual = raw.get("actual_cost_usd")
    provider_reported_cost = (
        float(actual) if isinstance(actual, (int, float)) else None
    )
    rates = dict(pricing or {})
    input_rate = rates.get("input_usd_per_million")
    output_rate = rates.get("output_usd_per_million")
    configured_estimate = None
    if isinstance(input_rate, (int, float)) and isinstance(
        output_rate, (int, float)
    ):
        configured_estimate = (
            input_tokens * float(input_rate) + output_tokens * float(output_rate)
        ) / 1_000_000
    return ProviderUsage(
        request_id,
        input_tokens,
        output_tokens,
        provider_reported_cost,
        configured_estimate,
    )
