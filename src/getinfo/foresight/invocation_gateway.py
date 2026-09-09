from __future__ import annotations

import datetime as dt
from typing import Mapping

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
    GovernedInvocationReceipt,
    InvocationExpectation,
    InvocationValidationResult,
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
    ) -> None:
        self.model_registry = model_registry
        self.invocation_journal = invocation_journal
        self.requirements = requirements or CapabilityRequirements("high")
        self.routing_policy = routing_policy or RoutingPolicy()
        self.timeout_seconds = float(timeout_seconds)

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
    ) -> tuple[InvocationValidationResult, InvocationExpectation]:
        candidate_sha256 = canonical_payload_sha256(candidate)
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
        )
        existing = self.invocation_journal.resolve(receipt_id, expectation)
        if existing.status == "completed_validated":
            return existing, expectation
        if existing.blockers != ("invocation_receipt_missing",):
            return existing, expectation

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
                expectation,
            )
        try:
            response = route.driver.generate_json(request)
            route.driver.record_health(response)
        except Exception as exc:
            return (
                InvocationValidationResult(
                    "blocked_model_unavailable",
                    (f"model_invocation_failed:{type(exc).__name__}",),
                ),
                expectation,
            )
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
        receipt = GovernedInvocationReceipt(
            receipt_id=receipt_id,
            stage=stage,
            dossier_id=dossier_id,
            snapshot_id=snapshot_id,
            snapshot_sha256=snapshot_sha256,
            context_id=context_id,
            context_receipt_sha256=context_receipt_sha256,
            evidence_ids=evidence_ids,
            provider=response.provider,
            model=response.model,
            model_call_id=str(response.trace_id or request.request_id),
            permit_id="permit_" + digest(
                {
                    "stage": stage,
                    "snapshot_id": snapshot_id,
                    "context_receipt_sha256": context_receipt_sha256,
                    "candidate_sha256": candidate_sha256,
                }
            )[:24],
            status=response.status,
            fallback_used=response.fallback_used,
            critic_status=critic_status if critic_status in {"pass", "fail"} else "fail",
            candidate_sha256=candidate_sha256,
            created_at=aware(issued_at, "issued_at").isoformat(),
        )
        try:
            self.invocation_journal.append(receipt)
        except (OSError, ValueError):
            return (
                InvocationValidationResult(
                    "blocked_unverified_invocation",
                    ("invocation_journal_append_failed",),
                ),
                expectation,
            )
        return self.invocation_journal.resolve(receipt_id, expectation), expectation


__all__ = ["ForesightInvocationGateway"]
