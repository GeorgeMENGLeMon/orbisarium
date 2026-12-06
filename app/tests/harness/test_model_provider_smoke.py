from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from getinfo.harness.capabilities import (
    CapabilityRequirements,
    CostEstimate,
    ModelCapabilities,
    ModelRequest,
    ModelResponse,
    ProviderHealth,
    RoutingPolicy,
)
from getinfo.harness.drivers import ModelRegistry
from getinfo.harness.smoke import run_model_provider_smoke
from scripts.model_provider_smoke import _build_synthetic_probe


@dataclass
class _SmokeDriver:
    health_status: str
    response_status: str
    error_type: str | None = None
    output: dict[str, object] | None = None
    provider: str = "smoke"
    model: str = "smoke-model"

    def capabilities(self) -> ModelCapabilities:
        return ModelCapabilities(
            provider=self.provider,
            model=self.model,
            reasoning_tier="xhigh",
            structured_output=True,
            context_tokens=200000,
        )

    def healthcheck(self) -> ProviderHealth:
        return ProviderHealth(
            provider=self.provider,
            model=self.model,
            status=self.health_status,
            checked_at="2026-07-11T00:00:00+00:00",
        )

    def estimate(self, request: ModelRequest) -> CostEstimate:
        return CostEstimate(
            provider="smoke",
            model="smoke-model",
            estimated_input_tokens=10,
            estimated_output_tokens=10,
            estimated_cost_usd=None,
            confidence="unknown",
            basis="test",
        )

    def generate_json(self, request: ModelRequest) -> ModelResponse:
        if self.response_status == "completed":
            return ModelResponse(
                status="completed",
                provider=self.provider,
                model=self.model,
                output=self.output or {"status": "ok"},
            )
        return ModelResponse(
            status=self.response_status,
            provider=self.provider,
            model=self.model,
            error_type=self.error_type,
        )


def _request() -> ModelRequest:
    return ModelRequest(
        request_id="smoke_request",
        agent_id="critic",
        prompt='Return exactly {"status":"ok"}.',
        output_schema={
            "type": "object",
            "required": ["status"],
            "properties": {"status": {"type": "string", "const": "ok"}},
        },
        no_content_log=True,
    )


def test_smoke_reports_explicit_block_when_no_model_is_available(
    tmp_path: Path,
) -> None:
    result = run_model_provider_smoke(
        registry=ModelRegistry(
            (_SmokeDriver("unavailable", "blocked", "missing_credentials"),)
        ),
        requirements=CapabilityRequirements(minimum_reasoning_tier="high"),
        policy=RoutingPolicy(preferred_providers=("smoke",)),
        request=_request(),
        trace_path=tmp_path / "trace.jsonl",
    )

    assert result["status"] == "blocked_model_unavailable"
    assert result["completed"] is False


def test_smoke_never_treats_provider_503_as_pass(tmp_path: Path) -> None:
    result = run_model_provider_smoke(
        registry=ModelRegistry(
            (_SmokeDriver("available", "failed", "http_503"),)
        ),
        requirements=CapabilityRequirements(minimum_reasoning_tier="high"),
        policy=RoutingPolicy(preferred_providers=("smoke",)),
        request=_request(),
        trace_path=tmp_path / "trace.jsonl",
    )

    assert result["status"] == "blocked_model_unavailable"
    assert result["completed"] is False
    assert result["attempts"][0]["error_type"] == "http_503"


def test_smoke_pass_requires_completed_structured_response(tmp_path: Path) -> None:
    trace_path = tmp_path / "trace.jsonl"
    result = run_model_provider_smoke(
        registry=ModelRegistry((_SmokeDriver("available", "completed"),)),
        requirements=CapabilityRequirements(minimum_reasoning_tier="high"),
        policy=RoutingPolicy(preferred_providers=("smoke",)),
        request=_request(),
        trace_path=trace_path,
    )

    assert result["status"] == "pass"
    assert result["completed"] is True
    assert trace_path.exists()


def test_smoke_revalidates_completed_driver_output(tmp_path: Path) -> None:
    result = run_model_provider_smoke(
        registry=ModelRegistry(
            (
                _SmokeDriver(
                    "available",
                    "completed",
                    output={"status": "wrong"},
                ),
            )
        ),
        requirements=CapabilityRequirements(minimum_reasoning_tier="high"),
        policy=RoutingPolicy(preferred_providers=("smoke",)),
        request=_request(),
        trace_path=tmp_path / "trace.jsonl",
    )

    assert result["status"] == "blocked_model_unavailable"
    assert result["completed"] is False
    assert result["attempts"][0]["error_type"] == "invalid_structured_output"


def test_smoke_continues_to_next_compatible_provider(tmp_path: Path) -> None:
    first = _SmokeDriver(
        "available",
        "failed",
        "http_503",
        provider="first",
        model="first-model",
    )
    second = _SmokeDriver(
        "available",
        "completed",
        provider="second",
        model="second-model",
    )

    result = run_model_provider_smoke(
        registry=ModelRegistry((first, second)),
        requirements=CapabilityRequirements(minimum_reasoning_tier="high"),
        policy=RoutingPolicy(preferred_providers=("first", "second")),
        request=_request(),
        trace_path=tmp_path / "trace.jsonl",
    )

    assert result["status"] == "pass"
    assert result["provider"] == "second"
    assert [item["provider"] for item in result["attempts"]] == ["first", "second"]


def test_smoke_rejects_schema_valid_but_incorrect_hidden_conformance_proof(
    tmp_path: Path,
) -> None:
    request = ModelRequest(
        request_id="strong_probe",
        agent_id="critic",
        prompt="Use the supplied tools and image.",
        output_schema={
            "type": "object",
            "required": ["status", "file_sha256", "vision_label"],
            "properties": {
                "status": {"type": "string", "const": "ok"},
                "file_sha256": {"type": "string"},
                "vision_label": {"type": "string"},
            },
        },
        metadata={
            "conformance_proof": {
                "expected_output": {
                    "file_sha256": "expected-secret-hash",
                    "vision_label": "magenta",
                }
            }
        },
    )
    driver = _SmokeDriver(
        "available",
        "completed",
        output={
            "status": "ok",
            "file_sha256": "guessed",
            "vision_label": "magenta",
        },
    )

    result = run_model_provider_smoke(
        registry=ModelRegistry((driver,)),
        requirements=CapabilityRequirements(minimum_reasoning_tier="high"),
        policy=RoutingPolicy(preferred_providers=("smoke",)),
        request=request,
        trace_path=tmp_path / "trace.jsonl",
    )

    assert result["status"] == "blocked_model_unavailable"
    assert result["attempts"][0]["error_type"] == "conformance_proof_failed"


def test_single_strong_probe_keeps_expected_answers_out_of_prompt_and_schema(
    tmp_path: Path,
) -> None:
    probe = _build_synthetic_probe(
        tmp_path / "fixture",
        route_id="single_strong_model",
        requires_vision_input=True,
    )
    expected = probe["metadata"]["conformance_proof"]["expected_output"]

    assert expected["file_marker"] not in probe["prompt"]
    assert expected["file_sha256"] not in probe["prompt"]
    assert expected["file_marker"] not in str(probe["output_schema"])
    assert expected["file_sha256"] not in str(probe["output_schema"])
    assert Path(probe["image_paths"][0]).read_bytes().startswith(b"\x89PNG")
