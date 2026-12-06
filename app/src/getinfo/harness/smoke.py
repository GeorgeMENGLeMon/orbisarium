from __future__ import annotations

from pathlib import Path
from dataclasses import replace
from typing import Any

from getinfo.harness.capabilities import (
    CapabilityRequirements,
    ModelRequest,
    ModelResponse,
    RoutingPolicy,
)
from getinfo.harness.drivers import ModelRegistry, required_capability_proofs
from getinfo.harness.traces import SafeModelTraceWriter
from getinfo.harness.adapters.common import validate_structured_output


def run_model_provider_smoke(
    *,
    registry: ModelRegistry,
    requirements: CapabilityRequirements,
    policy: RoutingPolicy,
    request: ModelRequest,
    trace_path: str | Path,
) -> dict[str, Any]:
    """Run one content-safe provider call and return an explicit verdict.

    A route declaration or a configured credential is never enough to pass.
    Only a completed, schema-valid response from the selected driver produces
    ``pass``. Provider and routing failures remain visible and cannot be
    converted into synthetic success payloads.
    """

    preferred_order = {
        provider: index for index, provider in enumerate(policy.preferred_providers)
    }
    ordered_drivers = sorted(
        registry.drivers,
        key=lambda driver: preferred_order.get(
            driver.capabilities().provider,
            len(preferred_order),
        ),
    )
    attempts: list[dict[str, Any]] = []
    blockers: set[str] = set()
    deferred: set[str] = set()
    writer = SafeModelTraceWriter(trace_path)
    for driver in ordered_drivers:
        route = ModelRegistry((driver,)).select(
            requirements,
            policy,
            request=request,
        )
        if route.driver is None:
            blockers.update(route.blockers)
            deferred.update(route.deferred_capabilities)
            continue
        response = route.driver.generate_json(request)
        if response.status == "completed" and validate_structured_output(
            response.output,
            request.output_schema,
        ) is None:
            response = ModelResponse(
                status="failed",
                provider=response.provider,
                model=response.model,
                error_type="invalid_structured_output",
            )
        proof = request.metadata.get("conformance_proof", {})
        expected = proof.get("expected_output", {}) if isinstance(proof, dict) else {}
        if response.status == "completed" and isinstance(expected, dict):
            actual = response.output or {}
            if any(actual.get(key) != value for key, value in expected.items()):
                response = ModelResponse(
                    status="failed",
                    provider=response.provider,
                    model=response.model,
                    error_type="conformance_proof_failed",
                )
        if response.status == "completed":
            response = replace(
                response,
                metadata={
                    **response.metadata,
                    "verified_capabilities": sorted(
                        required_capability_proofs(requirements)
                    ),
                },
            )
        record_health = getattr(route.driver, "record_health", None)
        if callable(record_health):
            record_health(response)
        writer.record(request=request, response=response)
        attempts.append(
            {
                "provider": response.provider,
                "model": response.model,
                "status": response.status,
                "error_type": response.error_type,
            }
        )
        if response.status == "completed":
            return {
                "status": "pass",
                "completed": True,
                "provider": response.provider,
                "model": response.model,
                "output_keys": sorted((response.output or {}).keys()),
                "error_type": None,
                "attempts": attempts,
            }

    if not attempts:
        provider = (
            policy.preferred_providers[0]
            if policy.preferred_providers
            else "unresolved"
        )
        response = ModelResponse(
            status="blocked",
            provider=provider,
            model="unresolved",
            error_type="model_unavailable",
        )
        writer.record(request=request, response=response)
        return {
            "status": "blocked_model_unavailable",
            "completed": False,
            "provider": provider,
            "model": None,
            "blockers": sorted(blockers or {"no_compatible_model"}),
            "deferred_capabilities": sorted(deferred),
            "error_type": response.error_type,
            "attempts": [],
        }
    return {
        "status": "blocked_model_unavailable",
        "completed": False,
        "provider": attempts[-1]["provider"],
        "model": attempts[-1]["model"],
        "error_type": "all_compatible_models_failed",
        "blockers": [],
        "alternative_route_blockers": sorted(blockers),
        "deferred_capabilities": sorted(deferred),
        "attempts": attempts,
    }
