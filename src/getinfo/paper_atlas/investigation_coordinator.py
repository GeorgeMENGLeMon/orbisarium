from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from getinfo.harness.blackboard import ResearchBlackboard
from getinfo.paper_atlas.build_state import (
    DurationReserved,
    DurationSettled,
    Event,
    GapResolution,
    ImportApplied,
    PaperAtlasBuildState,
    remaining_wall_seconds,
)
from getinfo.paper_atlas.build_store import PaperAtlasBuildStore
from getinfo.paper_atlas.contracts import PaperAtlasPolicy, digest
from getinfo.paper_atlas.dependencies import AuthoritativeDependencySnapshot
from getinfo.paper_atlas.investigation_adapter import (
    InvestigationCommand,
    InvestigationObservationResolver,
    InvestigationWorkflow,
)
from getinfo.paper_atlas.investigation_outbox import (
    InvestigationImportPlan,
    apply_import_plan,
    prepare_import_plan,
)
from getinfo.paper_atlas.operation_models import BoundedInvestigationRequest


class StrictModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class InvestigationBatchResult(StrictModel):
    imports: tuple[InvestigationImportPlan, ...]
    resolutions: tuple[GapResolution, ...]
    completed: bool
    blocker_code: str | None = None


class InvestigationCoordinator:
    def __init__(
        self,
        *,
        blackboard: ResearchBlackboard,
        store: PaperAtlasBuildStore,
        workflow: InvestigationWorkflow,
        observation_resolver: InvestigationObservationResolver,
        clock: Callable[[], float],
        utcnow: Callable[[], datetime],
        crash_hook: Callable[[str, str], None] | None = None,
    ) -> None:
        self.blackboard = blackboard
        self.store = store
        self.workflow = workflow
        self.observation_resolver = observation_resolver
        self.clock = clock
        self.utcnow = utcnow
        self.crash_hook = crash_hook

    def _existing_plan(
        self,
        *,
        build_id: str,
        operation_key: str,
        request_sha256: str,
    ) -> InvestigationImportPlan | None:
        matches = [
            item
            for item in self.store.load_imports(
                build_id, model=InvestigationImportPlan
            )
            if item.operation_key == operation_key
            and item.request_sha256 == request_sha256
        ]
        if len(matches) > 1:
            raise ValueError("duplicate investigation import identity")
        return matches[0] if matches else None

    def execute(
        self,
        *,
        requests: tuple[BoundedInvestigationRequest, ...],
        state: PaperAtlasBuildState,
        dependencies: AuthoritativeDependencySnapshot,
        policy: PaperAtlasPolicy,
        operation_key: str,
        parent_context_receipt_sha256: str,
        parent_attempt_record_sha256: str,
        append_event: Callable[[Event], PaperAtlasBuildState],
    ) -> InvestigationBatchResult:
        if not requests:
            return InvestigationBatchResult(
                imports=(),
                resolutions=(),
                completed=False,
                blocker_code="investigation_request_missing",
            )
        if (
            len(state.investigation_import_ids) + len(requests)
            > policy.max_child_workflows
        ):
            return InvestigationBatchResult(
                imports=(),
                resolutions=(),
                completed=False,
                blocker_code="child_workflow_budget_exhausted",
            )
        plans: list[InvestigationImportPlan] = []
        resolutions: dict[str, GapResolution] = {}
        for request in requests:
            request_sha256 = digest(
                {
                    "parent_attempt_record_sha256": (
                        parent_attempt_record_sha256
                    ),
                    "operation_key": operation_key,
                    "request": request,
                }
            )
            plan = self._existing_plan(
                build_id=state.build_id,
                operation_key=operation_key,
                request_sha256=request_sha256,
            )
            outcome = None
            if plan is None:
                remaining = remaining_wall_seconds(
                    state.duration,
                    Decimal(str(policy.max_wall_seconds)),
                )
                if remaining <= 0:
                    return InvestigationBatchResult(
                        imports=tuple(plans),
                        resolutions=tuple(resolutions.values()),
                        completed=False,
                        blocker_code="wall_time_budget_exhausted",
                    )
                command = InvestigationCommand(
                    build_id=state.build_id,
                    operation_key=operation_key,
                    request_sha256=request_sha256,
                    dossier_id=dependencies.seed_artifact.dossier_id,
                    focal_paper_id=dependencies.seed_artifact.focal_paper_id,
                    objective=request.objective,
                    query=request.query,
                    expected_evidence_kind=request.expected_evidence_kind,
                    gap_sha256s=request.gap_sha256s,
                    parent_context_receipt_sha256=(
                        parent_context_receipt_sha256
                    ),
                    initial_blackboard_frontier_sha256=(
                        state.current_frontier.snapshot_sha256
                    ),
                    remaining_rounds=max(
                        1,
                        policy.max_research_rounds - state.targeted_round,
                    ),
                    remaining_wall_seconds=remaining,
                    remaining_cost_usd=max(
                        Decimal("0"),
                        Decimal(str(policy.max_model_cost_usd))
                        - state.charged_model_cost_usd,
                    ),
                )
                reservation_id = "duration-investigation-" + request_sha256[:24]
                reservation = next(
                    (
                        item
                        for item in state.duration.outstanding_reservations
                        if item.reservation_id == reservation_id
                    ),
                    None,
                )
                started_utc = self.utcnow()
                started = self.clock()
                if reservation is None:
                    state = append_event(
                        DurationReserved(
                            reservation_id=reservation_id,
                            attempt_or_import_id=request_sha256,
                            reserved_seconds=remaining,
                            created_at_utc=started_utc,
                        )
                    )
                outcome = self.workflow.execute(command)
                ended_utc = self.utcnow()
                elapsed = max(
                    Decimal(str(self.clock() - started)),
                    Decimal(str(outcome.receipt.total_wall_seconds)),
                )
                state = append_event(
                    DurationSettled(
                        reservation_id=reservation_id,
                        session_id=state.build_id,
                        started_at_utc=started_utc,
                        ended_at_utc=ended_utc,
                        elapsed_seconds=elapsed,
                        reason="investigation_workflow",
                    )
                )
                successful = outcome.receipt.status in {
                    "completed_validated",
                    "completed_with_gaps",
                }
                observations = (
                    self.observation_resolver.resolve(
                        command=command,
                        outcome=outcome,
                    )
                    if successful
                    else ()
                )
                plan = prepare_import_plan(
                    build_id=state.build_id,
                    operation_key=operation_key,
                    request_sha256=request_sha256,
                    investigation_receipt_sha256=outcome.receipt_sha256,
                    before_frontier=state.current_frontier,
                    observations=observations,
                    expected_new_evidence_ids=(
                        outcome.new_evidence_ids if successful else ()
                    ),
                    resolved_gap_sha256s=(
                        outcome.resolved_gap_sha256s if successful else ()
                    ),
                )
                self.store.persist_import(state.build_id, plan)
                if self.crash_hook is not None:
                    self.crash_hook("after_import_prepared", plan.import_id)
            applied = (
                plan
                if plan.status == "applied"
                else apply_import_plan(
                    plan,
                    board=self.blackboard,
                    dossier_id=dependencies.seed_artifact.dossier_id,
                    crash_hook=self.crash_hook,
                )
            )
            self.store.persist_import(state.build_id, applied)
            if self.crash_hook is not None:
                self.crash_hook("after_import_applied", applied.import_id)
            receipt_hashes = tuple(
                sorted(
                    {
                        receipt
                        for item in applied.observations
                        for receipt in item.evidence_receipt_sha256s
                    }
                    or {applied.investigation_receipt_sha256}
                )
            )
            for gap_sha256 in applied.resolved_gap_sha256s:
                resolutions[gap_sha256] = GapResolution(
                    gap_sha256=gap_sha256,
                    authority_receipt_sha256s=receipt_hashes,
                )
            if applied.import_id not in state.investigation_import_ids:
                state = append_event(
                    ImportApplied(
                        import_id=applied.import_id,
                        after_frontier=applied.after_frontier,
                        resolutions=tuple(
                            resolution
                            for resolution in resolutions.values()
                            if any(
                                gap.gap_sha256 == resolution.gap_sha256
                                for gap in state.open_gaps
                            )
                        ),
                    )
                )
            plans.append(applied)
            if outcome is not None and outcome.receipt.status not in {
                "completed_validated",
                "completed_with_gaps",
            }:
                return InvestigationBatchResult(
                    imports=tuple(plans),
                    resolutions=tuple(resolutions.values()),
                    completed=False,
                    blocker_code="investigation_workflow_unavailable",
                )
            if not set(request.gap_sha256s) <= set(
                applied.resolved_gap_sha256s
            ):
                return InvestigationBatchResult(
                    imports=tuple(plans),
                    resolutions=tuple(resolutions.values()),
                    completed=False,
                    blocker_code="investigation_gap_unresolved",
                )
        return InvestigationBatchResult(
            imports=tuple(plans),
            resolutions=tuple(
                sorted(resolutions.values(), key=lambda item: item.gap_sha256)
            ),
            completed=True,
        )


__all__ = ["InvestigationBatchResult", "InvestigationCoordinator"]
