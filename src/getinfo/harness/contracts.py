from __future__ import annotations

import hashlib
import json
from datetime import datetime
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Any, Mapping

from getinfo.harness.capabilities import CapabilityRequirements, RoutingPolicy


TOKEN_ESTIMATOR = "ceil_chars_div_4"
UNBOUND_EVIDENCE_ID = "__unbound_evidence__"


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _tuple(value: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    return tuple(str(item) for item in value if str(item).strip())


def _evidence_ids(value: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    return tuple(sorted(set(_tuple(value))))


def _freeze_json(value: object) -> object:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        if any(not isinstance(key, str) for key in value):
            raise ValueError("worker result payload object keys must be strings")
        return MappingProxyType({key: _freeze_json(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze_json(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(_freeze_json(item) for item in value)
    raise ValueError("worker result payload must contain JSON-compatible values")


def _plain_json(value: object) -> object:
    if isinstance(value, Mapping):
        return {str(key): _plain_json(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_plain_json(item) for item in value]
    if isinstance(value, frozenset):
        return sorted((_plain_json(item) for item in value), key=_canonical_json)
    return value


def _required(value: str, name: str) -> None:
    if not value.strip():
        raise ValueError(f"{name} is required")


def estimate_tokens(text: str) -> int:
    """Use a stable conservative estimate without provider-specific tokenizers."""
    return (len(text) + 3) // 4


def objective_digest(objective: str) -> str:
    _required(objective, "objective")
    return _sha256(objective)


class _Copyable:
    """Small compatibility bridge for worker payload replacement in the next phase."""

    def model_copy(self, *, update: dict[str, Any] | None = None) -> Any:
        return replace(self, **(update or {}))


@dataclass(frozen=True)
class ResearchContract(_Copyable):
    contract_id: str
    dossier_id: str
    objective: str
    task_type: str = "research"
    output_schema: tuple[str, ...] = ()
    allowed_tools: tuple[str, ...] = ()
    allowed_child_task_types: tuple[str, ...] = ()
    allowed_child_operations: tuple[str, ...] = ("read", "verify", "compare", "search")
    required_evidence_ids: tuple[str, ...] = ()
    max_depth: int = 0
    max_tasks: int = 1

    def __post_init__(self) -> None:
        _required(self.contract_id, "contract_id")
        _required(self.dossier_id, "dossier_id")
        _required(self.objective, "objective")
        _required(self.task_type, "task_type")
        if self.max_depth < 0 or self.max_tasks < 1:
            raise ValueError("research contract limits must be non-negative and non-zero")
        object.__setattr__(self, "output_schema", _tuple(self.output_schema))
        object.__setattr__(self, "allowed_tools", _tuple(self.allowed_tools))
        object.__setattr__(
            self, "allowed_child_task_types", _tuple(self.allowed_child_task_types)
        )
        object.__setattr__(
            self, "allowed_child_operations", _tuple(self.allowed_child_operations)
        )
        object.__setattr__(self, "required_evidence_ids", _evidence_ids(self.required_evidence_ids))

    def to_payload(self) -> dict[str, object]:
        return {
            "contract_id": self.contract_id,
            "dossier_id": self.dossier_id,
            "objective": self.objective,
            "task_type": self.task_type,
            "output_schema": list(self.output_schema),
            "allowed_tools": list(self.allowed_tools),
            "allowed_child_task_types": list(self.allowed_child_task_types),
            "allowed_child_operations": list(self.allowed_child_operations),
            "required_evidence_ids": list(self.required_evidence_ids),
            "max_depth": self.max_depth,
            "max_tasks": self.max_tasks,
        }

    @classmethod
    def from_payload(cls, payload: object) -> ResearchContract:
        if not isinstance(payload, Mapping):
            raise ValueError("persisted research contract must be an object")
        expected = {
            "contract_id",
            "dossier_id",
            "objective",
            "task_type",
            "output_schema",
            "allowed_tools",
            "allowed_child_task_types",
            "allowed_child_operations",
            "required_evidence_ids",
            "max_depth",
            "max_tasks",
        }
        if set(payload) != expected:
            raise ValueError("persisted research contract fields mismatch")

        def strict_strings(name: str) -> tuple[str, ...]:
            value = payload[name]
            if isinstance(value, str) or not isinstance(value, (list, tuple)):
                raise ValueError(f"persisted research contract {name} is invalid")
            items = tuple(value)
            if any(not isinstance(item, str) or not item.strip() for item in items):
                raise ValueError(f"persisted research contract {name} is invalid")
            return items

        strings: dict[str, str] = {}
        for name in ("contract_id", "dossier_id", "objective", "task_type"):
            value = payload[name]
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"persisted research contract {name} is invalid")
            strings[name] = value
        max_depth = payload["max_depth"]
        max_tasks = payload["max_tasks"]
        if isinstance(max_depth, bool) or not isinstance(max_depth, int):
            raise ValueError("persisted research contract max_depth is invalid")
        if isinstance(max_tasks, bool) or not isinstance(max_tasks, int):
            raise ValueError("persisted research contract max_tasks is invalid")
        return cls(
            contract_id=strings["contract_id"],
            dossier_id=strings["dossier_id"],
            objective=strings["objective"],
            task_type=strings["task_type"],
            output_schema=strict_strings("output_schema"),
            allowed_tools=strict_strings("allowed_tools"),
            allowed_child_task_types=strict_strings("allowed_child_task_types"),
            allowed_child_operations=strict_strings("allowed_child_operations"),
            required_evidence_ids=strict_strings("required_evidence_ids"),
            max_depth=max_depth,
            max_tasks=max_tasks,
        )


@dataclass(frozen=True)
class OrchestrationOwnership(_Copyable):
    process_id: str
    run_id: str
    attempt_id: str

    def __post_init__(self) -> None:
        _required(self.process_id, "process_id")
        _required(self.run_id, "run_id")
        _required(self.attempt_id, "attempt_id")

    def to_payload(self) -> dict[str, str]:
        return {
            "process_id": self.process_id,
            "run_id": self.run_id,
            "attempt_id": self.attempt_id,
        }

    @property
    def anchor_sha256(self) -> str:
        return _sha256(self.to_payload())


@dataclass(frozen=True)
class TaskNode(_Copyable):
    task_id: str
    dossier_id: str
    objective: str
    task_type: str = "research"
    evidence_ids: tuple[str, ...] = ()
    parent_task_id: str | None = None
    depth: int = 0
    required_output_fields: tuple[str, ...] = ()
    allowed_tools: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _required(self.task_id, "task_id")
        _required(self.dossier_id, "dossier_id")
        _required(self.objective, "objective")
        _required(self.task_type, "task_type")
        if self.depth < 0:
            raise ValueError("task depth cannot be negative")
        object.__setattr__(self, "evidence_ids", _evidence_ids(self.evidence_ids))
        object.__setattr__(self, "required_output_fields", _tuple(self.required_output_fields))
        object.__setattr__(self, "allowed_tools", _tuple(self.allowed_tools))


@dataclass(frozen=True)
class TaskGraph(_Copyable):
    graph_id: str
    dossier_id: str
    nodes: tuple[TaskNode, ...]

    def __post_init__(self) -> None:
        _required(self.graph_id, "graph_id")
        _required(self.dossier_id, "dossier_id")
        nodes = tuple(self.nodes)
        if not nodes:
            raise ValueError("task graph requires at least one task")
        task_ids = tuple(node.task_id for node in nodes)
        if len(set(task_ids)) != len(task_ids):
            raise ValueError("task graph task IDs must be unique")
        if any(node.dossier_id != self.dossier_id for node in nodes):
            raise ValueError("task graph nodes must belong to its dossier")
        known_ids = set(task_ids)
        if any(node.parent_task_id and node.parent_task_id not in known_ids for node in nodes):
            raise ValueError("task graph parent task must be in graph")
        parent_by_task = {node.task_id: node.parent_task_id for node in nodes}
        if any(node.parent_task_id == node.task_id for node in nodes):
            raise ValueError("task cannot parent itself")

        def visit(task_id: str, ancestors: set[str]) -> None:
            parent_id = parent_by_task[task_id]
            if parent_id is None:
                return
            if parent_id in ancestors:
                raise ValueError("task graph contains a parent cycle")
            visit(parent_id, ancestors | {task_id})

        for task_id in parent_by_task:
            visit(task_id, set())
        node_by_id = {node.task_id: node for node in nodes}
        for node in nodes:
            if node.parent_task_id is None:
                if node.depth != 0:
                    raise ValueError("root task depth must be zero")
            elif node.depth != node_by_id[node.parent_task_id].depth + 1:
                raise ValueError("task depth must be exactly one beyond its parent")
        object.__setattr__(self, "nodes", nodes)


@dataclass(frozen=True)
class ContextBudget(_Copyable):
    max_chars: int
    max_chunks: int
    max_tokens: int | None = None

    def __post_init__(self) -> None:
        if self.max_chars <= 0:
            raise ValueError("max_chars must be positive")
        if self.max_chunks <= 0:
            raise ValueError("max_chunks must be positive")
        if self.max_tokens is not None and self.max_tokens <= 0:
            raise ValueError("max_tokens must be positive when set")


@dataclass(frozen=True)
class ContextChunk(_Copyable):
    chunk_id: str
    evidence_ids: tuple[str, ...]
    source_ref: str
    text: str
    observation_id: str

    def __post_init__(self) -> None:
        _required(self.chunk_id, "chunk_id")
        _required(self.source_ref, "source_ref")
        _required(self.observation_id, "observation_id")
        if not self.text.strip():
            raise ValueError("context chunk text is required")
        evidence_ids = _evidence_ids(self.evidence_ids)
        if not evidence_ids:
            raise ValueError("context chunk requires evidence_ids")
        object.__setattr__(self, "evidence_ids", evidence_ids)

    @property
    def char_count(self) -> int:
        return len(self.text)

    @property
    def estimated_tokens(self) -> int:
        return estimate_tokens(self.text)

    @property
    def content_sha256(self) -> str:
        return _sha256(
            {
                "chunk_id": self.chunk_id,
                "observation_id": self.observation_id,
                "evidence_ids": self.evidence_ids,
                "source_ref": self.source_ref,
                "text": self.text,
            }
        )


@dataclass(frozen=True)
class ContextReceipt(_Copyable):
    context_id: str
    dossier_id: str
    task_id: str
    sequence_no: int
    evidence_ids: tuple[str, ...]
    chunk_ids: tuple[str, ...]
    rules_sha256: str
    chunk_content_sha256s: tuple[str, ...] = ()
    source_refs: tuple[str, ...] = ()
    observation_ids: tuple[str, ...] = ()
    max_tokens: int | None = None
    token_estimator: str = TOKEN_ESTIMATOR
    receipt_sha256: str = ""

    def __post_init__(self) -> None:
        _required(self.context_id, "context_id")
        _required(self.dossier_id, "dossier_id")
        _required(self.task_id, "task_id")
        _required(self.rules_sha256, "rules_sha256")
        if self.sequence_no < 0:
            raise ValueError("sequence_no cannot be negative")
        evidence_ids = _evidence_ids(self.evidence_ids)
        chunk_ids = _tuple(self.chunk_ids)
        chunk_hashes = _tuple(self.chunk_content_sha256s)
        source_refs = _tuple(self.source_refs)
        observation_ids = _tuple(self.observation_ids)
        if not evidence_ids or not chunk_ids:
            raise ValueError("context receipt requires selected evidence and chunks")
        if len({len(chunk_ids), len(chunk_hashes), len(source_refs), len(observation_ids)}) != 1:
            raise ValueError("context receipt must bind every selected chunk")
        if self.max_tokens is not None and self.max_tokens <= 0:
            raise ValueError("receipt max_tokens must be positive when set")
        _required(self.token_estimator, "token_estimator")
        object.__setattr__(self, "evidence_ids", evidence_ids)
        object.__setattr__(self, "chunk_ids", chunk_ids)
        object.__setattr__(self, "chunk_content_sha256s", chunk_hashes)
        object.__setattr__(self, "source_refs", source_refs)
        object.__setattr__(self, "observation_ids", observation_ids)
        expected = _sha256(
            {
                "context_id": self.context_id,
                "dossier_id": self.dossier_id,
                "task_id": self.task_id,
                "sequence_no": self.sequence_no,
                "evidence_ids": evidence_ids,
                "chunk_ids": chunk_ids,
                "chunk_content_sha256s": chunk_hashes,
                "source_refs": source_refs,
                "observation_ids": observation_ids,
                "rules_sha256": self.rules_sha256,
                "max_tokens": self.max_tokens,
                "token_estimator": self.token_estimator,
            }
        )
        if self.receipt_sha256 and self.receipt_sha256 != expected:
            raise ValueError("context receipt hash does not match selected context")
        object.__setattr__(self, "receipt_sha256", expected)

    @property
    def content_sha256(self) -> str:
        return self.receipt_sha256


@dataclass(frozen=True)
class ContextEnvelope(_Copyable):
    context_id: str
    dossier_id: str
    task_id: str
    sequence_no: int
    evidence_ids: tuple[str, ...]
    chunks: tuple[ContextChunk, ...]
    budget: ContextBudget
    allocation_rules: tuple[str, ...]
    receipt: ContextReceipt

    def __post_init__(self) -> None:
        _required(self.context_id, "context_id")
        if self.sequence_no < 0:
            raise ValueError("sequence_no cannot be negative")
        evidence_ids = _evidence_ids(self.evidence_ids)
        chunks = tuple(self.chunks)
        rules = _tuple(self.allocation_rules)
        if not evidence_ids or not chunks or not rules:
            raise ValueError("context envelope requires evidence, chunks, and allocation rules")
        if self.receipt.context_id != self.context_id or self.receipt.task_id != self.task_id:
            raise ValueError("context receipt must match envelope")
        if self.receipt.dossier_id != self.dossier_id or self.receipt.sequence_no != self.sequence_no:
            raise ValueError("context receipt must match envelope snapshot")
        if self.receipt.evidence_ids != evidence_ids:
            raise ValueError("context receipt evidence must match envelope")
        if self.receipt.chunk_ids != tuple(chunk.chunk_id for chunk in chunks):
            raise ValueError("context receipt chunks must match envelope")
        if self.receipt.chunk_content_sha256s != tuple(chunk.content_sha256 for chunk in chunks):
            raise ValueError("context receipt content hashes must match envelope")
        if self.receipt.source_refs != tuple(chunk.source_ref for chunk in chunks):
            raise ValueError("context receipt source refs must match envelope")
        if self.receipt.observation_ids != tuple(chunk.observation_id for chunk in chunks):
            raise ValueError("context receipt observations must match envelope")
        if self.receipt.max_tokens != self.budget.max_tokens:
            raise ValueError("context receipt token budget must match envelope")
        if self.receipt.token_estimator != TOKEN_ESTIMATOR:
            raise ValueError("context receipt token estimator is unsupported")
        if sum(chunk.char_count for chunk in chunks) > self.budget.max_chars:
            raise ValueError("context envelope exceeds character budget")
        if len(chunks) > self.budget.max_chunks:
            raise ValueError("context envelope exceeds chunk budget")
        if self.budget.max_tokens is not None and sum(chunk.estimated_tokens for chunk in chunks) > self.budget.max_tokens:
            raise ValueError("context envelope exceeds token budget")
        object.__setattr__(self, "evidence_ids", evidence_ids)
        object.__setattr__(self, "chunks", chunks)
        object.__setattr__(self, "allocation_rules", rules)


@dataclass(frozen=True)
class Observation(_Copyable):
    dossier_id: str
    observation_id: str
    evidence_ids: tuple[str, ...]
    chunk_id: str
    text: str
    source_ref: str
    observation_type: str = "evidence"

    def __post_init__(self) -> None:
        _required(self.dossier_id, "dossier_id")
        _required(self.observation_id, "observation_id")
        _required(self.chunk_id, "chunk_id")
        _required(self.source_ref, "source_ref")
        if not self.text.strip():
            raise ValueError("observation text is required")
        evidence_ids = _evidence_ids(self.evidence_ids)
        if not evidence_ids:
            raise ValueError("observation requires evidence_ids")
        object.__setattr__(self, "evidence_ids", evidence_ids)

    def as_context_chunk(self) -> ContextChunk:
        return ContextChunk(
            chunk_id=self.chunk_id,
            evidence_ids=self.evidence_ids,
            source_ref=self.source_ref,
            text=self.text,
            observation_id=self.observation_id,
        )


@dataclass(frozen=True)
class BlackboardSnapshot(_Copyable):
    dossier_id: str
    sequence_no: int
    observations: tuple[Observation, ...]

    def __post_init__(self) -> None:
        _required(self.dossier_id, "dossier_id")
        if self.sequence_no < 0:
            raise ValueError("sequence_no cannot be negative")
        observations = tuple(self.observations)
        if any(item.dossier_id != self.dossier_id for item in observations):
            raise ValueError("snapshot observations must belong to its dossier")
        object.__setattr__(self, "observations", observations)


@dataclass(frozen=True)
class ChildWorkflowRequest(_Copyable):
    request_id: str
    dossier_id: str
    requesting_task_id: str
    objective: str
    evidence_ids: tuple[str, ...]
    reason: str
    task_type: str = "research"
    objective_scope: str = "parent"
    parent_objective_sha256: str = ""
    bounded_question: str = ""
    operation: str = "read"

    def __post_init__(self) -> None:
        for value, name in (
            (self.request_id, "request_id"),
            (self.dossier_id, "dossier_id"),
            (self.requesting_task_id, "requesting_task_id"),
            (self.objective, "objective"),
            (self.reason, "reason"),
            (self.task_type, "task_type"),
            (self.objective_scope, "objective_scope"),
            (self.operation, "operation"),
        ):
            _required(value, name)
        evidence_ids = _evidence_ids(self.evidence_ids)
        if not evidence_ids:
            raise ValueError("child workflow request requires evidence_ids")
        object.__setattr__(self, "evidence_ids", evidence_ids)
        if self.objective_scope != "parent":
            raise ValueError("child objective_scope must be exactly parent")
        question = self.bounded_question or self.objective
        if not question.strip() or len(question) > 240 or "\n" in question or "\r" in question:
            raise ValueError("child bounded question must be one line and at most 240 characters")
        object.__setattr__(self, "bounded_question", question.strip())
        if self.parent_objective_sha256 and len(self.parent_objective_sha256) != 64:
            raise ValueError("child parent objective digest is invalid")


@dataclass(frozen=True)
class WorkerOutput(_Copyable):
    task_id: str
    dossier_id: str
    context_id: str
    context_receipt_sha256: str
    status: str
    results: tuple["WorkerResult", ...] = ()
    evidence_ids: tuple[str, ...] = ()
    claims: tuple[str, ...] = ()
    uncertainty: tuple[str, ...] = ()
    missing_context: tuple[str, ...] = ()
    child_workflow_request: ChildWorkflowRequest | None = None
    fallback_used: bool = False

    def __post_init__(self) -> None:
        for value, name in (
            (self.task_id, "task_id"),
            (self.dossier_id, "dossier_id"),
            (self.context_id, "context_id"),
            (self.context_receipt_sha256, "context_receipt_sha256"),
            (self.status, "status"),
        ):
            _required(value, name)
        allowed_statuses = {
            "completed",
            "completed_validated",
            "completed_with_gaps",
            "needs_more_context",
            "child_workflow_requested",
            "blocked_missing_evidence",
            "blocked_model_unavailable",
            "blocked_tool_unavailable",
            "failed_quality_gate",
            "deferred_budget",
            "blocked_unknown_external_outcome",
        }
        if self.status not in allowed_statuses:
            raise ValueError("worker output status is not allowed")
        results = tuple(self.results)
        if any(not isinstance(result, WorkerResult) for result in results):
            raise ValueError("worker output results must be typed WorkerResult values")
        if self.status in {"completed", "completed_validated", "completed_with_gaps"} and not results:
            raise ValueError("completed worker output requires typed results")
        evidence_ids = _evidence_ids(self.evidence_ids)
        if self.status in {"completed", "completed_validated", "completed_with_gaps"} and not evidence_ids:
            result_evidence = {item for result in results for item in result.evidence_ids}
            if result_evidence == {UNBOUND_EVIDENCE_ID}:
                evidence_ids = (UNBOUND_EVIDENCE_ID,)
            else:
                raise ValueError("completed worker output requires nonempty output evidence")
        if self.status == "needs_more_context" and not self.missing_context:
            raise ValueError("needs_more_context requires missing_context")
        if self.fallback_used and self.status in {"completed", "completed_validated", "completed_with_gaps"}:
            raise ValueError("fallback cannot be recorded as completed research")
        if self.child_workflow_request and (
            self.child_workflow_request.dossier_id != self.dossier_id
            or self.child_workflow_request.requesting_task_id != self.task_id
        ):
            raise ValueError("child workflow request must be bound to its worker task")
        if self.child_workflow_request and self.status != "child_workflow_requested":
            raise ValueError("child workflow request requires child_workflow_requested status")
        if self.status == "child_workflow_requested" and self.child_workflow_request is None:
            raise ValueError("child_workflow_requested requires a child workflow request")
        object.__setattr__(self, "results", results)
        object.__setattr__(self, "evidence_ids", evidence_ids)
        object.__setattr__(self, "claims", _tuple(self.claims))
        object.__setattr__(self, "uncertainty", _tuple(self.uncertainty))
        object.__setattr__(self, "missing_context", _tuple(self.missing_context))


@dataclass(frozen=True)
class WorkerResult(_Copyable):
    result_id: str
    result_type: str
    payload: Mapping[str, object]
    evidence_ids: tuple[str, ...] = (UNBOUND_EVIDENCE_ID,)

    def __post_init__(self) -> None:
        _required(self.result_id, "result_id")
        _required(self.result_type, "result_type")
        evidence_ids = _evidence_ids(self.evidence_ids)
        if not evidence_ids:
            raise ValueError("worker result requires nonempty evidence_ids")
        if not isinstance(self.payload, Mapping):
            raise ValueError("worker result payload must be an object")
        object.__setattr__(self, "evidence_ids", evidence_ids)
        object.__setattr__(self, "payload", _freeze_json(self.payload))

    def to_json_dict(self) -> dict[str, object]:
        payload = {
            "result_id": self.result_id,
            "result_type": self.result_type,
            "payload": _plain_json(self.payload),
        }
        if self.evidence_ids != (UNBOUND_EVIDENCE_ID,):
            payload["evidence_ids"] = list(self.evidence_ids)
        return payload


TERMINAL_RESEARCH_STATUSES = (
    "completed_validated",
    "completed_with_gaps",
    "blocked_missing_evidence",
    "blocked_model_unavailable",
    "blocked_tool_unavailable",
    "failed_quality_gate",
    "deferred_budget",
    "blocked_unknown_external_outcome",
)


@dataclass(frozen=True)
class OrchestrationPolicy(_Copyable):
    max_wall_seconds: float
    max_model_cost_usd: float
    max_children_per_task: int
    max_retries: int = 1

    def __post_init__(self) -> None:
        if self.max_wall_seconds <= 0:
            raise ValueError("max_wall_seconds must be positive")
        if self.max_model_cost_usd < 0:
            raise ValueError("max_model_cost_usd cannot be negative")
        if self.max_children_per_task < 0:
            raise ValueError("max_children_per_task cannot be negative")
        if self.max_retries < 0:
            raise ValueError("max_retries cannot be negative")


@dataclass(frozen=True)
class ExecutionPermit(_Copyable):
    permit_id: str
    dossier_id: str
    task_id: str
    task_type: str
    context_id: str
    context_receipt_sha256: str
    evidence_ids: tuple[str, ...]
    allowed_tools: tuple[str, ...]
    max_cost_usd: float
    deadline_monotonic: float
    child_result_bindings: tuple["ChildResultBinding", ...] = ()

    def __post_init__(self) -> None:
        for value, name in (
            (self.permit_id, "permit_id"),
            (self.dossier_id, "dossier_id"),
            (self.task_id, "task_id"),
            (self.task_type, "task_type"),
            (self.context_id, "context_id"),
            (self.context_receipt_sha256, "context_receipt_sha256"),
        ):
            _required(value, name)
        evidence_ids = _evidence_ids(self.evidence_ids)
        if not evidence_ids:
            raise ValueError("execution permit requires evidence_ids")
        if self.max_cost_usd <= 0:
            raise ValueError("execution permit max_cost_usd must be positive")
        if self.deadline_monotonic <= 0:
            raise ValueError("execution permit deadline must be positive")
        object.__setattr__(self, "evidence_ids", evidence_ids)
        object.__setattr__(self, "allowed_tools", _tuple(self.allowed_tools))
        bindings = tuple(self.child_result_bindings)
        if any(not isinstance(binding, ChildResultBinding) for binding in bindings):
            raise ValueError("execution permit requires typed child result bindings")
        object.__setattr__(self, "child_result_bindings", bindings)


@dataclass(frozen=True)
class ChildResultBinding(_Copyable):
    child_task_id: str
    result_id: str
    result_sha256: str
    result_type: str
    evidence_ids: tuple[str, ...]
    payload: Mapping[str, object]

    def __post_init__(self) -> None:
        for value, name in (
            (self.child_task_id, "child_task_id"),
            (self.result_id, "result_id"),
            (self.result_sha256, "result_sha256"),
            (self.result_type, "result_type"),
        ):
            _required(value, name)
        evidence_ids = _evidence_ids(self.evidence_ids)
        if not evidence_ids:
            raise ValueError("child result binding requires evidence_ids")
        if not isinstance(self.payload, Mapping):
            raise ValueError("child result binding payload must be an object")
        frozen_payload = _freeze_json(self.payload)
        expected = _sha256(
            {
                "result_id": self.result_id,
                "result_type": self.result_type,
                "evidence_ids": evidence_ids,
                "payload": _plain_json(frozen_payload),
            }
        )
        if self.result_sha256 != expected:
            raise ValueError("child result snapshot digest does not match payload")
        object.__setattr__(self, "evidence_ids", evidence_ids)
        object.__setattr__(self, "payload", frozen_payload)

    @classmethod
    def from_result(cls, child_task_id: str, result: "WorkerResult") -> "ChildResultBinding":
        snapshot = {
            "result_id": result.result_id,
            "result_type": result.result_type,
            "evidence_ids": result.evidence_ids,
            "payload": result.to_json_dict()["payload"],
        }
        return cls(
            child_task_id=child_task_id,
            result_id=result.result_id,
            result_sha256=_sha256(snapshot),
            result_type=result.result_type,
            evidence_ids=result.evidence_ids,
            payload=result.payload,
        )


@dataclass(frozen=True)
class ToolCallRequest(_Copyable):
    request_id: str
    tool_name: str
    evidence_ids: tuple[str, ...]
    arguments: Mapping[str, object]

    def __post_init__(self) -> None:
        _required(self.request_id, "request_id")
        _required(self.tool_name, "tool_name")
        evidence_ids = _evidence_ids(self.evidence_ids)
        if not evidence_ids:
            raise ValueError("tool call request requires evidence_ids")
        if not isinstance(self.arguments, Mapping):
            raise ValueError("tool call arguments must be an object")
        object.__setattr__(self, "evidence_ids", evidence_ids)
        object.__setattr__(self, "arguments", _freeze_json(self.arguments))


@dataclass(frozen=True)
class ToolCallResult(_Copyable):
    request_id: str
    tool_name: str
    status: str
    evidence_ids: tuple[str, ...]
    payload: Mapping[str, object]

    def __post_init__(self) -> None:
        _required(self.request_id, "request_id")
        _required(self.tool_name, "tool_name")
        if self.status not in {"completed", "blocked", "failed"}:
            raise ValueError("tool call result status is invalid")
        evidence_ids = _evidence_ids(self.evidence_ids)
        if not evidence_ids:
            raise ValueError("tool call result requires evidence_ids")
        if not isinstance(self.payload, Mapping):
            raise ValueError("tool call result payload must be an object")
        object.__setattr__(self, "evidence_ids", evidence_ids)
        object.__setattr__(self, "payload", _freeze_json(self.payload))


@dataclass(frozen=True)
class WorkerPlan(_Copyable):
    prompt: str
    output_schema: Mapping[str, object]
    capability_requirements: CapabilityRequirements
    routing_policy: RoutingPolicy
    tool_requests: tuple[ToolCallRequest, ...] = ()

    def __post_init__(self) -> None:
        _required(self.prompt, "prompt")
        if not isinstance(self.output_schema, Mapping) or not self.output_schema:
            raise ValueError("worker plan requires an output schema")
        requests = tuple(self.tool_requests)
        if any(not isinstance(request, ToolCallRequest) for request in requests):
            raise ValueError("worker plan requires typed tool call requests")
        if len({request.request_id for request in requests}) != len(requests):
            raise ValueError("worker plan tool request IDs must be unique")
        object.__setattr__(self, "output_schema", _freeze_json(self.output_schema))
        object.__setattr__(self, "tool_requests", requests)


@dataclass(frozen=True)
class ModelCallReceipt(_Copyable):
    call_id: str
    permit_id: str
    context_receipt_sha256: str
    cost_usd: float
    status: str
    cost_kind: str = "actual"
    estimated_cost_usd: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    provider_request_id: str | None = None
    accounting_uncertain: bool = False
    provider_reported_cost_usd: float | None = None
    usage_derived_estimate_usd: float | None = None
    fixed_configured_cost_usd: float | None = None
    reserved_cost_usd: float | None = None

    def __post_init__(self) -> None:
        for value, name in (
            (self.call_id, "call_id"),
            (self.permit_id, "permit_id"),
            (self.context_receipt_sha256, "context_receipt_sha256"),
            (self.status, "status"),
        ):
            _required(value, name)
        if self.cost_usd < 0:
            raise ValueError("model call receipt cost cannot be negative")
        if self.status not in {"completed", "blocked", "failed"}:
            raise ValueError("model call receipt status is invalid")
        if self.cost_kind not in {
            "actual",
            "fixed_configured",
            "usage_derived_estimated",
            "reserved",
            "unknown",
        }:
            raise ValueError("model call receipt cost_kind is invalid")
        if self.estimated_cost_usd is not None and self.estimated_cost_usd < 0:
            raise ValueError("model call receipt estimate cannot be negative")
        if self.input_tokens is not None and self.input_tokens < 0:
            raise ValueError("model call receipt input tokens cannot be negative")
        if self.output_tokens is not None and self.output_tokens < 0:
            raise ValueError("model call receipt output tokens cannot be negative")
        provenance = {
            "actual": self.provider_reported_cost_usd,
            "fixed_configured": self.fixed_configured_cost_usd,
            "usage_derived_estimated": self.usage_derived_estimate_usd,
            "reserved": self.reserved_cost_usd,
        }
        for value in provenance.values():
            if value is not None and value < 0:
                raise ValueError("model call receipt provenance cost cannot be negative")
        expected = provenance.get(self.cost_kind)
        if self.cost_kind != "unknown" and expected is None:
            raise ValueError("model call receipt cost provenance is required")
        if self.cost_kind in {"actual", "fixed_configured"} and expected != self.cost_usd:
            raise ValueError("exact model cost must match its provenance")
        if self.cost_kind == "usage_derived_estimated" and self.reserved_cost_usd != self.cost_usd:
            raise ValueError("usage-derived model cost must charge its reservation")
        if self.cost_kind == "reserved" and expected != self.cost_usd:
            raise ValueError("reserved model cost must match its provenance")
        if (
            self.cost_kind in {"usage_derived_estimated", "reserved", "unknown"}
            and not self.accounting_uncertain
        ):
            raise ValueError("non-exact model cost must be accounting uncertain")


@dataclass(frozen=True)
class ToolUseReceipt(_Copyable):
    receipt_id: str
    permit_id: str
    context_receipt_sha256: str
    tool_name: str
    evidence_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        for value, name in (
            (self.receipt_id, "receipt_id"),
            (self.permit_id, "permit_id"),
            (self.context_receipt_sha256, "context_receipt_sha256"),
            (self.tool_name, "tool_name"),
        ):
            _required(value, name)
        evidence_ids = _evidence_ids(self.evidence_ids)
        if not evidence_ids:
            raise ValueError("tool use receipt requires evidence_ids")
        object.__setattr__(self, "evidence_ids", evidence_ids)


@dataclass(frozen=True)
class WorkerExecution(_Copyable):
    permit_id: str
    context_receipt_sha256: str
    output: WorkerOutput
    model_receipt: ModelCallReceipt | None
    tool_receipts: tuple[ToolUseReceipt, ...] = ()
    failure_kind: str | None = None

    def __post_init__(self) -> None:
        _required(self.permit_id, "permit_id")
        _required(self.context_receipt_sha256, "context_receipt_sha256")
        receipts = tuple(self.tool_receipts)
        if any(not isinstance(receipt, ToolUseReceipt) for receipt in receipts):
            raise ValueError("worker execution requires typed tool receipts")
        object.__setattr__(self, "tool_receipts", receipts)
        if self.failure_kind is not None:
            _required(self.failure_kind, "failure_kind")


@dataclass(frozen=True)
class GatewayReplayRecord(_Copyable):
    permit_id: str
    call_id: str | None
    request_hmac_sha256: str
    retained_response_sha256: str | None
    external_call_tail_hmac_sha256: str
    execution_sha256: str
    execution: WorkerExecution
    started_at_utc: datetime | None
    completed_at_utc: datetime | None

    def __post_init__(self) -> None:
        _required(self.permit_id, "permit_id")
        for value, name in (
            (self.request_hmac_sha256, "request_hmac_sha256"),
            (
                self.external_call_tail_hmac_sha256,
                "external_call_tail_hmac_sha256",
            ),
            (self.execution_sha256, "execution_sha256"),
        ):
            if len(value) != 64 or set(value) - set("0123456789abcdef"):
                raise ValueError(f"{name} must be a sha256 value")
        if self.retained_response_sha256 is not None and (
            len(self.retained_response_sha256) != 64
            or set(self.retained_response_sha256) - set("0123456789abcdef")
        ):
            raise ValueError("retained_response_sha256 must be a sha256 value")
        if not isinstance(self.execution, WorkerExecution):
            raise TypeError("gateway replay record requires WorkerExecution")
        for value in (self.started_at_utc, self.completed_at_utc):
            if value is not None and value.tzinfo is None:
                raise ValueError("gateway replay timestamps must be aware")


@dataclass(frozen=True)
class EvaluationDecision(_Copyable):
    status: str
    blockers: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _required(self.status, "status")
        object.__setattr__(self, "blockers", _tuple(self.blockers))


@dataclass(frozen=True)
class OrchestrationResult(_Copyable):
    status: str
    task_graph: TaskGraph
    worker_outputs: tuple[WorkerOutput, ...]
    context_envelopes: tuple[ContextEnvelope, ...]
    evaluation_decisions: tuple[EvaluationDecision, ...]
    cumulative_model_cost_usd: float
    blackboard_sequence: int


@dataclass(frozen=True)
class ResearchOrchestrationConfig(_Copyable):
    contract: ResearchContract
    policy: OrchestrationPolicy
    context_budget: ContextBudget
