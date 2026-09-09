from __future__ import annotations

import hashlib
import hmac
import json
import os
import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, fields, is_dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Protocol

from filelock import FileLock

from getinfo.harness.blackboard import ResearchBlackboard
from getinfo.harness.capabilities import (
    CapabilityRequirements,
    ModelRequest,
    ModelResponse,
    RoutingPolicy,
)
from getinfo.harness.contracts import (
    ChildResultBinding,
    ChildWorkflowRequest,
    ContextBudget,
    ContextChunk,
    ContextEnvelope,
    ContextReceipt,
    EvaluationDecision,
    ExecutionPermit,
    GatewayReplayRecord,
    ModelCallReceipt,
    OrchestrationPolicy,
    OrchestrationResult,
    OrchestrationOwnership,
    ResearchContract,
    ResearchOrchestrationConfig,
    TERMINAL_RESEARCH_STATUSES,
    TaskGraph,
    TaskNode,
    ToolCallRequest,
    ToolCallResult,
    ToolUseReceipt,
    WorkerExecution,
    WorkerOutput,
    WorkerPlan,
    WorkerResult,
    objective_digest,
)
from getinfo.harness.drivers import ModelRegistry
from getinfo.harness.evaluator import evaluate_worker_execution
from getinfo.utils import load_data


ACTIVE_TASK_STATES = {"queued", "running", "waiting", "failed_retryable"}


def _plain(value: object) -> object:
    if is_dataclass(value):
        return {field.name: _plain(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted((_plain(item) for item in value), key=_canonical_json)
    return value


def _canonical_json(value: object) -> str:
    return json.dumps(_plain(value), ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _hmac_digest(key: bytes, value: object) -> str:
    return hmac.new(key, _canonical_json(value).encode("utf-8"), hashlib.sha256).hexdigest()


def _require_integrity_key(key: bytes) -> bytes:
    if not isinstance(key, bytes) or len(key) < 32:
        raise ValueError("integrity key must be at least 32 bytes")
    return key


def load_research_orchestration_config(
    config_path: str | Path,
    *,
    dossier_id: str,
    objective: str,
    evidence_ids: tuple[str, ...],
    contract_id: str = "default",
) -> ResearchOrchestrationConfig:
    data = load_data(config_path)
    contract_raw = data.get("default_contract")
    policy_raw = data.get("default_policy")
    budget_raw = data.get("context_budget")
    if not all(isinstance(item, dict) for item in (contract_raw, policy_raw, budget_raw)):
        raise ValueError("research contracts config requires contract, policy, and context budget")
    contract = ResearchContract(
        contract_id=contract_id,
        dossier_id=dossier_id,
        objective=objective,
        task_type=str(contract_raw.get("task_type", "research")),
        output_schema=tuple(str(item) for item in contract_raw.get("output_schema", ())),
        allowed_tools=tuple(str(item) for item in contract_raw.get("allowed_tools", ())),
        allowed_child_task_types=tuple(
            str(item) for item in contract_raw.get("allowed_child_task_types", ())
        ),
        allowed_child_operations=tuple(
            str(item) for item in contract_raw.get(
                "allowed_child_operations", ("read", "verify", "compare", "search")
            )
        ),
        required_evidence_ids=evidence_ids,
        max_depth=int(contract_raw.get("max_depth", 0)),
        max_tasks=int(contract_raw.get("max_tasks", 1)),
    )
    policy = OrchestrationPolicy(
        float(policy_raw["max_wall_seconds"]),
        float(policy_raw["max_model_cost_usd"]),
        int(policy_raw["max_children_per_task"]),
        int(policy_raw.get("max_retries", 1)),
    )
    budget = ContextBudget(
        int(budget_raw["max_chars"]),
        int(budget_raw["max_chunks"]),
        int(budget_raw["max_tokens"]) if budget_raw.get("max_tokens") is not None else None,
    )
    return ResearchOrchestrationConfig(contract, policy, budget)


class GatewayPolicyError(RuntimeError):
    pass


class GatewayBudgetExceeded(RuntimeError):
    pass


@dataclass(frozen=True)
class WorkerProgram:
    """Trusted local declarative worker configuration, not a Python security sandbox.

    Untrusted model data enters only through ``to_output`` and is converted into
    validated frozen contract values. Arbitrary worker callbacks are intentionally
    not accepted by the orchestrator or gateway.
    """

    instruction: str
    capability_requirements: CapabilityRequirements
    routing_policy: RoutingPolicy
    tool_requests: tuple[ToolCallRequest, ...] = ()
    required_output_fields: tuple[str, ...] = ("summary",)
    output_property_schemas: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.instruction.strip():
            raise ValueError("worker instruction is required")
        if not isinstance(self.capability_requirements, CapabilityRequirements):
            raise TypeError("worker capability requirements must be typed")
        if not isinstance(self.routing_policy, RoutingPolicy):
            raise TypeError("worker routing policy must be typed")
        requests = tuple(self.tool_requests)
        if any(not isinstance(item, ToolCallRequest) for item in requests):
            raise ValueError("worker program requires typed tool requests")
        object.__setattr__(self, "tool_requests", requests)
        fields = tuple(self.required_output_fields)
        if not fields or any(not field.strip() for field in fields):
            raise ValueError("worker program requires named output fields")
        if len(set(fields)) != len(fields):
            raise ValueError("worker program output fields must be unique")
        object.__setattr__(self, "required_output_fields", fields)
        schemas = dict(self.output_property_schemas)
        if any(name not in fields for name in schemas):
            raise ValueError("worker output schema names must be required output fields")
        if set(schemas) & {"summary", "citations"}:
            raise ValueError("summary and citations use the governed base schema")
        if any(not isinstance(schema, Mapping) for schema in schemas.values()):
            raise ValueError("worker output property schemas must be JSON schema objects")
        object.__setattr__(
            self,
            "output_property_schemas",
            MappingProxyType(schemas),
        )

    def build_plan(
        self, *, task: TaskNode, context: ContextEnvelope, permit: ExecutionPermit
    ) -> WorkerPlan:
        if task.required_output_fields != self.required_output_fields:
            raise GatewayPolicyError("worker program output schema does not match task contract")
        properties: dict[str, object] = {
            "summary": {"type": "string", "minLength": 1},
            "citations": {
                "type": "array",
                "minItems": 1,
                "items": {"type": "string", "minLength": 1},
            },
        }
        for field in self.required_output_fields:
            properties.setdefault(
                field,
                dict(_plain(self.output_property_schemas.get(field, {}))),
            )
        return WorkerPlan(
            prompt=self.instruction,
            output_schema={
                "type": "object",
                "properties": properties,
                "required": self.required_output_fields,
            },
            capability_requirements=self.capability_requirements,
            routing_policy=self.routing_policy,
            tool_requests=self.tool_requests,
        )

    def to_output(
        self,
        *,
        task: TaskNode,
        context: ContextEnvelope,
        permit: ExecutionPermit,
        model_response: ModelResponse,
        tool_results: tuple[ToolCallResult, ...],
    ) -> WorkerOutput:
        if model_response.status != "completed":
            return self.blocked_output(task, context, "blocked_model_unavailable")
        payload = model_response.output or {}
        status = str(payload.get("status", "completed"))
        allowed = {
            "completed",
            "completed_with_gaps",
            "needs_more_context",
            "child_workflow_requested",
            "blocked_missing_evidence",
            "blocked_tool_unavailable",
            "failed_quality_gate",
            "deferred_budget",
        }
        if status not in allowed:
            return self.blocked_output(task, context, "failed_quality_gate")
        child = None
        if status == "child_workflow_requested":
            try:
                child = ChildWorkflowRequest(
                    request_id=str(payload.get("request_id", "")),
                    dossier_id=task.dossier_id,
                    requesting_task_id=task.task_id,
                    objective=str(payload.get("bounded_question", "")),
                    evidence_ids=tuple(str(item) for item in payload.get("evidence_ids", ())),
                    reason="model_requested_bounded_child",
                    task_type=str(payload.get("task_type", "")),
                    objective_scope=str(payload.get("objective_scope", "parent")),
                    parent_objective_sha256=str(payload.get("parent_objective_sha256", "")),
                    bounded_question=str(payload.get("bounded_question", "")),
                    operation=str(payload.get("operation", "")),
                )
            except (TypeError, ValueError):
                return self.blocked_output(task, context, "failed_quality_gate")
        results: tuple[WorkerResult, ...] = ()
        grounded_result_evidence: tuple[str, ...] = ()
        if status in {"completed", "completed_with_gaps"}:
            result_payload: dict[str, object] = {}
            for field in self.required_output_fields:
                value = payload.get(field)
                if field == "summary":
                    if not isinstance(value, str) or not value.strip():
                        return self.blocked_output(task, context, "failed_quality_gate")
                    result_payload[field] = value
                elif field == "citations":
                    if (
                        not isinstance(value, (list, tuple))
                        or not value
                        or any(not isinstance(item, str) or not item.strip() for item in value)
                    ):
                        return self.blocked_output(task, context, "failed_quality_gate")
                    citations = tuple(item.strip() for item in value)
                    grounded_result_evidence = self._ground_citations(citations, context)
                    if not grounded_result_evidence:
                        return self.blocked_output(task, context, "failed_quality_gate")
                    result_payload[field] = citations
                elif value is None or value == "" or value == () or value == []:
                    return self.blocked_output(task, context, "failed_quality_gate")
                else:
                    result_payload[field] = value
            results = (
                WorkerResult(
                    result_id="result_" + _digest(
                        {
                            "task_id": task.task_id,
                            "payload": result_payload,
                            "evidence": task.evidence_ids,
                        }
                    )[:20],
                    result_type="finding",
                    payload=result_payload,
                    evidence_ids=grounded_result_evidence or task.evidence_ids,
                ),
            )
        missing = tuple(str(item) for item in payload.get("missing_context", ()))
        uncertainty = tuple(str(item) for item in payload.get("uncertainty", ()))
        if status == "completed_with_gaps" and not (missing or uncertainty):
            uncertainty = ("model_reported_gaps",)
        if status == "needs_more_context" and not missing:
            missing = ("unspecified_context",)
        return WorkerOutput(
            task_id=task.task_id,
            dossier_id=task.dossier_id,
            context_id=context.context_id,
            context_receipt_sha256=context.receipt.receipt_sha256,
            status=status,
            results=results,
            evidence_ids=grounded_result_evidence or task.evidence_ids,
            missing_context=missing,
            uncertainty=uncertainty,
            child_workflow_request=child,
        )

    @staticmethod
    def _ground_citations(
        citations: tuple[str, ...], context: ContextEnvelope
    ) -> tuple[str, ...]:
        """Resolve every citation to evidence selected in the exact context receipt."""

        direct_evidence = set(context.evidence_ids)
        references: dict[str, set[str]] = {}
        for chunk in context.chunks:
            for reference in (chunk.chunk_id, chunk.source_ref):
                references.setdefault(reference, set()).update(chunk.evidence_ids)

        grounded: set[str] = set()
        for citation in citations:
            if citation in direct_evidence:
                grounded.add(citation)
                continue
            matched = references.get(citation)
            if not matched:
                return ()
            grounded.update(matched)
        return tuple(sorted(grounded))

    @staticmethod
    def blocked_output(
        task: TaskNode, context: ContextEnvelope, status: str
    ) -> WorkerOutput:
        return WorkerOutput(
            task.task_id,
            task.dossier_id,
            context.context_id,
            context.receipt.receipt_sha256,
            status,
        )


class ToolBroker(Protocol):
    def execute(
        self, *, request: ToolCallRequest, permit: ExecutionPermit, context: ContextEnvelope
    ) -> ToolCallResult: ...


class _UnknownExternalOutcome(RuntimeError):
    def __init__(self, call_id: str) -> None:
        super().__init__(call_id)
        self.call_id = call_id


class GovernedExecutionGateway:
    """Route models/tools and issue receipts inside the trusted local Python process.

    This is not an in-process sandbox against malicious Python. Registry, broker,
    integrity key, and concrete ``WorkerProgram`` construction are trusted operator
    inputs; provider responses are untrusted and pass through typed conversion.
    """

    def __init__(
        self,
        *,
        state_dir: str | Path,
        model_registry: ModelRegistry,
        tool_broker: ToolBroker,
        integrity_key: bytes,
        clock: Callable[[], float] | None = None,
        utcnow: Callable[[], datetime] | None = None,
        crash_hook: Callable[[str, str], None] | None = None,
    ) -> None:
        self.state_dir = Path(state_dir)
        self.model_registry = model_registry
        self.tool_broker = tool_broker
        self.integrity_key = _require_integrity_key(integrity_key)
        self.clock = clock or time.monotonic
        self.utcnow = utcnow or (lambda: datetime.now(UTC))
        self.crash_hook = crash_hook
        self._lock = FileLock(str(self.state_dir / "gateway.lock"))
        self.calls_path = self.state_dir / "external-calls.jsonl"
        self.state_dir.mkdir(parents=True, exist_ok=True)

    def execute(
        self,
        *,
        program: WorkerProgram,
        task: TaskNode,
        context: ContextEnvelope,
        permit: ExecutionPermit,
    ) -> WorkerExecution:
        with self._lock:
            cached = self._load_cached(permit)
            if cached is not None:
                return cached
            self._validate_permit(task, context, permit)
            if type(program) is not WorkerProgram:
                raise TypeError("gateway requires concrete WorkerProgram")
            plan = program.build_plan(task=task, context=context, permit=permit)
            self._validate_plan(plan, permit)
            base_request = self._model_request(
                plan, permit, task=task, context=context, tool_results=()
            )
            effective_policy = self._bounded_policy(plan.routing_policy, permit.max_cost_usd)
            route = self.model_registry.select(
                plan.capability_requirements,
                effective_policy,
                request=base_request,
            )
            call_id = "call_" + _digest({"permit_id": permit.permit_id})[:20]
            if set(route.blockers) & {
                "estimated_cost_exceeds_policy",
                "unknown_cost",
                "cost_estimate_requires_request",
            }:
                raise GatewayBudgetExceeded("model estimate exceeds permit budget")
            if route.status != "selected" or route.driver is None:
                response = ModelResponse(
                    status="blocked",
                    provider="gateway",
                    model="unavailable",
                    error_type=";".join(route.blockers) or "provider_unavailable",
                )
                output = program.to_output(
                    task=task,
                    context=context,
                    permit=permit,
                    model_response=response,
                    tool_results=(),
                )
                execution = WorkerExecution(
                    permit.permit_id,
                    permit.context_receipt_sha256,
                    output,
                    ModelCallReceipt(
                        call_id,
                        permit.permit_id,
                        permit.context_receipt_sha256,
                        0.0,
                        "blocked",
                        cost_kind="unknown",
                        accounting_uncertain=True,
                    ),
                )
                self._persist(execution, permit)
                return execution

            preflight_estimate = route.driver.estimate(base_request)
            preflight_reservation = self._reservation(preflight_estimate)
            if preflight_reservation > permit.max_cost_usd:
                raise GatewayBudgetExceeded("model reservation exceeds permit budget")

            tool_results: list[ToolCallResult] = []
            tool_receipts: list[ToolUseReceipt] = []
            try:
                for request in plan.tool_requests:
                    result = self._execute_tool_call(request, permit, context)
                    if (
                        result.request_id != request.request_id
                        or result.tool_name != request.tool_name
                        or not set(result.evidence_ids) <= set(request.evidence_ids)
                    ):
                        raise GatewayPolicyError("tool broker returned an invalid scoped result")
                    tool_results.append(result)
                    tool_receipts.append(
                        ToolUseReceipt(
                            receipt_id="tool_" + _digest(
                                {"permit_id": permit.permit_id, "request": request.request_id}
                            )[:20],
                            permit_id=permit.permit_id,
                            context_receipt_sha256=permit.context_receipt_sha256,
                            tool_name=request.tool_name,
                            evidence_ids=result.evidence_ids,
                        )
                    )
            except _UnknownExternalOutcome:
                execution = WorkerExecution(
                    permit.permit_id,
                    permit.context_receipt_sha256,
                    program.blocked_output(task, context, "blocked_unknown_external_outcome"),
                    None,
                    tuple(tool_receipts),
                    "unknown_external_outcome",
                )
                self._persist(execution, permit)
                return execution

            model_request = self._model_request(
                plan,
                permit,
                task=task,
                context=context,
                tool_results=tuple(tool_results),
            )
            estimate = route.driver.estimate(model_request)
            if estimate.estimated_cost_usd is None:
                raise GatewayBudgetExceeded("model cost estimate is required")
            reservation = self._reservation(estimate)
            if reservation > permit.max_cost_usd:
                raise GatewayBudgetExceeded("model estimate exceeds permit budget")
            try:
                response = self._execute_model_call(
                    call_id, route.driver, model_request
                )
            except _UnknownExternalOutcome:
                execution = WorkerExecution(
                    permit.permit_id,
                    permit.context_receipt_sha256,
                    program.blocked_output(task, context, "blocked_unknown_external_outcome"),
                    ModelCallReceipt(
                        call_id,
                        permit.permit_id,
                        permit.context_receipt_sha256,
                        reservation,
                        "blocked",
                        cost_kind="reserved",
                        estimated_cost_usd=estimate.estimated_cost_usd,
                        accounting_uncertain=True,
                        reserved_cost_usd=reservation,
                    ),
                    tuple(tool_receipts),
                    "unknown_external_outcome",
                )
                self._persist(execution, permit)
                return execution
            if (
                route.capabilities is None
                or response.provider != route.capabilities.provider
                or response.model != route.capabilities.model
                or response.fallback_used
            ):
                usage = response.usage
                provider_cost = (
                    usage.provider_reported_cost_usd if usage else None
                )
                charged_cost = (
                    provider_cost
                    if provider_cost is not None
                    else reservation
                )
                execution = WorkerExecution(
                    permit_id=permit.permit_id,
                    context_receipt_sha256=permit.context_receipt_sha256,
                    output=program.blocked_output(
                        task,
                        context,
                        "failed_quality_gate",
                    ),
                    model_receipt=ModelCallReceipt(
                        call_id=call_id,
                        permit_id=permit.permit_id,
                        context_receipt_sha256=(
                            permit.context_receipt_sha256
                        ),
                        cost_usd=charged_cost,
                        status=response.status,
                        cost_kind=(
                            "actual"
                            if provider_cost is not None
                            else "reserved"
                        ),
                        estimated_cost_usd=estimate.estimated_cost_usd,
                        input_tokens=(
                            usage.input_tokens if usage else None
                        ),
                        output_tokens=(
                            usage.output_tokens if usage else None
                        ),
                        provider_request_id=(
                            usage.request_id if usage else None
                        ),
                        provider_reported_cost_usd=provider_cost,
                        accounting_uncertain=provider_cost is None,
                        reserved_cost_usd=(
                            None
                            if provider_cost is not None
                            else reservation
                        ),
                    ),
                    tool_receipts=tuple(tool_receipts),
                    failure_kind="route_identity_mismatch",
                )
                self._persist(execution, permit)
                raise GatewayPolicyError(
                    "model response identity does not match selected route"
                )
            route.driver.record_health(response)
            output = program.to_output(
                task=task,
                context=context,
                permit=permit,
                model_response=response,
                tool_results=tuple(tool_results),
            )
            usage = response.usage
            provider_cost = usage.provider_reported_cost_usd if usage else None
            usage_estimate = (
                usage.configured_token_rate_estimate_usd if usage else None
            )
            receipt_costs: dict[str, float | None] = {
                "provider_reported_cost_usd": None,
                "usage_derived_estimate_usd": None,
                "fixed_configured_cost_usd": None,
                "reserved_cost_usd": None,
            }
            if provider_cost is not None:
                charged_cost = provider_cost
                cost_kind = "actual"
                accounting_uncertain = False
                receipt_costs["provider_reported_cost_usd"] = provider_cost
            elif estimate.confidence == "exact":
                charged_cost = estimate.estimated_cost_usd
                cost_kind = "fixed_configured"
                accounting_uncertain = False
                receipt_costs["fixed_configured_cost_usd"] = charged_cost
            elif usage_estimate is not None:
                charged_cost = usage_estimate * 1.25
                cost_kind = "usage_derived_estimated"
                accounting_uncertain = True
                receipt_costs["usage_derived_estimate_usd"] = usage_estimate
                receipt_costs["reserved_cost_usd"] = charged_cost
            else:
                charged_cost = reservation
                cost_kind = "reserved"
                accounting_uncertain = True
                receipt_costs["reserved_cost_usd"] = reservation
            execution = WorkerExecution(
                permit_id=permit.permit_id,
                context_receipt_sha256=permit.context_receipt_sha256,
                output=output,
                model_receipt=ModelCallReceipt(
                    call_id=call_id,
                    permit_id=permit.permit_id,
                    context_receipt_sha256=permit.context_receipt_sha256,
                    cost_usd=charged_cost,
                    status=response.status,
                    cost_kind=cost_kind,
                    estimated_cost_usd=estimate.estimated_cost_usd,
                    input_tokens=usage.input_tokens if usage else None,
                    output_tokens=usage.output_tokens if usage else None,
                    provider_request_id=usage.request_id if usage else None,
                    accounting_uncertain=accounting_uncertain,
                    **receipt_costs,
                ),
                tool_receipts=tuple(tool_receipts),
                failure_kind=response.error_type,
            )
            self._persist(execution, permit)
            return execution

    @staticmethod
    def _reservation(estimate: object) -> float:
        if estimate.confidence == "unknown":
            raise GatewayBudgetExceeded("model cost confidence is unknown")
        amount = estimate.estimated_cost_usd
        if amount is None:
            raise GatewayBudgetExceeded("model cost estimate is required")
        return amount if estimate.confidence == "exact" else amount * 1.25

    def _validate_permit(
        self, task: TaskNode, context: ContextEnvelope, permit: ExecutionPermit
    ) -> None:
        if (
            permit.task_id != task.task_id
            or permit.task_type != task.task_type
            or permit.dossier_id != task.dossier_id
            or permit.context_id != context.context_id
            or permit.context_receipt_sha256 != context.receipt.receipt_sha256
            or permit.evidence_ids != context.evidence_ids
            or permit.allowed_tools != task.allowed_tools
        ):
            raise GatewayPolicyError("execution permit does not bind task and context")
        if self.clock() >= permit.deadline_monotonic:
            raise GatewayBudgetExceeded("execution permit deadline has expired")

    @staticmethod
    def _validate_plan(plan: WorkerPlan, permit: ExecutionPermit) -> None:
        if not plan.capability_requirements.requires_tools <= set(permit.allowed_tools):
            raise GatewayPolicyError("plan capability tools exceed permit")
        if (
            plan.routing_policy.max_estimated_cost_usd is not None
            and plan.routing_policy.max_estimated_cost_usd > permit.max_cost_usd
        ):
            raise GatewayPolicyError("plan routing cost exceeds permit")
        for request in plan.tool_requests:
            if request.tool_name not in permit.allowed_tools:
                raise GatewayPolicyError(f"tool request {request.tool_name} exceeds permit")
            if not set(request.evidence_ids) <= set(permit.evidence_ids):
                raise GatewayPolicyError(f"tool request {request.tool_name} exceeds evidence scope")

    @staticmethod
    def _bounded_policy(policy: RoutingPolicy, max_cost: float) -> RoutingPolicy:
        requested = policy.max_estimated_cost_usd
        return RoutingPolicy(
            preferred_providers=policy.preferred_providers,
            allow_configured_health=policy.allow_configured_health,
            allow_degraded_health=policy.allow_degraded_health,
            max_estimated_cost_usd=max_cost if requested is None else min(requested, max_cost),
            allow_escalation=policy.allow_escalation,
            allow_unknown_cost=False,
        )

    def _model_request(
        self,
        plan: WorkerPlan,
        permit: ExecutionPermit,
        *,
        task: TaskNode,
        context: ContextEnvelope,
        tool_results: tuple[ToolCallResult, ...],
    ) -> ModelRequest:
        canonical_context = {
            "task": {
                "task_id": task.task_id,
                "task_type": task.task_type,
                "objective": task.objective,
                "evidence_ids": task.evidence_ids,
            },
            "context": {
                "context_id": context.context_id,
                "sequence_no": context.sequence_no,
                "evidence_ids": context.evidence_ids,
                "allocation_rules": context.allocation_rules,
                "chunks": context.chunks,
            },
            "child_results": permit.child_result_bindings,
        }
        canonical_text = _canonical_json(canonical_context)
        prompt = (
            "Trusted task instruction:\n"
            + plan.prompt
            + "\n\nGOVERNED_CONTEXT_JSON:\n"
            + canonical_text
        )
        if tool_results:
            prompt += "\nTrusted tool results:\n" + _canonical_json(tool_results)
        return ModelRequest(
            request_id=permit.permit_id,
            agent_id=permit.task_type,
            prompt=prompt,
            output_schema=dict(_plain(plan.output_schema)),
            timeout_seconds=120.0,
            no_content_log=True,
            metadata={
                "context_receipt_sha256": permit.context_receipt_sha256,
                "canonical_context_sha256": _digest(canonical_context),
                "canonical_context_hmac_sha256": _hmac_digest(
                    self.integrity_key, canonical_context
                ),
            },
        )

    def _execute_tool_call(
        self,
        request: ToolCallRequest,
        permit: ExecutionPermit,
        context: ContextEnvelope,
    ) -> ToolCallResult:
        call_id = "tool_" + _digest(
            {"permit_id": permit.permit_id, "request_id": request.request_id}
        )[:20]
        latest = self._latest_call(call_id)
        if latest is not None and latest["state"] == "completed":
            return ToolCallResult(**latest["result"])
        if latest is not None and latest["state"] in {"started", "uncertain"}:
            recovered = self._recover_external(self.tool_broker, call_id)
            if isinstance(recovered, ToolCallResult):
                self._append_call(call_id, "tool", "completed", result=_plain(recovered))
                return recovered
            if latest["state"] != "uncertain":
                self._append_call(call_id, "tool", "uncertain")
            raise _UnknownExternalOutcome(call_id)
        request_binding = {
            "permit_id": permit.permit_id,
            "context_receipt_sha256": permit.context_receipt_sha256,
            "request": request,
        }
        if latest is None:
            self._append_call(
                call_id, "tool", "prepared", request_hmac=_hmac_digest(self.integrity_key, request_binding)
            )
        self._append_call(call_id, "tool", "started")
        result = self.tool_broker.execute(request=request, permit=permit, context=context)
        self._crash("after_tool_success_before_completion", call_id)
        self._append_call(call_id, "tool", "completed", result=_plain(result))
        return result

    def _execute_model_call(
        self, call_id: str, driver: object, request: ModelRequest
    ) -> ModelResponse:
        latest = self._latest_call(call_id)
        if latest is not None and latest["state"] == "completed":
            return _model_response(latest["result"])
        if latest is not None and latest["state"] in {"started", "uncertain"}:
            recovered = self._recover_external(driver, call_id)
            if isinstance(recovered, ModelResponse):
                self._append_call(call_id, "model", "completed", result=_plain(recovered))
                return recovered
            if latest["state"] != "uncertain":
                self._append_call(call_id, "model", "uncertain")
            raise _UnknownExternalOutcome(call_id)
        if latest is None:
            self._append_call(
                call_id,
                "model",
                "prepared",
                request_hmac=_hmac_digest(self.integrity_key, request),
            )
        self._append_call(call_id, "model", "started")
        response = driver.generate_json(request)
        self._crash("after_model_success_before_completion", call_id)
        self._append_call(call_id, "model", "completed", result=_plain(response))
        return response

    @staticmethod
    def _recover_external(client: object, call_id: str) -> object | None:
        recover = getattr(client, "recover", None)
        if not callable(recover):
            return None
        return recover(call_id=call_id)

    def _crash(self, stage: str, call_id: str) -> None:
        if self.crash_hook is not None:
            self.crash_hook(stage, call_id)

    def _append_call(
        self,
        call_id: str,
        kind: str,
        state: str,
        *,
        request_hmac: str | None = None,
        result: object | None = None,
    ) -> None:
        if state not in {"prepared", "started", "completed", "uncertain"}:
            raise ValueError("invalid external call journal state")
        events = self._read_call_events()
        event = {
            "sequence_no": len(events) + 1,
            "previous_event_hmac_sha256": events[-1]["event_hmac_sha256"] if events else "",
            "call_id": call_id,
            "kind": kind,
            "state": state,
            "request_hmac_sha256": request_hmac,
            "result": _plain(result),
            "occurred_at_utc": self.utcnow().isoformat(),
        }
        event["event_hmac_sha256"] = _hmac_digest(self.integrity_key, event)
        with self.calls_path.open("a", encoding="utf-8") as handle:
            handle.write(_canonical_json(event) + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    def _read_call_events(self) -> list[dict[str, object]]:
        if not self.calls_path.exists():
            return []
        events: list[dict[str, object]] = []
        # JSON permits U+2028/U+2029 inside strings. str.splitlines() treats
        # those characters as record boundaries and corrupts otherwise valid
        # JSONL containing paper or page text, so split only on the JSONL LF.
        for number, line in enumerate(
            (
                line
                for line in self.calls_path.read_text(encoding="utf-8").split("\n")
                if line.strip()
            ),
            1,
        ):
            event = json.loads(line)
            supplied = event.pop("event_hmac_sha256", None)
            previous = events[-1]["event_hmac_sha256"] if events else ""
            if (
                event.get("sequence_no") != number
                or event.get("previous_event_hmac_sha256") != previous
                or not hmac.compare_digest(
                    str(supplied), _hmac_digest(self.integrity_key, event)
                )
            ):
                raise ValueError("external call journal HMAC mismatch")
            event["event_hmac_sha256"] = supplied
            events.append(event)
        return events

    def _latest_call(self, call_id: str) -> dict[str, object] | None:
        matches = [event for event in self._read_call_events() if event["call_id"] == call_id]
        return matches[-1] if matches else None

    def _cache_path(self, permit_id: str) -> Path:
        return self.state_dir / f"{permit_id}.json"

    def _persist(self, execution: WorkerExecution, permit: ExecutionPermit) -> None:
        execution_data = _plain(execution)
        payload = {
            "execution": execution_data,
            "execution_hmac_sha256": _hmac_digest(self.integrity_key, execution_data),
            "permit_hmac_sha256": _hmac_digest(self.integrity_key, permit),
        }
        path = self._cache_path(execution.permit_id)
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=self.state_dir, prefix="execution.", delete=False
        ) as handle:
            handle.write(_canonical_json(payload) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
            temporary = Path(handle.name)
        os.replace(temporary, path)

    def _load_cached(self, permit: ExecutionPermit) -> WorkerExecution | None:
        path = self._cache_path(permit.permit_id)
        if not path.exists():
            return None
        payload = json.loads(path.read_text(encoding="utf-8"))
        execution_data = payload.get("execution")
        signature = payload.get("execution_hmac_sha256")
        if not isinstance(execution_data, dict) or not hmac.compare_digest(
            str(signature), _hmac_digest(self.integrity_key, execution_data)
        ):
            raise ValueError("gateway execution HMAC mismatch")
        if not hmac.compare_digest(
            str(payload.get("permit_hmac_sha256")),
            _hmac_digest(self.integrity_key, permit),
        ):
            raise ValueError("gateway cached permit HMAC mismatch")
        execution = _worker_execution(execution_data)
        if (
            execution.permit_id != permit.permit_id
            or execution.context_receipt_sha256 != permit.context_receipt_sha256
        ):
            raise ValueError("cached gateway execution does not match permit")
        return execution

    def load_recorded_execution(
        self,
        *,
        permit: ExecutionPermit,
    ) -> GatewayReplayRecord | None:
        with self._lock:
            execution = self._load_cached(permit)
            if execution is None:
                return None
            call_id = (
                execution.model_receipt.call_id
                if execution.model_receipt is not None
                else None
            )
            events = self._read_call_events()
            matched = (
                [item for item in events if item.get("call_id") == call_id]
                if call_id is not None
                else []
            )
            prepared = next(
                (
                    item
                    for item in matched
                    if item.get("state") == "prepared"
                    and item.get("request_hmac_sha256")
                ),
                None,
            )
            completed = next(
                (
                    item
                    for item in reversed(matched)
                    if item.get("state") == "completed"
                ),
                None,
            )

            def timestamp(item: Mapping[str, object] | None) -> datetime | None:
                if item is None or not item.get("occurred_at_utc"):
                    return None
                parsed = datetime.fromisoformat(
                    str(item["occurred_at_utc"]).replace("Z", "+00:00")
                )
                return parsed if parsed.tzinfo is not None else None

            request_hmac = (
                str(prepared["request_hmac_sha256"])
                if prepared is not None
                else _hmac_digest(self.integrity_key, permit)
            )
            retained = (
                _digest(completed.get("result"))
                if completed is not None
                else None
            )
            tail = (
                str(events[-1]["event_hmac_sha256"])
                if events
                else _hmac_digest(
                    self.integrity_key,
                    {"permit_id": permit.permit_id, "journal": "empty"},
                )
            )
            return GatewayReplayRecord(
                permit_id=permit.permit_id,
                call_id=call_id,
                request_hmac_sha256=request_hmac,
                retained_response_sha256=retained,
                external_call_tail_hmac_sha256=tail,
                execution_sha256=_digest(execution),
                execution=execution,
                started_at_utc=timestamp(
                    next(
                        (
                            item
                            for item in matched
                            if item.get("state") == "started"
                        ),
                        None,
                    )
                ),
                completed_at_utc=timestamp(completed),
            )


class ResearchOrchestrator:
    """Own the concrete governed gateway; local Python configuration remains trusted."""
    def __init__(
        self,
        *,
        state_dir: str | Path,
        blackboard: ResearchBlackboard,
        worker_program: WorkerProgram,
        model_registry: ModelRegistry,
        tool_broker: ToolBroker,
        gateway_state_dir: str | Path,
        policy: OrchestrationPolicy,
        context_budget: ContextBudget,
        integrity_key: bytes,
        clock: Callable[[], float] | None = None,
        gateway_crash_hook: Callable[[str, str], None] | None = None,
    ) -> None:
        if type(worker_program) is not WorkerProgram:
            raise TypeError("orchestrator requires concrete WorkerProgram")
        self.state_dir = Path(state_dir)
        self.events_path = self.state_dir / "orchestration.jsonl"
        self.checkpoint_path = self.state_dir / "orchestration-checkpoint.json"
        self._lock = FileLock(str(self.state_dir / "orchestration.lock"))
        self.blackboard = blackboard
        self.worker_program = worker_program
        self.policy = policy
        self.context_budget = context_budget
        self.integrity_key = _require_integrity_key(integrity_key)
        self.clock = clock or time.monotonic
        self.execution_gateway = GovernedExecutionGateway(
            state_dir=gateway_state_dir,
            model_registry=model_registry,
            tool_broker=tool_broker,
            integrity_key=self.integrity_key,
            clock=self.clock,
            crash_hook=gateway_crash_hook,
        )

    def execute(
        self,
        contract: ResearchContract,
        dossier: object | None = None,
        *,
        dossier_id: str | None = None,
        blackboard_sequence: int | None = None,
        ownership: OrchestrationOwnership | None = None,
    ) -> OrchestrationResult:
        if blackboard_sequence is not None and (
            isinstance(blackboard_sequence, bool)
            or not isinstance(blackboard_sequence, int)
            or blackboard_sequence < 0
        ):
            raise ValueError("blackboard_sequence must be a nonnegative integer")
        if ownership is not None and not isinstance(ownership, OrchestrationOwnership):
            raise TypeError("ownership must be OrchestrationOwnership")
        identity, dossier_anchor = self._dossier_identity(dossier, dossier_id)
        snapshot = self.blackboard.snapshot(identity, sequence_no=blackboard_sequence)
        if ownership is None:
            ownership_anchors = {
                "process_id": "__standalone_process__",
                "run_id": "__standalone_run__",
                "attempt_id": "__standalone_attempt__",
                "ownership_anchor": _digest({"scope": "standalone"}),
            }
        else:
            ownership_anchors = {
                **ownership.to_payload(),
                "ownership_anchor": ownership.anchor_sha256,
            }
        anchors = {
            "dossier_anchor": dossier_anchor,
            "contract_anchor": _digest(contract),
            "blackboard_anchor": _digest(snapshot),
            **ownership_anchors,
        }
        self.state_dir.mkdir(parents=True, exist_ok=True)
        session_mark = self.clock()
        with self._lock:
            state = self._load_or_create(contract, identity, snapshot.sequence_no, anchors)
            self._recover_running_tasks(state)
            if str(state["run_status"]) in TERMINAL_RESEARCH_STATUSES:
                reduced = self._terminal_status(state)
                if reduced != state["run_status"]:
                    self._set_run_status(state, reduced, reason="terminal_reducer_fail_closed")
                return self._result(state)

            while True:
                queued = [
                    self._node(raw)
                    for raw in state["nodes"]
                    if state["task_states"].get(raw["task_id"]) in {"queued", "failed_retryable"}
                ]
                if not queued:
                    break
                task = sorted(queued, key=lambda item: (-item.depth, item.task_id))[0]
                now = self.clock()
                projected_elapsed = float(state["elapsed_wall_seconds"]) + max(0.0, now - session_mark)
                remaining_wall = self.policy.max_wall_seconds - projected_elapsed
                remaining_cost = self.policy.max_model_cost_usd - float(
                    state["cumulative_model_cost_usd"]
                )
                if remaining_wall <= 0 or remaining_cost <= 0:
                    state["elapsed_wall_seconds"] = projected_elapsed
                    session_mark = now
                    self._record_budget(state, "preflight_budget_exhausted")
                    self._transition(state, task.task_id, "deferred_budget")
                    continue

                active_raw = state["active_permits"].get(task.task_id)
                if active_raw:
                    permit = self._permit_from_raw(active_raw)
                    envelope = self._context_for_permit(state, permit)
                    self._transition(
                        state, task.task_id, "running", reason="reuse_issued_permit"
                    )
                else:
                    attempts = int(state["attempts"].get(task.task_id, 0)) + 1
                    if attempts > self.policy.max_retries + 1:
                        self._record_decision(
                            state,
                            EvaluationDecision("failed_quality_gate", ("max_retries_exceeded",)),
                        )
                        self._transition(state, task.task_id, "failed_quality_gate")
                        continue
                    state["attempts"][task.task_id] = attempts
                    self._transition(state, task.task_id, "running")
                    try:
                        envelope = self.blackboard.allocate(
                            task, self.context_budget, sequence_no=int(state["blackboard_sequence"])
                        )
                    except Exception as exc:
                        session_mark = self._persist_elapsed(state, session_mark, "context_error")
                        decision = EvaluationDecision(
                            "failed_quality_gate", (f"context_error:{type(exc).__name__}",)
                        )
                        self._record_decision(state, decision)
                        self._transition(state, task.task_id, decision.status)
                        continue
                    state["contexts"].append(_plain(envelope))
                    self._record(state, "context_receipt", _plain(envelope.receipt))
                    permit = self._mint_permit(
                        state,
                        contract,
                        task,
                        envelope,
                        remaining_cost=remaining_cost,
                        deadline=now + remaining_wall,
                        attempt=attempts,
                    )
                    permit_raw = _plain(permit)
                    state["active_permits"][task.task_id] = permit_raw
                    state["permits_by_task"].setdefault(task.task_id, []).append(permit_raw)
                    self._record(state, "execution_permit_issued", permit_raw)

                try:
                    execution = self.execution_gateway.execute(
                        program=self.worker_program,
                        task=task,
                        context=envelope,
                        permit=permit,
                    )
                except GatewayBudgetExceeded as exc:
                    session_mark = self._persist_elapsed(state, session_mark, "gateway_budget")
                    self._record_decision(
                        state, EvaluationDecision("deferred_budget", (str(exc),))
                    )
                    state["active_permits"].pop(task.task_id, None)
                    self._transition(state, task.task_id, "deferred_budget")
                    continue
                except GatewayPolicyError as exc:
                    session_mark = self._persist_elapsed(state, session_mark, "gateway_policy")
                    self._record_decision(
                        state, EvaluationDecision("failed_quality_gate", (str(exc),))
                    )
                    state["active_permits"].pop(task.task_id, None)
                    self._transition(state, task.task_id, "failed_quality_gate")
                    continue
                except Exception as exc:
                    session_mark = self._persist_elapsed(state, session_mark, "gateway_error")
                    self._record_decision(
                        state,
                        EvaluationDecision(
                            "failed_retryable", (f"gateway_error:{type(exc).__name__}",)
                        ),
                    )
                    self._transition(
                        state, task.task_id, "failed_retryable", reason="gateway_error"
                    )
                    continue

                session_mark = self._persist_elapsed(state, session_mark, "gateway_returned")
                state["outputs"].append(_plain(execution.output))
                state["executions"].append(_plain(execution))
                self._record(state, "worker_execution", _plain(execution))
                call_cost = 0.0
                call_id = None
                if execution.model_receipt is not None:
                    call_id = execution.model_receipt.call_id
                    if call_id not in state["charged_call_ids"]:
                        call_cost = execution.model_receipt.cost_usd
                        state["charged_call_ids"].append(call_id)
                        state["cumulative_model_cost_usd"] = round(
                            float(state["cumulative_model_cost_usd"]) + call_cost, 12
                        )
                self._record_budget(state, "gateway_model_receipt")
                elapsed = float(state["elapsed_wall_seconds"])
                if elapsed > self.policy.max_wall_seconds:
                    decision = EvaluationDecision(
                        "deferred_budget", ("max_wall_seconds_exceeded",)
                    )
                elif call_cost > permit.max_cost_usd or (
                    float(state["cumulative_model_cost_usd"]) > self.policy.max_model_cost_usd
                ):
                    decision = EvaluationDecision("deferred_budget", ("model_cost_overrun",))
                else:
                    decision = evaluate_worker_execution(
                        execution,
                        envelope,
                        permit,
                        task=task,
                        current_blackboard_sequence=int(state["blackboard_sequence"]),
                    )
                    if (
                        decision.status == "completed_validated"
                        and execution.model_receipt is not None
                        and execution.model_receipt.accounting_uncertain
                    ):
                        decision = EvaluationDecision(
                            "completed_with_gaps", ("model_cost_accounting_uncertain",)
                        )
                self._record_decision(state, decision)
                state["active_permits"].pop(task.task_id, None)
                if decision.status == "child_workflow_requested":
                    limited = self._handle_child_request(state, contract, task, execution.output)
                    if limited is not None:
                        self._record_decision(state, limited)
                        self._transition(state, task.task_id, limited.status)
                else:
                    self._transition(state, task.task_id, decision.status)
                    if decision.status in {"completed_validated", "completed_with_gaps"}:
                        self._release_parent(state, task.task_id)

            terminal = self._terminal_status(state)
            if terminal == "failed_quality_gate" and any(
                status in ACTIVE_TASK_STATES for status in state["task_states"].values()
            ):
                self._record_decision(
                    state,
                    EvaluationDecision("failed_quality_gate", ("nonterminal_task_state",)),
                )
            self._set_run_status(state, terminal, reason="terminal_reducer")
            return self._result(state)

    def _load_or_create(
        self,
        contract: ResearchContract,
        dossier_id: str,
        blackboard_sequence: int,
        anchors: Mapping[str, str],
    ) -> dict[str, object]:
        events = self._read_events()
        if self.checkpoint_path.exists():
            checkpoint = json.loads(self.checkpoint_path.read_text(encoding="utf-8"))
            signature = checkpoint.pop("checkpoint_hmac_sha256", None)
            if not hmac.compare_digest(
                str(signature), _hmac_digest(self.integrity_key, checkpoint)
            ):
                raise ValueError("checkpoint HMAC mismatch")
            state = checkpoint
            if not events or state.get("last_event_hmac_sha256") != events[-1]["event_hmac_sha256"]:
                raise ValueError("checkpoint HMAC anchor does not match event history")
            if self._state_hmac(state) != events[-1]["state_hmac_sha256"]:
                raise ValueError("checkpoint state HMAC does not match last event")
            for name, expected in anchors.items():
                if state.get(name) != expected:
                    raise ValueError(f"{name.replace('_', ' ')} mismatch")
            return state
        if events:
            raise ValueError("orchestration checkpoint is missing")
        if contract.dossier_id != dossier_id:
            raise ValueError("contract dossier does not match dossier anchor")
        root = TaskNode(
            task_id="task_" + anchors["contract_anchor"][:16],
            dossier_id=dossier_id,
            objective=contract.objective,
            task_type=contract.task_type,
            evidence_ids=contract.required_evidence_ids,
            required_output_fields=contract.output_schema,
            allowed_tools=contract.allowed_tools,
        )
        state: dict[str, object] = {
            "schema_version": 4,
            "dossier_id": dossier_id,
            **anchors,
            "blackboard_sequence": blackboard_sequence,
            "nodes": [_plain(root)],
            "task_states": {root.task_id: "queued"},
            "attempts": {},
            "child_counts": {},
            "materialized_requests": {},
            "dependencies": {},
            "child_result_bindings": {},
            "permits_by_task": {},
            "active_permits": {},
            "outputs": [],
            "contexts": [],
            "executions": [],
            "decisions": [],
            "charged_call_ids": [],
            "cumulative_model_cost_usd": 0.0,
            "elapsed_wall_seconds": 0.0,
            "run_status": "running",
            "last_event_hmac_sha256": "",
        }
        self._record(state, "graph_mutation", {"action": "root_created", "node": _plain(root)})
        return state

    def _recover_running_tasks(self, state: dict[str, object]) -> None:
        for task_id, status in tuple(state["task_states"].items()):
            if status == "running":
                self._transition(
                    state,
                    task_id,
                    "failed_retryable",
                    reason="recovered_running_task",
                )
        if state["run_status"] in TERMINAL_RESEARCH_STATUSES and any(
            status in ACTIVE_TASK_STATES for status in state["task_states"].values()
        ):
            self._set_run_status(state, "failed_quality_gate", reason="terminal_reducer_fail_closed")

    def _mint_permit(
        self,
        state: Mapping[str, object],
        contract: ResearchContract,
        task: TaskNode,
        envelope: ContextEnvelope,
        *,
        remaining_cost: float,
        deadline: float,
        attempt: int,
    ) -> ExecutionPermit:
        bindings = tuple(
            ChildResultBinding(**item)
            for item in state["child_result_bindings"].get(task.task_id, [])
        )
        permit_id = "permit_" + _digest(
            {
                "contract_anchor": state["contract_anchor"],
                "task_id": task.task_id,
                "context_receipt": envelope.receipt.receipt_sha256,
                "attempt": attempt,
                "remaining_cost": remaining_cost,
                "deadline": deadline,
                "child_result_bindings": bindings,
            }
        )[:20]
        return ExecutionPermit(
            permit_id=permit_id,
            dossier_id=task.dossier_id,
            task_id=task.task_id,
            task_type=task.task_type,
            context_id=envelope.context_id,
            context_receipt_sha256=envelope.receipt.receipt_sha256,
            evidence_ids=envelope.evidence_ids,
            allowed_tools=tuple(tool for tool in task.allowed_tools if tool in contract.allowed_tools),
            max_cost_usd=remaining_cost,
            deadline_monotonic=deadline,
            child_result_bindings=bindings,
        )

    def _handle_child_request(
        self,
        state: dict[str, object],
        contract: ResearchContract,
        parent: TaskNode,
        output: WorkerOutput,
    ) -> EvaluationDecision | None:
        request = output.child_workflow_request
        assert request is not None
        blockers: list[str] = []
        if request.task_type not in contract.allowed_child_task_types:
            blockers.append("child_task_type_not_allowed")
        if request.objective_scope != "parent":
            blockers.append("child_objective_outside_scope")
        if request.parent_objective_sha256 != objective_digest(parent.objective):
            blockers.append("child_parent_objective_mismatch")
        if request.operation not in contract.allowed_child_operations:
            blockers.append("child_operation_not_allowed")
        if not set(request.evidence_ids) <= set(parent.evidence_ids):
            blockers.append("child_evidence_outside_scope")
        if parent.depth + 1 > contract.max_depth:
            blockers.append("max_depth_exceeded")
        count = int(state["child_counts"].get(parent.task_id, 0))
        request_key = f"{parent.task_id}:{request.request_id}"
        existing_id = state["materialized_requests"].get(request_key)
        if existing_id is None and len(state["nodes"]) >= contract.max_tasks:
            blockers.append("max_tasks_exceeded")
        if existing_id is None and count >= self.policy.max_children_per_task:
            blockers.append("max_children_per_task_exceeded")
        if blockers:
            budget = all(item.startswith("max_") for item in blockers)
            return EvaluationDecision(
                "deferred_budget" if budget else "failed_quality_gate", tuple(sorted(blockers))
            )

        if existing_id is None:
            objective = (
                "Parent objective (governing): "
                + parent.objective
                + "\nBounded operation ["
                + request.operation
                + "]: "
                + request.bounded_question
            )
            task_id = "task_" + _digest(
                {
                    "contract_anchor": state["contract_anchor"],
                    "parent_task_id": parent.task_id,
                    "request_id": request.request_id,
                    "task_type": request.task_type,
                    "bounded_question": request.bounded_question,
                    "operation": request.operation,
                    "evidence_ids": request.evidence_ids,
                }
            )[:16]
            child = TaskNode(
                task_id=task_id,
                dossier_id=parent.dossier_id,
                objective=objective,
                task_type=request.task_type,
                evidence_ids=request.evidence_ids,
                parent_task_id=parent.task_id,
                depth=parent.depth + 1,
                required_output_fields=parent.required_output_fields,
                allowed_tools=parent.allowed_tools,
            )
            if not any(raw["task_id"] == task_id for raw in state["nodes"]):
                state["nodes"].append(_plain(child))
                state["task_states"][task_id] = "queued"
                state["child_counts"][parent.task_id] = count + 1
                self._record(
                    state, "graph_mutation", {"action": "child_created", "node": _plain(child)}
                )
            state["materialized_requests"][request_key] = task_id
            existing_id = task_id
        dependencies = state["dependencies"].setdefault(parent.task_id, [])
        if existing_id not in dependencies:
            dependencies.append(existing_id)
        self._transition(state, parent.task_id, "waiting", reason="child_dependency")
        if state["task_states"].get(existing_id) in {"completed_validated", "completed_with_gaps"}:
            self._bind_child_results(state, parent.task_id, existing_id)
            self._transition(state, parent.task_id, "queued", reason="child_dependency_reused")
        return None

    def _release_parent(self, state: dict[str, object], child_task_id: str) -> None:
        child = next((self._node(raw) for raw in state["nodes"] if raw["task_id"] == child_task_id), None)
        if child is None or child.parent_task_id is None:
            return
        parent_id = child.parent_task_id
        dependencies = state["dependencies"].get(parent_id, [])
        if not dependencies or not all(
            state["task_states"].get(task_id) in {"completed_validated", "completed_with_gaps"}
            for task_id in dependencies
        ):
            return
        for dependency_id in dependencies:
            self._bind_child_results(state, parent_id, dependency_id)
        if state["task_states"].get(parent_id) == "waiting":
            self._transition(state, parent_id, "queued", reason="child_dependencies_completed")

    def _bind_child_results(
        self, state: dict[str, object], parent_task_id: str, child_task_id: str
    ) -> None:
        bindings = state["child_result_bindings"].setdefault(parent_task_id, [])
        known = {(item["child_task_id"], item["result_id"]) for item in bindings}
        child_outputs = [
            self._output(raw) for raw in state["outputs"] if raw["task_id"] == child_task_id
        ]
        if not child_outputs:
            return
        for result in child_outputs[-1].results:
            key = (child_task_id, result.result_id)
            if key not in known:
                bindings.append(
                    _plain(
                        ChildResultBinding.from_result(child_task_id, result)
                    )
                )

    def _context_for_permit(
        self, state: Mapping[str, object], permit: ExecutionPermit
    ) -> ContextEnvelope:
        for raw in reversed(state["contexts"]):
            if raw["context_id"] == permit.context_id and raw["task_id"] == permit.task_id:
                return self._context(raw)
        raise ValueError("issued permit context is missing")

    @staticmethod
    def _permit_from_raw(raw: Mapping[str, object]) -> ExecutionPermit:
        return ExecutionPermit(
            **{
                **raw,
                "child_result_bindings": tuple(
                    ChildResultBinding(**item) for item in raw.get("child_result_bindings", [])
                ),
            }
        )

    def _persist_elapsed(self, state: dict[str, object], session_mark: float, reason: str) -> float:
        now = self.clock()
        state["elapsed_wall_seconds"] = float(state["elapsed_wall_seconds"]) + max(
            0.0, now - session_mark
        )
        self._record_budget(state, reason)
        return now

    def _record_budget(self, state: dict[str, object], reason: str) -> None:
        self._record(
            state,
            "cumulative_budget",
            {
                "reason": reason,
                "elapsed_wall_seconds": state["elapsed_wall_seconds"],
                "model_cost_usd": state["cumulative_model_cost_usd"],
                "charged_call_ids": state["charged_call_ids"],
            },
        )

    def _record_decision(self, state: dict[str, object], decision: EvaluationDecision) -> None:
        state["decisions"].append(_plain(decision))
        self._record(state, "evaluation_decision", _plain(decision))

    def _transition(
        self,
        state: dict[str, object],
        task_id: str,
        target: str,
        *,
        reason: str | None = None,
    ) -> None:
        source = state["task_states"].get(task_id)
        state["task_states"][task_id] = target
        payload = {"task_id": task_id, "from": source, "to": target}
        if reason:
            payload["reason"] = reason
        self._record(state, "task_transition", payload)

    def _set_run_status(self, state: dict[str, object], target: str, *, reason: str) -> None:
        source = str(state["run_status"])
        if source == target:
            return
        state["run_status"] = target
        self._record(
            state, "run_status_changed", {"from": source, "to": target, "reason": reason}
        )

    def _record(self, state: dict[str, object], event_type: str, payload: object) -> None:
        events = self._read_events()
        previous = str(state.get("last_event_hmac_sha256", ""))
        event = {
            "sequence_no": len(events) + 1,
            "previous_event_hmac_sha256": previous,
            "event_type": event_type,
            "payload": _plain(payload),
            "state_hmac_sha256": self._state_hmac(state),
        }
        event["event_hmac_sha256"] = _hmac_digest(self.integrity_key, event)
        with self.events_path.open("a", encoding="utf-8") as handle:
            handle.write(_canonical_json(event) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        state["last_event_hmac_sha256"] = event["event_hmac_sha256"]
        self._write_checkpoint(state)

    def _state_hmac(self, state: Mapping[str, object]) -> str:
        return _hmac_digest(
            self.integrity_key,
            {key: value for key, value in state.items() if key != "last_event_hmac_sha256"},
        )

    def _read_events(self) -> list[dict[str, object]]:
        if not self.events_path.exists():
            return []
        events: list[dict[str, object]] = []
        for number, line in enumerate(
            (
                line
                for line in self.events_path.read_text(encoding="utf-8").split("\n")
                if line.strip()
            ),
            1,
        ):
            event = json.loads(line)
            supplied = event.pop("event_hmac_sha256", None)
            previous = events[-1]["event_hmac_sha256"] if events else ""
            if (
                event.get("sequence_no") != number
                or event.get("previous_event_hmac_sha256") != previous
                or not hmac.compare_digest(
                    str(supplied), _hmac_digest(self.integrity_key, event)
                )
                or not isinstance(event.get("state_hmac_sha256"), str)
            ):
                raise ValueError("orchestration event HMAC mismatch")
            event["event_hmac_sha256"] = supplied
            events.append(event)
        return events

    def _write_checkpoint(self, state: Mapping[str, object]) -> None:
        checkpoint = dict(_plain(state))
        checkpoint["checkpoint_hmac_sha256"] = _hmac_digest(self.integrity_key, checkpoint)
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=self.state_dir, prefix="checkpoint.", delete=False
        ) as handle:
            handle.write(_canonical_json(checkpoint) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
            temporary = Path(handle.name)
        os.replace(temporary, self.checkpoint_path)

    @staticmethod
    def _terminal_status(state: Mapping[str, object]) -> str:
        statuses = set(state["task_states"].values())
        if any(status in ACTIVE_TASK_STATES or status not in TERMINAL_RESEARCH_STATUSES for status in statuses):
            return "failed_quality_gate"
        for status in (
            "failed_quality_gate",
            "blocked_model_unavailable",
            "blocked_tool_unavailable",
            "blocked_missing_evidence",
            "blocked_unknown_external_outcome",
            "deferred_budget",
            "completed_with_gaps",
        ):
            if status in statuses:
                return status
        return "completed_validated"

    def _result(self, state: Mapping[str, object]) -> OrchestrationResult:
        nodes = tuple(self._node(item) for item in state["nodes"])
        return OrchestrationResult(
            status=str(state["run_status"]),
            task_graph=TaskGraph(
                "graph_" + str(state["contract_anchor"])[:16],
                str(state["dossier_id"]),
                nodes,
            ),
            worker_outputs=tuple(self._output(item) for item in state["outputs"]),
            context_envelopes=tuple(self._context(item) for item in state["contexts"]),
            evaluation_decisions=tuple(EvaluationDecision(**item) for item in state["decisions"]),
            cumulative_model_cost_usd=float(state["cumulative_model_cost_usd"]),
            blackboard_sequence=int(state["blackboard_sequence"]),
        )

    @staticmethod
    def _dossier_identity(dossier: object | None, dossier_id: str | None) -> tuple[str, str]:
        value = dossier_id
        if value is None and isinstance(dossier, str):
            value = dossier
        if value is None and dossier is not None:
            value = getattr(dossier, "dossier_id", None) or getattr(dossier, "id", None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError("dossier_id is required")
        anchor = dossier if dossier is not None and not isinstance(dossier, str) else {"dossier_id": value}
        return value, _digest(anchor)

    @staticmethod
    def _node(raw: Mapping[str, object]) -> TaskNode:
        return TaskNode(**raw)

    @staticmethod
    def _output(raw: Mapping[str, object]) -> WorkerOutput:
        return _worker_output(raw)

    @staticmethod
    def _context(raw: Mapping[str, object]) -> ContextEnvelope:
        return ContextEnvelope(
            **{
                **raw,
                "chunks": tuple(ContextChunk(**item) for item in raw["chunks"]),
                "budget": ContextBudget(**raw["budget"]),
                "receipt": ContextReceipt(**raw["receipt"]),
            }
        )


def _worker_output(raw: Mapping[str, object]) -> WorkerOutput:
    child_raw = raw.get("child_workflow_request")
    return WorkerOutput(
        **{
            **raw,
            "results": tuple(WorkerResult(**item) for item in raw.get("results", [])),
            "child_workflow_request": ChildWorkflowRequest(**child_raw) if child_raw else None,
        }
    )


def _worker_execution(raw: Mapping[str, object]) -> WorkerExecution:
    model_raw = raw.get("model_receipt")
    return WorkerExecution(
        permit_id=str(raw["permit_id"]),
        context_receipt_sha256=str(raw["context_receipt_sha256"]),
        output=_worker_output(raw["output"]),
        model_receipt=ModelCallReceipt(**model_raw) if model_raw else None,
        tool_receipts=tuple(ToolUseReceipt(**item) for item in raw.get("tool_receipts", [])),
        failure_kind=raw.get("failure_kind"),
    )


def _model_response(raw: Mapping[str, object]) -> ModelResponse:
    usage_raw = raw.get("usage")
    usage = None
    if isinstance(usage_raw, Mapping):
        from getinfo.harness.capabilities import ProviderUsage

        usage = ProviderUsage(**usage_raw)
    return ModelResponse(
        status=raw["status"],
        provider=str(raw["provider"]),
        model=str(raw["model"]),
        output=dict(raw["output"]) if isinstance(raw.get("output"), Mapping) else None,
        fallback_used=bool(raw.get("fallback_used", False)),
        error_type=raw.get("error_type"),
        trace_id=raw.get("trace_id"),
        metadata=dict(raw.get("metadata", {})),
        usage=usage,
    )
