from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Mapping
from typing import Any

from getinfo.harness.adapters.common import (
    classify_provider_error,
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


CodexTransport = Callable[..., dict[str, Any]]

_CODEX_ENV_ALLOWLIST = {
    "PATH",
    "HOME",
    "USER",
    "SHELL",
    "TMPDIR",
    "LANG",
    "LC_ALL",
    "TERM",
    "CODEX_HOME",
    "CODEX_API_KEY",
    "OPENAI_API_KEY",
    "CPA_API_KEY",
    "CPA_BASE_URL",
    "GETINFO_CPA_API_KEY",
    "GETINFO_CPA_BASE_URL",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
}


def _minimal_codex_env(source: Mapping[str, str]) -> dict[str, str]:
    return {
        key: value
        for key, value in source.items()
        if key in _CODEX_ENV_ALLOWLIST or key.startswith("LC_")
    }


def _strict_codex_schema(value: Any) -> Any:
    """Return the strict object form required by Codex structured output."""

    if isinstance(value, list):
        return [_strict_codex_schema(item) for item in value]
    if not isinstance(value, dict):
        return value
    normalized = {
        key: _strict_codex_schema(item)
        for key, item in copy.deepcopy(value).items()
    }
    schema_type = normalized.get("type")
    object_schema = schema_type == "object" or (
        isinstance(schema_type, list) and "object" in schema_type
    )
    if object_schema or "properties" in normalized:
        normalized["additionalProperties"] = False
        properties = normalized.get("properties")
        if isinstance(properties, dict):
            normalized["required"] = list(properties)
    return normalized


def call_codex_transport(*args: Any, **kwargs: Any) -> dict[str, Any]:
    prompt = str(args[0]) if args else str(kwargs["prompt"])
    timeout = float(kwargs["timeout"])
    model = str(kwargs["model"])
    output_schema = kwargs["output_schema"]
    reasoning_tier = str(kwargs.get("reasoning_tier") or "high")
    image_paths = tuple(str(path) for path in kwargs.get("image_paths", ()))
    env = _minimal_codex_env(dict(kwargs.get("env") or os.environ))
    executable = shutil.which("codex", path=env.get("PATH"))
    if not executable:
        raise RuntimeError("codex CLI is unavailable")
    with tempfile.TemporaryDirectory(prefix="getinfo-codex-driver-") as temp_dir:
        temp_root = Path(temp_dir)
        schema_path = temp_root / "output-schema.json"
        output_path = temp_root / "last-message.json"
        schema_path.write_text(
            json.dumps(_strict_codex_schema(output_schema), sort_keys=True),
            encoding="utf-8",
        )
        schema_path.chmod(0o600)
        command = [
            executable,
            "exec",
            "--ephemeral",
            "--skip-git-repo-check",
            "--sandbox",
            "read-only",
            "--color",
            "never",
            "--model",
            model,
            "-c",
            f'model_reasoning_effort="{reasoning_tier}"',
            "--output-schema",
            str(schema_path),
            "--output-last-message",
            str(output_path),
        ]
        for image_path in image_paths:
            command.extend(["--image", image_path])
        command.append("-")
        proc = subprocess.run(
            command,
            input=prompt,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
            env=env,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"codex exec failed with return code {proc.returncode}")
        if not output_path.exists():
            raise RuntimeError("codex exec did not create a final response")
        parsed = json.loads(output_path.read_text(encoding="utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("codex final response is not a JSON object")
        return {
            "provider": "codex",
            "model": model,
            "api_style": "codex_exec_output_schema",
            "json": parsed,
        }


class CodexCliDriver:
    def __init__(
        self,
        *,
        model: str,
        reasoning_tier: ReasoningTier = "xhigh",
        context_tokens: int = 200_000,
        env: Mapping[str, str] | None = None,
        transport: CodexTransport | None = None,
        tools: frozenset[str] = frozenset({"filesystem", "shell"}),
        vision_input: bool = False,
        health_store: ProviderHealthReceiptStore | None = None,
        pricing: Mapping[str, Any] | None = None,
    ) -> None:
        self.model = model
        self.reasoning_tier = reasoning_tier
        self.context_tokens = context_tokens
        self.tools = tools
        self.vision_input = vision_input
        self.env = dict(os.environ if env is None else env)
        self.transport = transport or call_codex_transport
        self.health_store = health_store
        self.pricing = dict(pricing or {})
        self.health_binding = provider_binding_hash(
            {
                "provider": "codex",
                "model": self.model,
                "endpoint": shutil.which("codex", path=self.env.get("PATH")) or "",
                "codex_home": self.env.get("CODEX_HOME", ""),
                "runtime_profile": self.env.get("GETINFO_RUNTIME_PROFILE", ""),
                "reasoning_tier": self.reasoning_tier,
                "context_tokens": self.context_tokens,
                "tools": sorted(self.tools),
                "vision_input": self.vision_input,
            }
        )

    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            provider="codex",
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
        if self.health_store is not None:
            receipt = self.health_store.lookup(
                "codex",
                self.model,
                binding=self.health_binding,
            )
            if receipt is not None:
                return receipt
        explicit = self.env.get("GETINFO_CODEX_READY")
        if explicit is not None:
            available = explicit.strip().lower() in {"1", "true", "yes", "on"}
        else:
            test_runtime = self.env.get("GETINFO_ENV", "").strip().lower() == "test"
            probes_allowed = self.env.get(
                "GETINFO_ALLOW_EXTERNAL_PROVIDER_PROBES", ""
            ).strip().lower() in {"1", "true", "yes", "on"}
            if test_runtime and not probes_allowed:
                return ProviderHealth(
                    provider="codex",
                    model=self.model,
                    status="unavailable",
                    checked_at=utc_now(),
                    error_type="external_provider_probes_disabled",
                )
            available = False
            installed = shutil.which("codex", path=self.env.get("PATH")) is not None
            status = "configured" if installed else "unavailable"
            return ProviderHealth(
                provider="codex",
                model=self.model,
                status=status,
                checked_at=utc_now(),
                error_type=None if installed else "codex_cli_unavailable",
            )
        return ProviderHealth(
            provider="codex",
            model=self.model,
            status="available" if available else "unavailable",
            checked_at=utc_now(),
            error_type=None if available else "codex_cli_unavailable",
        )

    def record_health(self, response: ModelResponse) -> None:
        if self.health_store is not None:
            self.health_store.record(response, binding=self.health_binding)

    def estimate(self, request: ModelRequest) -> CostEstimate:
        return heuristic_estimate(
            provider="codex",
            model=self.model,
            request=request,
            pricing=self.pricing,
        )

    def generate_json(self, request: ModelRequest) -> ModelResponse:
        if self.healthcheck().status == "unavailable":
            return ModelResponse(
                status="blocked",
                provider="codex",
                model=self.model,
                error_type="codex_cli_unavailable",
            )
        try:
            response = self.transport(
                request.prompt,
                timeout=request.timeout_seconds,
                model=self.model,
                output_schema=request.output_schema,
                reasoning_tier=self.reasoning_tier,
                image_paths=request.image_paths,
                env=self.env,
            )
        except Exception as exc:
            return ModelResponse(
                status="failed",
                provider="codex",
                model=self.model,
                error_type=classify_provider_error(exc),
            )
        return response_from_transport(
            provider="codex",
            model=self.model,
            request=request,
            transport_response=response,
            pricing=self.pricing,
        )
