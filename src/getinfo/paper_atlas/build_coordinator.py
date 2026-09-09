from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from filelock import FileLock

from getinfo.harness.drivers import ModelRegistry
from getinfo.harness.orchestrator import (
    GatewayBudgetExceeded,
    GovernedExecutionGateway,
    ToolBroker,
)
from getinfo.paper_atlas.build_finalizer import (
    FinalAssessment,
    assess_final_gates,
    make_build_receipt,
    project_artifact,
    reconstruct_convergence,
)
from getinfo.paper_atlas.build_identity import select_build_identity
from getinfo.paper_atlas.build_loop import run_build_loop
from getinfo.paper_atlas.build_receipt import PaperAtlasBuildReceipt
from getinfo.paper_atlas.build_state import (
    _PREFIX,
    _SUFFIX,
    AcceptedOperationRef,
    ArtifactPersisted,
    ArtifactPersistPrepared,
    BuildCompleted,
    BuildInterrupted,
    BuildRetryableBlocked,
    BuildTerminalFailed,
    ConvergenceRecorded,
    DependenciesResolved,
    DurationReserved,
    DurationSettled,
    Event,
    ModelAttemptRecorded,
    OperationAccepted,
    OperationNeedsResearch,
    OperationPrepared,
    OperationRejected,
    PaperAtlasBuildState,
    RoutePinned,
    new_build_state,
    reconstruct_runtime_deadline,
)
from getinfo.paper_atlas.build_store import PaperAtlasBuildStore
from getinfo.paper_atlas.contracts import (
    FrontierInterrupt,
    PaperAtlasOperationName,
    PaperAtlasPolicy,
    artifact_sha256,
)
from getinfo.paper_atlas.convergence import has_converged
from getinfo.paper_atlas.dependencies import (
    AuthoritativeDependencySnapshot,
    PaperAtlasBuildRequest,
)
from getinfo.paper_atlas.investigation_coordinator import (
    InvestigationBatchResult,
    InvestigationCoordinator,
)
from getinfo.paper_atlas.investigation_outbox import (
    ExternalFrontierInterleave,
    InvestigationImportPlan,
    frontier_for,
)
from getinfo.paper_atlas.model_execution import ModelAttemptRecord
from getinfo.paper_atlas.operation_executor import (
    OperationAttemptOutcome,
    OperationExecutor,
    select_pinned_route,
)
from getinfo.paper_atlas.operation_registry import OperationInstruction
from getinfo.paper_atlas.projection_records import AcceptedOperation
from getinfo.paper_atlas.coordinator_authority import (
    PaperAtlasCoordinatorAuthorityContext,
    SealedPaperAtlasCoordinatorAuthority,
)
from getinfo.paper_atlas.construction_integrity import (
    require_coordinator_construction_seal,
)
from getinfo.paper_atlas.production_capabilities import (
    require_coordinator_construction_capability,
)


class _PaperAtlasBuildCoordinatorCore(SealedPaperAtlasCoordinatorAuthority):
    def __init__(
        self,
        *,
        gateway_state_dir: str | Path,
        model_registry: ModelRegistry,
        tool_broker: ToolBroker,
        authority_context: PaperAtlasCoordinatorAuthorityContext,
        store: PaperAtlasBuildStore,
        integrity_key: bytes,
        instructions: dict[PaperAtlasOperationName, OperationInstruction],
        clock: Callable[[], float],
        utcnow: Callable[[], datetime],
        gateway_crash_hook: Callable[[str, str], None] | None = None,
        outbox_crash_hook: Callable[[str, str], None] | None = None,
    ) -> None:
        self._initialize_authority_context(authority_context)
        self.gateway_state_dir = Path(gateway_state_dir)
        self.model_registry = model_registry
        self.tool_broker = tool_broker
        self.store = store
        self.integrity_key = integrity_key
        self.instructions = instructions
        self.clock = clock
        self.utcnow = utcnow
        self.gateway_crash_hook = gateway_crash_hook
        self.outbox_crash_hook = outbox_crash_hook

    def _append(
        self, state: PaperAtlasBuildState, event: Event
    ) -> PaperAtlasBuildState:
        return self.store.append_event(
            state.build_id,
            event,
            expected_revision=state.revision,
        )

    def _operations(
        self, state: PaperAtlasBuildState
    ) -> tuple[AcceptedOperation, ...]:
        by_key = {
            item.operation_key: item
            for item in self.store.load_operations(state.build_id)
        }
        ordered: list[AcceptedOperation] = []
        for reference in state.accepted_operations:
            operation = by_key.get(reference.operation_key)
            if (
                operation is None
                or operation.operation_name != reference.operation_name
                or operation.output_sha256 != reference.output_sha256
            ):
                raise ValueError("accepted operation checkpoint mismatch")
            ordered.append(operation)
        return tuple(ordered)

    def _attempts(
        self, state: PaperAtlasBuildState,
        *,
        tolerate_active_capture: bool = False,
    ) -> tuple[ModelAttemptRecord, ...]:
        attempts: list[ModelAttemptRecord] = []
        for attempt_id in state.model_attempt_ids:
            try:
                attempts.append(
                    self.store.load_attempt(state.build_id, attempt_id)
                )
            except FileNotFoundError:
                if not tolerate_active_capture:
                    raise
        return tuple(attempts)

    def _imports(
        self, state: PaperAtlasBuildState
    ) -> tuple[InvestigationImportPlan, ...]:
        by_id = {
            item.import_id: item
            for item in self.store.load_imports(
                state.build_id, model=InvestigationImportPlan
            )
        }
        imports = tuple(
            by_id[item] for item in state.investigation_import_ids
        )
        if any(item.status != "applied" for item in imports):
            raise ValueError("recorded investigation import is not applied")
        return imports

    @staticmethod
    def _next_operation(
        state: PaperAtlasBuildState, policy: PaperAtlasPolicy,
    ) -> tuple[PaperAtlasOperationName, int] | None:
        if state.phase == "prefix":
            return _PREFIX[state.next_operation_index], 1
        if state.phase == "targeted":
            if state.targeted_round >= policy.max_research_rounds:
                return None
            return "targeted_research", state.targeted_round + 1
        if state.phase == "suffix":
            return _SUFFIX[state.next_operation_index], 1
        return None

    @staticmethod
    def _terminal_status(blockers: tuple[str, ...]) -> str:
        if "source_independence_below_minimum" in blockers:
            return "blocked_source_independence"
        if "critical_contradiction" in blockers:
            return "blocked_critical_contradiction"
        if "research_did_not_converge" in blockers:
            return "blocked_non_converged"
        if any("budget" in item for item in blockers):
            return "blocked_budget"
        if any("identity" in item for item in blockers):
            return "blocked_unresolved_identity"
        if any("missing_evidence" in item for item in blockers):
            return "blocked_missing_evidence"
        return "failed_quality_gate"

    def _assessment(
        self,
        *,
        state: PaperAtlasBuildState,
        dependencies: AuthoritativeDependencySnapshot,
        policy: PaperAtlasPolicy,
    ) -> FinalAssessment:
        return assess_final_gates(
            operations=self._operations(state),
            attempts=self._attempts(state),
            state=state,
            dependencies=dependencies,
            evidence_authority=self.evidence_authority,
            corroboration_evaluator=self.corroboration_evaluator,
            policy=policy,
        )

    def _receipt(
        self,
        *,
        state: PaperAtlasBuildState,
        dependencies: AuthoritativeDependencySnapshot,
        policy: PaperAtlasPolicy,
        status: str,
        blockers: tuple[str, ...],
        assessment: FinalAssessment | None = None,
        artifact_content_sha256: str | None = None,
        persist: bool = False,
    ) -> PaperAtlasBuildReceipt:
        receipt = make_build_receipt(
            state=state,
            dependencies=dependencies,
            policy=policy,
            operations=self._operations(state),
            attempts=self._attempts(state),
            investigations=self._imports(state),
            assessment=assessment,
            status=status,
            blockers=blockers,
            artifact_content_sha256=artifact_content_sha256,
        )
        if persist:
            self.store.persist_final_receipt(state.build_id, receipt)
        return receipt

    def _investigate(
        self,
        *,
        outcome: OperationAttemptOutcome,
        state_box: list[PaperAtlasBuildState],
        dependencies: AuthoritativeDependencySnapshot,
        policy: PaperAtlasPolicy,
    ) -> InvestigationBatchResult:
        if (
            self.investigation_workflow is None
            or self.investigation_observation_resolver is None
        ):
            return InvestigationBatchResult(
                imports=(),
                resolutions=(),
                completed=False,
                blocker_code="investigation_workflow_unavailable",
            )

        def append(event: Event) -> PaperAtlasBuildState:
            state_box[0] = self._append(state_box[0], event)
            return state_box[0]

        coordinator = InvestigationCoordinator(
            blackboard=self.blackboard,
            store=self.store,
            workflow=self.investigation_workflow,
            observation_resolver=self.investigation_observation_resolver,
            clock=self.clock,
            utcnow=self.utcnow,
            crash_hook=self.outbox_crash_hook,
        )
        return coordinator.execute(
            requests=outcome.child_requests,
            state=state_box[0],
            dependencies=dependencies,
            policy=policy,
            operation_key=outcome.operation_key,
            parent_context_receipt_sha256=(
                outcome.context_receipt.receipt_sha256
            ),
            parent_attempt_record_sha256=outcome.attempt.record_sha256,
            append_event=append,
        )

    def _execute_operation(
        self,
        *,
        state: PaperAtlasBuildState,
        dependencies: AuthoritativeDependencySnapshot,
        policy: PaperAtlasPolicy,
        route: object,
        gateway: GovernedExecutionGateway,
        operation: PaperAtlasOperationName,
        round_no: int,
    ) -> tuple[PaperAtlasBuildState, OperationAttemptOutcome]:
        state_box = [state]

        def append(event: Event) -> PaperAtlasBuildState:
            state_box[0] = self._append(state_box[0], event)
            return state_box[0]

        executor = OperationExecutor(
            blackboard=self.blackboard,
            gateway=gateway,
            store=self.store,
            evidence_authority=self.evidence_authority,
            instructions=self.instructions,
        )
        outcome = executor.execute(
            state=state,
            dependencies=dependencies,
            policy=policy,
            route=route,
            operation=operation,
            round_no=round_no,
            prior_operations=self._operations(state),
            prior_attempts=self._attempts(
                state, tolerate_active_capture=True
            ),
            deadline_monotonic=reconstruct_runtime_deadline(
                state.duration,
                max_wall_seconds=Decimal(
                    str(policy.max_wall_seconds)
                ),
                now_monotonic=self.clock(),
                now_utc=self.utcnow(),
            ),
            utcnow=self.utcnow,
            on_prepared=lambda active: append(
                OperationPrepared(active_operation=active)
            ),
            on_duration_reserved=lambda rid, aid, seconds, created: append(
                DurationReserved(
                    reservation_id=rid,
                    attempt_or_import_id=aid,
                    reserved_seconds=seconds,
                    created_at_utc=created,
                )
            ),
            on_duration_settled=lambda rid, sid, started, ended, elapsed, reason: append(
                DurationSettled(
                    reservation_id=rid,
                    session_id=sid,
                    started_at_utc=started,
                    ended_at_utc=ended,
                    elapsed_seconds=elapsed,
                    reason=reason,
                )
            ),
            on_attempt_recorded=lambda attempt_id, cost: append(
                ModelAttemptRecorded(
                    attempt_id=attempt_id,
                    charged_cost_usd=cost,
                )
            ),
        )
        return state_box[0], outcome

    def _accept(
        self,
        state: PaperAtlasBuildState,
        outcome: OperationAttemptOutcome,
        *,
        resolutions: tuple[object, ...] = (),
    ) -> PaperAtlasBuildState:
        operation = outcome.accepted_operation
        if operation is None:
            raise ValueError("accepted outcome lacks an operation")
        signed_sha256 = self.store.persist_operation(
            state.build_id, operation
        )
        return self._append(
            state,
            OperationAccepted(
                operation=AcceptedOperationRef(
                    operation_key=operation.operation_key,
                    operation_name=operation.operation_name,
                    round_no=outcome.round_no,
                    output_sha256=operation.output_sha256,
                    accepted_record_sha256=signed_sha256,
                ),
                opened_gaps=outcome.opened_gaps,
                resolutions=resolutions,
                critic_decision=outcome.critic_decision,
            ),
        )

    def _finalize_artifact(
        self,
        *,
        state: PaperAtlasBuildState,
        dependencies: AuthoritativeDependencySnapshot,
        policy: PaperAtlasPolicy,
        assessment: FinalAssessment,
    ) -> PaperAtlasBuildReceipt:
        projection = project_artifact(
            build_id=state.build_id,
            state=state,
            dependencies=dependencies,
            operations=self._operations(state),
            attempts=self._attempts(state),
            investigations=self._imports(state),
            assessment=assessment,
        )
        content_sha256 = artifact_sha256(projection.artifact)
        self.store.persist_artifact_intent(
            state.build_id,
            {
                "projection_sha256": projection.projection_sha256,
                "artifact_sha256": content_sha256,
            },
        )
        if state.projection_sha256 is None:
            state = self._append(
                state,
                ArtifactPersistPrepared(
                    projection_sha256=projection.projection_sha256
                ),
            )
        elif state.projection_sha256 != projection.projection_sha256:
            raise ValueError("artifact projection changed during replay")
        version = self.repository.save(projection.artifact)
        version_id = str(getattr(version, "id", "") or projection.artifact.id)
        content_sha256 = str(
            getattr(version, "content_sha256", "") or content_sha256
        )
        if state.artifact_version_id is None:
            state = self._append(
                state,
                ArtifactPersisted(artifact_version_id=version_id),
            )
        elif state.artifact_version_id != version_id:
            raise ValueError("artifact version changed during replay")
        if state.lifecycle != "completed_validated":
            state = self._append(state, BuildCompleted())
        return self._receipt(
            state=state,
            dependencies=dependencies,
            policy=policy,
            status="completed_validated",
            blockers=(),
            assessment=assessment,
            artifact_content_sha256=content_sha256,
            persist=True,
        )

    def build(
        self,
        request: PaperAtlasBuildRequest,
        policy: PaperAtlasPolicy,
        *,
        frontier_interrupt: FrontierInterrupt | None = None,
    ) -> PaperAtlasBuildReceipt:
        require_coordinator_construction_seal(
            coordinator=self,
            authority_context=self._authority_context,
            integrity_key=self.integrity_key,
        )
        self._authority_context.attest()
        frontier = frontier_for(self.blackboard, request.dossier_id)
        dependencies = self.dependency_authority.resolve(
            request, blackboard_sequence=frontier.sequence_no
        )
        selection = select_build_identity(
            store=self.store,
            request_sha256=request.request_sha256,
            dependencies=dependencies,
            policy_sha256=policy.policy_sha256,
            frontier=frontier,
        )
        build_dir = self.store.build_dir(selection.build_id)
        with FileLock(str(build_dir / "run.lock")):
            if (build_dir / "events.jsonl").exists():
                state = self.store.load_state(selection.build_id)
            else:
                state = self.store.initialize(
                    new_build_state(
                        build_id=selection.build_id,
                        predecessor_build_id=(
                            selection.predecessor_build_id
                        ),
                        request_sha256=request.request_sha256,
                        dependency_sha256=dependencies.dependency_sha256,
                        policy_sha256=policy.policy_sha256,
                        frontier=frontier,
                        now_utc=self.utcnow(),
                    )
                )
            final = self.store.load_final_receipt(
                state.build_id, model=PaperAtlasBuildReceipt
            )
            if final is not None:
                return final
            if state.lifecycle == "terminal_failed":
                assessment = self._assessment(
                    state=state,
                    dependencies=dependencies,
                    policy=policy,
                )
                return self._receipt(
                    state=state,
                    dependencies=dependencies,
                    policy=policy,
                    status=self._terminal_status(state.blocker_codes),
                    blockers=state.blocker_codes,
                    assessment=assessment,
                    persist=True,
                )
            if state.lifecycle in {
                "created",
                "retryable_blocked",
                "interrupted",
                "waiting_investigation",
            }:
                state = self._append(state, DependenciesResolved())
            selected = select_pinned_route(
                registry=self.model_registry,
                policy=policy,
                build_id=state.build_id,
                existing=state.pinned_route,
            )
            if selected is None:
                state = self._append(
                    state,
                    BuildRetryableBlocked(
                        blocker_code="no_compatible_pinned_model"
                    ),
                )
                return self._receipt(
                    state=state,
                    dependencies=dependencies,
                    policy=policy,
                    status="retryable_blocked",
                    blockers=state.blocker_codes,
                )
            driver, route = selected
            if state.pinned_route is None:
                state = self._append(state, RoutePinned(route=route))
            gateway = GovernedExecutionGateway(
                state_dir=self.gateway_state_dir / state.build_id,
                model_registry=ModelRegistry(
                    (driver,),
                    config_revision=self.model_registry.config_revision,
                ),
                tool_broker=self.tool_broker,
                integrity_key=self.integrity_key,
                clock=self.clock,
                utcnow=self.utcnow,
                crash_hook=self.gateway_crash_hook,
            )
            return run_build_loop(
                runtime=self,
                state=state,
                dependencies=dependencies,
                policy=policy,
                gateway=gateway,
                route=route,
                frontier_interrupt=frontier_interrupt,
            )
class PaperAtlasBuildCoordinator(_PaperAtlasBuildCoordinatorCore):
    def __init__(
        self, *, construction_capability: object,
        gateway_state_dir: str | Path, model_registry: ModelRegistry,
        tool_broker: ToolBroker, authority_context: PaperAtlasCoordinatorAuthorityContext,
        store: PaperAtlasBuildStore, integrity_key: bytes,
        instructions: dict[PaperAtlasOperationName, OperationInstruction],
        clock: Callable[[], float], utcnow: Callable[[], datetime],
        gateway_crash_hook: Callable[[str, str], None] | None = None,
        outbox_crash_hook: Callable[[str, str], None] | None = None,
    ) -> None:
        require_coordinator_construction_capability(construction_capability)
        from getinfo.paper_atlas.builder import PaperAtlasProductionComposition
        if type(authority_context) is not PaperAtlasProductionComposition:
            raise TypeError(
                "production coordinator requires PaperAtlasProductionComposition"
            )
        super().__init__(
            gateway_state_dir=gateway_state_dir, model_registry=model_registry,
            tool_broker=tool_broker, authority_context=authority_context,
            store=store, integrity_key=integrity_key,
            instructions=instructions,
            clock=clock, utcnow=utcnow,
            gateway_crash_hook=gateway_crash_hook,
            outbox_crash_hook=outbox_crash_hook,
        )
