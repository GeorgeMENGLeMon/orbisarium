from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from getinfo.harness.blackboard import ResearchBlackboard
from getinfo.harness.contracts import (
    EvaluationDecision,
    Observation,
    OrchestrationResult,
    ResearchContract,
    TERMINAL_RESEARCH_STATUSES,
    TaskGraph,
    TaskNode,
)
from getinfo.microkernel.autonomy import LeaseBroker
from getinfo.microkernel.models import (
    ORCHESTRATION_STATUS_TO_PROCESS_STATE,
    PriorityVector,
    ProcessBudget,
    ProcessState,
    ResearchProcess,
)
from getinfo.microkernel.repository import SQLMicrokernelRepository
from getinfo.microkernel.scheduler import ResearchScheduler
from getinfo.microkernel.state_machine import validate_process_transition
from getinfo.storage.migration_runner import apply_migrations

# Task 5 owns this runtime/bridge contract and keeps the tests at the outer
# process boundary rather than inventing a second worker framework.
from getinfo.microkernel.runtime import (
    ExistingResearchOrchestrationSession,
    ExistingResearchOrchestratorFactory,
    KernelTickResult,
    MicrokernelRuntime,
    OrchestrationExecutionReceipt,
    ResearchDirector,
    _sha256 as _runtime_sha256,
)
from getinfo.pipeline.microkernel_bridge import (
    BridgeSubmissionResult,
    MicrokernelBridgeContext,
    submit_contract_step_to_microkernel,
)


NOW = "2026-07-19T12:00:00Z"


def _priority() -> PriorityVector:
    return PriorityVector(
        expected_information_gain=0.9,
        personal_research_relevance=0.8,
        scientific_or_strategic_impact=0.9,
        urgency=0.7,
        evidence_gap_value=0.8,
        expected_cost_and_risk=0.2,
    )


def _process(
    process_id: str = "process_1",
    *,
    dossier_id: str = "dossier_1",
    state: ProcessState = ProcessState.QUEUED,
    attempts: int = 0,
    checkpoint: Mapping[str, Any] | None = None,
    result_refs: tuple[str, ...] = (),
    blockers: tuple[str, ...] = (),
    autonomy_lease_id: str | None = None,
) -> ResearchProcess:
    return ResearchProcess.create(
        process_id=process_id,
        dossier_id=dossier_id,
        process_type="research_invention.mine",
        objective="Explain and test the new research signal.",
        priority=_priority(),
        budget=ProcessBudget(
            max_model_cost_usd=5.0,
            max_compute_cost_usd=1.0,
            max_wall_seconds=600,
        ),
        state=state,
        attempts=attempts,
        checkpoint=dict(checkpoint or {}),
        result_refs=result_refs,
        blockers=blockers,
        autonomy_lease_id=autonomy_lease_id,
        created_at=NOW,
        updated_at=NOW,
    )


def _contract(*, allowed_tools: tuple[str, ...] = ()) -> ResearchContract:
    return ResearchContract(
        contract_id="contract_1",
        dossier_id="dossier_1",
        objective="Explain and test the new research signal.",
        task_type="research_invention",
        output_schema=("research_problem", "experiment_blueprint"),
        required_evidence_ids=("evidence_1",),
        allowed_tools=allowed_tools,
        max_depth=0,
        max_tasks=1,
    )


def _orchestration_result(
    *,
    status: str = "completed_validated",
    blockers: tuple[str, ...] = (),
) -> OrchestrationResult:
    node = TaskNode(
        task_id="task_contract_1",
        dossier_id="dossier_1",
        objective="Explain and test the new research signal.",
        task_type="research_invention",
        evidence_ids=("evidence_1",),
    )
    return OrchestrationResult(
        status=status,
        task_graph=TaskGraph("graph_contract_1", "dossier_1", (node,)),
        worker_outputs=(),
        context_envelopes=(),
        evaluation_decisions=(EvaluationDecision(status, blockers),),
        cumulative_model_cost_usd=0.0,
        blackboard_sequence=1,
    )


class _FakeDirector:
    """A director fake with the real Task 5 planning boundary, not a second runtime."""

    def __init__(self, contract: ResearchContract) -> None:
        self.contract = contract
        self.calls: list[tuple[str, int]] = []

    def plan(
        self,
        process: ResearchProcess,
        dossier_snapshot: object,
        capability_inventory: object,
    ) -> ResearchContract:
        del dossier_snapshot, capability_inventory
        self.calls.append((process.id, process.attempts))
        return self.contract


class _FakeSession:
    def __init__(
        self,
        *,
        receipt_factory: Callable[..., OrchestrationExecutionReceipt],
        open_kwargs: Mapping[str, Any],
    ) -> None:
        self._receipt_factory = receipt_factory
        self._open_kwargs = dict(open_kwargs)
        self.calls = 0

    def execute(self) -> OrchestrationExecutionReceipt:
        self.calls += 1
        return self._receipt_factory(**self._open_kwargs)


class _FakeOrchestratorFactory:
    """Models the existing process-scoped session requirement.

    A runtime must open a new session per process/run, then call execute exactly
    once. The fake intentionally does not create a second planner or worker API.
    """

    def __init__(self, receipt_factory: Callable[..., OrchestrationExecutionReceipt]) -> None:
        self.receipt_factory = receipt_factory
        self.open_calls: list[dict[str, Any]] = []
        self.sessions: list[_FakeSession] = []

    def open(self, **kwargs: Any) -> _FakeSession:
        self.open_calls.append(dict(kwargs))
        session = _FakeSession(
            receipt_factory=self.receipt_factory,
            open_kwargs=kwargs,
        )
        self.sessions.append(session)
        return session

    @property
    def execution_count(self) -> int:
        return sum(session.calls for session in self.sessions)


class _ToolRequestSession:
    requires_tools = True

    def __init__(self) -> None:
        self.calls = 0

    def execute(self) -> OrchestrationExecutionReceipt:
        self.calls += 1
        raise AssertionError("tool-bearing session must not execute")


class _ToolRequestFactory:
    def __init__(self) -> None:
        self.session = _ToolRequestSession()

    def open(self, **_kwargs: Any) -> _ToolRequestSession:
        return self.session


class _CrashBeforeModelSession:
    requires_tools = False

    def execute(self) -> OrchestrationExecutionReceipt:
        raise SystemExit("simulated crash after running checkpoint")


class _CrashBeforeModelFactory:
    def open(self, **_kwargs: Any) -> _CrashBeforeModelSession:
        return _CrashBeforeModelSession()


def _receipt_factory(
    *,
    status: str = "completed_validated",
    result_refs: tuple[str, ...] = ("orchestration:run_1",),
    blockers: tuple[str, ...] = (),
    trusted_model_cost_usd: float = 0.25,
    measured_wall_seconds: int = 4,
    mutate: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> Callable[..., OrchestrationExecutionReceipt]:
    def build(**open_kwargs: Any) -> OrchestrationExecutionReceipt:
        contract = open_kwargs["contract"]
        process = open_kwargs["process"]
        values: dict[str, Any] = {
            "run_id": open_kwargs["run_id"],
            "process_id": process.id,
            "attempt_id": open_kwargs["attempt_id"],
            "contract_anchor": open_kwargs["contract_anchor"],
            "blackboard_anchor": open_kwargs["blackboard_anchor"],
            "context_receipt_sha256": open_kwargs["context_receipt_sha256"],
            "checkpoint_sha256": open_kwargs["checkpoint_sha256"],
            "provider_receipt_ids": ("provider:receipt_1",),
            "gateway_receipt_ids": ("gateway:receipt_1",),
            "trusted_model_cost_usd": trusted_model_cost_usd,
            "measured_wall_seconds": measured_wall_seconds,
            "status": status,
            "result_refs": result_refs,
            "blockers": blockers,
            "orchestration_result": _orchestration_result(
                status=status,
                blockers=blockers,
            ),
            "contract_id": contract.contract_id,
        }
        if mutate is not None:
            values = mutate(values)
        return OrchestrationExecutionReceipt(**values)

    return build


@pytest.fixture
def connection() -> sqlite3.Connection:
    value = sqlite3.connect(":memory:", check_same_thread=False)
    value.row_factory = sqlite3.Row
    value.execute("PRAGMA foreign_keys = ON")
    value.execute("PRAGMA busy_timeout = 10000")
    apply_migrations(value)
    try:
        yield value
    finally:
        value.close()


@pytest.fixture
def repository(connection: sqlite3.Connection) -> SQLMicrokernelRepository:
    return SQLMicrokernelRepository(connection, dialect="sqlite")


@pytest.fixture
def blackboard(tmp_path: Path) -> ResearchBlackboard:
    value = ResearchBlackboard(tmp_path / "blackboard")
    value.append_observation(
        Observation(
            dossier_id="dossier_1",
            observation_id="observation_1",
            evidence_ids=("evidence_1",),
            chunk_id="chunk_1",
            text="A grounded source document chunk for the research process.",
            source_ref="source_document:1",
        )
    )
    return value


def _runtime(
    repository: SQLMicrokernelRepository,
    blackboard: ResearchBlackboard,
    *,
    contract: ResearchContract | None = None,
    receipt_factory: Callable[..., OrchestrationExecutionReceipt] | None = None,
) -> tuple[MicrokernelRuntime, _FakeDirector, _FakeOrchestratorFactory]:
    director = _FakeDirector(contract or _contract())
    factory = _FakeOrchestratorFactory(receipt_factory or _receipt_factory())
    runtime = MicrokernelRuntime(
        repository=repository,
        scheduler=ResearchScheduler(repository),
        lease_broker=LeaseBroker(
            repository,
            now=lambda: NOW,
            privacy_scopes=("public",),
        ),
        director=director,
        orchestrator_factory=factory,
        blackboard=blackboard,
        now=lambda: NOW,
    )
    return runtime, director, factory


def test_unknown_external_outcome_is_explicit_blocked_state_and_needs_reconciliation() -> None:
    assert (
        ProcessState.BLOCKED_UNKNOWN_EXTERNAL_OUTCOME.value
        == "blocked_unknown_external_outcome"
    )
    assert validate_process_transition(
        ProcessState.RUNNING,
        ProcessState.BLOCKED_UNKNOWN_EXTERNAL_OUTCOME,
    ).allowed
    assert not validate_process_transition(
        ProcessState.BLOCKED_UNKNOWN_EXTERNAL_OUTCOME,
        ProcessState.QUEUED,
    ).allowed
    assert validate_process_transition(
        ProcessState.BLOCKED_UNKNOWN_EXTERNAL_OUTCOME,
        ProcessState.QUEUED,
        blocker_cleared=True,
    ).allowed


def test_noncompleted_process_cannot_hold_result_refs() -> None:
    with pytest.raises(ValueError, match="result_refs.*completed"):
        _process(result_refs=("orchestration:not_terminal",))


def test_terminal_orchestration_status_authority_is_centralized() -> None:
    assert set(ORCHESTRATION_STATUS_TO_PROCESS_STATE) == set(
        TERMINAL_RESEARCH_STATUSES
    )
    assert len(set(ORCHESTRATION_STATUS_TO_PROCESS_STATE.values())) == len(
        ORCHESTRATION_STATUS_TO_PROCESS_STATE
    )


def test_existing_session_rejects_frozen_blackboard_anchor_before_model_call(
    blackboard: ResearchBlackboard,
) -> None:
    class CountingOrchestrator:
        def __init__(self) -> None:
            self.blackboard = blackboard
            self.worker_program = type("Program", (), {"tool_requests": ()})()
            self.calls = 0

        def execute(self, *_args: Any, **_kwargs: Any) -> OrchestrationResult:
            self.calls += 1
            return _orchestration_result()

    orchestrator = CountingOrchestrator()
    session = ExistingResearchOrchestrationSession(
        orchestrator=orchestrator,
        process=_process(),
        contract=_contract(),
        run_id="run_1",
        attempt_id="attempt_1",
        contract_anchor=_runtime_sha256(_contract()),
        blackboard_anchor="not_the_frozen_snapshot_anchor",
        blackboard_sequence=1,
        context_receipt_sha256="context_anchor",
        checkpoint_sha256="checkpoint_anchor",
    )

    with pytest.raises(ValueError, match="blackboard anchor"):
        session.execute()
    assert orchestrator.calls == 0


def test_execution_receipt_requires_all_trusted_lifecycle_anchors() -> None:
    receipt = OrchestrationExecutionReceipt(
        run_id="run_1",
        process_id="process_1",
        attempt_id="attempt_1",
        contract_id="contract_1",
        contract_anchor="contract_sha",
        blackboard_anchor="blackboard_sha",
        context_receipt_sha256="context_sha",
        checkpoint_sha256="checkpoint_sha",
        provider_receipt_ids=("provider:receipt_1",),
        gateway_receipt_ids=("gateway:receipt_1",),
        trusted_model_cost_usd=0.25,
        measured_wall_seconds=4,
        status="completed_validated",
        result_refs=("orchestration:run_1",),
        blockers=(),
        orchestration_result=_orchestration_result(),
    )

    assert receipt.run_id == "run_1"
    assert receipt.process_id == "process_1"
    assert receipt.attempt_id == "attempt_1"
    assert receipt.trusted_model_cost_usd == 0.25
    assert receipt.measured_wall_seconds == 4
    with pytest.raises(ValueError, match="checkpoint|anchor|required"):
        replace(receipt, checkpoint_sha256="")


def test_existing_orchestrator_factory_rejects_cross_process_instance_sharing() -> None:
    class BareOrchestrator:
        pass

    bare_orchestrator = BareOrchestrator()
    factory = ExistingResearchOrchestratorFactory(
        lambda **_kwargs: bare_orchestrator
    )
    common = {
        "contract": _contract(),
        "run_id": "run_1",
        "attempt_id": "attempt_1",
        "contract_anchor": "contract_sha",
        "blackboard_anchor": "blackboard_sha",
        "blackboard_sequence": 1,
        "context_receipt_sha256": "context_sha",
        "checkpoint_sha256": "checkpoint_sha",
    }

    factory.open(process=_process("process_1"), **common)
    with pytest.raises(ValueError, match="cannot be shared"):
        factory.open(
            process=_process("process_2"),
            **{**common, "run_id": "run_2", "attempt_id": "attempt_2"},
        )


def test_runtime_maps_validated_model_only_result_and_persists_exact_refs(
    repository: SQLMicrokernelRepository,
    blackboard: ResearchBlackboard,
) -> None:
    process = repository.create_process(_process())
    runtime, director, factory = _runtime(repository, blackboard)

    result = runtime.tick(limit=1)

    stored = repository.get_process(process.id)
    assert isinstance(result, KernelTickResult)
    assert result.executed_process_ids == (process.id,)
    assert stored.state is ProcessState.COMPLETED_VALIDATED
    assert stored.result_refs == ("orchestration:run_1",)
    assert stored.blockers == ()
    assert stored.attempts == 1
    assert director.calls == [(process.id, 0)]
    assert factory.execution_count == 1
    assert factory.open_calls[0]["process"].id == process.id


def test_runtime_rejects_tool_bearing_contract_before_model_or_tool_call(
    repository: SQLMicrokernelRepository,
    blackboard: ResearchBlackboard,
) -> None:
    process = repository.create_process(_process())
    runtime, _director, factory = _runtime(
        repository,
        blackboard,
        contract=_contract(allowed_tools=("evidence.search",)),
    )

    result = runtime.tick(limit=1)

    stored = repository.get_process(process.id)
    assert result.executed_process_ids == ()
    assert result.blocked_process_ids == (process.id,)
    assert stored.state is ProcessState.BLOCKED_TOOL_UNAVAILABLE
    assert stored.result_refs == ()
    assert factory.execution_count == 0


def test_runtime_rejects_worker_tool_request_before_session_execution(
    repository: SQLMicrokernelRepository,
    blackboard: ResearchBlackboard,
) -> None:
    process = repository.create_process(_process())
    factory = _ToolRequestFactory()
    runtime = MicrokernelRuntime(
        repository=repository,
        scheduler=ResearchScheduler(repository),
        lease_broker=LeaseBroker(
            repository,
            now=lambda: NOW,
            privacy_scopes=("public",),
        ),
        director=_FakeDirector(_contract()),
        orchestrator_factory=factory,
        blackboard=blackboard,
        now=lambda: NOW,
    )

    result = runtime.tick(limit=1)

    stored = repository.get_process(process.id)
    assert result.executed_process_ids == ()
    assert result.blocked_process_ids == (process.id,)
    assert stored.state is ProcessState.BLOCKED_TOOL_UNAVAILABLE
    assert stored.blockers == ("stage_a_worker_tool_request_rejected",)
    assert factory.session.calls == 0


@pytest.mark.parametrize(
    ("orchestrator_status", "expected_state", "blockers"),
    [
        (
            "blocked_model_unavailable",
            ProcessState.BLOCKED_MODEL_UNAVAILABLE,
            ("model_unavailable",),
        ),
        ("blocked_missing_evidence", ProcessState.BLOCKED_MISSING_EVIDENCE, ("evidence_gap",)),
        ("blocked_tool_unavailable", ProcessState.BLOCKED_TOOL_UNAVAILABLE, ("tool_unavailable",)),
        ("failed_quality_gate", ProcessState.FAILED_QUALITY_GATE, ("quality_failure",)),
        ("deferred_budget", ProcessState.DEFERRED_BUDGET, ("budget_exhausted",)),
        (
            "blocked_unknown_external_outcome",
            ProcessState.BLOCKED_UNKNOWN_EXTERNAL_OUTCOME,
            ("reconcile_provider_receipt",),
        ),
    ],
)
def test_runtime_maps_truthful_terminal_statuses_without_promoting_results(
    repository: SQLMicrokernelRepository,
    blackboard: ResearchBlackboard,
    orchestrator_status: str,
    expected_state: ProcessState,
    blockers: tuple[str, ...],
) -> None:
    process = repository.create_process(_process())
    runtime, _director, _factory = _runtime(
        repository,
        blackboard,
        receipt_factory=_receipt_factory(
            status=orchestrator_status,
            result_refs=("orchestration:must_not_promote",),
            blockers=blockers,
        ),
    )

    runtime.tick(limit=1)

    stored = repository.get_process(process.id)
    assert stored.state is expected_state
    assert stored.blockers == blockers
    assert stored.result_refs == ()


@pytest.mark.parametrize(
    ("status", "expected_state", "expected_refs"),
    [
        ("completed_validated", ProcessState.COMPLETED_VALIDATED, ("orchestration:run_1",)),
        ("completed_with_gaps", ProcessState.COMPLETED_WITH_GAPS, ("orchestration:run_1",)),
        ("failed_quality_gate", ProcessState.FAILED_QUALITY_GATE, ()),
    ],
)
def test_only_completed_results_receive_result_refs(
    repository: SQLMicrokernelRepository,
    blackboard: ResearchBlackboard,
    status: str,
    expected_state: ProcessState,
    expected_refs: tuple[str, ...],
) -> None:
    process = repository.create_process(_process())
    runtime, _director, _factory = _runtime(
        repository,
        blackboard,
        receipt_factory=_receipt_factory(status=status),
    )

    runtime.tick(limit=1)

    stored = repository.get_process(process.id)
    assert stored.state is expected_state
    assert stored.result_refs == expected_refs


@pytest.mark.parametrize(
    "mutate",
    [
        lambda values: {**values, "status": "unrecognized_status"},
        lambda values: {**values, "contract_anchor": "wrong_contract_anchor"},
        lambda values: {**values, "context_receipt_sha256": "wrong_context_anchor"},
        lambda values: {**values, "checkpoint_sha256": "wrong_checkpoint_anchor"},
    ],
)
def test_runtime_fails_closed_for_unknown_status_or_receipt_anchor_mismatch(
    repository: SQLMicrokernelRepository,
    blackboard: ResearchBlackboard,
    mutate: Callable[[dict[str, Any]], dict[str, Any]],
) -> None:
    process = repository.create_process(_process())
    runtime, _director, _factory = _runtime(
        repository,
        blackboard,
        receipt_factory=_receipt_factory(mutate=mutate),
    )

    runtime.tick(limit=1)

    stored = repository.get_process(process.id)
    assert stored.state is ProcessState.FAILED_QUALITY_GATE
    assert stored.result_refs == ()
    assert stored.blockers


def test_running_process_resumes_same_run_checkpoint_without_double_charge(
    repository: SQLMicrokernelRepository,
    blackboard: ResearchBlackboard,
) -> None:
    process = repository.create_process(_process())
    director = _FakeDirector(_contract())
    crashing_runtime = MicrokernelRuntime(
        repository=repository,
        scheduler=ResearchScheduler(repository),
        lease_broker=LeaseBroker(
            repository,
            now=lambda: NOW,
            privacy_scopes=("public",),
        ),
        director=director,
        orchestrator_factory=_CrashBeforeModelFactory(),
        blackboard=blackboard,
        now=lambda: NOW,
        runtime_id="runtime_before_charge_recovery",
    )

    with pytest.raises(SystemExit, match="simulated crash"):
        crashing_runtime.tick(limit=1)
    running = repository.get_process(process.id)
    persisted_run_id = running.checkpoint["orchestration_run_id"]
    persisted_attempt_id = running.checkpoint["attempt_id"]

    resume_now = "2026-07-19T12:01:00Z"
    factory = _FakeOrchestratorFactory(_receipt_factory())
    runtime = MicrokernelRuntime(
        repository=repository,
        scheduler=ResearchScheduler(repository),
        lease_broker=LeaseBroker(
            repository,
            now=lambda: resume_now,
            privacy_scopes=("public",),
        ),
        director=director,
        orchestrator_factory=factory,
        blackboard=blackboard,
        now=lambda: resume_now,
        runtime_id="runtime_after_charge_recovery",
    )

    first = runtime.tick(limit=1)
    second = runtime.tick(limit=1)
    stored = repository.get_process(process.id)

    assert first.executed_process_ids == (process.id,)
    assert second.executed_process_ids == ()
    assert factory.execution_count == 1
    assert factory.open_calls[0]["run_id"] == persisted_run_id
    assert factory.open_calls[0]["attempt_id"] == persisted_attempt_id
    assert stored.attempts == 1
    assert stored.checkpoint["budget_usage"]["model_cost_usd"] == 0.25
    assert director.calls == [(process.id, 0)]


def test_running_recovery_reuses_frozen_snapshot_and_does_not_repersist_attempt(
    repository: SQLMicrokernelRepository,
    blackboard: ResearchBlackboard,
) -> None:
    process = repository.create_process(_process())
    director = _FakeDirector(_contract())
    first_runtime = MicrokernelRuntime(
        repository=repository,
        scheduler=ResearchScheduler(repository),
        lease_broker=LeaseBroker(
            repository,
            now=lambda: NOW,
            privacy_scopes=("public",),
        ),
        director=director,
        orchestrator_factory=_CrashBeforeModelFactory(),
        blackboard=blackboard,
        now=lambda: NOW,
        runtime_id="runtime_before_crash",
    )

    with pytest.raises(SystemExit, match="simulated crash"):
        first_runtime.tick(limit=1)
    running = repository.get_process(process.id)
    frozen_sequence = running.checkpoint["blackboard_sequence"]
    blackboard.append_observation(
        Observation(
            dossier_id="dossier_1",
            observation_id="observation_after_crash",
            evidence_ids=("evidence_after_crash",),
            chunk_id="chunk_after_crash",
            text="This observation must not alter the resumed frozen context.",
            source_ref="source_document:after_crash",
        )
    )

    resume_now = "2026-07-19T12:01:00Z"
    resumed_factory = _FakeOrchestratorFactory(_receipt_factory())
    resumed_runtime = MicrokernelRuntime(
        repository=repository,
        scheduler=ResearchScheduler(repository),
        lease_broker=LeaseBroker(
            repository,
            now=lambda: resume_now,
            privacy_scopes=("public",),
        ),
        director=director,
        orchestrator_factory=resumed_factory,
        blackboard=blackboard,
        now=lambda: resume_now,
        runtime_id="runtime_after_crash",
    )
    result = resumed_runtime.tick(limit=1)
    stored = repository.get_process(process.id)
    events = repository.list_events(process.id)

    assert result.executed_process_ids == (process.id,)
    assert stored.state is ProcessState.COMPLETED_VALIDATED
    assert stored.attempts == 1
    assert stored.checkpoint["blackboard_sequence"] == frozen_sequence
    assert sum(event.event_type == "runtime.process_running" for event in events) == 1
    assert director.calls == [(process.id, 0)]


def test_active_recovery_listing_is_bounded_and_precedes_new_queue_work(
    repository: SQLMicrokernelRepository,
) -> None:
    for index, state in enumerate(
        (
            ProcessState.RUNNING,
            ProcessState.WAITING_FOR_EVIDENCE,
            ProcessState.WAITING_FOR_CHILD,
            ProcessState.WAITING_FOR_LEASE,
            ProcessState.RUNNING,
        ),
        start=1,
    ):
        repository.create_process(_process(f"active_{index}", state=state))
    repository.create_process(_process("queued_1", state=ProcessState.QUEUED))

    active = repository.list_active_recovery_processes(limit=3)

    assert len(active) == 3
    assert all(
        process.state
        in {
            ProcessState.RUNNING,
            ProcessState.WAITING_FOR_EVIDENCE,
            ProcessState.WAITING_FOR_CHILD,
            ProcessState.WAITING_FOR_LEASE,
        }
        for process in active
    )
    assert "queued_1" not in {process.id for process in active}


def test_waiting_for_lease_recovery_precedes_new_queue_work(
    repository: SQLMicrokernelRepository,
    blackboard: ResearchBlackboard,
) -> None:
    waiting = repository.create_process(
        _process("process_waiting", state=ProcessState.WAITING_FOR_LEASE)
    )
    queued = repository.create_process(
        _process("process_queued", state=ProcessState.QUEUED)
    )
    runtime, _director, factory = _runtime(repository, blackboard)

    result = runtime.tick(limit=1)

    assert result.executed_process_ids == (waiting.id,)
    assert repository.get_process(waiting.id).state is ProcessState.COMPLETED_VALIDATED
    assert repository.get_process(queued.id).state is ProcessState.QUEUED
    assert factory.execution_count == 1


def test_terminal_reconciliation_is_atomic_and_idempotent(
    repository: SQLMicrokernelRepository,
    blackboard: ResearchBlackboard,
) -> None:
    process = repository.create_process(_process())
    runtime, _director, _factory = _runtime(repository, blackboard)

    runtime.tick(limit=1)
    first = repository.get_process(process.id)
    first_events = repository.list_events(process.id)
    runtime.tick(limit=1)
    second = repository.get_process(process.id)
    second_events = repository.list_events(process.id)

    assert first.state is ProcessState.COMPLETED_VALIDATED
    assert first.result_refs == ("orchestration:run_1",)
    assert first.blockers == ()
    assert first.checkpoint["budget_usage"] == {
        "model_cost_usd": 0.25,
        "compute_cost_usd": 0.0,
        "wall_seconds": 4,
    }
    assert first.checkpoint["orchestration_receipt"]["run_id"] == "run_1"
    assert any(event.event_type == "orchestration.receipt_reconciled" for event in first_events)
    assert second == first
    assert second_events == first_events


def _bridge_context(
    repository: SQLMicrokernelRepository,
    *,
    dossier_ids: tuple[str, ...] = ("dossier_1",),
) -> MicrokernelBridgeContext:
    return MicrokernelBridgeContext(
        repository=repository,
        contract_id="daily-heavy-contract",
        resolve_dossier_ids=lambda _step: dossier_ids,
        priority=_priority(),
        budget=ProcessBudget(
            max_model_cost_usd=5.0,
            max_compute_cost_usd=1.0,
            max_wall_seconds=600,
        ),
        now=lambda: NOW,
    )


def _bridge_step(
    *,
    step_type: str = "research_invention.mine",
    input_payload: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "id": "invention-step",
        "type": step_type,
        "topic_id": "topic_1",
        "input": dict(input_payload or {"signal_id": "signal_1"}),
    }


def test_bridge_accepts_only_the_cognitive_kernel_whitelist(
    repository: SQLMicrokernelRepository,
) -> None:
    context = _bridge_context(repository)
    managed = (
        "research_expansion.mine",
        "research_invention.mine",
        "exploration.execute",
        "daily_heavy.analyze",
        "experiment.run",
        "golden_dossier.materialize",
    )
    for step_type in managed:
        result = submit_contract_step_to_microkernel(_bridge_step(step_type=step_type), context)
        assert isinstance(result, BridgeSubmissionResult)
        assert result.status == "queued"
        assert result.completed is False
        assert len(result.process_ids) == 1

    ignored = submit_contract_step_to_microkernel(
        _bridge_step(step_type="collector.official_sources"),
        context,
    )
    assert ignored.status == "not_microkernel_managed"
    assert ignored.completed is False
    assert ignored.process_ids == ()


def test_bridge_requires_exactly_one_dossier_and_never_picks_one_arbitrarily(
    repository: SQLMicrokernelRepository,
) -> None:
    result = submit_contract_step_to_microkernel(
        _bridge_step(),
        _bridge_context(repository, dossier_ids=("dossier_1", "dossier_2")),
    )

    assert result.status == "rejected_ambiguous_dossier"
    assert result.completed is False
    assert result.process_ids == ()
    assert repository.list_runnable_processes(limit=10) == []


@pytest.mark.parametrize(
    ("dossier_resolution", "expected_status"),
    [
        (("dossier_1", ""), "rejected_invalid_dossier_resolution"),
        (("dossier_1", None), "rejected_invalid_dossier_resolution"),
        (("dossier_1", "dossier_1"), "rejected_ambiguous_dossier"),
        ("dossier_1", "rejected_invalid_dossier_resolution"),
    ],
)
def test_bridge_rejects_every_malformed_or_multi_entry_dossier_resolution(
    repository: SQLMicrokernelRepository,
    dossier_resolution: object,
    expected_status: str,
) -> None:
    context = MicrokernelBridgeContext(
        repository=repository,
        contract_id="daily-heavy-contract",
        resolve_dossier_ids=lambda _step: dossier_resolution,  # type: ignore[return-value]
        priority=_priority(),
        budget=ProcessBudget(
            max_model_cost_usd=5.0,
            max_compute_cost_usd=1.0,
            max_wall_seconds=600,
        ),
        now=lambda: NOW,
    )

    result = submit_contract_step_to_microkernel(_bridge_step(), context)

    assert result.status == expected_status
    assert result.process_ids == ()
    assert repository.list_runnable_processes(limit=10) == []


def test_bridge_identity_is_idempotent_but_changes_for_changed_input(
    repository: SQLMicrokernelRepository,
) -> None:
    context = _bridge_context(repository)
    first = submit_contract_step_to_microkernel(_bridge_step(), context)
    repeated = submit_contract_step_to_microkernel(_bridge_step(), context)
    changed = submit_contract_step_to_microkernel(
        _bridge_step(input_payload={"signal_id": "signal_2"}),
        context,
    )

    assert first.status == repeated.status == changed.status == "queued"
    assert first.completed is repeated.completed is changed.completed is False
    assert first.process_ids == repeated.process_ids
    assert first.process_ids != changed.process_ids
    assert len(repository.list_runnable_processes(limit=10)) == 2


def test_bridge_queued_response_cannot_be_misreported_as_research_completion(
    repository: SQLMicrokernelRepository,
) -> None:
    result = submit_contract_step_to_microkernel(_bridge_step(), _bridge_context(repository))

    assert result.status == "queued"
    assert result.completed is False
    assert result.research_status is None
    assert result.result_refs == ()
    process = repository.get_process(result.process_ids[0])
    assert process.state is ProcessState.QUEUED
    assert process.result_refs == ()


def test_two_runtime_instances_cas_claim_one_process_before_any_model_call(
    tmp_path: Path,
    blackboard: ResearchBlackboard,
) -> None:
    database = tmp_path / "runtime-race.sqlite"
    connection_a = sqlite3.connect(database, timeout=10.0, check_same_thread=False)
    connection_b = sqlite3.connect(database, timeout=10.0, check_same_thread=False)
    for connection in (connection_a, connection_b):
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
    apply_migrations(connection_a)
    repo_a = SQLMicrokernelRepository(connection_a, dialect="sqlite")
    repo_b = SQLMicrokernelRepository(connection_b, dialect="sqlite")
    process = repo_a.create_process(_process())
    barrier = threading.Barrier(2)
    calls: list[str] = []

    def receipt_factory(**kwargs: Any) -> OrchestrationExecutionReceipt:
        calls.append(str(kwargs["run_id"]))
        return _receipt_factory()(**kwargs)

    runtime_a, _director_a, _factory_a = _runtime(
        repo_a,
        blackboard,
        receipt_factory=receipt_factory,
    )
    runtime_b, _director_b, _factory_b = _runtime(
        repo_b,
        blackboard,
        receipt_factory=receipt_factory,
    )

    def run(runtime: MicrokernelRuntime) -> KernelTickResult:
        barrier.wait()
        return runtime.tick(limit=1)

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = tuple(pool.map(run, (runtime_a, runtime_b)))
        stored = repo_a.get_process(process.id)
    finally:
        connection_a.close()
        connection_b.close()

    assert sum(result.executed_process_ids == (process.id,) for result in results) == 1
    assert len(calls) == 1
    assert stored.state is ProcessState.COMPLETED_VALIDATED
