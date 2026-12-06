from __future__ import annotations

import http.client
import json
from pathlib import Path
import urllib.error
from concurrent.futures import ThreadPoolExecutor

import pytest

from getinfo.harness.adapters.codex_cli import CodexCliDriver
from getinfo.harness.adapters.common import classify_provider_error
from getinfo.harness.adapters.cpa import CpaDriver, call_cpa_transport
from getinfo.harness.adapters.deepseek import DeepSeekDriver, call_deepseek_transport
from getinfo.harness.adapters.gemini import GeminiDriver, call_gemini_transport
from getinfo.harness.adapters.siliconflow import (
    SiliconFlowDriver,
    call_siliconflow_transport,
)
from getinfo.harness.capabilities import ModelRequest, ModelResponse
from getinfo.harness.provider_errors import is_transient_provider_error
from getinfo.harness.traces import ProviderHealthReceiptStore, SafeModelTraceWriter


def _request() -> ModelRequest:
    return ModelRequest(
        request_id="request_secret",
        agent_id="critic",
        prompt="Private full text and secret-token must never enter traces.",
        output_schema={
            "type": "object",
            "required": ["verdict"],
            "properties": {"verdict": {"type": "string"}},
        },
        timeout_seconds=42.0,
        no_content_log=True,
    )


def test_remote_disconnect_is_classified_as_transient_network_error() -> None:
    assert classify_provider_error(http.client.RemoteDisconnected("remote closed")) == "network_error"
    assert is_transient_provider_error("RemoteDisconnected") is True


def test_cpa_driver_returns_completed_structured_json_without_raw_content() -> None:
    calls: list[dict[str, object]] = []

    def transport(
        prompt,
        *,
        timeout,
        model,
        api_style,
        reasoning_effort,
        output_schema,
        image_paths,
        env,
    ):
        calls.append(
            {
                "prompt": prompt,
                "timeout": timeout,
                "model": model,
                "api_style": api_style,
                "reasoning_effort": reasoning_effort,
                "output_schema": output_schema,
                "image_paths": image_paths,
            }
        )
        return {
            "provider": "cpa_chatgpt",
            "model": "gpt-frontier",
            "api_style": "responses",
            "raw_text": '{"verdict":"pass"}',
            "json": {"verdict": "pass"},
        }

    driver = CpaDriver(
        model="gpt-frontier",
        api_style="auto",
        env={
            "CPA_API_KEY": "secret-token",
            "CPA_BASE_URL": "https://cpa.example/v1",
        },
        transport=transport,
    )

    response = driver.generate_json(_request())

    assert response.status == "completed"
    assert response.output == {"verdict": "pass"}
    assert response.fallback_used is False
    assert response.raw_content is None
    assert calls[0]["timeout"] == 42.0
    assert calls[0]["reasoning_effort"] == "xhigh"
    assert calls[0]["output_schema"] == _request().output_schema
    assert calls[0]["image_paths"] == ()
    assert driver.healthcheck().status == "configured"


def test_deepseek_driver_uses_openai_compatible_chat_endpoint_and_structured_json(
    monkeypatch,
) -> None:
    requests: list[tuple[str, dict[str, object]]] = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self) -> bytes:
            return json.dumps(
                {
                    "id": "deepseek-request-1",
                    "choices": [{"message": {"content": '{"verdict":"pass"}'}}],
                    "usage": {"prompt_tokens": 4, "completion_tokens": 2},
                }
            ).encode()

    def urlopen(request, *, timeout):
        requests.append((request.full_url, json.loads(request.data)))
        assert timeout == 42.0
        assert request.headers["Authorization"] == "Bearer deepseek-secret"
        return Response()

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    result = call_deepseek_transport(
        "Return the result.",
        timeout=42.0,
        model="deepseek-v4-pro",
        reasoning_effort="high",
        output_schema=_request().output_schema,
        env={
            "DEEPSEEK_API_KEY": "deepseek-secret",
            "DEEPSEEK_BASE_URL": "https://api.deepseek.com",
            "GETINFO_ALLOW_TEST_PROVIDER_NETWORK": "1",
            "GETINFO_ENV": "test",
        },
    )

    assert result["provider"] == "deepseek"
    assert result["json"] == {"verdict": "pass"}
    assert requests[0][0] == "https://api.deepseek.com/chat/completions"
    assert requests[0][1]["model"] == "deepseek-v4-pro"
    assert requests[0][1]["response_format"] == {"type": "json_object"}
    assert requests[0][1]["thinking"] == {"type": "enabled"}
    assert requests[0][1]["reasoning_effort"] == "high"


def test_deepseek_driver_missing_credentials_is_blocked() -> None:
    driver = DeepSeekDriver(model="deepseek-v4-pro", env={})

    response = driver.generate_json(_request())

    assert response.status == "blocked"
    assert response.error_type == "missing_credentials"


@pytest.mark.parametrize(
    ("requested", "expected"),
    [("low", "high"), ("medium", "high"), ("high", "high"), ("xhigh", "high"), ("max", "max")],
)
def test_deepseek_driver_keeps_thinking_at_high_or_max(
    requested: str,
    expected: str,
) -> None:
    driver = DeepSeekDriver(
        model="deepseek-v4-pro",
        reasoning_effort=requested,
        env={"DEEPSEEK_API_KEY": "secret"},
    )

    assert driver.reasoning_effort == expected


def test_siliconflow_driver_uses_its_own_openai_compatible_credentials(
    monkeypatch,
) -> None:
    requests: list[tuple[str, dict[str, object]]] = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self) -> bytes:
            return json.dumps(
                {
                    "id": "siliconflow-request-1",
                    "choices": [{"message": {"content": '{"verdict":"pass"}'}}],
                    "usage": {"prompt_tokens": 4, "completion_tokens": 2},
                }
            ).encode()

    def urlopen(request, *, timeout):
        requests.append((request.full_url, json.loads(request.data)))
        assert timeout == 42.0
        assert request.headers["Authorization"] == "Bearer siliconflow-secret"
        return Response()

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    result = call_siliconflow_transport(
        "Return the result.",
        timeout=42.0,
        model="deepseek-ai/DeepSeek-R1",
        thinking_budget=8192,
        output_schema=_request().output_schema,
        env={
            "SILICONFLOW_API_KEY": "siliconflow-secret",
            "SILICONFLOW_BASE_URL": "https://api.siliconflow.com/v1",
            "GETINFO_ALLOW_TEST_PROVIDER_NETWORK": "1",
            "GETINFO_ENV": "test",
        },
    )

    assert result["provider"] == "siliconflow"
    assert result["json"] == {"verdict": "pass"}
    assert requests[0][0] == "https://api.siliconflow.com/v1/chat/completions"
    assert requests[0][1]["model"] == "deepseek-ai/DeepSeek-R1"
    assert requests[0][1]["response_format"] == {"type": "json_object"}
    assert "reasoning_effort" not in requests[0][1]
    assert requests[0][1]["thinking_budget"] == 8192


def test_siliconflow_driver_missing_credentials_is_blocked() -> None:
    driver = SiliconFlowDriver(model="deepseek-ai/DeepSeek-R1", env={})

    response = driver.generate_json(_request())

    assert response.status == "blocked"
    assert response.error_type == "missing_credentials"


def test_siliconflow_driver_raises_reasoning_to_high_budget() -> None:
    calls: list[int] = []

    def transport(prompt, **kwargs):
        calls.append(int(kwargs["thinking_budget"]))
        return {
            "provider": "siliconflow",
            "model": "deepseek-ai/DeepSeek-R1",
            "api_style": "chat_completions",
            "json": {"verdict": "pass"},
        }

    driver = SiliconFlowDriver(
        model="deepseek-ai/DeepSeek-R1",
        reasoning_tier="low",
        env={"SILICONFLOW_API_KEY": "secret"},
        transport=transport,
    )

    response = driver.generate_json(_request())

    assert response.status == "completed"
    assert driver.reasoning_tier == "high"
    assert calls == [8192]
    assert response.metadata["reasoning_effort"] == "high"


def test_cpa_driver_caps_sol_execution_effort_at_xhigh() -> None:
    calls: list[str] = []

    def transport(prompt, **kwargs):
        calls.append(str(kwargs["reasoning_effort"]))
        return {
            "provider": "cpa_chatgpt",
            "model": "gpt-5.6-sol",
            "api_style": "responses",
            "json": {"verdict": "pass"},
        }

    driver = CpaDriver(
        model="gpt-5.6-sol",
        reasoning_tier="xhigh",
        reasoning_effort="max",
        env={
            "CPA_API_KEY": "secret-token",
            "CPA_BASE_URL": "https://cpa.example/v1",
        },
        transport=transport,
    )

    response = driver.generate_json(_request())

    assert response.status == "completed"
    assert driver.capabilities().reasoning_tier == "xhigh"
    assert calls == ["xhigh"]
    assert response.metadata["reasoning_effort"] == "xhigh"


@pytest.mark.parametrize(
    ("model", "requested", "expected"),
    [
        ("gpt-5.6-sol", "low", "medium"),
        ("gpt-5.6-sol", "xhigh", "xhigh"),
        ("gpt-5.6-sol", "max", "xhigh"),
        ("gpt-5.6-terra", "medium", "high"),
        ("gpt-5.6-terra", "high", "high"),
        ("gpt-5.6-terra", "max", "xhigh"),
        ("gpt-5.6-luna", "high", "max"),
        ("gpt-6.1-sol", "low", "medium"),
        ("gpt-6.1-sol", "max", "xhigh"),
        ("gpt-6-sol", "medium", "medium"),
        ("gpt-6-luna", "high", "max"),
        ("gpt-5.4-mini", "medium", "high"),
    ],
)
def test_cpa_reasoning_effort_enforces_model_policy_range(
    model: str,
    requested: str,
    expected: str,
) -> None:
    driver = CpaDriver(
        model=model,
        reasoning_effort=requested,
        env={
            "CPA_API_KEY": "secret-token",
            "CPA_BASE_URL": "https://cpa.example/v1",
        },
    )

    assert driver.reasoning_effort == expected


def test_cpa_driver_can_opt_into_provider_strict_json_schema() -> None:
    calls: list[object] = []

    def transport(prompt, **kwargs):
        calls.append(kwargs.get("strict_output_schema"))
        return {
            "provider": "cpa_chatgpt",
            "model": "gpt-5.6-sol",
            "api_style": "responses",
            "json": {"verdict": "pass"},
        }

    driver = CpaDriver(
        model="gpt-5.6-sol",
        strict_output_schema=True,
        env={
            "CPA_API_KEY": "secret-token",
            "CPA_BASE_URL": "https://cpa.example/v1",
        },
        transport=transport,
    )

    response = driver.generate_json(_request())

    assert response.status == "completed"
    assert calls == [True]


def test_cpa_responses_transport_sends_strict_schema_to_provider(monkeypatch) -> None:
    requests: list[dict[str, object]] = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self) -> bytes:
            return json.dumps(
                {
                    "id": "response-1",
                    "output_text": '{"verdict":"pass"}',
                    "usage": {"input_tokens": 1, "output_tokens": 1},
                }
            ).encode()

    def urlopen(request, *, timeout):
        requests.append(json.loads(request.data))
        assert timeout == 42.0
        return Response()

    monkeypatch.setattr("urllib.request.urlopen", urlopen)

    result = call_cpa_transport(
        "Return the result.",
        timeout=42.0,
        model="gpt-5.6-sol",
        api_style="responses",
        output_schema=_request().output_schema,
        strict_output_schema=True,
        env={
            "CPA_API_KEY": "secret-token",
            "CPA_BASE_URL": "https://cpa.example/v1",
        },
    )

    assert result["json"] == {"verdict": "pass"}
    assert requests[0]["text"]["format"]["strict"] is True


def test_cpa_driver_missing_credentials_is_blocked_not_completed() -> None:
    driver = CpaDriver(model="gpt-frontier", env={})

    response = driver.generate_json(_request())

    assert response.status == "blocked"
    assert response.error_type == "missing_credentials"
    assert response.output is None
    assert response.fallback_used is False


def test_cpa_default_transport_cannot_network_in_test_runtime(monkeypatch) -> None:
    calls: list[str] = []

    def forbidden(*_args, **_kwargs):
        calls.append("network")
        raise AssertionError("network must not be reached")

    monkeypatch.setattr("urllib.request.urlopen", forbidden)

    with pytest.raises(RuntimeError, match="test_network_disabled"):
        call_cpa_transport(
            "synthetic prompt",
            timeout=1,
            model="gpt-test",
            env={
                "GETINFO_ENV": "test",
                "CPA_API_KEY": "test-only",
                "CPA_BASE_URL": "https://provider.example/v1",
            },
        )

    assert calls == []


def test_gemini_default_transport_cannot_network_in_test_runtime(
    monkeypatch,
) -> None:
    calls: list[str] = []

    def forbidden(*_args, **_kwargs):
        calls.append("network")
        raise AssertionError("network must not be reached")

    monkeypatch.setattr("urllib.request.urlopen", forbidden)

    with pytest.raises(RuntimeError, match="test_network_disabled"):
        call_gemini_transport(
            "gemini_api_key",
            "synthetic prompt",
            timeout=1,
            model="gemini-test",
            env={
                "GETINFO_ENV": "test",
                "GEMINI_API_KEY": "test-only",
            },
        )

    assert calls == []


def test_cpa_driver_requires_explicit_compatible_endpoint() -> None:
    driver = CpaDriver(
        model="gpt-frontier",
        env={"CPA_API_KEY": "secret-token"},
    )

    response = driver.generate_json(_request())

    assert response.status == "blocked"
    assert response.error_type == "missing_base_url"


def test_invalid_provider_json_is_failed_not_fallback_success() -> None:
    def transport(*args, **kwargs):
        return {
            "provider": "cpa_chatgpt",
            "model": "gpt-frontier",
            "raw_text": "not json",
            "json": {},
        }

    driver = CpaDriver(
        model="gpt-frontier",
        env={
            "CPA_API_KEY": "secret-token",
            "CPA_BASE_URL": "https://cpa.example/v1",
        },
        transport=transport,
    )

    response = driver.generate_json(_request())

    assert response.status == "failed"
    assert response.error_type == "invalid_structured_output"
    assert response.output is None


def test_invalid_structured_output_records_content_free_validation_diagnostics() -> None:
    request = ModelRequest(
        request_id="request_diagnostics",
        agent_id="expert_lens_worker",
        prompt="Return the governed contribution.",
        output_schema={
            "type": "object",
            "required": ["operator_id", "claims", "experiment"],
            "properties": {
                "operator_id": {"type": "string"},
                "claims": {"type": "array"},
                "experiment": {"type": "object"},
            },
        },
    )
    driver = CpaDriver(
        model="gpt-frontier",
        env={
            "CPA_API_KEY": "secret-token",
            "CPA_BASE_URL": "https://cpa.example/v1",
        },
        transport=lambda *args, **kwargs: {
            "request_id": "provider-request-123",
            "raw_text": '{"operator_id":"agent_trajectory_operator","claims":"secret claim"}',
            "json": {
                "operator_id": "agent_trajectory_operator",
                "claims": "secret claim",
            },
        },
    )

    response = driver.generate_json(request)

    assert response.status == "failed"
    assert response.error_type == "invalid_structured_output"
    assert response.metadata["provider_request_id"] == "provider-request-123"
    diagnostics = response.metadata["structured_output_diagnostics"]
    assert diagnostics["missing_required_fields"] == ["experiment"]
    assert diagnostics["invalid_fields"] == [
        {"field": "claims", "validator": "type"}
    ]
    assert diagnostics["present_required_fields"] == ["claims", "operator_id"]
    assert diagnostics["observed_json_sha256"]
    assert diagnostics["observed_json_bytes"] > 0
    assert "secret claim" not in json.dumps(response.metadata, sort_keys=True)


def test_structured_output_must_satisfy_schema_types_and_const() -> None:
    request = ModelRequest(
        request_id="request_schema",
        agent_id="critic",
        prompt="Return the synthetic conformance object.",
        output_schema={
            "type": "object",
            "required": ["status", "score"],
            "properties": {
                "status": {"type": "string", "const": "ok"},
                "score": {"type": "number"},
            },
        },
    )
    driver = CpaDriver(
        model="gpt-frontier",
        env={
            "CPA_API_KEY": "secret-token",
            "CPA_BASE_URL": "https://cpa.example/v1",
        },
        transport=lambda *args, **kwargs: {
            "json": {"status": "not-ok", "score": "high"},
        },
    )

    response = driver.generate_json(request)

    assert response.status == "failed"
    assert response.error_type == "invalid_structured_output"


def test_structured_output_honors_full_json_schema_constraints() -> None:
    request = ModelRequest(
        request_id="request_full_schema",
        agent_id="critic",
        prompt="Return a bounded result.",
        output_schema={
            "type": "object",
            "required": ["label", "score", "mode"],
            "properties": {
                "label": {"type": "string", "minLength": 1},
                "score": {"type": "number", "maximum": 100},
                "mode": {
                    "oneOf": [
                        {"const": "accept"},
                        {"const": "reject"},
                    ]
                },
            },
        },
    )
    driver = CpaDriver(
        model="gpt-frontier",
        env={
            "CPA_API_KEY": "secret-token",
            "CPA_BASE_URL": "https://cpa.example/v1",
        },
        transport=lambda *args, **kwargs: {
            "json": {"label": "", "score": 999, "mode": "maybe"},
        },
    )

    response = driver.generate_json(request)

    assert response.status == "failed"
    assert response.error_type == "invalid_structured_output"


def test_provider_http_status_is_preserved_without_response_body() -> None:
    def transport(*args, **kwargs):
        raise urllib.error.HTTPError(
            "https://provider.example/v1/chat/completions",
            503,
            "unavailable",
            {},
            None,
        )

    driver = CpaDriver(
        model="gpt-frontier",
        env={
            "CPA_API_KEY": "secret-token",
            "CPA_BASE_URL": "https://cpa.example/v1",
        },
        transport=transport,
    )

    response = driver.generate_json(_request())

    assert response.status == "failed"
    assert response.error_type == "http_503"


def test_gemini_and_codex_adapters_share_driver_contract() -> None:
    def gemini_transport(prompt, *, timeout, model, image_paths, env):
        return {
            "provider": "vertex_gemini",
            "model": model,
            "raw_text": '{"verdict":"review"}',
            "json": {"verdict": "review"},
        }

    codex_calls: list[dict[str, object]] = []

    def codex_transport(
        prompt,
        *,
        timeout,
        model,
        output_schema,
        reasoning_tier,
        image_paths,
        env,
    ):
        codex_calls.append(
            {
                "model": model,
                "output_schema": output_schema,
                "reasoning_tier": reasoning_tier,
                "image_paths": image_paths,
            }
        )
        return {
            "provider": "codex",
            "model": model,
            "raw_text": '{"verdict":"repair"}',
            "json": {"verdict": "repair"},
        }

    gemini = GeminiDriver(
        provider="vertex_gemini",
        model="gemini-test",
        env={"GCP_PROJECT_ID": "project", "GETINFO_VERTEX_AUTH_READY": "1"},
        transport=gemini_transport,
    )
    codex = CodexCliDriver(
        model="codex-test",
        env={"GETINFO_CODEX_READY": "1"},
        transport=codex_transport,
    )

    assert gemini.generate_json(_request()).output == {"verdict": "review"}
    assert codex.generate_json(_request()).output == {"verdict": "repair"}
    assert codex_calls == [
        {
            "model": "codex-test",
            "output_schema": _request().output_schema,
            "reasoning_tier": "xhigh",
            "image_paths": (),
        }
    ]
    assert gemini.capabilities().vision_input is False
    assert codex.capabilities().tools >= frozenset({"filesystem", "shell"})


def test_cpa_and_gemini_forward_image_paths_to_their_transports(
    tmp_path: Path,
) -> None:
    image_path = tmp_path / "evidence.png"
    image_path.write_bytes(b"image-fixture")
    calls: list[tuple[str, tuple[str, ...]]] = []

    def cpa_transport(prompt, **kwargs):
        calls.append(("cpa", tuple(kwargs["image_paths"])))
        return {"json": {"verdict": "pass"}}

    def gemini_transport(prompt, **kwargs):
        calls.append(("gemini", tuple(kwargs["image_paths"])))
        return {"json": {"verdict": "pass"}}

    request = ModelRequest(
        **{
            **_request().__dict__,
            "image_paths": (str(image_path),),
        }
    )
    cpa = CpaDriver(
        model="gpt-frontier",
        vision_input=True,
        env={
            "CPA_API_KEY": "secret-token",
            "CPA_BASE_URL": "https://cpa.example/v1",
        },
        transport=cpa_transport,
    )
    gemini = GeminiDriver(
        provider="gemini_api_key",
        model="gemini-test",
        vision_input=True,
        env={"GEMINI_API_KEY": "secret-token"},
        transport=gemini_transport,
    )

    assert cpa.generate_json(request).status == "completed"
    assert gemini.generate_json(request).status == "completed"
    assert calls == [
        ("cpa", (str(image_path),)),
        ("gemini", (str(image_path),)),
    ]


def test_codex_default_transport_uses_stdin_ephemeral_schema_run(monkeypatch) -> None:
    calls: list[dict[str, object]] = []

    class Proc:
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(command, **kwargs):
        calls.append({"command": command, **kwargs})
        output_path = Path(command[command.index("--output-last-message") + 1])
        output_path.write_text('{"verdict":"repair"}', encoding="utf-8")
        return Proc()

    monkeypatch.setattr(
        "getinfo.harness.adapters.codex_cli.shutil.which",
        lambda *args, **kwargs: "/usr/local/bin/codex",
    )
    monkeypatch.setattr(
        "getinfo.harness.adapters.codex_cli.subprocess.run",
        fake_run,
    )
    driver = CodexCliDriver(
        model="codex-test",
        tools=frozenset({"filesystem", "shell", "web_search"}),
        vision_input=True,
        env={
            "PATH": "/usr/local/bin",
            "HOME": "/home/test",
            "GETINFO_CODEX_READY": "1",
            "CPA_API_KEY": "must-not-reach-codex",
            "GETINFO_DATABASE_URL": "must-not-reach-codex",
        },
    )
    request = ModelRequest(
        **{
            **_request().__dict__,
            "image_paths": ("/tmp/evidence.png",),
        }
    )

    response = driver.generate_json(request)

    command = calls[0]["command"]
    assert response.output == {"verdict": "repair"}
    assert "--ephemeral" in command
    assert "--output-schema" in command
    assert "--image" in command
    assert "/tmp/evidence.png" in command
    assert request.prompt not in command
    assert calls[0]["input"] == request.prompt
    assert "CPA_API_KEY" not in calls[0]["env"]
    assert "GETINFO_DATABASE_URL" not in calls[0]["env"]


def test_safe_trace_never_records_prompt_output_or_credentials(tmp_path: Path) -> None:
    trace_path = tmp_path / "model-trace.jsonl"
    writer = SafeModelTraceWriter(trace_path)
    request = _request()
    driver = CpaDriver(
        model="gpt-frontier",
        env={
            "CPA_API_KEY": "secret-token",
            "CPA_BASE_URL": "https://cpa.example/v1",
        },
        transport=lambda *args, **kwargs: {
            "provider": "cpa_chatgpt",
            "model": "gpt-frontier",
            "raw_text": '{"verdict":"pass"}',
            "json": {"verdict": "pass"},
        },
    )
    response = driver.generate_json(request)

    writer.record(request=request, response=response)

    text = trace_path.read_text(encoding="utf-8")
    payload = json.loads(text)
    assert payload["request_id"] == "request_secret"
    assert payload["status"] == "completed"
    assert payload["prompt_sha256"]
    assert "Private full text" not in text
    assert "secret-token" not in text
    assert '"verdict"' not in text


def test_successful_smoke_receipt_promotes_configured_provider_health(
    tmp_path: Path,
) -> None:
    store = ProviderHealthReceiptStore(tmp_path / "provider-health.json")
    driver = CpaDriver(
        model="gpt-frontier",
        env={
            "CPA_API_KEY": "secret-token",
            "CPA_BASE_URL": "https://cpa.example/v1",
            "GETINFO_RUNTIME_PROFILE": "test",
        },
        health_store=store,
    )
    store.record(
        ModelResponse(
            status="completed",
            provider="cpa_chatgpt",
            model="gpt-frontier",
            output={"status": "ok"},
        ),
        binding=driver.health_binding,
    )

    health = driver.healthcheck()

    assert health.status == "available"
    assert health.recent_success_rate == 1.0
    assert health.details["verified_capabilities"] == ["structured_output"]
    assert "secret-token" not in store.path.read_text(encoding="utf-8")

    changed_endpoint = CpaDriver(
        model="gpt-frontier",
        env={
            "CPA_API_KEY": "secret-token",
            "CPA_BASE_URL": "https://different.example/v1",
            "GETINFO_RUNTIME_PROFILE": "test",
        },
        health_store=store,
    )
    assert changed_endpoint.healthcheck().status == "configured"


def test_single_transient_failure_does_not_fuse_recently_healthy_provider(
    tmp_path: Path,
) -> None:
    store = ProviderHealthReceiptStore(tmp_path / "provider-health.json")
    driver = CpaDriver(
        model="gpt-frontier",
        env={
            "CPA_API_KEY": "secret-token",
            "CPA_BASE_URL": "https://cpa.example/v1",
            "GETINFO_RUNTIME_PROFILE": "test",
        },
        health_store=store,
    )
    store.record(
        ModelResponse(
            status="completed",
            provider="cpa_chatgpt",
            model="gpt-frontier",
            output={"status": "ok"},
        ),
        binding=driver.health_binding,
    )
    store.record(
        ModelResponse(
            status="failed",
            provider="cpa_chatgpt",
            model="gpt-frontier",
            error_type="http_502",
        ),
        binding=driver.health_binding,
    )

    health = driver.healthcheck()

    assert health.status == "available"
    assert health.details["consecutive_failures"] == 1
    assert health.details["last_error_type"] == "http_502"


def test_invalid_structured_output_does_not_degrade_provider_transport_health(
    tmp_path: Path,
) -> None:
    store = ProviderHealthReceiptStore(tmp_path / "provider-health.json")
    driver = CpaDriver(
        model="gpt-frontier",
        env={
            "CPA_API_KEY": "secret-token",
            "CPA_BASE_URL": "https://cpa.example/v1",
            "GETINFO_RUNTIME_PROFILE": "test",
        },
        health_store=store,
    )
    store.record(
        ModelResponse(
            status="completed",
            provider="cpa_chatgpt",
            model="gpt-frontier",
            output={"status": "ok"},
        ),
        binding=driver.health_binding,
    )
    store.record(
        ModelResponse(
            status="failed",
            provider="cpa_chatgpt",
            model="gpt-frontier",
            error_type="invalid_structured_output",
        ),
        binding=driver.health_binding,
    )

    health = driver.healthcheck()
    payload = json.loads(store.path.read_text(encoding="utf-8"))

    assert health.status == "available"
    assert health.details["consecutive_failures"] == 0
    assert len(payload["receipts"]) == 1


def test_repeated_transient_failures_degrade_provider_after_threshold(
    tmp_path: Path,
) -> None:
    store = ProviderHealthReceiptStore(
        tmp_path / "provider-health.json",
        transient_failure_threshold=3,
    )
    driver = CpaDriver(
        model="gpt-frontier",
        env={
            "CPA_API_KEY": "secret-token",
            "CPA_BASE_URL": "https://cpa.example/v1",
            "GETINFO_RUNTIME_PROFILE": "test",
        },
        health_store=store,
    )
    store.record(
        ModelResponse(
            status="completed",
            provider="cpa_chatgpt",
            model="gpt-frontier",
            output={"status": "ok"},
        ),
        binding=driver.health_binding,
    )
    for _ in range(3):
        store.record(
            ModelResponse(
                status="failed",
                provider="cpa_chatgpt",
                model="gpt-frontier",
                error_type="http_502",
            ),
            binding=driver.health_binding,
        )

    health = driver.healthcheck()

    assert health.status == "degraded"
    assert health.details["consecutive_failures"] == 3


def test_provider_health_receipts_do_not_lose_concurrent_writes(
    tmp_path: Path,
) -> None:
    store = ProviderHealthReceiptStore(tmp_path / "provider-health.json")

    def write(index: int) -> None:
        store.record(
            ModelResponse(
                status="completed",
                provider="provider",
                model=f"model-{index}",
                output={"status": "ok"},
            ),
            binding=f"binding-{index}",
        )

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(write, range(24)))

    payload = json.loads(store.path.read_text(encoding="utf-8"))
    assert len(payload["receipts"]) == 24


def test_provider_health_retention_preserves_each_model_binding(
    tmp_path: Path,
) -> None:
    store = ProviderHealthReceiptStore(tmp_path / "provider-health.json")
    cold_binding = "source-coverage-high-binding"
    store.record(
        ModelResponse(
            status="completed",
            provider="cpa_chatgpt",
            model="gpt-frontier",
            output={"status": "ok"},
        ),
        binding=cold_binding,
    )
    for _ in range(105):
        store.record(
            ModelResponse(
                status="completed",
                provider="cpa_chatgpt",
                model="gpt-frontier",
                output={"status": "ok"},
            ),
            binding="hot-exploration-binding",
        )

    health = store.lookup(
        "cpa_chatgpt",
        "gpt-frontier",
        binding=cold_binding,
    )
    payload = json.loads(store.path.read_text(encoding="utf-8"))

    assert health is not None
    assert health.status == "available"
    assert {item["binding"] for item in payload["receipts"]} == {
        cold_binding,
        "hot-exploration-binding",
    }
    assert len(payload["receipts"]) <= 41


def test_provider_health_atomic_replace_preserves_existing_owner(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "provider-health.json"
    path.write_text('{"schemaVersion": 1, "receipts": []}\n', encoding="utf-8")
    original = path.stat()
    chown_calls: list[tuple[Path, int, int]] = []

    monkeypatch.setattr(
        "getinfo.harness.traces.os.chown",
        lambda target, uid, gid: chown_calls.append((Path(target), uid, gid)),
    )

    ProviderHealthReceiptStore(path).record(
        ModelResponse(
            status="completed",
            provider="cpa_chatgpt",
            model="gpt-5.6-sol",
            output={"status": "ok"},
        ),
        binding="binding",
    )

    assert chown_calls
    assert chown_calls[-1][1:] == (original.st_uid, original.st_gid)
