from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, fields, is_dataclass, replace
from datetime import UTC, datetime, timedelta
from math import ceil, isfinite
from pathlib import Path
from typing import Any, Protocol
from weakref import WeakKeyDictionary

from getinfo.harness.blackboard import ResearchBlackboard
from getinfo.harness.contracts import (
    OrchestrationOwnership,
    OrchestrationResult,
    ResearchContract,
)
from getinfo.microkernel.autonomy import Capability, LeaseBroker
from getinfo.microkernel.models import (
    ORCHESTRATION_STATUS_TO_PROCESS_STATE,
    ProcessState,
    ResearchProcess,
    to_plain_json,
)
from getinfo.microkernel.repository import (
    ConcurrentProcessUpdate,
    SQLMicrokernelRepository,
    StoredMicrokernelDataError,
)
from getinfo.microkernel.scheduler import ResearchScheduler


_COMPLETED_STATES = frozenset(
    {ProcessState.COMPLETED_VALIDATED, ProcessState.COMPLETED_WITH_GAPS}
)
_BLOCKED_STATES = frozenset(
    {
        ProcessState.BLOCKED_MISSING_EVIDENCE,
        ProcessState.BLOCKED_MODEL_UNAVAILABLE,
        ProcessState.BLOCKED_TOOL_UNAVAILABLE,
        ProcessState.BLOCKED_UNKNOWN_EXTERNAL_OUTCOME,
        ProcessState.FAILED_QUALITY_GATE,
    }
)


def _plain(value: object) -> object:
    if is_dataclass(value):
        return {item.name: _plain(getattr(value, item.name)) for item in fields(value)}
    if isinstance(value, Mapping):
        return {
            str(key): _plain(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted((_plain(item) for item in value), key=_canonical_json)
    return value


def _canonical_json(value: object) -> str:
    return json.dumps(
        _plain(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _sha256(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _required(value: str, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} is required")


def _strings(value: object, name: str) -> tuple[str, ...]:
    if isinstance(value, str):
        raise ValueError(f"{name} must be a sequence of strings")
    if not isinstance(value, Iterable):
        raise ValueError(f"{name} must be a sequence of strings")
    items = tuple(value)
    if any(not isinstance(item, str) or not item.strip() for item in items):
        raise ValueError(f"{name} must contain nonempty strings")
    return items


def _timestamp(value: str) -> datetime:
    normalized = f"{value[:-1]}+00:00" if value.endswith("Z") else value
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamp must include timezone")
    return parsed.astimezone(UTC)


def _timestamp_text(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _process_suffix(process_id: str) -> str:
    if process_id.startswith("process_") and len(process_id) > len("process_"):
        return process_id[len("process_") :]
    return hashlib.sha256(process_id.encode("utf-8")).hexdigest()[:20]


def _deterministic_attempt_id(process_id: str, attempt_number: int) -> str:
    suffix = _process_suffix(process_id)
    return (
        f"attempt_{suffix}"
        if attempt_number == 1
        else f"attempt_{suffix}_{attempt_number}"
    )


def _deterministic_run_id(process_id: str, attempt_number: int) -> str:
    suffix = _process_suffix(process_id)
    return f"run_{suffix}" if attempt_number == 1 else f"run_{suffix}_{attempt_number}"


def _running_checkpoint_sha256(checkpoint: Mapping[str, object]) -> str:
    stable = {
        key: value
        for key, value in checkpoint.items()
        if key
        not in {
            "checkpoint_sha256",
            "runtime_claim_id",
            "runtime_claim_expires_at",
        }
    }
    return _sha256(stable)


@dataclass(frozen=True)
class OrchestrationExecutionReceipt:
    """Anchored process receipt; ``OrchestrationResult`` alone is not accounting."""

    run_id: str
    process_id: str
    attempt_id: str
    contract_id: str
    contract_anchor: str
    blackboard_anchor: str
    context_receipt_sha256: str
    checkpoint_sha256: str
    provider_receipt_ids: tuple[str, ...]
    gateway_receipt_ids: tuple[str, ...]
    trusted_model_cost_usd: float
    measured_wall_seconds: int
    status: str
    result_refs: tuple[str, ...]
    blockers: tuple[str, ...]
    orchestration_result: OrchestrationResult

    def __post_init__(self) -> None:
        for name in (
            "run_id",
            "process_id",
            "attempt_id",
            "contract_id",
            "contract_anchor",
            "blackboard_anchor",
            "context_receipt_sha256",
            "checkpoint_sha256",
            "status",
        ):
            _required(getattr(self, name), name)
        object.__setattr__(
            self,
            "provider_receipt_ids",
            _strings(self.provider_receipt_ids, "provider_receipt_ids"),
        )
        object.__setattr__(
            self,
            "gateway_receipt_ids",
            _strings(self.gateway_receipt_ids, "gateway_receipt_ids"),
        )
        object.__setattr__(self, "result_refs", _strings(self.result_refs, "result_refs"))
        object.__setattr__(self, "blockers", _strings(self.blockers, "blockers"))
        if not isinstance(self.orchestration_result, OrchestrationResult):
            raise TypeError("orchestration_result must be OrchestrationResult")
        if self.orchestration_result.status != self.status:
            raise ValueError("receipt status must match orchestration result")
        if (
            isinstance(self.trusted_model_cost_usd, bool)
            or not isinstance(self.trusted_model_cost_usd, (int, float))
            or not isfinite(float(self.trusted_model_cost_usd))
            or self.trusted_model_cost_usd < 0
        ):
            raise ValueError("trusted_model_cost_usd must be finite and nonnegative")
        if (
            isinstance(self.measured_wall_seconds, bool)
            or not isinstance(self.measured_wall_seconds, int)
            or self.measured_wall_seconds < 0
        ):
            raise ValueError("measured_wall_seconds must be a nonnegative integer")

    @property
    def orchestration_result_sha256(self) -> str:
        return _sha256(self.orchestration_result)

    def to_payload(self) -> dict[str, object]:
        return {
            "run_id": self.run_id,
            "process_id": self.process_id,
            "attempt_id": self.attempt_id,
            "contract_id": self.contract_id,
            "contract_anchor": self.contract_anchor,
            "blackboard_anchor": self.blackboard_anchor,
            "context_receipt_sha256": self.context_receipt_sha256,
            "checkpoint_sha256": self.checkpoint_sha256,
            "provider_receipt_ids": list(self.provider_receipt_ids),
            "gateway_receipt_ids": list(self.gateway_receipt_ids),
            "trusted_model_cost_usd": float(self.trusted_model_cost_usd),
            "measured_wall_seconds": self.measured_wall_seconds,
            "status": self.status,
            "result_refs": list(self.result_refs),
            "blockers": list(self.blockers),
            "orchestration_result_sha256": self.orchestration_result_sha256,
        }

    @property
    def receipt_sha256(self) -> str:
        return _sha256(self.to_payload())


class ResearchDirector(Protocol):
    def plan(
        self,
        process: ResearchProcess,
        dossier_snapshot: object,
        capability_inventory: object,
    ) -> ResearchContract: ...


class OrchestrationSession(Protocol):
    @property
    def requires_tools(self) -> bool: ...

    def execute(self) -> OrchestrationExecutionReceipt: ...


class OrchestratorFactory(Protocol):
    def open(self, **kwargs: Any) -> OrchestrationSession: ...


@dataclass(frozen=True)
class KernelTickResult:
    executed_process_ids: tuple[str, ...] = ()
    blocked_process_ids: tuple[str, ...] = ()
    deferred_process_ids: tuple[str, ...] = ()
    conflict_process_ids: tuple[str, ...] = ()


class ExistingResearchOrchestrationSession:
    """Small TCB adapter around one existing process-scoped orchestrator."""

    def __init__(
        self,
        *,
        orchestrator: Any,
        process: ResearchProcess,
        contract: ResearchContract,
        run_id: str,
        attempt_id: str,
        contract_anchor: str,
        blackboard_anchor: str,
        blackboard_sequence: int,
        context_receipt_sha256: str,
        checkpoint_sha256: str,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.orchestrator = orchestrator
        self.process = process
        self.contract = contract
        self.run_id = run_id
        self.attempt_id = attempt_id
        self.contract_anchor = contract_anchor
        self.blackboard_anchor = blackboard_anchor
        if (
            isinstance(blackboard_sequence, bool)
            or not isinstance(blackboard_sequence, int)
            or blackboard_sequence < 0
        ):
            raise ValueError("blackboard_sequence must be a nonnegative integer")
        self.blackboard_sequence = blackboard_sequence
        self.context_receipt_sha256 = context_receipt_sha256
        self.checkpoint_sha256 = checkpoint_sha256
        self.monotonic = monotonic

    @property
    def requires_tools(self) -> bool:
        program = getattr(self.orchestrator, "worker_program", None)
        return bool(self.contract.allowed_tools) or bool(
            getattr(program, "tool_requests", ())
        )

    @property
    def ownership(self) -> OrchestrationOwnership:
        return OrchestrationOwnership(
            process_id=self.process.id,
            run_id=self.run_id,
            attempt_id=self.attempt_id,
        )

    def _verify_frozen_inputs(self) -> None:
        if _sha256(self.contract) != self.contract_anchor:
            raise ValueError("orchestration contract anchor mismatch")
        blackboard = getattr(self.orchestrator, "blackboard", None)
        if not isinstance(blackboard, ResearchBlackboard):
            raise TypeError("orchestrator must expose its ResearchBlackboard")
        snapshot = blackboard.snapshot(
            self.process.dossier_id,
            sequence_no=self.blackboard_sequence,
        )
        if _sha256(snapshot) != self.blackboard_anchor:
            raise ValueError("orchestration blackboard anchor mismatch")

    def _verified_checkpoint(self) -> tuple[dict[str, Any], str]:
        from getinfo.harness.orchestrator import _hmac_digest

        path = Path(self.orchestrator.checkpoint_path)
        raw = path.read_bytes()
        checkpoint = json.loads(raw.decode("utf-8"))
        signature = checkpoint.pop("checkpoint_hmac_sha256", None)
        if not hmac.compare_digest(
            str(signature),
            _hmac_digest(self.orchestrator.integrity_key, checkpoint),
        ):
            raise ValueError("orchestration checkpoint HMAC mismatch")
        if checkpoint.get("contract_anchor") != self.contract_anchor:
            raise ValueError("orchestration contract anchor mismatch")
        if checkpoint.get("blackboard_anchor") != self.blackboard_anchor:
            raise ValueError("orchestration blackboard anchor mismatch")
        expected_ownership = {
            "process_id": self.process.id,
            "run_id": self.run_id,
            "attempt_id": self.attempt_id,
            "ownership_anchor": self.ownership.anchor_sha256,
        }
        for name, expected in expected_ownership.items():
            if checkpoint.get(name) != expected:
                raise ValueError(f"orchestration {name.replace('_', ' ')} mismatch")
        if checkpoint.get("blackboard_sequence") != self.blackboard_sequence:
            raise ValueError("orchestration blackboard sequence mismatch")
        return checkpoint, hashlib.sha256(raw).hexdigest()

    def execute(self) -> OrchestrationExecutionReceipt:
        if self.requires_tools:
            raise ValueError("stage_a_tool_contract_rejected")
        self._verify_frozen_inputs()
        started = self.monotonic()
        result = self.orchestrator.execute(
            self.contract,
            dossier_id=self.process.dossier_id,
            blackboard_sequence=self.blackboard_sequence,
            ownership=self.ownership,
        )
        elapsed = max(0.0, self.monotonic() - started)
        checkpoint, harness_checkpoint_sha256 = self._verified_checkpoint()
        trusted_cost = float(checkpoint.get("cumulative_model_cost_usd", -1.0))
        if trusted_cost < 0 or trusted_cost != result.cumulative_model_cost_usd:
            raise ValueError("orchestration model cost anchor mismatch")
        if result.blackboard_sequence != self.blackboard_sequence:
            raise ValueError("orchestration result blackboard sequence mismatch")
        provider_ids: list[str] = []
        gateway_ids: list[str] = [f"harness-checkpoint:{harness_checkpoint_sha256}"]
        executions = checkpoint.get("executions", ())
        if not isinstance(executions, list):
            raise ValueError("orchestration executions checkpoint is invalid")
        for execution in executions:
            if not isinstance(execution, Mapping):
                raise ValueError("orchestration execution receipt is invalid")
            model_receipt = execution.get("model_receipt")
            if not isinstance(model_receipt, Mapping):
                continue
            call_id = model_receipt.get("call_id")
            provider_id = model_receipt.get("provider_request_id")
            if isinstance(call_id, str) and call_id:
                gateway_ids.append(call_id)
            if isinstance(provider_id, str) and provider_id:
                provider_ids.append(provider_id)
        blockers = tuple(
            blocker
            for decision in result.evaluation_decisions
            if decision.status == result.status
            for blocker in decision.blockers
        )
        result_refs = (
            (f"orchestration:{self.run_id}",)
            if result.status in {"completed_validated", "completed_with_gaps"}
            else ()
        )
        measured = max(
            int(ceil(elapsed)) if elapsed > 0 else 0,
            int(ceil(float(checkpoint.get("elapsed_wall_seconds", 0.0)))),
        )
        return OrchestrationExecutionReceipt(
            run_id=self.run_id,
            process_id=self.process.id,
            attempt_id=self.attempt_id,
            contract_id=self.contract.contract_id,
            contract_anchor=self.contract_anchor,
            blackboard_anchor=self.blackboard_anchor,
            context_receipt_sha256=self.context_receipt_sha256,
            checkpoint_sha256=self.checkpoint_sha256,
            provider_receipt_ids=tuple(dict.fromkeys(provider_ids)),
            gateway_receipt_ids=tuple(dict.fromkeys(gateway_ids)),
            trusted_model_cost_usd=trusted_cost,
            measured_wall_seconds=measured,
            status=result.status,
            result_refs=result_refs,
            blockers=tuple(dict.fromkeys(blockers)),
            orchestration_result=result,
        )


class ExistingResearchOrchestratorFactory:
    """Build a fresh orchestrator object for each process/run boundary."""

    def __init__(
        self,
        builder: Callable[..., Any],
        *,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        if not callable(builder):
            raise TypeError("builder must create a process-scoped orchestrator")
        self.builder = builder
        self.monotonic = monotonic
        self._boundaries: WeakKeyDictionary[object, tuple[str, str]] = (
            WeakKeyDictionary()
        )

    def open(self, **kwargs: Any) -> ExistingResearchOrchestrationSession:
        orchestrator = self.builder(
            process=kwargs["process"],
            run_id=kwargs["run_id"],
            attempt_id=kwargs["attempt_id"],
        )
        boundary = (str(kwargs["process"].id), str(kwargs["run_id"]))
        try:
            prior = self._boundaries.get(orchestrator)
            if prior is not None and prior != boundary:
                raise ValueError(
                    "a bare ResearchOrchestrator cannot be shared across processes"
                )
            self._boundaries[orchestrator] = boundary
        except TypeError as exc:
            raise TypeError(
                "process-scoped orchestrator instances must support weak references"
            ) from exc
        return ExistingResearchOrchestrationSession(
            orchestrator=orchestrator,
            process=kwargs["process"],
            contract=kwargs["contract"],
            run_id=kwargs["run_id"],
            attempt_id=kwargs["attempt_id"],
            contract_anchor=kwargs["contract_anchor"],
            blackboard_anchor=kwargs["blackboard_anchor"],
            blackboard_sequence=kwargs["blackboard_sequence"],
            context_receipt_sha256=kwargs["context_receipt_sha256"],
            checkpoint_sha256=kwargs["checkpoint_sha256"],
            monotonic=self.monotonic,
        )


class MicrokernelRuntime:
    def __init__(
        self,
        *,
        repository: SQLMicrokernelRepository,
        scheduler: ResearchScheduler,
        lease_broker: LeaseBroker,
        director: ResearchDirector,
        orchestrator_factory: OrchestratorFactory,
        blackboard: ResearchBlackboard,
        now: Callable[[], str],
        runtime_id: str | None = None,
        claim_seconds: int = 30,
    ) -> None:
        if isinstance(claim_seconds, bool) or claim_seconds <= 0:
            raise ValueError("claim_seconds must be positive")
        self.repository = repository
        self.scheduler = scheduler
        self.lease_broker = lease_broker
        self.director = director
        self.orchestrator_factory = orchestrator_factory
        self.blackboard = blackboard
        self.now = now
        self.runtime_id = runtime_id or f"runtime_{uuid.uuid4().hex}"
        self.claim_seconds = claim_seconds

    def _claim_deadline(self, at: str) -> str:
        return _timestamp_text(_timestamp(at) + timedelta(seconds=self.claim_seconds))

    def _claim_active_for_other(self, process: ResearchProcess, at: str) -> bool:
        owner = process.checkpoint.get("runtime_claim_id")
        expiry = process.checkpoint.get("runtime_claim_expires_at")
        if not isinstance(owner, str) or not isinstance(expiry, str):
            return False
        if owner == self.runtime_id:
            return False
        try:
            return _timestamp(expiry) > _timestamp(at)
        except ValueError:
            return False

    def _claim_queued(self, process: ResearchProcess, at: str) -> ResearchProcess | None:
        checkpoint = to_plain_json(process.checkpoint)
        checkpoint["runtime_claim_id"] = self.runtime_id
        checkpoint["runtime_claim_expires_at"] = self._claim_deadline(at)
        try:
            return self.repository.update_process(
                replace(
                    process,
                    state=ProcessState.WAITING_FOR_LEASE,
                    checkpoint=checkpoint,
                    updated_at=at,
                ),
                expected_version=process.version,
                event_type="runtime.process_claimed",
                actor_id=self.runtime_id,
            )
        except ConcurrentProcessUpdate:
            return None

    def _claim_running_recovery(
        self,
        process: ResearchProcess,
        at: str,
    ) -> ResearchProcess | None:
        if self._claim_active_for_other(process, at):
            return None
        checkpoint = to_plain_json(process.checkpoint)
        checkpoint["runtime_claim_id"] = self.runtime_id
        checkpoint["runtime_claim_expires_at"] = self._claim_deadline(at)
        try:
            return self.repository.update_process(
                replace(process, checkpoint=checkpoint, updated_at=at),
                expected_version=process.version,
                event_type="runtime.recovery_claimed",
                actor_id=self.runtime_id,
            )
        except ConcurrentProcessUpdate:
            return None

    def _lease(self, process: ResearchProcess) -> object:
        if process.autonomy_lease_id is not None:
            lease = self.repository.get_lease(process.autonomy_lease_id)
            decision = self.lease_broker.authorize(
                lease,
                capability=Capability.CONTEXT_REQUEST,
                dossier_id=process.dossier_id,
            )
            if not decision.allowed:
                raise ValueError(f"lease_not_authorized:{decision.reason}")
            return lease
        return self.lease_broker.issue_frontier_lease(
            principal=self.runtime_id,
            purpose=f"model-only research process {process.id}",
            dossier_ids=(process.dossier_id,),
            rollback_anchor=None,
            max_model_cost_usd=process.budget.max_model_cost_usd,
            max_compute_cost_usd=process.budget.max_compute_cost_usd,
            max_wall_seconds=process.budget.max_wall_seconds,
            capabilities=(Capability.CONTEXT_REQUEST,),
            privacy_scopes=("public",),
        )

    def _terminal_without_receipt(
        self,
        process: ResearchProcess,
        *,
        state: ProcessState,
        blocker: str,
        at: str,
    ) -> ResearchProcess:
        current = process
        if current.state is not ProcessState.RUNNING:
            current = self.repository.update_process(
                replace(current, state=ProcessState.RUNNING, updated_at=at),
                expected_version=current.version,
                event_type="runtime.process_running",
                actor_id=self.runtime_id,
            )
        return self.repository.update_process(
            replace(
                current,
                state=state,
                blockers=(blocker,),
                result_refs=(),
                updated_at=at,
            ),
            expected_version=current.version,
            event_type="runtime.process_failed_closed",
            actor_id=self.runtime_id,
            event_payload={"blocker": blocker, "state": state.value},
        )

    def _prepare_running(
        self,
        process: ResearchProcess,
        *,
        recovery: bool,
        at: str,
    ) -> tuple[ResearchProcess, ResearchContract] | None:
        current = process
        was_running = current.state is ProcessState.RUNNING
        if recovery:
            claimed = self._claim_running_recovery(current, at)
            if claimed is None:
                return None
            current = claimed
        try:
            lease = self._lease(current)
            checkpoint = to_plain_json(current.checkpoint)
            sequence = checkpoint.get("blackboard_sequence") if was_running else None
            if sequence is not None and (
                isinstance(sequence, bool)
                or not isinstance(sequence, int)
                or sequence < 0
            ):
                raise ValueError("running checkpoint blackboard sequence is invalid")
            snapshot = self.blackboard.snapshot(
                current.dossier_id,
                sequence_no=sequence,
            )
            if was_running:
                contract = ResearchContract.from_payload(
                    checkpoint.get("research_contract")
                )
            else:
                contract = self.director.plan(
                    current,
                    snapshot,
                    {
                        "stage": "stage_a",
                        "mode": "model_only",
                        "syscall_capabilities": (),
                    },
                )
            if not isinstance(contract, ResearchContract):
                raise TypeError("director must return ResearchContract")
            if contract.dossier_id != current.dossier_id:
                raise ValueError("contract dossier does not match process")
            attempt_number = (
                current.attempts
                if was_running and current.attempts > 0
                else current.attempts + 1
            )
            attempt_id = checkpoint.get("attempt_id")
            if not isinstance(attempt_id, str) or not attempt_id:
                attempt_id = _deterministic_attempt_id(current.id, attempt_number)
            run_id = checkpoint.get("orchestration_run_id")
            if not isinstance(run_id, str) or not run_id:
                run_id = _deterministic_run_id(current.id, attempt_number)
            contract_anchor = _sha256(contract)
            blackboard_anchor = _sha256(snapshot)
            anchored_values = {
                "contract_id": contract.contract_id,
                "contract_anchor": contract_anchor,
                "blackboard_anchor": blackboard_anchor,
                "blackboard_sequence": snapshot.sequence_no,
            }
            if was_running:
                for name, expected in anchored_values.items():
                    existing = checkpoint.get(name)
                    if existing is not None and existing != expected:
                        raise ValueError(f"running checkpoint {name} mismatch")
            context_receipt = checkpoint.get("context_receipt_sha256")
            if not isinstance(context_receipt, str) or not context_receipt:
                context_receipt = _sha256(
                    {
                        "process_id": current.id,
                        "run_id": run_id,
                        "contract_anchor": contract_anchor,
                        "blackboard_anchor": blackboard_anchor,
                    }
                )
            complete_running_checkpoint = was_running and all(
                checkpoint.get(name) is not None and checkpoint.get(name) != ""
                for name in (
                    "attempt_id",
                    "blackboard_anchor",
                    "blackboard_sequence",
                    "checkpoint_sha256",
                    "context_receipt_sha256",
                    "contract_anchor",
                    "contract_id",
                    "orchestration_run_id",
                    "research_contract",
                )
            )
            if complete_running_checkpoint:
                if checkpoint["checkpoint_sha256"] != _running_checkpoint_sha256(
                    checkpoint
                ):
                    raise ValueError("running checkpoint SHA-256 mismatch")
                return current, contract
            checkpoint.update(
                {
                    "attempt_id": attempt_id,
                    "blackboard_anchor": blackboard_anchor,
                    "blackboard_sequence": snapshot.sequence_no,
                    "contract_anchor": contract_anchor,
                    "contract_id": contract.contract_id,
                    "context_receipt_sha256": context_receipt,
                    "orchestration_run_id": run_id,
                    "research_contract": contract.to_payload(),
                    "runtime_claim_id": self.runtime_id,
                    "runtime_claim_expires_at": self._claim_deadline(at),
                    "budget_usage": checkpoint.get(
                        "budget_usage",
                        {
                            "model_cost_usd": 0.0,
                            "compute_cost_usd": 0.0,
                            "wall_seconds": 0,
                        },
                    ),
                }
            )
            checkpoint["checkpoint_sha256"] = _running_checkpoint_sha256(checkpoint)
        except Exception as exc:
            self._terminal_without_receipt(
                current,
                state=ProcessState.FAILED_QUALITY_GATE,
                blocker=f"runtime_preflight:{type(exc).__name__}",
                at=at,
            )
            return None
        try:
            running = self.repository.update_process(
                replace(
                    current,
                    state=ProcessState.RUNNING,
                    autonomy_lease_id=str(getattr(lease, "id")),
                    context_snapshot_id=(
                        f"blackboard:{snapshot.sequence_no}:{blackboard_anchor[:16]}"
                    ),
                    checkpoint=checkpoint,
                    attempts=attempt_number,
                    updated_at=at,
                ),
                expected_version=current.version,
                event_type="runtime.process_running",
                actor_id=self.runtime_id,
                event_payload={
                    "attempt_id": attempt_id,
                    "run_id": run_id,
                    "context_receipt_sha256": context_receipt,
                },
            )
        except ConcurrentProcessUpdate:
            return None
        return running, contract

    def _execute_process(
        self,
        process: ResearchProcess,
        contract: ResearchContract,
        at: str,
    ) -> tuple[ResearchProcess, bool]:
        checkpoint = process.checkpoint
        if contract.allowed_tools:
            return (
                self._terminal_without_receipt(
                    process,
                    state=ProcessState.BLOCKED_TOOL_UNAVAILABLE,
                    blocker="stage_a_tool_contract_rejected",
                    at=at,
                ),
                False,
            )
        open_kwargs = {
            "process": process,
            "contract": contract,
            "run_id": checkpoint["orchestration_run_id"],
            "attempt_id": checkpoint["attempt_id"],
            "contract_anchor": checkpoint["contract_anchor"],
            "blackboard_anchor": checkpoint["blackboard_anchor"],
            "blackboard_sequence": checkpoint["blackboard_sequence"],
            "context_receipt_sha256": checkpoint["context_receipt_sha256"],
            "checkpoint_sha256": checkpoint["checkpoint_sha256"],
        }
        try:
            session = self.orchestrator_factory.open(**open_kwargs)
            if bool(getattr(session, "requires_tools", False)):
                return (
                    self._terminal_without_receipt(
                        process,
                        state=ProcessState.BLOCKED_TOOL_UNAVAILABLE,
                        blocker="stage_a_worker_tool_request_rejected",
                        at=at,
                    ),
                    False,
                )
            receipt = session.execute()
            if not isinstance(receipt, OrchestrationExecutionReceipt):
                raise TypeError("session must return OrchestrationExecutionReceipt")
            expected = {
                "run_id": open_kwargs["run_id"],
                "process_id": process.id,
                "attempt_id": open_kwargs["attempt_id"],
                "contract_id": contract.contract_id,
                "contract_anchor": open_kwargs["contract_anchor"],
                "blackboard_anchor": open_kwargs["blackboard_anchor"],
                "context_receipt_sha256": open_kwargs["context_receipt_sha256"],
                "checkpoint_sha256": open_kwargs["checkpoint_sha256"],
            }
            if any(getattr(receipt, key) != value for key, value in expected.items()):
                raise ValueError("orchestration receipt anchor mismatch")
            if receipt.status not in ORCHESTRATION_STATUS_TO_PROCESS_STATE:
                raise ValueError("unknown orchestration receipt status")
            stored = self.repository.reconcile_orchestration_receipt(
                process_id=process.id,
                expected_version=process.version,
                receipt=receipt,
                reconciled_at=at,
            )
            return stored, True
        except ConcurrentProcessUpdate:
            return self.repository.get_process(process.id), False
        except (TypeError, ValueError, StoredMicrokernelDataError) as exc:
            current = self.repository.get_process(process.id)
            if current.state is ProcessState.RUNNING:
                current = self._terminal_without_receipt(
                    current,
                    state=ProcessState.FAILED_QUALITY_GATE,
                    blocker=f"invalid_orchestration_receipt:{type(exc).__name__}",
                    at=at,
                )
            return current, True
        except Exception as exc:
            current = self.repository.get_process(process.id)
            if current.state is ProcessState.RUNNING:
                current = self._terminal_without_receipt(
                    current,
                    state=ProcessState.BLOCKED_UNKNOWN_EXTERNAL_OUTCOME,
                    blocker=f"reconcile_orchestration_outcome:{type(exc).__name__}",
                    at=at,
                )
            return current, True

    @staticmethod
    def _record_result(
        process: ResearchProcess,
        executed: bool,
        executed_ids: list[str],
        blocked_ids: list[str],
        deferred_ids: list[str],
    ) -> None:
        if executed:
            executed_ids.append(process.id)
        if process.state in _BLOCKED_STATES:
            blocked_ids.append(process.id)
        elif process.state is ProcessState.DEFERRED_BUDGET:
            deferred_ids.append(process.id)

    def tick(self, limit: int = 1) -> KernelTickResult:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ValueError("limit must be a positive integer")
        executed_ids: list[str] = []
        blocked_ids: list[str] = []
        deferred_ids: list[str] = []
        conflict_ids: list[str] = []
        slots = limit

        active = self.repository.list_active_recovery_processes(
            limit=limit,
            states=(ProcessState.RUNNING, ProcessState.WAITING_FOR_LEASE),
        )
        for candidate in active:
            if slots <= 0:
                break
            at = self.now()
            prepared = self._prepare_running(candidate, recovery=True, at=at)
            if prepared is None:
                current = self.repository.get_process(candidate.id)
                if current.state in {
                    ProcessState.RUNNING,
                    ProcessState.WAITING_FOR_LEASE,
                }:
                    conflict_ids.append(candidate.id)
                else:
                    self._record_result(
                        current,
                        False,
                        executed_ids,
                        blocked_ids,
                        deferred_ids,
                    )
                    slots -= 1
                continue
            process, contract = prepared
            stored, executed = self._execute_process(process, contract, at)
            self._record_result(
                stored, executed, executed_ids, blocked_ids, deferred_ids
            )
            slots -= 1

        while slots > 0:
            at = self.now()
            decision = self.scheduler.next_process(now=at)
            candidate = decision.process
            if candidate is None:
                break
            claimed = self._claim_queued(candidate, at)
            if claimed is None:
                conflict_ids.append(candidate.id)
                continue
            prepared = self._prepare_running(claimed, recovery=False, at=at)
            if prepared is None:
                current = self.repository.get_process(claimed.id)
                self._record_result(
                    current, False, executed_ids, blocked_ids, deferred_ids
                )
                slots -= 1
                continue
            process, contract = prepared
            stored, executed = self._execute_process(process, contract, at)
            self._record_result(
                stored, executed, executed_ids, blocked_ids, deferred_ids
            )
            slots -= 1

        return KernelTickResult(
            executed_process_ids=tuple(dict.fromkeys(executed_ids)),
            blocked_process_ids=tuple(dict.fromkeys(blocked_ids)),
            deferred_process_ids=tuple(dict.fromkeys(deferred_ids)),
            conflict_process_ids=tuple(dict.fromkeys(conflict_ids)),
        )


__all__ = [
    "ExistingResearchOrchestrationSession",
    "ExistingResearchOrchestratorFactory",
    "KernelTickResult",
    "MicrokernelRuntime",
    "OrchestrationExecutionReceipt",
    "OrchestrationSession",
    "OrchestratorFactory",
    "ResearchDirector",
]
