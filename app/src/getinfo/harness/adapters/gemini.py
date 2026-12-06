from __future__ import annotations

import os
import base64
import http.client
import json
import mimetypes
from pathlib import Path
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any

from getinfo.harness.adapters.common import (
    classify_provider_error,
    extract_json_object,
    gemini_output_text,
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
from getinfo.utils import utc_now
from getinfo.harness.traces import ProviderHealthReceiptStore, provider_binding_hash


GeminiTransport = Callable[..., dict[str, Any]]


def _find_gcloud() -> str | None:
    bundled = Path.home() / "google-cloud-sdk" / "bin" / "gcloud"
    return shutil.which("gcloud") or (str(bundled) if bundled.exists() else None)


def call_gemini_transport(
    provider: str,
    prompt: str,
    *,
    timeout: float,
    model: str,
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
    generation_config = {
        "temperature": float(values.get("GETINFO_GEMINI_TEMPERATURE", "0.4")),
        "maxOutputTokens": int(values.get("GETINFO_GEMINI_MAX_OUTPUT_TOKENS", "8192")),
        "responseMimeType": "application/json",
    }
    parts: list[dict[str, Any]] = [{"text": prompt}]
    for raw_path in image_paths:
        path = Path(raw_path)
        mime_type = mimetypes.guess_type(path.name)[0] or "image/png"
        parts.append(
            {
                "inlineData": {
                    "mimeType": mime_type,
                    "data": base64.b64encode(path.read_bytes()).decode("ascii"),
                }
            }
        )
    body = json.dumps(
        {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": generation_config,
        }
    ).encode("utf-8")
    if provider == "gemini_api_key":
        api_key = (
            values.get("GETINFO_GEMINI_API_KEY")
            or values.get("GEMINI_API_KEY")
            or values.get("GOOGLE_API_KEY")
            or values.get("GOOGLE_GENERATIVE_AI_API_KEY")
        )
        if not api_key:
            raise RuntimeError("missing_credentials")
        base_url = (
            values.get("GETINFO_GEMINI_API_BASE_URL")
            or values.get("GEMINI_API_BASE_URL")
            or "https://generativelanguage.googleapis.com/v1beta"
        ).rstrip("/")
        request = urllib.request.Request(
            f"{base_url}/models/{model}:generateContent",
            data=body,
            headers={"X-Goog-Api-Key": api_key, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8", errors="ignore"))
    elif provider == "vertex_gemini":
        gcloud = _find_gcloud()
        if not gcloud:
            raise RuntimeError("gcloud_unavailable")
        token_proc = subprocess.run(
            [gcloud, "auth", "application-default", "print-access-token"],
            text=True,
            capture_output=True,
            timeout=min(timeout, 30.0),
            check=False,
        )
        if token_proc.returncode != 0 or not token_proc.stdout.strip():
            raise RuntimeError("vertex_credentials_unavailable")
        project = values.get("GCP_PROJECT_ID") or ""
        location = values.get("GCP_LOCATION") or "global"
        if not project:
            raise RuntimeError("missing_gcp_project")
        url = (
            f"https://aiplatform.googleapis.com/v1/projects/{project}/locations/{location}"
            f"/publishers/google/models/{model}:generateContent"
        )
        request = urllib.request.Request(
            url,
            data=body,
            headers={
                "Authorization": f"Bearer {token_proc.stdout.strip()}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        proxy = values.get("GEMINI_VERTEX_PROXY", "")
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy, "https": proxy})
            if proxy
            else urllib.request.ProxyHandler({})
        )
        attempts = max(1, int(values.get("GETINFO_VERTEX_RETRIES", "3")))
        for attempt in range(1, attempts + 1):
            try:
                with opener.open(request, timeout=timeout) as response:
                    payload = json.loads(
                        response.read().decode("utf-8", errors="ignore")
                    )
                break
            except urllib.error.HTTPError as exc:
                if exc.code not in {429, 500, 503, 504} or attempt >= attempts:
                    raise
            except (
                urllib.error.URLError,
                http.client.RemoteDisconnected,
                ConnectionResetError,
            ):
                if attempt >= attempts:
                    raise
            time.sleep(min(8.0, 2.0 * attempt))
        else:
            raise RuntimeError("vertex_request_failed")
    else:
        raise ValueError(f"unsupported Gemini provider: {provider}")
    if not isinstance(payload, dict):
        payload = {}
    text = gemini_output_text(payload)
    return {
        "provider": provider,
        "model": model,
        "api_style": "generate_content",
        "raw_text": text,
        "json": extract_json_object(text),
        "request_id": payload.get("responseId"),
        "usage_metadata": payload.get("usageMetadata"),
    }


class GeminiDriver:
    def __init__(
        self,
        *,
        provider: str,
        model: str,
        reasoning_tier: ReasoningTier = "high",
        context_tokens: int = 1_000_000,
        tools: frozenset[str] = frozenset(),
        env: Mapping[str, str] | None = None,
        transport: GeminiTransport | None = None,
        vision_input: bool = False,
        health_store: ProviderHealthReceiptStore | None = None,
        pricing: Mapping[str, Any] | None = None,
    ) -> None:
        if provider not in {"vertex_gemini", "gemini_api_key"}:
            raise ValueError("unsupported Gemini provider")
        self.provider = provider
        self.model = model
        self.reasoning_tier = reasoning_tier
        self.context_tokens = context_tokens
        self.tools = tools
        self.vision_input = vision_input
        self.env = dict(os.environ if env is None else env)
        self.transport = transport
        self.health_store = health_store
        self.pricing = dict(pricing or {})
        endpoint = (
            self.env.get("GETINFO_GEMINI_API_BASE_URL")
            or self.env.get("GEMINI_API_BASE_URL")
            or "https://generativelanguage.googleapis.com/v1beta"
            if self.provider == "gemini_api_key"
            else "vertex://"
            + str(self.env.get("GCP_PROJECT_ID") or "")
            + "/"
            + str(self.env.get("GCP_LOCATION") or "global")
        )
        self.health_binding = provider_binding_hash(
            {
                "provider": self.provider,
                "model": self.model,
                "endpoint": endpoint,
                "runtime_profile": self.env.get("GETINFO_RUNTIME_PROFILE", ""),
                "reasoning_tier": self.reasoning_tier,
                "context_tokens": self.context_tokens,
                "tools": sorted(self.tools),
                "vision_input": self.vision_input,
            }
        )

    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            provider=self.provider,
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
        if self.provider == "vertex_gemini":
            explicit_ready = self.env.get("GETINFO_VERTEX_AUTH_READY") == "1"
            test_runtime = self.env.get("GETINFO_ENV", "").strip().lower() == "test"
            probes_allowed = self.env.get(
                "GETINFO_ALLOW_EXTERNAL_PROVIDER_PROBES", ""
            ).strip().lower() in {"1", "true", "yes", "on"}
            configured = explicit_ready or (
                bool(self.env.get("GCP_PROJECT_ID"))
                and (not test_runtime or probes_allowed)
            )
        else:
            configured = bool(
                self.env.get("GETINFO_GEMINI_API_KEY")
                or self.env.get("GEMINI_API_KEY")
                or self.env.get("GOOGLE_API_KEY")
            )
        if configured and self.health_store is not None:
            receipt = self.health_store.lookup(
                self.provider,
                self.model,
                binding=self.health_binding,
            )
            if receipt is not None:
                return receipt
        return ProviderHealth(
            provider=self.provider,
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
            provider=self.provider,
            model=self.model,
            request=request,
            pricing=self.pricing,
        )

    def _transport(self) -> GeminiTransport:
        if self.transport is not None:
            return self.transport
        return lambda prompt, **kwargs: call_gemini_transport(
            self.provider,
            prompt,
            **kwargs,
        )

    def generate_json(self, request: ModelRequest) -> ModelResponse:
        if self.healthcheck().status == "unavailable":
            return ModelResponse(
                status="blocked",
                provider=self.provider,
                model=self.model,
                error_type="missing_credentials",
            )
        try:
            response = self._transport()(
                request.prompt,
                timeout=request.timeout_seconds,
                model=self.model,
                image_paths=request.image_paths,
                env=self.env,
            )
        except Exception as exc:
            return ModelResponse(
                status="failed",
                provider=self.provider,
                model=self.model,
                error_type=classify_provider_error(exc),
            )
        return response_from_transport(
            provider=self.provider,
            model=self.model,
            request=request,
            transport_response=response,
            pricing=self.pricing,
        )
