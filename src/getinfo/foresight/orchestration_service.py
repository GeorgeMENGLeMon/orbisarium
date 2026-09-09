from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from getinfo.dossiers.models import DossierAction, DossierSnapshot
from getinfo.dossiers.repository import DossierRepository
from getinfo.dossiers.service import DossierService
from getinfo.foresight.actions import CompiledAction, compile_action
from getinfo.foresight.convergence import (
    ConvergenceSignal,
    detect_convergence,
)
from getinfo.foresight.contract_integrity import GovernedContractIntegrity
from getinfo.foresight.forecasts import (
    DossierForecastLedgerAdapter,
    ForecastContractReceipt,
    ForecastEntry,
    ForecastPersistenceConflict,
    ForecastPersistenceFailure,
    ForecastTransactionUnavailable,
    canonical_forecast_contract_payload,
    canonical_payload_sha256,
)
from getinfo.foresight.invocation_gateway import ForesightInvocationGateway
from getinfo.foresight.operations import (
    ForesightOperation,
    ForesightOperationRegistry,
    canonical_operation_identity,
    operation_result_payload,
    replay_action,
    replay_expectation,
)
from getinfo.foresight.opportunities import OpportunityVector, detect_opportunity
from getinfo.foresight.orchestration_context import (
    canonical_foresight_context_sha256,
    digest,
    plain,
    snapshot_evidence_ids,
    unique,
)
from getinfo.foresight.orchestration_types import (
    ForecastResolutionRequest,
    ForesightOrchestrationRequest,
    ForesightOrchestrationResult,
    ForesightResolutionResult,
)
from getinfo.foresight.provenance import CanonicalProvenanceResolver
from getinfo.foresight.resolution_service import ForecastResolutionService
from getinfo.foresight.trajectories import Trajectory, build_trajectory
from getinfo.harness.invocation_journal import GovernedInvocationReceipt


@dataclass(frozen=True)
class _PreparedForesight:
    trajectory: Trajectory
    convergence: ConvergenceSignal
    opportunity: OpportunityVector
    forecast_id: str
    invocation_receipt_id: str
    candidate: dict[str, object]


class ProductionForesightOrchestrator:
    """Canonical snapshot to governed forecast, bounded action, and calibration."""

    def __init__(
        self,
        repository: DossierRepository,
        invocation_gateway: ForesightInvocationGateway,
    ) -> None:
        self.repository = repository
        self.invocation_gateway = invocation_gateway
        self.provenance = CanonicalProvenanceResolver(repository)
        self.contract_integrity = GovernedContractIntegrity(
            repository,
            invocation_gateway.invocation_journal,
        )
        self.operations = ForesightOperationRegistry(
            repository,
            lock_root=str(invocation_gateway.invocation_journal.path) + ".operations",
            integrity_key=invocation_gateway.invocation_journal.integrity_key,
        )
        self.resolution_service = ForecastResolutionService(
            repository=repository,
            invocation_gateway=invocation_gateway,
            contract_integrity=self.contract_integrity,
            ledger_factory=self.forecast_ledger,
        )

    def forecast_ledger(self, dossier_id: str) -> DossierForecastLedgerAdapter:
        return DossierForecastLedgerAdapter(
            self.repository,
            dossier_id=dossier_id,
            contract_integrity=self.contract_integrity,
        )

    def _canonical_snapshot(
        self,
        *,
        dossier_id: str,
        snapshot_id: str,
        snapshot_sha256: str,
    ) -> tuple[DossierSnapshot | None, ForesightOrchestrationResult | None]:
        snapshot = self.repository.latest_snapshot(dossier_id)
        if snapshot is None:
            return None, ForesightOrchestrationResult(
                "blocked_missing_evidence",
                ("canonical_snapshot_missing",),
            )
        dossier = self.repository.get(dossier_id)
        if (
            snapshot.id != snapshot_id
            or snapshot.content_sha256 != snapshot_sha256
            or snapshot.dossier_version != dossier.version
        ):
            return None, ForesightOrchestrationResult(
                "deferred_stale_snapshot",
                ("canonical_snapshot_mismatch",),
            )
        return snapshot, None

    @staticmethod
    def _bound_evidence(
        snapshot: DossierSnapshot,
        required: tuple[str, ...],
    ) -> tuple[tuple[str, ...], ForesightOrchestrationResult | None]:
        allowed = snapshot_evidence_ids(snapshot)
        required = unique(required)
        if not required or not set(required).issubset(allowed):
            return allowed, ForesightOrchestrationResult(
                "blocked_missing_evidence",
                ("foresight_evidence_not_bound_to_snapshot",),
            )
        return allowed, None

    def _prepare(
        self,
        request: ForesightOrchestrationRequest,
        snapshot: DossierSnapshot,
    ) -> tuple[_PreparedForesight | None, ForesightOrchestrationResult | None]:
        hypothesis_ids = {
            str(item.get("id") or "")
            for item in snapshot.snapshot.get("hypotheses", [])
            if isinstance(item, Mapping)
        }
        if request.forecast.hypothesis_id not in hypothesis_ids:
            return None, ForesightOrchestrationResult(
                "blocked_missing_evidence",
                ("forecast_hypothesis_not_in_snapshot",),
            )
        required_evidence = unique(
            (
                *(item.evidence_id for item in request.observations),
                *(
                    evidence_id
                    for branch in request.convergence.branches
                    for evidence_id in branch.evidence_ids
                ),
            )
        )
        _allowed, blocker = self._bound_evidence(snapshot, required_evidence)
        if blocker is not None:
            return None, blocker
        canonicalized, provenance_failure = self.provenance.canonicalize(
            request,
            snapshot,
        )
        if provenance_failure is not None:
            return None, ForesightOrchestrationResult(
                provenance_failure.status,
                (provenance_failure.blocker,),
            )
        assert canonicalized is not None
        try:
            trajectory = build_trajectory(
                dossier_id=request.dossier_id,
                observations=canonicalized.observations,
                coverage=canonicalized.coverage,
                window_days=canonicalized.coverage.window_days,
                as_of=request.now,
            )
            convergence = detect_convergence(
                dossier_id=request.dossier_id,
                branches=canonicalized.branches,
                shared_bottleneck=request.convergence.shared_bottleneck,
                direction=request.convergence.direction,
                alternatives=request.convergence.alternatives,
                expires_at=request.convergence.expires_at,
                minimum_independent_branches=(
                    request.convergence.minimum_independent_branches
                ),
            )
            if convergence is None:
                return None, ForesightOrchestrationResult(
                    "deferred_insufficient_convergence",
                    ("independent_convergence_not_established",),
                    trajectory=trajectory,
                )
            opportunity_id = "opportunity_" + digest(
                {
                    "dossier_id": request.dossier_id,
                    "snapshot_id": request.snapshot_id,
                    "why_now": request.opportunity.why_now,
                    "evidence_ids": trajectory.evidence_ids,
                    "convergence_id": convergence.signal_id,
                }
            )[:24]
            opportunity = detect_opportunity(
                opportunity_id=opportunity_id,
                dossier_id=request.dossier_id,
                opportunity_type=request.opportunity.opportunity_type,
                why_now=request.opportunity.why_now,
                enabling_changes=request.opportunity.enabling_changes,
                prerequisites=request.opportunity.prerequisites,
                competition=request.opportunity.competition,
                expected_value=request.opportunity.expected_value,
                cost=request.opportunity.cost,
                reversibility=request.opportunity.reversibility,
                user_fit=request.opportunity.user_fit,
                uncertainty=request.opportunity.uncertainty,
                expires_at=request.opportunity.expires_at,
                novelty=request.opportunity.novelty,
                enabling_change_strength=(
                    request.opportunity.enabling_change_strength
                ),
                expected_information_gain=(
                    request.opportunity.expected_information_gain
                ),
                tractability=request.opportunity.tractability,
                public_confidence=request.opportunity.public_confidence,
                falsifiers=request.opportunity.falsifiers,
                causal_hypothesis=request.opportunity.causal_hypothesis,
                trajectory=trajectory,
                convergence=convergence,
                now=request.now,
            )
        except (TypeError, ValueError) as exc:
            return None, ForesightOrchestrationResult(
                "failed_quality_gate",
                (f"foresight_derivation_failed:{type(exc).__name__}:{exc}",),
            )
        forecast_id = "forecast_" + digest(
            {
                "dossier_id": request.dossier_id,
                "snapshot_id": request.snapshot_id,
                "statement": request.forecast.statement,
                "horizon": request.forecast.horizon,
            }
        )[:24]
        receipt_core = {
            "stage": "foresight_synthesis",
            "dossier_id": request.dossier_id,
            "snapshot_id": request.snapshot_id,
            "context_receipt_sha256": request.context_receipt_sha256,
            "forecast_id": forecast_id,
            "statement": request.forecast.statement,
            "evidence_ids": opportunity.evidence_ids,
        }
        invocation_receipt_id = "invocation_" + digest(receipt_core)[:24]
        candidate = canonical_forecast_contract_payload(
            forecast_id=forecast_id,
            root_forecast_id=forecast_id,
            previous_revision_id=None,
            dossier_id=request.dossier_id,
            snapshot_id=request.snapshot_id,
            snapshot_sha256=request.snapshot_sha256,
            context_receipt_sha256=request.context_receipt_sha256,
            model_receipt_id=invocation_receipt_id,
            hypothesis_id=request.forecast.hypothesis_id,
            domain=request.forecast.domain,
            statement=request.forecast.statement,
            probability=request.forecast.probability,
            horizon=request.forecast.horizon,
            created_at=request.now,
            confirmation_triggers=request.forecast.confirmation_triggers,
            falsifiers=request.forecast.falsifiers,
            resolution_rule=request.forecast.resolution_rule,
            reference_class=request.forecast.reference_class,
            base_rate=request.forecast.base_rate,
            evidence_ids=opportunity.evidence_ids,
            source_ids=opportunity.source_ids,
            evidence_quality=request.forecast.evidence_quality,
            outcome_kind=request.forecast.outcome_kind,
            scoring_rule=request.forecast.scoring_rule,
        )
        return (
            _PreparedForesight(
                trajectory,
                convergence,
                opportunity,
                forecast_id,
                invocation_receipt_id,
                candidate,
            ),
            None,
        )

    @staticmethod
    def _forecast_entry(
        request: ForesightOrchestrationRequest,
        prepared: _PreparedForesight,
        governed: GovernedInvocationReceipt,
    ) -> ForecastEntry:
        contract_sha256 = canonical_payload_sha256(prepared.candidate)
        contract_receipt = ForecastContractReceipt(
            receipt_id="forecast_contract_" + contract_sha256[:24],
            contract_id="contract_" + prepared.forecast_id,
            contract_sha256=contract_sha256,
            verification_receipt_id=governed.receipt_id,
            dossier_id=request.dossier_id,
            snapshot_id=request.snapshot_id,
            snapshot_sha256=request.snapshot_sha256,
            context_receipt_sha256=request.context_receipt_sha256,
            model_receipt_id=governed.receipt_id,
            status="completed_validated",
            provider=governed.provider,
            model=governed.model,
            evidence_ids=governed.evidence_ids,
            issued_at=request.now,
            critic_status=governed.critic_status,
            fallback_used=governed.fallback_used,
        )
        return ForecastEntry(
            forecast_id=prepared.forecast_id,
            root_forecast_id=prepared.forecast_id,
            previous_revision_id=None,
            dossier_id=request.dossier_id,
            snapshot_id=request.snapshot_id,
            snapshot_sha256=request.snapshot_sha256,
            context_receipt_sha256=request.context_receipt_sha256,
            model_receipt_id=governed.receipt_id,
            hypothesis_id=request.forecast.hypothesis_id,
            statement=request.forecast.statement,
            probability=request.forecast.probability,
            horizon=request.forecast.horizon,
            confirmation_triggers=request.forecast.confirmation_triggers,
            falsifiers=request.forecast.falsifiers,
            resolution_rule=request.forecast.resolution_rule,
            reference_class=request.forecast.reference_class,
            base_rate=request.forecast.base_rate,
            evidence_ids=prepared.opportunity.evidence_ids,
            source_ids=prepared.opportunity.source_ids,
            domain=request.forecast.domain,
            authoring_model=governed.model,
            contract_receipt_id=contract_receipt.receipt_id,
            created_at=request.now,
            evidence_quality=request.forecast.evidence_quality,
            outcome_kind=request.forecast.outcome_kind,
            scoring_rule=request.forecast.scoring_rule,
            contract_receipt=contract_receipt,
        )

    @staticmethod
    def _dossier_action(
        request: ForesightOrchestrationRequest,
        prepared: _PreparedForesight,
        forecast: ForecastEntry,
        action: CompiledAction,
    ) -> DossierAction:
        return DossierAction(
            id=action.action_id,
            dossier_id=request.dossier_id,
            action_type=action.action_type,
            status=action.status,
            priority=request.action.priority,
            objective=action.objective,
            target_ref_type="forecast",
            target_ref_id=forecast.forecast_id,
            assigned_agent_id=request.action.assigned_agent_id,
            privacy_scope=request.action.privacy_scope,
            success_criteria=action.success_criteria,
            due_at=action.expires_at.isoformat(),
            version=1,
            created_at=request.now.isoformat(),
            updated_at=request.now.isoformat(),
            raw={
                "foresight_schema": "foresight.compiled_action.v1",
                "snapshot_id": request.snapshot_id,
                "snapshot_sha256": request.snapshot_sha256,
                "context_receipt_sha256": request.context_receipt_sha256,
                "model_receipt_id": forecast.model_receipt_id,
                "forecast_contract_sha256": (
                    forecast.contract_receipt.contract_sha256
                    if forecast.contract_receipt is not None
                    else ""
                ),
                "opportunity_id": prepared.opportunity.opportunity_id,
                "evidence_ids": list(action.evidence_ids),
                "source_ids": list(action.source_ids),
                "failure_criteria": list(action.failure_criteria),
                "approval_policy": action.approval_policy,
                "access_class": action.access_class.value,
                "budget": plain(action.budget),
                "details": plain(action.details),
            },
        )

    def _replay_operation(
        self,
        operation: ForesightOperation,
    ) -> ForesightOrchestrationResult:
        if not operation.integrity_valid:
            return ForesightOrchestrationResult(
                "blocked_persistence_failure",
                ("committed_operation_integrity_mismatch",),
            )
        try:
            forecast = self.forecast_ledger(
                operation.dossier_id
            ).get_forecast(operation.forecast_id)
            action = replay_action(operation.result.get("action"))
            expectation = replay_expectation(
                operation.result.get("invocation_expectation")
            )
        except (KeyError, TypeError, ValueError) as exc:
            return ForesightOrchestrationResult(
                "blocked_persistence_failure",
                (f"committed_operation_replay_failed:{type(exc).__name__}",),
            )
        if (
            not isinstance(forecast, ForecastEntry)
            or forecast.forecast_id != operation.forecast_id
            or action.action_id != operation.action_id
            or action.dossier_id != operation.dossier_id
        ):
            return ForesightOrchestrationResult(
                "blocked_persistence_failure",
                ("committed_operation_identity_mismatch",),
            )
        return ForesightOrchestrationResult(
            "completed_validated",
            (),
            forecast=forecast,
            action=action,
            invocation_expectation=expectation,
        )

    def run(
        self,
        request: ForesightOrchestrationRequest,
    ) -> ForesightOrchestrationResult:
        operation_key, _request_sha256 = canonical_operation_identity(request)
        with self.operations.lock(operation_key):
            existing = self.operations.get(operation_key)
            if existing is not None and existing.completed:
                return self._replay_operation(existing)
            return self._run_once(request, operation_key=operation_key)

    def _run_once(
        self,
        request: ForesightOrchestrationRequest,
        *,
        operation_key: str,
    ) -> ForesightOrchestrationResult:
        snapshot, blocker = self._canonical_snapshot(
            dossier_id=request.dossier_id,
            snapshot_id=request.snapshot_id,
            snapshot_sha256=request.snapshot_sha256,
        )
        if blocker is not None:
            return blocker
        assert snapshot is not None
        prepared, blocker = self._prepare(request, snapshot)
        if blocker is not None:
            return blocker
        assert prepared is not None
        allowed_evidence = snapshot_evidence_ids(snapshot)
        expected_context_sha256 = canonical_foresight_context_sha256(
            dossier_id=request.dossier_id,
            snapshot_id=request.snapshot_id,
            snapshot_sha256=request.snapshot_sha256,
            context_id=request.context_id,
            evidence_ids=prepared.opportunity.evidence_ids,
        )
        if request.context_receipt_sha256 != expected_context_sha256:
            return ForesightOrchestrationResult(
                "blocked_unbound_context",
                ("foresight_context_receipt_mismatch",),
                trajectory=prepared.trajectory,
                convergence=prepared.convergence,
                opportunity=prepared.opportunity,
            )
        operation, owned = self.operations.claim(request, now=request.now)
        if operation.completed:
            return self._replay_operation(operation)
        if not owned:
            return ForesightOrchestrationResult(
                "deferred_operation_in_flight",
                ("identical_foresight_operation_in_flight",),
                trajectory=prepared.trajectory,
                convergence=prepared.convergence,
                opportunity=prepared.opportunity,
            )
        try:
            validation, expectation = self.invocation_gateway.review(
                receipt_id=prepared.invocation_receipt_id,
                stage="foresight_synthesis",
                dossier_id=request.dossier_id,
                snapshot_id=request.snapshot_id,
                snapshot_sha256=request.snapshot_sha256,
                context_id=request.context_id,
                context_receipt_sha256=request.context_receipt_sha256,
                evidence_ids=prepared.opportunity.evidence_ids,
                allowed_evidence_ids=allowed_evidence,
                candidate=prepared.candidate,
                issued_at=request.now,
            )
        except Exception:
            self.operations.mark_failed(
                operation_key,
                error_type="model_invocation_programming_failure",
                now=request.now,
            )
            raise
        if validation.status != "completed_validated" or validation.receipt is None:
            self.operations.mark_failed(
                operation_key,
                error_type=validation.status,
                now=request.now,
            )
            return ForesightOrchestrationResult(
                validation.status,
                validation.blockers,
                trajectory=prepared.trajectory,
                convergence=prepared.convergence,
                opportunity=prepared.opportunity,
                invocation_expectation=expectation,
            )
        governed = validation.receipt
        forecast = self._forecast_entry(request, prepared, governed)
        try:
            action = compile_action(
                prepared.opportunity,
                action_type=request.action.action_type,
                objective=request.action.objective,
                budget=request.action.budget,
                success_criteria=request.action.success_criteria,
                failure_criteria=request.action.failure_criteria,
                details=request.action.details,
                privacy_scope=request.action.privacy_scope,
                external_publish=request.action.external_publish,
                provider_activation=request.action.provider_activation,
                destructive=request.action.destructive,
                private_browser=request.action.private_browser,
                login_required=request.action.login_required,
                private_feed=request.action.private_feed,
                access_class=request.action.access_class,
                now=request.now,
            )
        except (TypeError, ValueError) as exc:
            self.operations.mark_failed(
                operation_key,
                error_type="bounded_action_compilation_failed",
                now=request.now,
            )
            return ForesightOrchestrationResult(
                "failed_quality_gate",
                (f"bounded_action_compilation_failed:{type(exc).__name__}:{exc}",),
                trajectory=prepared.trajectory,
                convergence=prepared.convergence,
                opportunity=prepared.opportunity,
                invocation_expectation=expectation,
            )
        persisted_action = self._dossier_action(
            request,
            prepared,
            forecast,
            action,
        )
        completion_event_payload = {
            "snapshot_id": request.snapshot_id,
            "trajectory_id": prepared.trajectory.trajectory_id,
            "convergence_id": prepared.convergence.signal_id,
            "opportunity_id": prepared.opportunity.opportunity_id,
            "forecast_id": forecast.forecast_id,
            "action_id": action.action_id,
            "model_receipt_id": governed.receipt_id,
        }
        completion_event_id = "dossier_event_" + digest(
            {
                "schema": "foresight.orchestration_completed.v1",
                "dossier_id": request.dossier_id,
                "payload": completion_event_payload,
            }
        )[:32]
        ledger = self.forecast_ledger(request.dossier_id)
        contract_envelope = self.contract_integrity.seal(
            record_type="forecast",
            record_id=forecast.forecast_id,
            dossier_id=request.dossier_id,
            payload=forecast.to_dict(),
            invocation_receipt_id=governed.receipt_id,
            expectation=expectation,
            created_at=request.now.isoformat(),
        )
        try:
            stored_forecast, stored_action, _stored_event = ledger.append_bundle(
                forecast,
                persisted_action,
                event_id=completion_event_id,
                event_type="foresight.orchestration_completed",
                actor_type="system",
                actor_id="production_foresight_orchestrator",
                event_payload=completion_event_payload,
                event_created_at=request.now.isoformat(),
                contract_envelope=contract_envelope,
                operation_key=operation_key,
                candidate_sha256=canonical_payload_sha256(prepared.candidate),
                successor_snapshot_factory=lambda: DossierService(
                    self.repository,
                    actor_type="system",
                    actor_id="production_foresight_orchestrator",
                ).snapshot(request.dossier_id),
                operation_result_factory=lambda _successor: operation_result_payload(
                    action=action,
                    expectation=expectation,
                ),
            )
        except (
            ForecastPersistenceConflict,
            ForecastPersistenceFailure,
            ForecastTransactionUnavailable,
        ) as exc:
            self.operations.mark_failed(
                operation_key,
                error_type=type(exc).__name__,
                now=request.now,
            )
            return ForesightOrchestrationResult(
                "blocked_persistence_failure",
                (f"forecast_action_unit_of_work_failed:{type(exc).__name__}",),
                trajectory=prepared.trajectory,
                convergence=prepared.convergence,
                opportunity=prepared.opportunity,
                invocation_expectation=expectation,
            )
        if stored_forecast != forecast or stored_action != persisted_action:
            return ForesightOrchestrationResult(
                "blocked_persistence_failure",
                ("forecast_action_unit_of_work_identity_mismatch",),
                trajectory=prepared.trajectory,
                convergence=prepared.convergence,
                opportunity=prepared.opportunity,
                invocation_expectation=expectation,
            )
        return ForesightOrchestrationResult(
            "completed_validated",
            (),
            prepared.trajectory,
            prepared.convergence,
            prepared.opportunity,
            forecast,
            action,
            expectation,
        )

    def resolve(
        self,
        request: ForecastResolutionRequest,
    ) -> ForesightResolutionResult:
        return self.resolution_service.resolve(request)

    def flush_resolution_outbox(self) -> int:
        return self.resolution_service.flush_outbox()


__all__ = ["ProductionForesightOrchestrator"]
