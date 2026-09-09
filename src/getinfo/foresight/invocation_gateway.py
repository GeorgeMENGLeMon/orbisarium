from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Mapping

from filelock import FileLock

from getinfo.foresight.forecasts import canonical_payload_sha256
from getinfo.foresight.orchestration_context import aware, canonical_json, digest
from getinfo.harness.capabilities import (
    CapabilityRequirements,
    ModelRequest,
    RoutingPolicy,
)
from getinfo.harness.drivers import ModelRegistry
from getinfo.harness.invocation_journal import (
    GovernedInvocationJournal,
    InvocationExpectation,
    InvocationValidationResult,
)
from getinfo.harness.provider_errors import (
    OperationalProviderError,
    ProviderTelemetryError,
)


class ForesightInvocationGateway:
    """Invoke a configured model and persist its governed audit receipt."""

    def __init__(
        self,
        *,
        model_registry: ModelRegistry,
        invocation_journal: GovernedInvocationJournal,
        requirements: CapabilityRequirements | None = None,
        routing_policy: RoutingPolicy | None = None,
        timeout_seconds: float = 180.0,
        permit_ttl_seconds: float = 300.0,
        gateway_id: str = "foresight_invocation_gateway",
        clock: object | None = None,
    ) -> None:
        self.model_registry = model_registry
        self.invocation_journal = invocation_journal
        self.requirements = requirements or CapabilityRequirements("high")
        self.routing_policy = routing_policy or RoutingPolicy()
        self.timeout_seconds = float(timeout_seconds)
        self.permit_ttl_seconds = float(permit_ttl_seconds)
        self.gateway_id = str(gateway_id).strip()
        self._clock = clock if callable(clock) else lambda: dt.datetime.now(dt.UTC)

    @staticmethod
    def _capability_contract_sha256(
        requirements: CapabilityRequirements,
        capabilities: object,
    ) -> str:
        return digest(
            {
                "schema": "model.capability_contract.v1",
                "requirements": {
                    "minimum_reasoning_tier": requirements.minimum_reasoning_tier,
                    "requires_structured_output": (
                        requirements.requires_structured_output
                    ),
                    "requires_tools": sorted(requirements.requires_tools),
                    "requires_multimodal": requirements.requires_multimodal,
                    "requires_vision_input": requirements.requires_vision_input,
                    "requires_image_generation": (
                        requirements.requires_image_generation
                    ),
                    "minimum_context_tokens": requirements.minimum_context_tokens,
                },
                "selected": {
                    "provider": str(getattr(capabilities, "provider", "")),
                    "model": str(getattr(capabilities, "model", "")),
                    "reasoning_tier": str(
                        getattr(capabilities, "reasoning_tier", "")
                    ),
                    "structured_output": bool(
                        getattr(capabilities, "structured_output", False)
                    ),
                    "tools": sorted(getattr(capabilities, "tools", ())),
                    "multimodal": bool(
                        getattr(capabilities, "multimodal", False)
                    ),
                    "vision_input": bool(
                        getattr(capabilities, "vision_input", False)
                    ),
                    "image_generation": bool(
                        getattr(capabilities, "image_generation", False)
                    ),
                    "context_tokens": int(
                        getattr(capabilities, "context_tokens", 0)
                    ),
                },
            }
        )

    def review(
        self,
        *,
        receipt_id: str,
        stage: str,
        dossier_id: str,
        snapshot_id: str,
        snapshot_sha256: str,
        context_id: str,
        context_receipt_sha256: str,
        evidence_ids: tuple[str, ...],
        allowed_evidence_ids: tuple[str, ...],
        candidate: Mapping[str, object],
        issued_at: dt.datetime,
    ) -> tuple[InvocationValidationResult, InvocationExpectation | None]:
        candidate_sha256 = canonical_payload_sha256(candidate)
        request = ModelRequest(
            request_id="foresight_review_" + candidate_sha256[:24],
            agent_id=stage,
            prompt=(
                "Critically review this canonical, evidence-bound foresight candidate. "
                "Return the exact candidate_sha256 and critic_status pass or fail. "
                "Do not rewrite evidence or snapshot bindings.\n\n"
                f"CANDIDATE_SHA256: {candidate_sha256}\n"
                f"CANONICAL_CANDIDATE_JSON: {canonical_json(candidate)}"
            ),
            output_schema={
                "type": "object",
                "required": [
                    "candidate_sha256",
                    "critic_status",
                    "critic_findings",
                ],
                "properties": {
                    "candidate_sha256": {"type": "string"},
                    "critic_status": {"type": "string", "enum": ["pass", "fail"]},
                    "critic_findings": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                },
            },
            timeout_seconds=self.timeout_seconds,
            no_content_log=True,
            metadata={
                "dossier_id": dossier_id,
                "snapshot_id": snapshot_id,
                "snapshot_sha256": snapshot_sha256,
                "context_id": context_id,
                "context_receipt_sha256": context_receipt_sha256,
                "evidence_ids": list(evidence_ids),
                "candidate_sha256": candidate_sha256,
            },
        )
        route = self.model_registry.select(
            self.requirements,
            self.routing_policy,
            request=request,
        )
        if route.status != "selected" or route.driver is None or route.capabilities is None:
            return (
                InvocationValidationResult(
                    "blocked_model_unavailable",
                    tuple(route.blockers or ("no_compatible_model",)),
                ),
                None,
            )
        context_created = aware(issued_at, "issued_at")
        capability_contract_sha256 = self._capability_contract_sha256(
            self.requirements,
            route.capabilities,
        )
        permit_id = "permit_" + digest(
            {
                "schema": "foresight.invocation_permit.v1",
                "receipt_id": receipt_id,
                "stage": stage,
                "dossier_id": dossier_id,
                "snapshot_id": snapshot_id,
                "snapshot_sha256": snapshot_sha256,
                "context_receipt_sha256": context_receipt_sha256,
                "evidence_ids": evidence_ids,
                "candidate_sha256": candidate_sha256,
                "provider": route.capabilities.provider,
                "model": route.capabilities.model,
                "capability_contract_sha256": capability_contract_sha256,
                "config_revision": self.model_registry.config_revision,
            }
        )[:24]
        invocation_lock = FileLock(
            str(Path(self.invocation_journal.path)) + f".{receipt_id}.invoke.lock"
        )
        with invocation_lock:
            now = aware(self._clock(), "gateway clock")
            permit = self.invocation_journal.get_permit(permit_id)
            if permit is None:
                permit = self.invocation_journal.issue_permit(
                    permit_id=permit_id,
                    stage=stage,
                    dossier_id=dossier_id,
                    snapshot_id=snapshot_id,
                    snapshot_sha256=snapshot_sha256,
                    context_id=context_id,
                    context_receipt_sha256=context_receipt_sha256,
                    evidence_ids=evidence_ids,
                    provider=route.capabilities.provider,
                    model=route.capabilities.model,
                    capability_contract_sha256=capability_contract_sha256,
                    config_revision=self.model_registry.config_revision,
                    candidate_sha256=candidate_sha256,
                    context_created_at=context_created.isoformat(),
                    issued_at=now.isoformat(),
                    expires_at=(
                        now + dt.timedelta(seconds=self.permit_ttl_seconds)
                    ).isoformat(),
                    gateway_id=self.gateway_id,
                )
            expectation = InvocationExpectation(
                stage=stage,
                dossier_id=dossier_id,
                snapshot_id=snapshot_id,
                snapshot_sha256=snapshot_sha256,
                context_receipt_sha256=context_receipt_sha256,
                required_evidence_ids=evidence_ids,
                allowed_evidence_ids=allowed_evidence_ids,
                candidate_sha256=candidate_sha256,
                require_critic_pass=True,
                provider=permit.provider,
                model=permit.model,
                capability_contract_sha256=permit.capability_contract_sha256,
                config_revision=permit.config_revision,
                permit_id=permit.permit_id,
                context_created_at=permit.context_created_at,
                permit_issued_at=permit.issued_at,
                permit_expires_at=permit.expires_at,
                validated_at=now.isoformat(),
                gateway_id=permit.gateway_id,
            )
            existing = self.invocation_journal.resolve(receipt_id, expectation)
            if existing.status == "completed_validated":
                try:
                    replayed = self.invocation_journal.load_gateway_output(
                        receipt_id
                    )
                except (OSError, ValueError, json.JSONDecodeError):
                    replayed = None
                if replayed is None:
                    return (
                        InvocationValidationResult(
                            "blocked_unverified_invocation",
                            ("invocation_model_output_not_replayable",),
                            existing.receipt,
                        ),
                        expectation,
                    )
                return existing, expectation
            if existing.blockers != ("invocation_receipt_missing",):
                return existing, expectation
            try:
                prepared = self.invocation_journal.recover_gateway_output(
                    receipt_id,
                    permit,
                )
            except (OSError, ValueError, json.JSONDecodeError):
                return (
                    InvocationValidationResult(
                        "blocked_unverified_invocation",
                        ("invocation_model_output_integrity_failed",),
                    ),
                    expectation,
                )
            if prepared is not None:
                prepared_receipt, _prepared_output = prepared
                self.invocation_journal.append(prepared_receipt)
                return (
                    self.invocation_journal.resolve(receipt_id, expectation),
                    expectation,
                )
            try:
                response = route.driver.generate_json(request)
            except OperationalProviderError as exc:
                return (
                    InvocationValidationResult(
                        "blocked_model_unavailable",
                        (f"model_invocation_failed:{type(exc).__name__}",),
                    ),
                    expectation,
                )
            try:
                route.driver.record_health(response)
            except ProviderTelemetryError:
                pass
            if (
                response.provider != route.capabilities.provider
                or response.model != route.capabilities.model
            ):
                return (
                    InvocationValidationResult(
                        "failed_quality_gate",
                        ("model_response_identity_mismatch",),
                    ),
                    expectation,
                )
            output = response.output if isinstance(response.output, dict) else {}
            critic_status = str(output.get("critic_status") or "fail")
            if output.get("candidate_sha256") != candidate_sha256:
                critic_status = "fail"
            try:
                receipt = self.invocation_journal.stage_gateway_output(
                    permit,
                    output=dict(output),
                    receipt_id=receipt_id,
                    model_call_id=str(response.trace_id or request.request_id),
                    status=response.status,
                    fallback_used=response.fallback_used,
                    critic_status=(
                        critic_status
                        if critic_status in {"pass", "fail"}
                        else "fail"
                    ),
                    candidate_sha256=candidate_sha256,
                    created_at=aware(self._clock(), "gateway clock").isoformat(),
                )
                self.invocation_journal.append(receipt)
            except (OSError, ValueError):
                winning = self.invocation_journal.resolve(receipt_id, expectation)
                if winning.status == "completed_validated":
                    return winning, expectation
                return (
                    InvocationValidationResult(
                        "blocked_unverified_invocation",
                        ("invocation_journal_append_failed",),
                    ),
                    expectation,
                )
            return self.invocation_journal.resolve(receipt_id, expectation), expectation


__all__ = ["ForesightInvocationGateway"]
