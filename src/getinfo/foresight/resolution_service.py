from __future__ import annotations

import datetime as dt
from typing import Callable

from getinfo.dossiers.models import DossierSnapshot
from getinfo.dossiers.repository import DossierRepository
from getinfo.foresight.contract_integrity import GovernedContractIntegrity
from getinfo.foresight.forecasts import (
    DossierForecastLedgerAdapter,
    ForecastEntry,
    ForecastOperationReceipt,
    ForecastPersistenceConflict,
    ForecastPersistenceFailure,
    ForecastResolution,
    ForecastTransactionUnavailable,
    canonical_payload_sha256,
    canonical_resolution_payload,
)
from getinfo.foresight.invocation_gateway import ForesightInvocationGateway
from getinfo.foresight.orchestration_context import (
    aware,
    canonical_foresight_context_sha256,
    digest,
    snapshot_evidence_ids,
    unique,
)
from getinfo.foresight.orchestration_types import (
    ForecastResolutionRequest,
    ForesightResolutionResult,
)
from getinfo.foresight.provenance import CanonicalProvenanceResolver
from getinfo.foresight.resolution_outbox import (
    ResolutionEventOutbox,
    ResolutionEventPublishFailure,
    ResolutionOutboxMessage,
    seal_resolution_outbox,
)


class ForecastResolutionService:
    """Governed resolution, calibration, and transactional event publication."""

    def __init__(
        self,
        *,
        repository: DossierRepository,
        invocation_gateway: ForesightInvocationGateway,
        contract_integrity: GovernedContractIntegrity,
        ledger_factory: Callable[[str], DossierForecastLedgerAdapter],
    ) -> None:
        self.repository = repository
        self.invocation_gateway = invocation_gateway
        self.contract_integrity = contract_integrity
        self.ledger_factory = ledger_factory
        self.provenance = CanonicalProvenanceResolver(repository)
        self.outbox = ResolutionEventOutbox(
            repository,
            integrity_key=contract_integrity.journal.integrity_key,
        )

    def resolve(
        self,
        request: ForecastResolutionRequest,
    ) -> ForesightResolutionResult:
        ledger = self.ledger_factory(request.dossier_id)
        try:
            forecast = ledger.get_forecast(request.forecast_id)
        except KeyError:
            return ForesightResolutionResult(
                "blocked_missing_evidence",
                ("forecast_not_found",),
            )
        if not isinstance(forecast, ForecastEntry) or forecast.contract_receipt is None:
            return ForesightResolutionResult(
                "failed_quality_gate",
                ("forecast_not_governed",),
            )
        existing = next(
            (
                item
                for item in ledger.history(forecast.root_forecast_id).resolutions
                if item.forecast_id == request.forecast_id
            ),
            None,
        )
        if existing is not None:
            return self._replay_resolution(request, forecast, existing)
        snapshot, blocker = self._canonical_snapshot(request)
        if blocker is not None:
            return blocker
        assert snapshot is not None
        allowed_evidence = snapshot_evidence_ids(snapshot)
        required_evidence = unique(request.resolution_evidence_ids)
        if not required_evidence or not set(required_evidence).issubset(
            allowed_evidence
        ):
            return ForesightResolutionResult(
                "blocked_missing_evidence",
                ("foresight_evidence_not_bound_to_snapshot",),
            )
        expected_context_sha256 = canonical_foresight_context_sha256(
            dossier_id=request.dossier_id,
            snapshot_id=request.snapshot_id,
            snapshot_sha256=request.snapshot_sha256,
            context_id=request.context_id,
            evidence_ids=required_evidence,
        )
        if request.context_receipt_sha256 != expected_context_sha256:
            return ForesightResolutionResult(
                "blocked_unbound_context",
                ("foresight_context_receipt_mismatch",),
            )
        canonical_sources, provenance_failure = (
            self.provenance.canonical_source_ids(
                snapshot,
                required_evidence,
            )
        )
        if provenance_failure is not None:
            return ForesightResolutionResult(
                provenance_failure.status,
                (provenance_failure.blocker,),
            )
        assert canonical_sources is not None
        if tuple(sorted(set(request.source_ids))) != canonical_sources:
            return ForesightResolutionResult(
                "blocked_untrusted_provenance",
                ("caller_source_identity_mismatch",),
            )
        resolved_at = aware(request.resolved_at, "resolved_at")
        scored, brier_score, blocker = self._score(
            forecast,
            request,
        )
        if blocker is not None:
            return blocker
        payload = canonical_resolution_payload(
            forecast_id=forecast.forecast_id,
            root_forecast_id=forecast.root_forecast_id,
            forecast_contract_sha256=forecast.contract_receipt.contract_sha256,
            status=request.status,
            outcome=request.outcome,
            resolution_evidence_ids=required_evidence,
            source_ids=canonical_sources,
            resolved_at=resolved_at,
            brier_score=brier_score,
            score=scored,
            scoring_rule=forecast.scoring_rule,
        )
        invocation_receipt_id = "invocation_" + digest(
            {
                "stage": "foresight_resolution",
                "dossier_id": request.dossier_id,
                "snapshot_id": request.snapshot_id,
                "forecast_id": request.forecast_id,
                "payload": payload,
            }
        )[:24]
        validation, expectation = self.invocation_gateway.review(
            receipt_id=invocation_receipt_id,
            stage="foresight_resolution",
            dossier_id=request.dossier_id,
            snapshot_id=request.snapshot_id,
            snapshot_sha256=request.snapshot_sha256,
            context_id=request.context_id,
            context_receipt_sha256=request.context_receipt_sha256,
            evidence_ids=required_evidence,
            allowed_evidence_ids=allowed_evidence,
            candidate=payload,
            issued_at=resolved_at,
        )
        if (
            validation.status != "completed_validated"
            or validation.receipt is None
            or expectation is None
        ):
            return ForesightResolutionResult(
                validation.status,
                validation.blockers,
                invocation_expectation=expectation,
            )
        governed = validation.receipt
        operation_receipt = ForecastOperationReceipt(
            receipt_id="forecast_resolution_"
            + canonical_payload_sha256(payload)[:24],
            operation="resolve",
            payload_sha256=canonical_payload_sha256(payload),
            verification_receipt_id=governed.receipt_id,
            status="completed_validated",
            issued_at=resolved_at,
        )
        try:
            resolution = ledger.resolve(
                request.forecast_id,
                status=request.status,
                outcome=request.outcome,
                resolution_evidence_ids=required_evidence,
                source_ids=canonical_sources,
                resolved_at=resolved_at,
                review_receipt_id=operation_receipt.receipt_id,
                score=request.score,
                operation_receipt=operation_receipt,
                invocation_expectation=expectation,
                outbox_factory=lambda item: self._outbox_message(
                    request,
                    item,
                    governed.receipt_id,
                ),
            )
        except (
            ForecastPersistenceConflict,
            ForecastPersistenceFailure,
            ForecastTransactionUnavailable,
        ) as exc:
            return ForesightResolutionResult(
                "blocked_persistence_failure",
                (f"resolution_unit_of_work_failed:{type(exc).__name__}",),
                invocation_expectation=expectation,
            )
        except (TypeError, ValueError) as exc:
            return ForesightResolutionResult(
                "failed_quality_gate",
                (f"resolution_validation_failed:{type(exc).__name__}:{exc}",),
                invocation_expectation=expectation,
            )
        outbox_id = self._outbox_id(resolution)
        try:
            self.outbox.publish(outbox_id)
        except ResolutionEventPublishFailure as exc:
            return ForesightResolutionResult(
                "completed_validated_event_pending",
                (f"resolution_event_outbox_pending:{type(exc).__name__}",),
                resolution,
                expectation,
            )
        return ForesightResolutionResult(
            "completed_validated",
            (),
            resolution,
            expectation,
        )

    def _replay_resolution(
        self,
        request: ForecastResolutionRequest,
        forecast: ForecastEntry,
        resolution: ForecastResolution,
    ) -> ForesightResolutionResult:
        resolved_at = aware(request.resolved_at, "resolved_at")
        scored, brier_score, blocker = self._score(forecast, request)
        if blocker is not None:
            return blocker
        payload = canonical_resolution_payload(
            forecast_id=forecast.forecast_id,
            root_forecast_id=forecast.root_forecast_id,
            forecast_contract_sha256=forecast.contract_receipt.contract_sha256,
            status=request.status,
            outcome=request.outcome,
            resolution_evidence_ids=unique(request.resolution_evidence_ids),
            source_ids=tuple(sorted(set(request.source_ids))),
            resolved_at=resolved_at,
            brier_score=brier_score,
            score=scored,
            scoring_rule=forecast.scoring_rule,
        )
        expected_invocation_id = "invocation_" + digest(
            {
                "stage": "foresight_resolution",
                "dossier_id": request.dossier_id,
                "snapshot_id": request.snapshot_id,
                "forecast_id": request.forecast_id,
                "payload": payload,
            }
        )[:24]
        if (
            resolution.operation_receipt.payload_sha256
            != canonical_payload_sha256(payload)
            or resolution.operation_receipt.verification_receipt_id
            != expected_invocation_id
        ):
            return ForesightResolutionResult(
                "failed_quality_gate",
                ("conflicting_resolution_replay",),
            )
        try:
            self.outbox.publish(self._outbox_id(resolution))
        except ResolutionEventPublishFailure as exc:
            return ForesightResolutionResult(
                "completed_validated_event_pending",
                (f"resolution_event_outbox_pending:{type(exc).__name__}",),
                resolution,
            )
        return ForesightResolutionResult(
            "completed_validated",
            (),
            resolution,
        )

    def flush_outbox(self) -> int:
        return self.outbox.publish_pending()

    def _canonical_snapshot(
        self,
        request: ForecastResolutionRequest,
    ) -> tuple[DossierSnapshot | None, ForesightResolutionResult | None]:
        snapshot = self.repository.latest_snapshot(request.dossier_id)
        if snapshot is None:
            return None, ForesightResolutionResult(
                "blocked_missing_evidence",
                ("canonical_snapshot_missing",),
            )
        dossier = self.repository.get(request.dossier_id)
        if (
            snapshot.id != request.snapshot_id
            or snapshot.content_sha256 != request.snapshot_sha256
            or snapshot.dossier_version != dossier.version
        ):
            return None, ForesightResolutionResult(
                "deferred_stale_snapshot",
                ("canonical_snapshot_mismatch",),
            )
        return snapshot, None

    @staticmethod
    def _score(
        forecast: ForecastEntry,
        request: ForecastResolutionRequest,
    ) -> tuple[
        float | None,
        float | None,
        ForesightResolutionResult | None,
    ]:
        if request.status == "expired_unresolved":
            if request.outcome is not None or request.score is not None:
                return None, None, ForesightResolutionResult(
                    "failed_quality_gate",
                    ("unresolved_forecast_cannot_be_scored",),
                )
            return None, None, None
        if forecast.outcome_kind == "binary":
            if not isinstance(request.outcome, bool) or (
                (request.status == "confirmed") != request.outcome
            ):
                return None, None, ForesightResolutionResult(
                    "failed_quality_gate",
                    ("binary_resolution_outcome_invalid",),
                )
            brier = round(
                (forecast.probability - float(request.outcome)) ** 2,
                12,
            )
            return brier, brier, None
        if request.outcome is None or request.score is None:
            return None, None, ForesightResolutionResult(
                "failed_quality_gate",
                ("nonbinary_resolution_score_missing",),
            )
        return request.score, None, None

    @staticmethod
    def _outbox_id(resolution: ForecastResolution) -> str:
        return "foresight_resolution_outbox_" + digest(
            {
                "schema": "foresight.resolution_outbox.v1",
                "resolution_id": resolution.resolution_id,
            }
        )[:32]

    def _outbox_message(
        self,
        request: ForecastResolutionRequest,
        resolution: ForecastResolution,
        model_receipt_id: str,
    ) -> ResolutionOutboxMessage:
        outbox_id = self._outbox_id(resolution)
        event_payload = {
            "snapshot_id": request.snapshot_id,
            "forecast_id": request.forecast_id,
            "resolution_id": resolution.resolution_id,
            "brier_score": resolution.brier_score,
            "model_receipt_id": model_receipt_id,
        }
        created_at = resolution.resolved_at.isoformat()
        payload_sha256, signature = seal_resolution_outbox(
            integrity_key=self.contract_integrity.journal.integrity_key,
            outbox_id=outbox_id,
            dossier_id=request.dossier_id,
            forecast_id=request.forecast_id,
            resolution_id=resolution.resolution_id,
            event_type="foresight.forecast_resolved",
            event_payload=event_payload,
            created_at=created_at,
        )
        return ResolutionOutboxMessage(
            outbox_id=outbox_id,
            dossier_id=request.dossier_id,
            forecast_id=request.forecast_id,
            resolution_id=resolution.resolution_id,
            event_type="foresight.forecast_resolved",
            event_payload=event_payload,
            event_payload_sha256=payload_sha256,
            outbox_hmac_sha256=signature,
            created_at=created_at,
        )


__all__ = ["ForecastResolutionService"]
