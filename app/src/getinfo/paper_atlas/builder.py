from __future__ import annotations

import hashlib
import hmac
import json
import os
import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import fields, is_dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlparse

from filelock import FileLock
from pydantic import ValidationError

from getinfo.harness.blackboard import ResearchBlackboard
from getinfo.harness.capabilities import (
    CapabilityRequirements,
    ModelRequest,
    RoutingPolicy,
)
from getinfo.harness.contracts import (
    ChildResultBinding,
    ContextBudget,
    ContextEnvelope,
    ExecutionPermit,
    Observation,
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
from getinfo.paper_atlas.contracts import (
    FrontierInterrupt,
    MANDATORY_OPERATIONS,
    PaperAtlasBuildInputs,
    PaperAtlasBuildReceipt,
    PaperAtlasBuildStatus,
    PaperAtlasChildWorkflowRequest,
    PaperAtlasContextReceipt,
    PaperAtlasInvestigationReceipt,
    PaperAtlasModelCallReceipt,
    PaperAtlasOperationName,
    PaperAtlasOperationOutput,
    PaperAtlasOperationReceipt,
    PaperAtlasPolicy,
    PinnedModelRoute,
    artifact_sha256,
    digest,
)
from getinfo.paper_atlas.models import PaperAtlasArtifact, PaperEdge, PaperNode
from getinfo.utils import load_data


_PREFIX_OPERATIONS: tuple[PaperAtlasOperationName, ...] = (
    "paper_walkthrough",
    "nearest_neighbor_search",
    "ancestry_analysis",
    "competing_route_analysis",
    "missing_evidence_search",
    "novelty_analysis",
    "skeptical_critique",
)
_SUFFIX_OPERATIONS: tuple[PaperAtlasOperationName, ...] = (
    "opportunity_analysis",
    "experiment_compilation",
    "synthesis",
)
_CRITICAL_ROLES = {
    "abstract_problem",
    "method_architecture",
    "evaluation_results",
    "limitations",
}
_DEFAULT_CONTRACTS_PATH = (
    Path(__file__).resolve().parents[3] / "config" / "paper-atlas-contracts.yaml"
)


class PaperAtlasBuildInputPort(Protocol):
    def load(
        self, dossier_id: str, focal_paper_id: str
    ) -> PaperAtlasBuildInputs: ...


class PaperAtlasRepositoryPort(Protocol):
    def save(self, artifact: PaperAtlasArtifact) -> object: ...


class PaperAtlasInvestigationResult(Protocol):
    observations: tuple[Observation, ...]
    receipt: PaperAtlasInvestigationReceipt


class PaperAtlasInvestigationPort(Protocol):
    def execute(
        self,
        *,
        request: PaperAtlasChildWorkflowRequest,
        dossier_id: str,
        operation_key: str,
    ) -> PaperAtlasInvestigationResult: ...


def _canonical_json(value: object) -> str:
    return json.dumps(
        _plain(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _plain(value: object) -> object:
    if hasattr(value, "model_dump"):
        return _plain(value.model_dump(mode="json"))  # type: ignore[union-attr]
    if is_dataclass(value):
        return {
            item.name: _plain(getattr(value, item.name))
            for item in fields(value)
        }
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted((_plain(item) for item in value), key=_canonical_json)
    return value


def _hmac_digest(key: bytes, value: object) -> str:
    return hmac.new(
        key,
        _canonical_json(value).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _atomic_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w",
        encoding="utf-8",
        dir=path.parent,
        prefix=f"{path.name}.",
        suffix=".tmp",
        delete=False,
    ) as handle:
        handle.write(_canonical_json(value))
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
        temporary = Path(handle.name)
    os.replace(temporary, path)


def _source_identity(source_ref: str) -> str:
    parsed = urlparse(source_ref)
    if parsed.scheme and parsed.netloc:
        hostname = (parsed.hostname or parsed.netloc).casefold()
        return hostname.removeprefix("www.")
    return source_ref.strip().casefold()


def _operation_key(
    operation: PaperAtlasOperationName,
    round_no: int,
) -> str:
    return (
        f"{operation}:round:{round_no}"
        if operation == "targeted_research"
        else operation
    )


def _operation_output_schema(
    operation: PaperAtlasOperationName,
    required_payload_fields: tuple[str, ...],
) -> dict[str, object]:
    evidence_ids = {
        "type": "array",
        "minItems": 1,
        "uniqueItems": True,
        "items": {"type": "string", "minLength": 1},
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "operation_id": {"const": operation},
            "status": {
                "type": "string",
                "enum": [
                    "completed",
                    "completed_with_gaps",
                    "needs_more_context",
                    "blocked_missing_evidence",
                ],
            },
            "claims": {"type": "array", "items": {"type": "object"}},
            "evidence_ids": evidence_ids,
            "uncertainty": {"type": "array", "items": {"type": "string"}},
            "missing_evidence": {
                "type": "array",
                "items": {"type": "string"},
            },
            "contradictions": {"type": "array", "items": {"type": "object"}},
            "graph_updates": {"type": "array", "items": {"type": "object"}},
            "child_workflow_requests": {
                "type": "array",
                "items": {"type": "object"},
            },
            "operation_payload": {
                "type": "object",
                "properties": {
                    name: {}
                    for name in required_payload_fields
                },
                "required": list(required_payload_fields),
            },
        },
        "required": [
            "operation_id",
            "status",
            "claims",
            "evidence_ids",
            "uncertainty",
            "missing_evidence",
            "contradictions",
            "graph_updates",
            "child_workflow_requests",
            "operation_payload",
        ],
    }


class PaperAtlasBuilder:
    """Build a Paper Atlas through one pinned model and an auditable operation graph."""

    def __init__(
        self,
        *,
        state_dir: str | Path,
        gateway_state_dir: str | Path,
        blackboard: ResearchBlackboard,
        model_registry: ModelRegistry,
        tool_broker: ToolBroker,
        input_port: PaperAtlasBuildInputPort,
        repository: PaperAtlasRepositoryPort,
        integrity_key: bytes,
        investigation_port: PaperAtlasInvestigationPort | None = None,
        contracts_path: str | Path = _DEFAULT_CONTRACTS_PATH,
        clock: Callable[[], float] | None = None,
        gateway_crash_hook: Callable[[str, str], None] | None = None,
    ) -> None:
        if not isinstance(integrity_key, bytes) or len(integrity_key) < 32:
            raise ValueError("paper atlas integrity key must be at least 32 bytes")
        self.state_dir = Path(state_dir)
        self.gateway_state_dir = Path(gateway_state_dir)
        self.blackboard = blackboard
        self.model_registry = model_registry
        self.tool_broker = tool_broker
        self.input_port = input_port
        self.repository = repository
        self.integrity_key = integrity_key
        self.investigation_port = investigation_port
        self.clock = clock or time.monotonic
        self.gateway_crash_hook = gateway_crash_hook
        self.operation_contracts = self._load_contracts(contracts_path)
        self.state_dir.mkdir(parents=True, exist_ok=True)

    def build(
        self,
        dossier_id: str,
        focal_paper_id: str,
        policy: PaperAtlasPolicy,
        *,
        frontier_interrupt: FrontierInterrupt | None = None,
    ) -> PaperAtlasBuildReceipt:
        if not dossier_id.strip() or not focal_paper_id.strip():
            raise ValueError("dossier and focal paper IDs are required")
        if not isinstance(policy, PaperAtlasPolicy):
            raise TypeError("paper atlas build requires a typed policy")
        inputs = self.input_port.load(dossier_id, focal_paper_id)
        if (
            inputs.seed_atlas.dossier_id != dossier_id
            or inputs.seed_atlas.focal_paper_id != focal_paper_id
        ):
            raise ValueError("build inputs do not match requested dossier and focal paper")
        initial_snapshot = self.blackboard.snapshot(dossier_id)
        snapshot_sha256 = digest(
            {
                "sequence_no": initial_snapshot.sequence_no,
                "observations": initial_snapshot.observations,
            }
        )
        existing_state = self._find_resumable_state(
            dossier_id=dossier_id,
            focal_paper_id=focal_paper_id,
            input_sha256=inputs.input_sha256,
            policy_sha256=policy.policy_sha256,
            current_sequence=initial_snapshot.sequence_no,
        )
        if existing_state is not None:
            build_id = str(existing_state["build_id"])
            initial_sequence = int(existing_state["initial_sequence"])
            initial_snapshot_sha256 = str(existing_state["snapshot_sha256"])
        else:
            build_id = "paper-atlas-build-" + digest(
                {
                    "dossier_id": dossier_id,
                    "focal_paper_id": focal_paper_id,
                    "input_sha256": inputs.input_sha256,
                    "policy_sha256": policy.policy_sha256,
                    "snapshot_sha256": snapshot_sha256,
                }
            )[:24]
            initial_sequence = initial_snapshot.sequence_no
            initial_snapshot_sha256 = snapshot_sha256
        build_dir = self.state_dir / "builds" / build_id
        build_dir.mkdir(parents=True, exist_ok=True)
        with FileLock(str(build_dir / "build.lock")):
            receipt_path = build_dir / "receipt.json"
            if receipt_path.exists():
                return PaperAtlasBuildReceipt.model_validate_json(
                    receipt_path.read_text(encoding="utf-8")
                )
            state = self._load_or_create_state(
                build_dir=build_dir,
                build_id=build_id,
                inputs=inputs,
                policy=policy,
                initial_sequence=initial_sequence,
                snapshot_sha256=initial_snapshot_sha256,
            )
            if state["status"] == "interrupted":
                state["status"] = "running"
                self._write_state(build_dir, state)

            preflight = self._preflight_blockers(
                inputs=inputs,
                dossier_id=dossier_id,
                focal_paper_id=focal_paper_id,
                sequence_no=int(state["current_sequence"]),
            )
            if preflight:
                status: PaperAtlasBuildStatus = (
                    "blocked_unresolved_identity"
                    if any(item.startswith("unresolved_identity") for item in preflight)
                    else "blocked_missing_evidence"
                )
                return self._finish_blocked(
                    build_dir, state, inputs, policy, status, preflight
                )

            pinned = self._pinned_driver(state, policy)
            if pinned is None:
                return self._finish_blocked(
                    build_dir,
                    state,
                    inputs,
                    policy,
                    "blocked_model_unavailable",
                    ("no_compatible_pinned_model",),
                )
            driver, route = pinned
            state["pinned_model_route"] = route.model_dump(mode="json")
            self._write_state(build_dir, state)
            gateway = GovernedExecutionGateway(
                state_dir=self.gateway_state_dir / build_id,
                model_registry=ModelRegistry(
                    (driver,),
                    config_revision=self.model_registry.config_revision,
                ),
                tool_broker=self.tool_broker,
                integrity_key=self.integrity_key,
                clock=self.clock,
                crash_hook=self.gateway_crash_hook,
            )

            while True:
                next_operation = self._next_operation(state, policy)
                if next_operation is None:
                    break
                operation, round_no = next_operation
                outcome = self._execute_operation(
                    build_dir=build_dir,
                    state=state,
                    inputs=inputs,
                    policy=policy,
                    gateway=gateway,
                    route=route,
                    operation=operation,
                    round_no=round_no,
                )
                if isinstance(outcome, tuple):
                    status, blockers = outcome
                    return self._finish_blocked(
                        build_dir,
                        state,
                        inputs,
                        policy,
                        status,
                        blockers,
                    )
                operation_receipt = outcome
                self._record_operation(
                    build_dir,
                    state,
                    operation_receipt,
                    policy,
                )
                if (
                    frontier_interrupt is not None
                    and operation == frontier_interrupt.after_operation
                ):
                    state["status"] = "interrupted"
                    state["interrupt_reason"] = frontier_interrupt.reason
                    self._append_event(
                        build_dir,
                        state,
                        "frontier_interrupted",
                        {
                            "operation_key": operation_receipt.operation_key,
                            "reason": frontier_interrupt.reason,
                        },
                    )
                    self._write_state(build_dir, state)
                    return self._make_receipt(
                        state=state,
                        inputs=inputs,
                        policy=policy,
                        status="interrupted",
                        blockers=(frontier_interrupt.reason,),
                    )

            final_blockers = self._final_gate_blockers(
                state=state,
                inputs=inputs,
                policy=policy,
            )
            if final_blockers:
                if "source_independence_below_minimum" in final_blockers:
                    status = "blocked_source_independence"
                elif "critical_contradiction" in final_blockers:
                    status = "blocked_critical_contradiction"
                elif "research_did_not_converge" in final_blockers:
                    status = "blocked_non_converged"
                else:
                    status = "failed_quality_gate"
                return self._finish_blocked(
                    build_dir,
                    state,
                    inputs,
                    policy,
                    status,
                    final_blockers,
                )
            try:
                artifact = self._compile_artifact(inputs, state)
            except (ValidationError, ValueError, TypeError) as exc:
                blocker = (
                    "rejected_dependency_promotion"
                    if "rejected dependency" in str(exc)
                    else "artifact_compilation_failed"
                )
                return self._finish_blocked(
                    build_dir,
                    state,
                    inputs,
                    policy,
                    "failed_quality_gate",
                    (blocker,),
                )
            version = self.repository.save(artifact)
            stored_id = str(getattr(version, "id", "") or artifact.id)
            stored_hash = str(
                getattr(version, "content_sha256", "")
                or artifact_sha256(artifact)
            )
            state["artifact_id"] = stored_id
            state["artifact_sha256"] = stored_hash
            state["status"] = "completed_validated"
            self._append_event(
                build_dir,
                state,
                "artifact_persisted",
                {"artifact_id": stored_id, "artifact_sha256": stored_hash},
            )
            self._write_state(build_dir, state)
            receipt = self._make_receipt(
                state=state,
                inputs=inputs,
                policy=policy,
                status="completed_validated",
                blockers=(),
            )
            _atomic_json(receipt_path, receipt.model_dump(mode="json"))
            return receipt

    def _find_resumable_state(
        self,
        *,
        dossier_id: str,
        focal_paper_id: str,
        input_sha256: str,
        policy_sha256: str,
        current_sequence: int,
    ) -> dict[str, Any] | None:
        builds_dir = self.state_dir / "builds"
        if not builds_dir.exists():
            return None
        matches: list[dict[str, Any]] = []
        for checkpoint_path in sorted(builds_dir.glob("*/checkpoint.json")):
            with FileLock(str(checkpoint_path.parent / "build.lock")):
                state = self._read_state(checkpoint_path)
                events = self._read_events(checkpoint_path.parent)
                expected_tail = (
                    events[-1]["event_hmac_sha256"] if events else ""
                )
                if state.get("journal_tail_hmac") != expected_tail:
                    raise ValueError(
                        "paper atlas checkpoint journal anchor mismatch"
                    )
            if (
                state.get("dossier_id") == dossier_id
                and state.get("focal_paper_id") == focal_paper_id
                and state.get("input_sha256") == input_sha256
                and state.get("policy_sha256") == policy_sha256
                and state.get("current_sequence") == current_sequence
            ):
                matches.append(state)
        if len(matches) > 1:
            terminal = [
                state
                for state in matches
                if state.get("status") == "completed_validated"
            ]
            if len(terminal) == 1:
                return terminal[0]
            raise ValueError("multiple resumable Paper Atlas builds share one frontier")
        return matches[0] if matches else None

    @staticmethod
    def _load_contracts(
        path: str | Path,
    ) -> dict[PaperAtlasOperationName, dict[str, object]]:
        data = load_data(path)
        raw = data.get("operations")
        if not isinstance(raw, Mapping):
            raise ValueError("paper atlas contracts require operations")
        contracts: dict[PaperAtlasOperationName, dict[str, object]] = {}
        for operation in MANDATORY_OPERATIONS:
            item = raw.get(operation)
            if not isinstance(item, Mapping):
                raise ValueError(f"missing paper atlas operation contract: {operation}")
            instruction = str(item.get("instruction") or "").strip()
            if not instruction:
                raise ValueError(f"empty paper atlas operation contract: {operation}")
            raw_fields = item.get("required_payload_fields")
            if (
                isinstance(raw_fields, (str, bytes))
                or not isinstance(raw_fields, (tuple, list))
            ):
                raise ValueError(
                    f"operation payload contract is missing: {operation}"
                )
            required_fields = tuple(
                str(name).strip()
                for name in raw_fields
                if str(name).strip()
            )
            if not required_fields or len(set(required_fields)) != len(
                required_fields
            ):
                raise ValueError(
                    f"operation payload contract is invalid: {operation}"
                )
            contracts[operation] = {
                "instruction": instruction,
                "required_payload_fields": required_fields,
            }
        return contracts

    def _load_or_create_state(
        self,
        *,
        build_dir: Path,
        build_id: str,
        inputs: PaperAtlasBuildInputs,
        policy: PaperAtlasPolicy,
        initial_sequence: int,
        snapshot_sha256: str,
    ) -> dict[str, Any]:
        path = build_dir / "checkpoint.json"
        if path.exists():
            state = self._read_state(path)
            expected = {
                "build_id": build_id,
                "input_sha256": inputs.input_sha256,
                "policy_sha256": policy.policy_sha256,
                "initial_sequence": initial_sequence,
                "snapshot_sha256": snapshot_sha256,
            }
            if any(state.get(key) != value for key, value in expected.items()):
                raise ValueError("paper atlas checkpoint anchors mismatch")
            events = self._read_events(build_dir)
            expected_tail = events[-1]["event_hmac_sha256"] if events else ""
            if state.get("journal_tail_hmac") != expected_tail:
                raise ValueError("paper atlas checkpoint journal anchor mismatch")
            return state
        now = self.clock()
        checkpoint_identity = digest(
            {
                "build_id": build_id,
                "input_sha256": inputs.input_sha256,
                "policy_sha256": policy.policy_sha256,
                "initial_sequence": initial_sequence,
                "snapshot_sha256": snapshot_sha256,
            }
        )
        state: dict[str, Any] = {
            "schema_version": 1,
            "build_id": build_id,
            "dossier_id": inputs.seed_atlas.dossier_id,
            "focal_paper_id": inputs.seed_atlas.focal_paper_id,
            "input_sha256": inputs.input_sha256,
            "policy_sha256": policy.policy_sha256,
            "initial_sequence": initial_sequence,
            "current_sequence": initial_sequence,
            "snapshot_sha256": snapshot_sha256,
            "checkpoint_identity": checkpoint_identity,
            "deadline_monotonic": now + policy.max_wall_seconds,
            "status": "running",
            "phase": "prefix",
            "prefix_index": 0,
            "suffix_index": 0,
            "targeted_round": 0,
            "zero_gain_rounds": 0,
            "operation_receipts": [],
            "completed_operation_keys": [],
            "critical_gaps": [],
            "seen_claim_ids": [],
            "seen_graph_update_ids": [],
            "seen_contradiction_ids": [],
            "child_workflow_count": 0,
            "cumulative_model_cost_usd": 0.0,
            "pinned_model_route": None,
            "active_operation": None,
            "artifact_id": None,
            "artifact_sha256": None,
            "journal_tail_hmac": "",
        }
        self._append_event(
            build_dir,
            state,
            "build_created",
            {
                "input_sha256": inputs.input_sha256,
                "policy_sha256": policy.policy_sha256,
                "snapshot_sha256": snapshot_sha256,
            },
        )
        self._write_state(build_dir, state)
        return state

    def _read_state(self, path: Path) -> dict[str, Any]:
        payload = json.loads(path.read_text(encoding="utf-8"))
        state = payload.get("state")
        signature = str(payload.get("state_hmac_sha256") or "")
        if not isinstance(state, dict) or not hmac.compare_digest(
            signature, _hmac_digest(self.integrity_key, state)
        ):
            raise ValueError("paper atlas checkpoint HMAC mismatch")
        return state

    def _write_state(self, build_dir: Path, state: Mapping[str, Any]) -> None:
        payload = {
            "state": state,
            "state_hmac_sha256": _hmac_digest(self.integrity_key, state),
        }
        _atomic_json(build_dir / "checkpoint.json", payload)

    def _append_event(
        self,
        build_dir: Path,
        state: dict[str, Any],
        event_type: str,
        payload: Mapping[str, Any],
    ) -> None:
        events = self._read_events(build_dir)
        event = {
            "sequence_no": len(events) + 1,
            "previous_event_hmac_sha256": (
                events[-1]["event_hmac_sha256"] if events else ""
            ),
            "event_type": event_type,
            "payload": dict(payload),
        }
        event["event_hmac_sha256"] = _hmac_digest(self.integrity_key, event)
        with (build_dir / "journal.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(_canonical_json(event))
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        state["journal_tail_hmac"] = event["event_hmac_sha256"]

    def _read_events(self, build_dir: Path) -> list[dict[str, Any]]:
        path = build_dir / "journal.jsonl"
        if not path.exists():
            return []
        events: list[dict[str, Any]] = []
        for number, line in enumerate(
            (line for line in path.read_text(encoding="utf-8").split("\n") if line),
            start=1,
        ):
            event = json.loads(line)
            supplied = str(event.pop("event_hmac_sha256", ""))
            previous = events[-1]["event_hmac_sha256"] if events else ""
            if (
                event.get("sequence_no") != number
                or event.get("previous_event_hmac_sha256") != previous
                or not hmac.compare_digest(
                    supplied, _hmac_digest(self.integrity_key, event)
                )
            ):
                raise ValueError("paper atlas journal HMAC mismatch")
            event["event_hmac_sha256"] = supplied
            events.append(event)
        return events

    def _preflight_blockers(
        self,
        *,
        inputs: PaperAtlasBuildInputs,
        dossier_id: str,
        focal_paper_id: str,
        sequence_no: int,
    ) -> tuple[str, ...]:
        blockers: list[str] = []
        identity = inputs.dependency("identity_resolution")
        if focal_paper_id in identity.unresolved_ids:
            blockers.append(f"unresolved_identity:{focal_paper_id}")
        snapshot = self.blackboard.snapshot(dossier_id, sequence_no=sequence_no)
        available_chunks = {
            observation.chunk_id for observation in snapshot.observations
        }
        negative_roles = {
            receipt.role
            for receipt in inputs.critical_negative_search_receipts
        }
        roles = set(inputs.critical_chunk_ids)
        for role in sorted(_CRITICAL_ROLES):
            chunk_id = inputs.critical_chunk_ids.get(role)  # type: ignore[arg-type]
            if chunk_id and chunk_id in available_chunks:
                continue
            if role == "limitations" and role in negative_roles:
                continue
            blockers.append(f"missing_{role}_chunk")
        unexpected = roles - _CRITICAL_ROLES
        blockers.extend(f"unexpected_critical_role:{item}" for item in unexpected)
        return tuple(sorted(set(blockers)))

    def _pinned_driver(
        self,
        state: Mapping[str, Any],
        policy: PaperAtlasPolicy,
    ) -> tuple[ModelDriver, PinnedModelRoute] | None:
        existing = state.get("pinned_model_route")
        if isinstance(existing, Mapping):
            route = PinnedModelRoute.model_validate(existing)
            if route.registry_revision != self.model_registry.config_revision:
                return None
            for driver in self.model_registry.drivers:
                capabilities = driver.capabilities()
                if (
                    capabilities.provider == route.provider
                    and capabilities.model == route.model
                    and digest(capabilities) == route.capability_sha256
                ):
                    return driver, route
            return None
        request = ModelRequest(
            request_id=f"{state['build_id']}:route",
            agent_id="paper_atlas.route",
            prompt="Select one capable model for the governed Paper Atlas workflow.",
            output_schema={
                "type": "object",
                "properties": {"status": {"type": "string"}},
                "required": ["status"],
            },
            no_content_log=True,
        )
        selected = self.model_registry.select(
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
            request=request,
        )
        if (
            selected.status != "selected"
            or selected.driver is None
            or selected.capabilities is None
        ):
            return None
        capabilities = selected.capabilities
        if capabilities.reasoning_tier not in {"high", "xhigh"}:
            return None
        route = PinnedModelRoute.create(
            provider=capabilities.provider,
            model=capabilities.model,
            reasoning_tier=capabilities.reasoning_tier,
            capability_sha256=digest(capabilities),
            registry_revision=self.model_registry.config_revision,
        )
        return selected.driver, route

    @staticmethod
    def _next_operation(
        state: dict[str, Any],
        policy: PaperAtlasPolicy,
    ) -> tuple[PaperAtlasOperationName, int] | None:
        phase = state["phase"]
        if phase == "prefix":
            index = int(state["prefix_index"])
            if index < len(_PREFIX_OPERATIONS):
                return _PREFIX_OPERATIONS[index], 1
            state["phase"] = "targeted"
            phase = "targeted"
        if phase == "targeted":
            if int(state["zero_gain_rounds"]) >= policy.zero_gain_rounds_required:
                state["phase"] = "suffix"
                phase = "suffix"
            else:
                round_no = int(state["targeted_round"]) + 1
                if round_no > policy.max_research_rounds:
                    state["phase"] = "non_converged"
                    return None
                return "targeted_research", round_no
        if phase == "suffix":
            index = int(state["suffix_index"])
            if index < len(_SUFFIX_OPERATIONS):
                return _SUFFIX_OPERATIONS[index], 1
            state["phase"] = "done"
            return None
        return None

    def _execute_operation(
        self,
        *,
        build_dir: Path,
        state: dict[str, Any],
        inputs: PaperAtlasBuildInputs,
        policy: PaperAtlasPolicy,
        gateway: GovernedExecutionGateway,
        route: PinnedModelRoute,
        operation: PaperAtlasOperationName,
        round_no: int,
    ) -> (
        PaperAtlasOperationReceipt
        | tuple[PaperAtlasBuildStatus, tuple[str, ...]]
    ):
        key = _operation_key(operation, round_no)
        snapshot = self.blackboard.snapshot(
            inputs.seed_atlas.dossier_id,
            sequence_no=int(state["current_sequence"]),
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
        task = TaskNode(
            task_id=f"{state['build_id']}:{key}",
            dossier_id=inputs.seed_atlas.dossier_id,
            objective=(
                f"Execute Paper Atlas operation {operation} for canonical paper "
                f"{inputs.seed_atlas.focal_paper_id}. Research round {round_no}."
            ),
            task_type=f"paper_atlas.{operation}",
            evidence_ids=evidence_ids,
            required_output_fields=("summary", "citations", "payload"),
            allowed_tools=(),
        )
        context_budget = ContextBudget(
            max_chars=policy.context_max_chars,
            max_chunks=policy.context_max_chunks,
            max_tokens=policy.context_max_tokens,
        )
        try:
            context = self.blackboard.allocate(
                task,
                context_budget,
                sequence_no=int(state["current_sequence"]),
            )
        except ValueError:
            return "blocked_missing_evidence", ("context_allocation_failed",)
        selected_chunks = {chunk.chunk_id for chunk in context.chunks}
        required_chunks = {
            chunk_id
            for role, chunk_id in inputs.critical_chunk_ids.items()
            if role != "limitations"
            or not inputs.critical_negative_search_receipts
        }
        if not required_chunks <= selected_chunks:
            return "blocked_missing_evidence", (
                "critical_chunks_excluded_by_context_budget",
            )
        active = state.get("active_operation")
        if isinstance(active, Mapping):
            if active.get("operation_key") != key:
                raise ValueError("checkpoint active operation mismatch")
            permit = self._permit_from_payload(active["permit"])
            if active.get("context_receipt_sha256") != context.receipt.receipt_sha256:
                raise ValueError("resumed operation context receipt mismatch")
        else:
            remaining_cost = policy.max_model_cost_usd - float(
                state["cumulative_model_cost_usd"]
            )
            if remaining_cost <= 0:
                return "blocked_budget", ("model_cost_budget_exhausted",)
            if self.clock() >= float(state["deadline_monotonic"]):
                return "blocked_budget", ("wall_time_budget_exhausted",)
            max_cost = min(policy.max_cost_per_call_usd, remaining_cost)
            permit = ExecutionPermit(
                permit_id="permit-" + digest(
                    {
                        "build_id": state["build_id"],
                        "operation_key": key,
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
                max_cost_usd=max_cost,
                deadline_monotonic=float(state["deadline_monotonic"]),
                child_result_bindings=self._analysis_bindings(state),
            )
            state["active_operation"] = {
                "operation_key": key,
                "context_receipt_sha256": context.receipt.receipt_sha256,
                "permit": _plain(permit),
            }
            self._append_event(
                build_dir,
                state,
                "operation_prepared",
                {
                    "operation_key": key,
                    "context_receipt_sha256": context.receipt.receipt_sha256,
                    "permit_id": permit.permit_id,
                },
            )
            self._write_state(build_dir, state)
        program = WorkerProgram(
            instruction=self._instruction(operation),
            capability_requirements=CapabilityRequirements(
                minimum_reasoning_tier=policy.minimum_reasoning_tier,
                requires_structured_output=True,
                minimum_context_tokens=policy.context_max_tokens or 0,
            ),
            routing_policy=RoutingPolicy(
                preferred_providers=(route.provider,),
                allow_configured_health=policy.allow_configured_health,
                allow_degraded_health=policy.allow_degraded_health,
                max_estimated_cost_usd=permit.max_cost_usd,
                allow_escalation=False,
                allow_unknown_cost=False,
            ),
            required_output_fields=("summary", "citations", "payload"),
            output_property_schemas={
                "payload": _operation_output_schema(
                    operation,
                    self._required_payload_fields(operation),
                )
            },
        )
        try:
            execution = gateway.execute(
                program=program,
                task=task,
                context=context,
                permit=permit,
            )
        except GatewayBudgetExceeded:
            return "blocked_budget", ("gateway_budget_exceeded",)
        except GatewayPolicyError:
            return "failed_quality_gate", ("pinned_model_identity_mismatch",)
        if execution.output.status == "failed_quality_gate":
            return "failed_quality_gate", ("malformed_or_ungrounded_model_output",)
        if execution.output.status not in {"completed", "completed_with_gaps"}:
            return "blocked_model_unavailable", (
                execution.failure_kind or execution.output.status,
            )
        if not execution.output.results:
            return "failed_quality_gate", ("missing_operation_result",)
        raw_payload = execution.output.results[0].payload.get("payload")
        try:
            output = PaperAtlasOperationOutput.model_validate(raw_payload)
        except (ValidationError, TypeError, ValueError):
            return "failed_quality_gate", ("malformed_operation_output",)
        if output.operation_id != operation:
            return "failed_quality_gate", ("operation_identity_mismatch",)
        if not set(self._required_payload_fields(operation)) <= set(
            output.operation_payload
        ):
            return "failed_quality_gate", (
                "operation_payload_contract_mismatch",
            )
        if not self._operation_evidence_ids(output) <= set(context.evidence_ids):
            return "failed_quality_gate", ("evidence_outside_context",)
        rejected_ids = {
            *inputs.dependency("opportunities").rejected_ids,
            *inputs.dependency("identity_resolution").unresolved_ids,
        }
        if any(
            str(update.payload.get("id") or update.update_id) in rejected_ids
            for update in output.graph_updates
        ):
            return "failed_quality_gate", ("rejected_dependency_promotion",)
        if execution.model_receipt is None:
            return "blocked_model_unavailable", ("missing_model_call_receipt",)
        model_call = PaperAtlasModelCallReceipt(
            operation_key=key,
            call_id=execution.model_receipt.call_id,
            model_id=route.model_id,
            context_receipt_sha256=context.receipt.receipt_sha256,
            cost_usd=execution.model_receipt.cost_usd,
            status=execution.model_receipt.status,
            permit_id=permit.permit_id,
        )
        context_receipt = PaperAtlasContextReceipt(
            operation_key=key,
            context_id=context.context_id,
            receipt_sha256=context.receipt.receipt_sha256,
            sequence_no=context.sequence_no,
            evidence_ids=context.evidence_ids,
            chunk_ids=tuple(chunk.chunk_id for chunk in context.chunks),
            source_refs=tuple(chunk.source_ref for chunk in context.chunks),
        )
        investigation_receipts_or_blocker = self._execute_investigations(
            state=state,
            output=output,
            operation_key=key,
            dossier_id=task.dossier_id,
            policy=policy,
        )
        if isinstance(investigation_receipts_or_blocker, str):
            return "blocked_missing_evidence", (
                investigation_receipts_or_blocker,
            )
        return PaperAtlasOperationReceipt(
            operation_key=key,
            operation_name=operation,
            round_no=round_no,
            output=output,
            output_sha256=digest(output),
            context_receipt=context_receipt,
            model_call=model_call,
            investigation_receipts=investigation_receipts_or_blocker,
        )

    def _instruction(self, operation: PaperAtlasOperationName) -> str:
        return (
            str(self.operation_contracts[operation]["instruction"])
            + "\nReturn only the declared JSON object. Every claim, contradiction, "
            "graph update, and child request must cite evidence present in "
            "GOVERNED_CONTEXT_JSON. Prior operation outputs are analysis state, not "
            "independent source evidence. Do not claim model diversity."
        )

    def _required_payload_fields(
        self,
        operation: PaperAtlasOperationName,
    ) -> tuple[str, ...]:
        return tuple(
            str(item)
            for item in self.operation_contracts[operation][
                "required_payload_fields"
            ]
        )

    @staticmethod
    def _analysis_bindings(
        state: Mapping[str, Any],
    ) -> tuple[ChildResultBinding, ...]:
        bindings: list[ChildResultBinding] = []
        for raw in state["operation_receipts"]:
            receipt = PaperAtlasOperationReceipt.model_validate(raw)
            result = WorkerResult(
                result_id="analysis-" + digest(
                    {
                        "operation_key": receipt.operation_key,
                        "output_sha256": receipt.output_sha256,
                    }
                )[:24],
                result_type="paper_atlas_analysis_state",
                payload={
                    "operation_key": receipt.operation_key,
                    "operation_name": receipt.operation_name,
                    "output_sha256": receipt.output_sha256,
                    "output": receipt.output.model_dump(mode="json"),
                },
                evidence_ids=receipt.output.evidence_ids,
            )
            bindings.append(
                ChildResultBinding.from_result(
                    f"analysis-task:{receipt.operation_key}",
                    result,
                )
            )
        return tuple(bindings)

    @staticmethod
    def _permit_from_payload(payload: object) -> ExecutionPermit:
        if not isinstance(payload, Mapping):
            raise ValueError("persisted execution permit must be an object")
        values = dict(payload)
        raw_bindings = values.get("child_result_bindings", ())
        if (
            isinstance(raw_bindings, (str, bytes))
            or not isinstance(raw_bindings, (tuple, list))
        ):
            raise ValueError("persisted child result bindings are invalid")
        values["child_result_bindings"] = tuple(
            ChildResultBinding(**dict(item))
            for item in raw_bindings
            if isinstance(item, Mapping)
        )
        if len(values["child_result_bindings"]) != len(raw_bindings):
            raise ValueError("persisted child result binding is invalid")
        return ExecutionPermit(**values)

    @staticmethod
    def _operation_evidence_ids(
        output: PaperAtlasOperationOutput,
    ) -> set[str]:
        evidence = set(output.evidence_ids)
        for claim in output.claims:
            evidence.update(claim.evidence_ids)
        for contradiction in output.contradictions:
            evidence.update(contradiction.evidence_ids)
        for update in output.graph_updates:
            evidence.update(update.evidence_ids)
        for request in output.child_workflow_requests:
            evidence.update(request.evidence_ids)
        return evidence

    def _execute_investigations(
        self,
        *,
        state: dict[str, Any],
        output: PaperAtlasOperationOutput,
        operation_key: str,
        dossier_id: str,
        policy: PaperAtlasPolicy,
    ) -> tuple[PaperAtlasInvestigationReceipt, ...] | str:
        if not output.child_workflow_requests:
            return ()
        if self.investigation_port is None:
            return "investigation_workflow_unavailable"
        receipts: list[PaperAtlasInvestigationReceipt] = []
        for request in output.child_workflow_requests:
            if int(state["child_workflow_count"]) >= policy.max_child_workflows:
                return "child_workflow_budget_exhausted"
            result = self.investigation_port.execute(
                request=request,
                dossier_id=dossier_id,
                operation_key=operation_key,
            )
            receipt = result.receipt
            if (
                receipt.request_id != request.request_id
                or receipt.operation_key != operation_key
            ):
                return "investigation_receipt_binding_mismatch"
            observed_evidence: set[str] = set()
            for observation in result.observations:
                if observation.dossier_id != dossier_id:
                    return "investigation_cross_dossier_observation"
                self.blackboard.ensure_observation(observation)
                observed_evidence.update(observation.evidence_ids)
            if observed_evidence != set(receipt.new_evidence_ids):
                return "investigation_evidence_receipt_mismatch"
            state["current_sequence"] = self.blackboard.snapshot(
                dossier_id
            ).sequence_no
            state["child_workflow_count"] = int(state["child_workflow_count"]) + 1
            receipts.append(receipt)
        return tuple(receipts)

    def _record_operation(
        self,
        build_dir: Path,
        state: dict[str, Any],
        receipt: PaperAtlasOperationReceipt,
        policy: PaperAtlasPolicy,
    ) -> None:
        state["operation_receipts"].append(receipt.model_dump(mode="json"))
        state["completed_operation_keys"].append(receipt.operation_key)
        state["cumulative_model_cost_usd"] = float(
            state["cumulative_model_cost_usd"]
        ) + receipt.model_call.cost_usd
        state["active_operation"] = None
        critical_gaps = set(state["critical_gaps"])
        critical_gaps.update(
            item
            for item in receipt.output.missing_evidence
            if item.startswith("critical:")
        )
        for investigation in receipt.investigation_receipts:
            critical_gaps.difference_update(investigation.resolved_gap_ids)
        state["critical_gaps"] = sorted(critical_gaps)
        if receipt.operation_name == "targeted_research":
            state["targeted_round"] = receipt.round_no
            gain = self._research_gain(state, receipt)
            state["zero_gain_rounds"] = (
                int(state["zero_gain_rounds"]) + 1
                if gain == 0 and not critical_gaps
                else 0
            )
            if int(state["zero_gain_rounds"]) >= policy.zero_gain_rounds_required:
                state["phase"] = "suffix"
        elif receipt.operation_name in _PREFIX_OPERATIONS:
            state["prefix_index"] = int(state["prefix_index"]) + 1
        elif receipt.operation_name in _SUFFIX_OPERATIONS:
            state["suffix_index"] = int(state["suffix_index"]) + 1
        self._append_event(
            build_dir,
            state,
            "operation_completed",
            {
                "operation_key": receipt.operation_key,
                "output_sha256": receipt.output_sha256,
                "context_receipt_sha256": (
                    receipt.context_receipt.receipt_sha256
                ),
                "model_call_id": receipt.model_call.call_id,
            },
        )
        self._write_state(build_dir, state)

    @staticmethod
    def _research_gain(
        state: dict[str, Any],
        receipt: PaperAtlasOperationReceipt,
    ) -> int:
        seen_claims = set(state["seen_claim_ids"])
        seen_updates = set(state["seen_graph_update_ids"])
        seen_contradictions = set(state["seen_contradiction_ids"])
        new_claims = {
            claim.claim_id
            for claim in receipt.output.claims
            if claim.confidence >= 0.8 and claim.claim_id not in seen_claims
        }
        new_updates = {
            update.update_id
            for update in receipt.output.graph_updates
            if update.confidence >= 0.8 and update.update_id not in seen_updates
        }
        new_contradictions = {
            item.contradiction_id
            for item in receipt.output.contradictions
            if item.contradiction_id not in seen_contradictions
        }
        state["seen_claim_ids"] = sorted(seen_claims | new_claims)
        state["seen_graph_update_ids"] = sorted(seen_updates | new_updates)
        state["seen_contradiction_ids"] = sorted(
            seen_contradictions | new_contradictions
        )
        investigation_gain = sum(
            item.gain_count for item in receipt.investigation_receipts
        )
        experiment_change = int(
            bool(receipt.output.operation_payload.get("experiment_changed"))
        )
        return (
            len(new_claims)
            + len(new_updates)
            + len(new_contradictions)
            + investigation_gain
            + experiment_change
        )

    def _final_gate_blockers(
        self,
        *,
        state: Mapping[str, Any],
        inputs: PaperAtlasBuildInputs,
        policy: PaperAtlasPolicy,
    ) -> tuple[str, ...]:
        blockers: list[str] = []
        if state["phase"] == "non_converged":
            blockers.append("research_did_not_converge")
        if int(state["zero_gain_rounds"]) < policy.zero_gain_rounds_required:
            blockers.append("research_did_not_converge")
        if state["critical_gaps"]:
            blockers.extend(
                f"unresolved_critical_gap:{item}"
                for item in state["critical_gaps"]
            )
        operations = tuple(
            PaperAtlasOperationReceipt.model_validate(item)
            for item in state["operation_receipts"]
        )
        if set(item.operation_name for item in operations) != set(
            MANDATORY_OPERATIONS
        ):
            blockers.append("mandatory_operation_missing")
        if any(
            contradiction.critical
            for item in operations
            for contradiction in item.output.contradictions
        ):
            blockers.append("critical_contradiction")
        source_count = self._source_independence_count(
            state=state,
            inputs=inputs,
        )
        if source_count < policy.min_independent_sources:
            blockers.append("source_independence_below_minimum")
        if float(state["cumulative_model_cost_usd"]) > policy.max_model_cost_usd:
            blockers.append("model_cost_budget_exceeded")
        if self.clock() > float(state["deadline_monotonic"]):
            blockers.append("wall_time_budget_exceeded")
        return tuple(sorted(set(blockers)))

    def _compile_artifact(
        self,
        inputs: PaperAtlasBuildInputs,
        state: Mapping[str, Any],
    ) -> PaperAtlasArtifact:
        operations = tuple(
            PaperAtlasOperationReceipt.model_validate(item)
            for item in state["operation_receipts"]
        )
        rejected_ids = {
            *inputs.dependency("opportunities").rejected_ids,
            *inputs.dependency("identity_resolution").unresolved_ids,
        }
        nodes = {node.id: node for node in inputs.seed_atlas.nodes}
        edge_by_id = {edge.id: edge for edge in inputs.seed_atlas.edges}
        pending_edges: list[PaperEdge] = []
        for operation in operations:
            for update in operation.output.graph_updates:
                item_id = str(update.payload.get("id") or update.update_id)
                if item_id in rejected_ids:
                    raise ValueError("rejected dependency item cannot be promoted")
                if update.update_type == "node":
                    node = PaperNode.model_validate(dict(update.payload))
                    existing = nodes.get(node.id)
                    if existing is not None and existing != node:
                        raise ValueError("model graph update conflicts with existing node")
                    nodes[node.id] = node
                else:
                    edge = PaperEdge.model_validate(dict(update.payload))
                    existing_edge = edge_by_id.get(edge.id)
                    if existing_edge is not None and existing_edge != edge:
                        raise ValueError("model graph update conflicts with existing edge")
                    pending_edges.append(edge)
        for edge in pending_edges:
            if edge.source_id not in nodes or edge.target_id not in nodes:
                raise ValueError("model graph update contains orphan edge")
            edge_by_id[edge.id] = edge
        dependency_build_receipts = tuple(
            {
                "kind": "authoritative_dependency",
                "dependency_type": item.dependency_type,
                "artifact_id": item.artifact_id,
                "artifact_sha256": item.artifact_sha256,
                "status": item.status,
            }
            for item in inputs.dependency_receipts
        )
        operation_build_receipts = tuple(
            {
                "kind": "governed_model_operation",
                "operation_key": item.operation_key,
                "operation_name": item.operation_name,
                "output_sha256": item.output_sha256,
                "context_receipt_sha256": (
                    item.context_receipt.receipt_sha256
                ),
                "model_call_id": item.model_call.call_id,
                "model_id": item.model_call.model_id,
            }
            for item in operations
        )
        reviews = tuple(
            {
                "kind": "paper_atlas_research_review",
                "operation_key": item.operation_key,
                "output_sha256": item.output_sha256,
                "evidence_ids": item.output.evidence_ids,
            }
            for item in operations
            if item.operation_name in {"skeptical_critique", "synthesis"}
        )
        return inputs.seed_atlas.model_copy(
            update={
                "nodes": tuple(sorted(nodes.values(), key=lambda item: item.id)),
                "edges": tuple(
                    sorted(edge_by_id.values(), key=lambda item: item.id)
                ),
                "build_receipts": (
                    *inputs.seed_atlas.build_receipts,
                    *dependency_build_receipts,
                    *operation_build_receipts,
                ),
                "review_receipts": (
                    *inputs.seed_atlas.review_receipts,
                    *reviews,
                ),
            }
        )

    def _finish_blocked(
        self,
        build_dir: Path,
        state: dict[str, Any],
        inputs: PaperAtlasBuildInputs,
        policy: PaperAtlasPolicy,
        status: PaperAtlasBuildStatus,
        blockers: tuple[str, ...],
    ) -> PaperAtlasBuildReceipt:
        state["status"] = status
        state["blockers"] = sorted(set(blockers))
        state["active_operation"] = None
        self._append_event(
            build_dir,
            state,
            "build_blocked",
            {"status": status, "blockers": state["blockers"]},
        )
        self._write_state(build_dir, state)
        receipt = self._make_receipt(
            state=state,
            inputs=inputs,
            policy=policy,
            status=status,
            blockers=tuple(state["blockers"]),
        )
        _atomic_json(
            build_dir / "receipt.json",
            receipt.model_dump(mode="json"),
        )
        return receipt

    def _make_receipt(
        self,
        *,
        state: Mapping[str, Any],
        inputs: PaperAtlasBuildInputs,
        policy: PaperAtlasPolicy,
        status: PaperAtlasBuildStatus,
        blockers: tuple[str, ...],
    ) -> PaperAtlasBuildReceipt:
        operations = tuple(
            PaperAtlasOperationReceipt.model_validate(item)
            for item in state["operation_receipts"]
        )
        model_calls = tuple(item.model_call for item in operations)
        investigations = tuple(
            investigation
            for item in operations
            for investigation in item.investigation_receipts
        )
        completed_operations = tuple(
            dict.fromkeys(item.operation_name for item in operations)
        )
        route = (
            PinnedModelRoute.model_validate(state["pinned_model_route"])
            if isinstance(state.get("pinned_model_route"), Mapping)
            else None
        )
        response_replay_sha256 = digest(
            tuple(item.output_sha256 for item in operations)
        )
        return PaperAtlasBuildReceipt.create(
            build_id=state["build_id"],
            dossier_id=state["dossier_id"],
            focal_paper_id=state["focal_paper_id"],
            status=status,
            blockers=tuple(sorted(set(blockers))),
            input_sha256=inputs.input_sha256,
            policy_sha256=policy.policy_sha256,
            pinned_model_route=route,
            completed_operations=completed_operations,
            operation_receipts=operations,
            model_calls=model_calls,
            investigation_receipts=investigations,
            dependency_receipts=inputs.dependency_receipts,
            source_independence_count=self._source_independence_count(
                state=state,
                inputs=inputs,
            ),
            independent_model_count=1 if route is not None else 0,
            unresolved_critical_gaps=tuple(state["critical_gaps"]),
            zero_gain_rounds=int(state["zero_gain_rounds"]),
            cumulative_model_cost_usd=float(
                state["cumulative_model_cost_usd"]
            ),
            checkpoint_identity=state["checkpoint_identity"],
            blackboard_sequence=int(state["current_sequence"]),
            artifact_id=state.get("artifact_id"),
            artifact_sha256=state.get("artifact_sha256"),
            response_replay_sha256=response_replay_sha256,
        )

    def _source_independence_count(
        self,
        *,
        state: Mapping[str, Any],
        inputs: PaperAtlasBuildInputs,
    ) -> int:
        operations = tuple(
            PaperAtlasOperationReceipt.model_validate(item)
            for item in state["operation_receipts"]
        )
        cited_evidence_ids = {
            evidence_id
            for operation in operations
            for evidence_id in operation.output.evidence_ids
        }
        snapshot = self.blackboard.snapshot(
            str(state["dossier_id"]),
            sequence_no=int(state["current_sequence"]),
        )
        source_refs = {
            observation.source_ref
            for observation in snapshot.observations
            if cited_evidence_ids.intersection(observation.evidence_ids)
        }
        if "limitations" not in inputs.critical_chunk_ids:
            source_refs.update(
                source_ref
                for receipt in inputs.critical_negative_search_receipts
                for source_ref in receipt.source_refs
            )
        return len(
            {
                _source_identity(source_ref)
                for source_ref in source_refs
            }
        )


__all__ = [
    "PaperAtlasBuildInputPort",
    "PaperAtlasBuilder",
    "PaperAtlasInvestigationPort",
    "PaperAtlasRepositoryPort",
]
