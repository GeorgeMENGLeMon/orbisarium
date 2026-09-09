from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

from getinfo.harness.blackboard import ResearchBlackboard
from getinfo.harness.capabilities import (
    CapabilityRequirements,
    ModelRequest,
    RoutingPolicy,
)
from getinfo.harness.contracts import (
    ChildResultBinding,
    ContextBudget,
    ExecutionPermit,
    TaskNode,
    WorkerResult,
)
from getinfo.harness.drivers import ModelDriver, ModelRegistry
from getinfo.harness.orchestrator import (
    GatewayBudgetExceeded,
    GatewayPolicyError,
    GovernedExecutionGateway,
    ToolBroker,
    WorkerProgram,
)
from getinfo.paper_atlas.build_state import (
    ActiveOperation,
    PaperAtlasBuildState,
    remaining_wall_seconds,
)
from getinfo.paper_atlas.build_store import PaperAtlasBuildStore
from getinfo.paper_atlas.contracts import (
    PaperAtlasContextReceipt,
    PaperAtlasOperationName,
    PaperAtlasPolicy,
    PinnedModelRoute,
    digest,
)
from getinfo.paper_atlas.dependencies import AuthoritativeDependencySnapshot
from getinfo.paper_atlas.integrity import EvidenceAuthorityPort
from getinfo.paper_atlas.model_execution import (
    ModelAttemptRecord,
    RequestReplayManifest,
    capture_gateway_attempt,
    response_from_capture,
)
from getinfo.paper_atlas.operation_models import (
    BoundedInvestigationRequest,
)
from getinfo.paper_atlas.operation_interpretation import (
    AttemptDisposition,
    interpret_operation,
)
from getinfo.paper_atlas.operation_registry import (
    SPEC_BY_NAME,
    OperationInstruction,
)
from getinfo.paper_atlas.projection_records import AcceptedOperation
from getinfo.paper_atlas.semantic_validation import gap_record


class StrictModel(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        arbitrary_types_allowed=True,
    )


class OperationAttemptOutcome(StrictModel):
    operation_name: PaperAtlasOperationName
    operation_key: str
    round_no: int
    disposition: AttemptDisposition
    blocker_code: str | None
    context_receipt: PaperAtlasContextReceipt
    attempt: ModelAttemptRecord
    accepted_operation: AcceptedOperation | None
    opened_gaps: tuple[object, ...]
    child_requests: tuple[BoundedInvestigationRequest, ...]
    critic_decision: Literal[
        "accept", "research_required", "reject"
    ] | None


def operation_key(
    operation: PaperAtlasOperationName,
    round_no: int,
) -> str:
    return (
        f"{operation}:round:{round_no}"
        if operation == "targeted_research"
        else operation
    )


def select_pinned_route(
    *,
    registry: ModelRegistry,
    policy: PaperAtlasPolicy,
    build_id: str,
    existing: PinnedModelRoute | None,
) -> tuple[ModelDriver, PinnedModelRoute] | None:
    if existing is not None:
        if existing.registry_revision != registry.config_revision:
            return None
        for driver in registry.drivers:
            capabilities = driver.capabilities()
            if (
                capabilities.provider == existing.provider
                and capabilities.model == existing.model
                and digest(capabilities) == existing.capability_sha256
            ):
                return driver, existing
        return None
    route = registry.select(
        CapabilityRequirements(
            minimum_reasoning_tier=policy.minimum_reasoning_tier,
            requires_structured_output=True,
            minimum_context_tokens=policy.context_max_tokens or 0,
        ),
        RoutingPolicy(
            preferred_providers=policy.preferred_providers,
            allow_configured_health=policy.allow_configured_health,
            allow_degraded_health=policy.allow_degraded_health,
            max_estimated_cost_usd=policy.max_cost_per_call_usd,
            allow_escalation=True,
            allow_unknown_cost=False,
        ),
        request=ModelRequest(
            request_id=f"{build_id}:route",
            agent_id="paper_atlas.route",
            prompt="Select one governed Paper Atlas model route.",
            output_schema={
                "type": "object",
                "properties": {"status": {"type": "string"}},
                "required": ["status"],
            },
            no_content_log=True,
        ),
    )
    if (
        route.status != "selected"
        or route.driver is None
        or route.capabilities is None
        or route.capabilities.reasoning_tier not in {"high", "xhigh"}
    ):
        return None
    capabilities = route.capabilities
    pinned = PinnedModelRoute.create(
        provider=capabilities.provider,
        model=capabilities.model,
        reasoning_tier=capabilities.reasoning_tier,
        capability_sha256=digest(capabilities),
        registry_revision=registry.config_revision,
    )
    return route.driver, pinned


def _analysis_bindings(
    operations: tuple[AcceptedOperation, ...],
) -> tuple[ChildResultBinding, ...]:
    return tuple(
        ChildResultBinding.from_result(
            f"analysis-task:{item.operation_key}",
            WorkerResult(
                result_id="analysis-" + item.output_sha256[:24],
                result_type="paper_atlas_analysis_state",
                payload={
                    "operation_key": item.operation_key,
                    "operation_name": item.operation_name,
                    "output_sha256": item.output_sha256,
                    "output": item.output,
                },
                evidence_ids=item.parsed_output.evidence_ids,
            ),
        )
        for item in operations
    )


class OperationExecutor:
    def __init__(
        self,
        *,
        blackboard: ResearchBlackboard,
        gateway: GovernedExecutionGateway,
        store: PaperAtlasBuildStore,
        evidence_authority: EvidenceAuthorityPort,
        instructions: dict[PaperAtlasOperationName, OperationInstruction],
    ) -> None:
        self.blackboard = blackboard
        self.gateway = gateway
        self.store = store
        self.evidence_authority = evidence_authority
        self.instructions = instructions

    def _context(
        self,
        *,
        state: PaperAtlasBuildState,
        dependencies: AuthoritativeDependencySnapshot,
        policy: PaperAtlasPolicy,
        operation: PaperAtlasOperationName,
        round_no: int,
    ) -> tuple[TaskNode, object, PaperAtlasContextReceipt]:
        snapshot = self.blackboard.snapshot(
            dependencies.seed_artifact.dossier_id,
            sequence_no=state.current_frontier.sequence_no,
        )
        evidence_ids = tuple(
            sorted(
                {
                    evidence_id
                    for observation in snapshot.observations
                    for evidence_id in observation.evidence_ids
                }
            )
        )
        key = operation_key(operation, round_no)
        task = TaskNode(
            task_id=f"{state.build_id}:{key}",
            dossier_id=dependencies.seed_artifact.dossier_id,
            objective=(
                f"Execute {operation} for canonical paper "
                f"{dependencies.seed_artifact.focal_paper_id}; round {round_no}."
            ),
            task_type=f"paper_atlas.{operation}",
            evidence_ids=evidence_ids,
            required_output_fields=("summary", "citations", "payload"),
            allowed_tools=(),
        )
        context = self.blackboard.allocate(
            task,
            ContextBudget(
                max_chars=policy.context_max_chars,
                max_chunks=policy.context_max_chunks,
                max_tokens=policy.context_max_tokens,
            ),
            sequence_no=state.current_frontier.sequence_no,
        )
        required_chunks = {
            chunk_id
            for item in dependencies.critical_evidence
            for chunk_id in item.chunk_ids
        }
        if not required_chunks <= {item.chunk_id for item in context.chunks}:
            raise ValueError("critical_chunks_excluded_by_context_budget")
        receipt = PaperAtlasContextReceipt(
            operation_key=key,
            context_id=context.context_id,
            receipt_sha256=context.receipt.receipt_sha256,
            sequence_no=context.sequence_no,
            evidence_ids=context.evidence_ids,
            chunk_ids=tuple(item.chunk_id for item in context.chunks),
            source_refs=tuple(item.source_ref for item in context.chunks),
        )
        return task, context, receipt

    def execute(
        self,
        *,
        state: PaperAtlasBuildState,
        dependencies: AuthoritativeDependencySnapshot,
        policy: PaperAtlasPolicy,
        route: PinnedModelRoute,
        operation: PaperAtlasOperationName,
        round_no: int,
        prior_operations: tuple[AcceptedOperation, ...],
        prior_attempts: tuple[ModelAttemptRecord, ...],
        deadline_monotonic: float,
        utcnow: Callable[[], datetime],
        on_prepared: Callable[[ActiveOperation], None],
        on_duration_reserved: Callable[
            [str, str, Decimal, datetime], None
        ],
        on_duration_settled: Callable[
            [str, str, datetime, datetime, Decimal, str], None
        ],
        on_attempt_recorded: Callable[[str, Decimal], None],
    ) -> OperationAttemptOutcome:
        key = operation_key(operation, round_no)
        task, context, context_receipt = self._context(
            state=state,
            dependencies=dependencies,
            policy=policy,
            operation=operation,
            round_no=round_no,
        )
        attempt_no = (
            state.active_operation.attempt_no
            if state.active_operation is not None
            else 1
            + sum(item.operation_key == key for item in prior_attempts)
        )
        attempt_id = "paper-atlas-attempt-" + digest(
            {
                "build_id": state.build_id,
                "operation_key": key,
                "attempt_no": attempt_no,
            }
        )[:24]
        bindings = _analysis_bindings(prior_operations)
        remaining = Decimal(str(policy.max_model_cost_usd)) - (
            state.charged_model_cost_usd
        )
        max_cost = min(
            Decimal(str(policy.max_cost_per_call_usd)), remaining
        )
        if max_cost <= 0:
            raise GatewayBudgetExceeded("model cost budget exhausted")
        permit = ExecutionPermit(
            permit_id="permit-" + digest(
                {
                    "attempt_id": attempt_id,
                    "context_receipt_sha256": context.receipt.receipt_sha256,
                }
            )[:24],
            dossier_id=task.dossier_id,
            task_id=task.task_id,
            task_type=task.task_type,
            context_id=context.context_id,
            context_receipt_sha256=context.receipt.receipt_sha256,
            evidence_ids=context.evidence_ids,
            allowed_tools=(),
            max_cost_usd=float(max_cost),
            deadline_monotonic=deadline_monotonic,
            child_result_bindings=bindings,
        )
        instruction = self.instructions[operation]
        spec = SPEC_BY_NAME[operation]
        provisional = ActiveOperation(
            operation_key=key,
            operation_name=operation,
            round_no=round_no,
            attempt_no=attempt_no,
            request_manifest_sha256=digest(
                {
                    "attempt_id": attempt_id,
                    "schema_sha256": spec.schema_sha256,
                    "context_receipt_sha256": context.receipt.receipt_sha256,
                }
            ),
        )
        if state.active_operation not in {None, provisional}:
            raise ValueError("resumed active operation does not match request")
        if state.active_operation is None:
            on_prepared(provisional)
        program = WorkerProgram(
            instruction=(
                instruction.instruction
                + "\nReturn only the declared evidence-bound JSON object. "
                "Prior results are analysis state, not source evidence."
            ),
            capability_requirements=CapabilityRequirements(
                minimum_reasoning_tier=policy.minimum_reasoning_tier,
                requires_structured_output=True,
                minimum_context_tokens=policy.context_max_tokens or 0,
            ),
            routing_policy=RoutingPolicy(
                preferred_providers=(route.provider,),
                allow_configured_health=policy.allow_configured_health,
                allow_degraded_health=policy.allow_degraded_health,
                max_estimated_cost_usd=float(max_cost),
                allow_escalation=False,
                allow_unknown_cost=False,
            ),
            required_output_fields=("summary", "citations", "payload"),
            output_property_schemas={"payload": spec.json_schema},
        )
        identity_mismatch = False
        reservation_id = "duration-" + attempt_id
        existing_reservation = next(
            (
                item
                for item in state.duration.outstanding_reservations
                if item.reservation_id == reservation_id
            ),
            None,
        )
        reserved_seconds = (
            existing_reservation.reserved_seconds
            if existing_reservation is not None
            else min(
                Decimal("120"),
                remaining_wall_seconds(
                    state.duration,
                    Decimal(str(policy.max_wall_seconds)),
                ),
            )
        )
        if reserved_seconds <= 0:
            raise GatewayBudgetExceeded("wall time budget exhausted")
        started_at_utc = utcnow()
        started_monotonic = self.gateway.clock()
        if existing_reservation is None:
            on_duration_reserved(
                reservation_id,
                attempt_id,
                reserved_seconds,
                started_at_utc,
            )
        try:
            execution = self.gateway.execute(
                program=program,
                task=task,
                context=context,
                permit=permit,
            )
        except GatewayPolicyError:
            replay = self.gateway.load_recorded_execution(permit=permit)
            if replay is None:
                raise
            execution = replay.execution
            identity_mismatch = True
        except GatewayBudgetExceeded:
            ended_at_utc = utcnow()
            on_duration_settled(
                reservation_id,
                state.build_id,
                started_at_utc,
                ended_at_utc,
                Decimal(str(self.gateway.clock() - started_monotonic)),
                "model_preflight",
            )
            raise
        capture = capture_gateway_attempt(
            attempt_id=attempt_id,
            gateway=self.gateway,
            permit=permit,
            execution=execution,
        )
        self.store.persist_gateway_capture(state.build_id, capture)
        if attempt_id not in state.model_attempt_ids:
            on_attempt_recorded(attempt_id, capture.charged_cost_usd)
        replay = self.gateway.load_recorded_execution(permit=permit)
        if replay is None:
            raise ValueError("gateway replay disappeared after capture")
        ended_at_utc = utcnow()
        measured_start = replay.started_at_utc or started_at_utc
        measured_end = replay.completed_at_utc or ended_at_utc
        elapsed = (
            Decimal(str((measured_end - measured_start).total_seconds()))
            if replay.started_at_utc is not None
            and replay.completed_at_utc is not None
            else Decimal(str(self.gateway.clock() - started_monotonic))
        )
        on_duration_settled(
            reservation_id,
            state.build_id,
            measured_start,
            measured_end,
            elapsed,
            "model_attempt",
        )
        request = RequestReplayManifest.create(
            attempt_id=attempt_id,
            operation_key=key,
            attempt_no=attempt_no,
            pinned_route_sha256=route.route_receipt_sha256,
            operation_contract_version=spec.contract_version,
            operation_schema_sha256=spec.schema_sha256,
            instruction_sha256=instruction.instruction_sha256,
            context_receipt_sha256=context_receipt.receipt_sha256,
            context_receipt=context_receipt,
            analysis_binding_sha256s=tuple(
                item.output_sha256 for item in prior_operations
            ),
            permit_sha256=digest(permit),
            gateway_request_hmac_sha256=replay.request_hmac_sha256,
        )
        interpreted = interpret_operation(
            execution=execution,
            identity_mismatch=identity_mismatch,
            operation=operation,
            spec=spec,
            prior_operations=prior_operations,
            dependencies=dependencies,
            context_evidence_ids=context.evidence_ids,
            authority=self.evidence_authority,
        )
        envelope = interpreted.envelope
        parse_status = interpreted.parse_status
        blocker = interpreted.blocker_code
        disposition = interpreted.disposition
        response = response_from_capture(
            capture,
            parse_status=parse_status,
            parsed_output_sha256=(
                digest(envelope) if envelope is not None else None
            ),
        )
        attempt_decision = {
            "accepted": "accepted",
            "waiting_investigation": "waiting_investigation",
            "retryable_blocked": "retryable_blocked",
            "terminal_quality_failure": "terminal_quality_failure",
            "budget_blocked": "terminal_quality_failure",
        }[disposition]
        attempt = ModelAttemptRecord.create(
            request=request,
            response=response,
            decision=attempt_decision,
        )
        self.store.persist_attempt(state.build_id, attempt)
        accepted = (
            AcceptedOperation.create(
                operation_name=operation,
                operation_key=key,
                attempt_record_sha256=attempt.record_sha256,
                output=envelope,
            )
            if envelope is not None
            and envelope.status in {"completed", "completed_with_gaps"}
            and blocker != "critic_rejected"
            else None
        )
        return OperationAttemptOutcome(
            operation_name=operation,
            operation_key=key,
            round_no=round_no,
            disposition=disposition,
            blocker_code=blocker,
            context_receipt=context_receipt,
            attempt=attempt,
            accepted_operation=accepted,
            opened_gaps=tuple(
                gap_record(item) for item in (envelope.gaps if envelope else ())
            ),
            child_requests=(
                envelope.child_workflow_requests if envelope else ()
            ),
            critic_decision=(
                envelope.payload.gate_decision
                if envelope is not None
                and operation == "skeptical_critique"
                else None
            ),
        )


__all__ = [
    "OperationAttemptOutcome",
    "OperationExecutor",
    "operation_key",
    "select_pinned_route",
]
