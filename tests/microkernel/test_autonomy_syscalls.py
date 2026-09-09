from __future__ import annotations

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest

from getinfo.microkernel.autonomy import (
    BREAK_GLASS_CAPABILITIES,
    FRONTIER_CAPABILITIES,
    Capability,
    LeaseBroker,
    PrivilegeAmplificationError,
)
from getinfo.microkernel.models import (
    LeaseState,
    PriorityVector,
    ProcessBudget,
    ProcessState,
    ResearchProcess,
)
from getinfo.microkernel.repository import SQLMicrokernelRepository
from getinfo.microkernel.syscalls import (
    NetworkArgumentsSchema,
    ResourceUsage,
    SyscallAmbiguousOutcome,
    SyscallBroker,
    SyscallDeterministicFailure,
    SyscallHandler,
    SyscallInFlightError,
    SyscallOutcomePersistenceError,
    SyscallPolicyError,
    SyscallRecoveryRequired,
    SyscallRequest,
    SyscallResult,
    UntargetedArgumentsSchema,
)
from getinfo.storage.migration_runner import apply_migrations


NOW = "2026-07-18T00:00:00Z"


def test_task4_public_api_is_exported_from_microkernel_package() -> None:
    import getinfo.microkernel as microkernel

    expected = {
        "AuthorizationDecision",
        "AutonomyProfile",
        "Capability",
        "DriverExecutionContext",
        "LeaseBroker",
        "NetworkArgumentsSchema",
        "NetworkTarget",
        "NormalizedSyscallArguments",
        "PathArgumentsSchema",
        "PrivilegeAmplificationError",
        "ResourceUsage",
        "ServiceArgumentsSchema",
        "SyscallAmbiguousOutcome",
        "SyscallArgumentSchema",
        "SyscallBroker",
        "SyscallDeterministicFailure",
        "SyscallHandler",
        "SyscallOutcomePersistenceError",
        "SyscallPolicyError",
        "SyscallReceipt",
        "SyscallRecoveryRequired",
        "SyscallRequest",
        "SyscallResult",
        "TargetKind",
        "UntargetedArgumentsSchema",
    }

    assert expected <= set(microkernel.__all__)
    for name in expected:
        assert getattr(microkernel, name) is not None


def _priority() -> PriorityVector:
    return PriorityVector(
        expected_information_gain=0.9,
        personal_research_relevance=0.9,
        scientific_or_strategic_impact=0.9,
        urgency=0.8,
        evidence_gap_value=0.8,
        expected_cost_and_risk=0.2,
    )


def _connection(path: Path | None = None) -> sqlite3.Connection:
    connection = sqlite3.connect(path or ":memory:", timeout=10.0, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    apply_migrations(connection)
    return connection


def _frontier_lease(
    repository: SQLMicrokernelRepository,
    *,
    lease_id: str = "lease_1",
    now: str = NOW,
):
    return LeaseBroker(
        repository,
        now=lambda: now,
        id_factory=lambda: lease_id,
        allowed_paths=("/worktrees/golden",),
        allowed_services=("getinfo-worker",),
        allowed_network_scopes=("openai.com",),
        privacy_scopes=("public", "private_personalized"),
    ).issue_frontier_lease(
        principal="research_director",
        purpose="golden boot",
        dossier_ids=("dossier_1",),
        rollback_anchor="git:abc123",
        max_model_cost_usd=5.0,
        max_compute_cost_usd=2.0,
        max_wall_seconds=7200,
    )


def _running_process(lease_id: str = "lease_1") -> ResearchProcess:
    return ResearchProcess.create(
        process_id="process_1",
        dossier_id="dossier_1",
        process_type="deep_research",
        objective="Investigate the signal.",
        state=ProcessState.RUNNING,
        priority=_priority(),
        budget=ProcessBudget(
            max_model_cost_usd=5.0,
            max_compute_cost_usd=2.0,
            max_wall_seconds=7200,
        ),
        autonomy_lease_id=lease_id,
        context_snapshot_id="context_1",
        checkpoint={
            "context_receipt_sha256": "ctx_sha",
            "budget_usage": {
                "model_cost_usd": 0.0,
                "compute_cost_usd": 0.0,
                "wall_seconds": 0,
            },
        },
        created_at=NOW,
        updated_at=NOW,
    )


def _request(*, request_id: str = "request_1") -> SyscallRequest:
    return SyscallRequest(
        request_id=request_id,
        process_id="process_1",
        lease_id="lease_1",
        dossier_id="dossier_1",
        context_receipt_sha256="ctx_sha",
        capability=Capability.CONTEXT_REQUEST,
        operation="context.inspect",
        arguments={"query": "agent runtime"},
        estimated_usage=ResourceUsage(
            model_cost_usd=0.5,
            compute_cost_usd=0.0,
            wall_seconds=10,
        ),
    )


def _broker(
    repository: SQLMicrokernelRepository,
    handler,
    *,
    now=lambda: NOW,
    monotonic=None,
) -> SyscallBroker:
    broker_kwargs = {"now": now}
    if monotonic is not None:
        broker_kwargs["monotonic"] = monotonic
    broker = SyscallBroker(repository, **broker_kwargs)

    def invoke(arguments, _context):
        return handler(arguments)

    broker.register(
        SyscallHandler(
            operation="context.inspect",
            required_capability=Capability.CONTEXT_REQUEST,
            argument_schema=UntargetedArgumentsSchema(
                allowed_fields=("query",),
            ),
            invoke=invoke,
        )
    )
    return broker


def test_capability_sets_match_frontier_and_break_glass_contract() -> None:
    assert {capability.value for capability in FRONTIER_CAPABILITIES} == {
        "network.search",
        "network.fetch",
        "browser.public",
        "workspace.read",
        "workspace.write",
        "code.execute",
        "experiment.execute",
        "service.restart.allowlisted",
        "source.candidate.write",
        "artifact.publish.private",
        "system.patch.staging",
        "system.rollback",
        "workflow.spawn",
        "context.request",
    }
    assert {capability.value for capability in BREAK_GLASS_CAPABILITIES} == {
        "secret.export",
        "database.destructive",
        "cloud.provision.paid",
        "public.publish",
        "evidence.delete.immutable",
        "production.deploy.irreversible",
    }


def test_frontier_lease_persists_and_never_grants_break_glass() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    lease = _frontier_lease(repository)

    assert repository.get_lease(lease.id) == lease
    assert set(lease.allowed_capabilities) == {
        capability.value for capability in FRONTIER_CAPABILITIES
    }
    broker = LeaseBroker(repository, now=lambda: NOW)
    for capability in BREAK_GLASS_CAPABILITIES:
        decision = broker.authorize(
            lease,
            capability=capability,
            dossier_id="dossier_1",
        )
        assert decision.allowed is False
        assert decision.reason == "break_glass_required"


@pytest.mark.parametrize("capability", tuple(BREAK_GLASS_CAPABILITIES))
def test_frontier_lease_refuses_to_issue_break_glass(capability: Capability) -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    broker = LeaseBroker(repository, now=lambda: NOW)

    with pytest.raises(PrivilegeAmplificationError, match="break_glass_required"):
        broker.issue_frontier_lease(
            principal="research_director",
            purpose="must fail closed",
            dossier_ids=("dossier_1",),
            rollback_anchor=None,
            max_model_cost_usd=1.0,
            max_compute_cost_usd=0.0,
            max_wall_seconds=60,
            capabilities=(capability,),
        )


def test_frontier_lease_expiry_is_bounded_by_requested_and_wall_duration() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    broker = LeaseBroker(repository, now=lambda: NOW, id_factory=lambda: "lease_short")
    requested = broker.issue_frontier_lease(
        principal="director",
        purpose="short request",
        dossier_ids=("dossier_1",),
        rollback_anchor="git:abc123",
        max_model_cost_usd=1.0,
        max_compute_cost_usd=0.0,
        max_wall_seconds=600,
        expires_at="2026-07-18T00:02:00Z",
    )
    assert requested.expires_at == "2026-07-18T00:02:00Z"

    wall_broker = LeaseBroker(
        repository,
        now=lambda: NOW,
        id_factory=lambda: "lease_wall",
    )
    wall = wall_broker.issue_frontier_lease(
        principal="director",
        purpose="wall bound",
        dossier_ids=("dossier_1",),
        rollback_anchor="git:abc123",
        max_model_cost_usd=1.0,
        max_compute_cost_usd=0.0,
        max_wall_seconds=60,
        expires_at="2026-07-18T00:10:00Z",
    )
    assert wall.expires_at == "2026-07-18T00:01:00Z"


def test_authorization_uses_real_path_and_hostname_boundaries(tmp_path: Path) -> None:
    root = tmp_path / "allowed"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "escape").symlink_to(outside, target_is_directory=True)
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    lease = LeaseBroker(
        repository,
        now=lambda: NOW,
        allowed_paths=(str(root),),
        allowed_network_scopes=("openai.com",),
    ).issue_frontier_lease(
        principal="research_director",
        purpose="boundary test",
        dossier_ids=("dossier_1",),
        rollback_anchor="git:abc123",
        max_model_cost_usd=1.0,
        max_compute_cost_usd=0.0,
        max_wall_seconds=60,
    )
    broker = LeaseBroker(repository, now=lambda: NOW)

    assert broker.authorize(
        lease,
        capability=Capability.WORKSPACE_WRITE,
        dossier_id="dossier_1",
        target=str(root / "ok.py"),
    ).allowed
    assert not broker.authorize(
        lease,
        capability=Capability.WORKSPACE_WRITE,
        dossier_id="dossier_1",
        target=str(root) + "-evil/file.py",
    ).allowed
    assert not broker.authorize(
        lease,
        capability=Capability.WORKSPACE_WRITE,
        dossier_id="dossier_1",
        target=str(root / "escape" / "file.py"),
    ).allowed
    assert broker.authorize(
        lease,
        capability=Capability.NETWORK_FETCH,
        dossier_id="dossier_1",
        network_target="api.openai.com",
    ).allowed
    assert not broker.authorize(
        lease,
        capability=Capability.NETWORK_FETCH,
        dossier_id="dossier_1",
        network_target="evil-openai.com",
    ).allowed


def test_network_search_and_service_restart_are_exactly_scoped() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    lease = _frontier_lease(repository)
    broker = LeaseBroker(repository, now=lambda: NOW)

    assert broker.authorize(
        lease,
        capability=Capability.NETWORK_SEARCH,
        dossier_id="dossier_1",
        network_target="api.openai.com",
    ).allowed
    assert not broker.authorize(
        lease,
        capability=Capability.NETWORK_SEARCH,
        dossier_id="dossier_1",
        network_target="openai.com.evil.example",
    ).allowed
    assert broker.authorize(
        lease,
        capability=Capability.SERVICE_RESTART_ALLOWLISTED,
        dossier_id="dossier_1",
        service="getinfo-worker",
    ).allowed
    assert not broker.authorize(
        lease,
        capability=Capability.SERVICE_RESTART_ALLOWLISTED,
        dossier_id="dossier_1",
        service="getinfo-worker-evil",
    ).allowed


@pytest.mark.parametrize(
    ("lease_changes", "authorization_changes", "reason"),
    [
        ({"state": LeaseState.REVOKED}, {}, "lease_revoked"),
        ({"state": LeaseState.EXHAUSTED}, {}, "lease_exhausted"),
        ({}, {"dossier_id": "dossier_other"}, "dossier_outside_lease"),
        ({}, {"privacy_scope": "secret"}, "privacy_outside_lease"),
        ({}, {"public_side_effect": True}, "public_side_effect_forbidden"),
        ({}, {"model_cost_usd": 6.0}, "budget_exhausted:model_cost_usd"),
        ({}, {"compute_cost_usd": 3.0}, "budget_exhausted:compute_cost_usd"),
        ({}, {"wall_seconds": 7201}, "budget_exhausted:wall_seconds"),
    ],
)
def test_authorization_fails_closed_for_state_scope_and_budget(
    lease_changes,
    authorization_changes,
    reason,
) -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    lease = _frontier_lease(repository)
    if "state" in lease_changes:
        connection.execute(
            "UPDATE autonomy_leases SET state = ? WHERE id = ?",
            (lease_changes["state"].value, lease.id),
        )
        connection.commit()
    broker = LeaseBroker(repository, now=lambda: NOW)
    kwargs = {
        "capability": Capability.NETWORK_SEARCH,
        "dossier_id": "dossier_1",
        "network_target": "api.openai.com",
    }
    kwargs.update(authorization_changes)
    decision = broker.authorize(lease, **kwargs)
    assert decision.allowed is False
    assert decision.reason == reason


def test_authorization_denies_expired_lease() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    lease = _frontier_lease(repository)
    decision = LeaseBroker(
        repository,
        now=lambda: "2026-07-18T03:00:00Z",
    ).authorize(
        lease,
        capability=Capability.NETWORK_SEARCH,
        dossier_id="dossier_1",
        network_target="api.openai.com",
    )
    assert decision.allowed is False
    assert decision.reason == "lease_expired"


def test_child_lease_rejects_capability_and_budget_amplification() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    parent = _frontier_lease(repository)
    broker = LeaseBroker(repository, now=lambda: NOW, id_factory=lambda: "child_1")

    with pytest.raises(PrivilegeAmplificationError, match="privilege_amplification"):
        broker.derive_child_lease(
            parent,
            principal="worker",
            purpose="child",
            dossier_ids=("dossier_1",),
            capabilities=(Capability.NETWORK_SEARCH, Capability.SECRET_EXPORT),
            allowed_paths=(),
            allowed_services=(),
            allowed_network_scopes=("openai.com",),
            privacy_scopes=("public",),
            max_model_cost_usd=1.0,
            max_compute_cost_usd=0.0,
            max_wall_seconds=60,
            expires_at="2026-07-18T00:01:00Z",
        )


def test_child_lease_rejects_every_scope_time_and_rollback_expansion() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    parent = _frontier_lease(repository)
    base = {
        "principal": "worker",
        "purpose": "child",
        "capabilities": (Capability.NETWORK_SEARCH,),
        "dossier_ids": ("dossier_1",),
        "allowed_paths": (),
        "allowed_services": (),
        "allowed_network_scopes": ("api.openai.com",),
        "privacy_scopes": ("public",),
        "max_model_cost_usd": 1.0,
        "max_compute_cost_usd": 1.0,
        "max_wall_seconds": 60,
        "expires_at": "2026-07-18T00:01:00Z",
        "rollback_anchor": None,
        "public_side_effects": False,
    }
    expansions = (
        {"dossier_ids": ("dossier_other",)},
        {"allowed_paths": ("/etc",)},
        {"allowed_services": ("other-service",)},
        {"allowed_network_scopes": ("evil.example",)},
        {"privacy_scopes": ("secret",)},
        {"public_side_effects": True},
        {"max_compute_cost_usd": 3.0},
        {"max_wall_seconds": 7201},
        {"expires_at": "2026-07-19T00:00:00Z"},
    )
    for index, changes in enumerate(expansions):
        broker = LeaseBroker(
            repository,
            now=lambda: NOW,
            id_factory=lambda index=index: f"child_scope_{index}",
        )
        kwargs = dict(base)
        kwargs.update(changes)
        with pytest.raises(PrivilegeAmplificationError, match="privilege_amplification"):
            broker.derive_child_lease(parent, **kwargs)

    rollback_kwargs = dict(base)
    rollback_kwargs.update(
        capabilities=(Capability.WORKSPACE_WRITE,),
        allowed_paths=("/worktrees/golden/child",),
    )
    with pytest.raises(PrivilegeAmplificationError, match="rollback_anchor_required"):
        LeaseBroker(
            repository,
            now=lambda: NOW,
            id_factory=lambda: "child_missing_rollback",
        ).derive_child_lease(parent, **rollback_kwargs)
def test_syscall_completed_replay_is_exactly_once() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    _frontier_lease(repository)
    repository.create_process(_running_process())
    calls = 0

    def handler(_arguments):
        nonlocal calls
        calls += 1
        return SyscallResult(
            output={"evidence_ids": ["evidence_1"]},
            usage=ResourceUsage(model_cost_usd=0.25, wall_seconds=4),
        )

    broker = _broker(repository, handler)
    first = broker.execute(_request())
    second = broker.execute(_request())

    assert first == second
    assert first.status == "completed"
    assert first.process_id == "process_1"
    assert first.lease_id == "lease_1"
    assert first.context_receipt_sha256 == "ctx_sha"
    assert calls == 1
    process = repository.get_process("process_1")
    assert process.checkpoint["budget_usage"] == {
        "model_cost_usd": 0.0,
        "compute_cost_usd": 0.0,
        "wall_seconds": first.usage.wall_seconds,
    }


def test_completed_replay_survives_later_process_terminal_state() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    _frontier_lease(repository)
    repository.create_process(_running_process())
    calls = 0

    def handler(_arguments):
        nonlocal calls
        calls += 1
        return SyscallResult(output={"ok": True}, usage=ResourceUsage())

    broker = _broker(repository, handler)
    first = broker.execute(_request())
    process = repository.get_process("process_1")
    repository.update_process(
        replace(
            process,
            state=ProcessState.COMPLETED_VALIDATED,
            updated_at="2026-07-18T00:01:00Z",
        ),
        expected_version=process.version,
    )

    assert broker.execute(_request()) == first
    assert calls == 1


def test_syscall_redacts_secret_shaped_handler_output() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    _frontier_lease(repository)
    repository.create_process(_running_process())
    receipt = _broker(
        repository,
        lambda _arguments: SyscallResult(
            output={
                "api_key": "do-not-store",
                "attributes": {"token": "hidden"},
            },
            usage=ResourceUsage(),
        ),
    ).execute(_request())

    assert receipt.status == "completed"
    assert receipt.error_type is None
    assert receipt.output == {
        "api_key": "[REDACTED]",
        "attributes": {"token": "[REDACTED]"},
    }
    assert "do-not-store" not in str(repository.get_process("process_1").checkpoint)


def test_ambiguous_started_request_requires_recovery_and_is_not_replayed() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    _frontier_lease(repository)
    repository.create_process(_running_process())
    calls = 0

    def crash(_arguments):
        nonlocal calls
        calls += 1
        raise KeyboardInterrupt

    broker = _broker(repository, crash)
    with pytest.raises(SyscallAmbiguousOutcome, match="outcome_unknown"):
        broker.execute(_request())
    with pytest.raises(SyscallRecoveryRequired, match="ambiguous_started_request"):
        broker.execute(_request())
    with pytest.raises(SyscallInFlightError, match="one_in_flight_syscall"):
        broker.execute(_request(request_id="request_2"))
    assert calls == 1


def test_ambiguous_recovery_precedes_later_lease_expiry() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    _frontier_lease(repository)
    repository.create_process(_running_process())

    def crash(_arguments):
        raise KeyboardInterrupt

    broker = _broker(repository, crash)
    with pytest.raises(SyscallAmbiguousOutcome, match="outcome_unknown"):
        broker.execute(_request())
    later = SyscallBroker(
        repository,
        now=lambda: "2026-07-18T03:00:00Z",
    )
    later.register(
        SyscallHandler(
            operation="context.inspect",
            required_capability=Capability.CONTEXT_REQUEST,
            argument_schema=UntargetedArgumentsSchema(
                allowed_fields=("query",),
            ),
            invoke=lambda arguments, _context: crash(arguments),
        )
    )

    with pytest.raises(SyscallRecoveryRequired, match="ambiguous_started_request"):
        later.execute(_request())


def test_handler_failure_is_ambiguous_and_retains_reservation() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    _frontier_lease(repository)
    repository.create_process(_running_process())

    def fail(_arguments):
        raise SyscallDeterministicFailure("DriverRejected")

    with pytest.raises(SyscallAmbiguousOutcome, match="outcome_unknown"):
        _broker(repository, fail).execute(_request())
    process = repository.get_process("process_1")

    assert "secret-token" not in str(process.checkpoint)
    assert process.checkpoint["budget_usage"] == {
        "model_cost_usd": 0.0,
        "compute_cost_usd": 0.0,
        "wall_seconds": 0,
    }
    assert process.checkpoint["syscall_v1"]["reservation"]["outcome_status"] == (
        "outcome_unknown"
    )
    blocker = "reconcile_syscall_outcome:request_1"
    assert process.state is ProcessState.BLOCKED_UNKNOWN_EXTERNAL_OUTCOME
    assert process.blockers == (blocker,)
    assert repository.get_lease("lease_1").raw["reservations"] == {
        "process_1:request_1": {
            "model_cost_usd": 0.5,
            "compute_cost_usd": 0.0,
            "wall_seconds": 10,
        }
    }
    event = repository.list_events("process_1")[-1]
    assert event.event_type == "syscall.outcome_unknown"
    assert event.payload == {
        "blocker": blocker,
        "from_state": ProcessState.RUNNING.value,
        "reason_type": "SyscallDeterministicFailure",
        "request_id": "request_1",
        "request_sha256": _request().sha256,
        "to_state": ProcessState.BLOCKED_UNKNOWN_EXTERNAL_OUTCOME.value,
    }


def test_post_dispatch_monotonic_failure_blocks_unknown_outcome() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    _frontier_lease(repository)
    repository.create_process(_running_process())
    ticks = iter((100.0, RuntimeError("monotonic unavailable")))
    calls = 0

    def monotonic() -> float:
        value = next(ticks)
        if isinstance(value, BaseException):
            raise value
        return value

    def handler(_arguments):
        nonlocal calls
        calls += 1
        return SyscallResult(output={"ok": True}, usage=ResourceUsage())

    with pytest.raises(SyscallAmbiguousOutcome, match="outcome_unknown") as caught:
        _broker(repository, handler, monotonic=monotonic).execute(_request())

    assert isinstance(caught.value.__cause__, RuntimeError)
    assert calls == 1
    process = repository.get_process("process_1")
    assert process.state is ProcessState.BLOCKED_UNKNOWN_EXTERNAL_OUTCOME
    assert process.checkpoint["syscall_v1"]["reservation"]["outcome_status"] == (
        "outcome_unknown"
    )


def test_post_dispatch_now_failure_uses_reserved_time_to_block_unknown_outcome() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    _frontier_lease(repository)
    repository.create_process(_running_process())
    clock_calls = 0

    def now() -> str:
        nonlocal clock_calls
        clock_calls += 1
        if clock_calls >= 3:
            raise RuntimeError("wall clock unavailable")
        return NOW

    with pytest.raises(SyscallAmbiguousOutcome, match="outcome_unknown") as caught:
        _broker(
            repository,
            lambda _arguments: SyscallResult(output={"ok": True}),
            now=now,
        ).execute(_request())

    assert isinstance(caught.value.__cause__, RuntimeError)
    process = repository.get_process("process_1")
    assert process.state is ProcessState.BLOCKED_UNKNOWN_EXTERNAL_OUTCOME
    reservation = process.checkpoint["syscall_v1"]["reservation"]
    assert reservation["outcome_status"] == "outcome_unknown"
    assert reservation["outcome_unknown_at"] == NOW


def test_terminal_reconciliation_failure_blocks_unknown_outcome(monkeypatch) -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    _frontier_lease(repository)
    repository.create_process(_running_process())

    def fail_reconciliation(**_kwargs):
        raise RuntimeError("terminal reconciliation unavailable")

    monkeypatch.setattr(repository, "finish_syscall", fail_reconciliation)
    with pytest.raises(SyscallAmbiguousOutcome, match="outcome_unknown") as caught:
        _broker(
            repository,
            lambda _arguments: SyscallResult(output={"ok": True}),
        ).execute(_request())

    assert isinstance(caught.value.__cause__, RuntimeError)
    process = repository.get_process("process_1")
    assert process.state is ProcessState.BLOCKED_UNKNOWN_EXTERNAL_OUTCOME
    assert process.checkpoint["syscall_v1"]["reservation"]["outcome_status"] == (
        "outcome_unknown"
    )


def test_transient_unknown_outcome_persistence_failure_retries_and_blocks(
    monkeypatch,
) -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    _frontier_lease(repository)
    repository.create_process(_running_process())
    original = repository.mark_syscall_outcome_unknown
    calls = 0

    def fail_once(**kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("transient repository failure")
        return original(**kwargs)

    monkeypatch.setattr(repository, "mark_syscall_outcome_unknown", fail_once)

    def handler_failure(_arguments):
        raise KeyboardInterrupt

    with pytest.raises(SyscallAmbiguousOutcome, match="outcome_unknown"):
        _broker(repository, handler_failure).execute(_request())

    process = repository.get_process("process_1")
    assert calls == 2
    assert process.state is ProcessState.BLOCKED_UNKNOWN_EXTERNAL_OUTCOME
    assert process.checkpoint["syscall_v1"]["reservation"]["outcome_status"] == (
        "outcome_unknown"
    )


def test_persistent_unknown_outcome_persistence_failure_is_explicit(
    monkeypatch,
) -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    _frontier_lease(repository)
    repository.create_process(_running_process())
    calls = 0

    def always_fail(**_kwargs):
        nonlocal calls
        calls += 1
        raise RuntimeError("repository unavailable")

    monkeypatch.setattr(repository, "mark_syscall_outcome_unknown", always_fail)

    def handler_failure(_arguments):
        raise KeyboardInterrupt

    with pytest.raises(
        SyscallOutcomePersistenceError,
        match="outcome_unknown_persistence_failed",
    ):
        _broker(repository, handler_failure).execute(_request())

    process = repository.get_process("process_1")
    reservation = process.checkpoint["syscall_v1"]["reservation"]
    assert calls == 2
    assert reservation["outcome_status"] == "started"
    assert process.result_refs == ()
    assert repository.inspect_syscall_request(
        process_id="process_1",
        request_id="request_1",
        request_sha256=_request().sha256,
    )["status"] == "recovery_required"


def test_stage_a_rejects_context_capability_with_untrusted_operation() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    _frontier_lease(repository)
    repository.create_process(_running_process())
    calls = 0
    broker = SyscallBroker(repository, now=lambda: NOW)

    def invoke(_arguments, _context):
        nonlocal calls
        calls += 1
        return SyscallResult(output={"ok": True})

    broker.register(
        SyscallHandler(
            operation="filesystem.delete",
            required_capability=Capability.CONTEXT_REQUEST,
            argument_schema=UntargetedArgumentsSchema(allowed_fields=("query",)),
            invoke=invoke,
        )
    )
    request = replace(_request(), operation="filesystem.delete")

    with pytest.raises(SyscallPolicyError, match="isolated_executor_required"):
        broker.execute(request)

    assert calls == 0
    assert repository.inspect_syscall_request(
        process_id="process_1",
        request_id="request_1",
        request_sha256=request.sha256,
    )["status"] == "new"


def test_concurrent_same_request_invokes_handler_once(tmp_path: Path) -> None:
    database = tmp_path / "kernel.sqlite"
    setup = _connection(database)
    setup_repository = SQLMicrokernelRepository(setup, dialect="sqlite")
    _frontier_lease(setup_repository)
    setup_repository.create_process(_running_process())
    setup.close()

    entered = threading.Event()
    release = threading.Event()
    calls = 0
    lock = threading.Lock()

    def handler(_arguments):
        nonlocal calls
        with lock:
            calls += 1
        entered.set()
        assert release.wait(timeout=5.0)
        return SyscallResult(output={"ok": True}, usage=ResourceUsage(wall_seconds=1))

    first_connection = _connection(database)
    second_connection = _connection(database)
    first_broker = _broker(
        SQLMicrokernelRepository(first_connection, dialect="sqlite"), handler
    )
    second_broker = _broker(
        SQLMicrokernelRepository(second_connection, dialect="sqlite"), handler
    )

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(first_broker.execute, _request())
        assert entered.wait(timeout=5.0)
        second = pool.submit(second_broker.execute, _request())
        with pytest.raises(SyscallRecoveryRequired):
            second.result(timeout=5.0)
        release.set()
        assert first.result(timeout=5.0).status == "completed"
    assert calls == 1
    first_connection.close()
    second_connection.close()


def test_unknown_operation_and_context_mismatch_fail_closed() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    _frontier_lease(repository)
    repository.create_process(_running_process())
    broker = _broker(
        repository,
        lambda _arguments: SyscallResult(output={}, usage=ResourceUsage()),
    )

    with pytest.raises(SyscallPolicyError, match="unknown_operation"):
        broker.execute(replace(_request(), operation="unknown.operation"))
    with pytest.raises(SyscallPolicyError, match="context_receipt_mismatch"):
        broker.execute(replace(_request(), context_receipt_sha256="wrong"))


def test_handler_capability_must_match_request_exactly() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    _frontier_lease(repository)
    repository.create_process(_running_process())
    broker = SyscallBroker(repository, now=lambda: NOW)
    broker.register(
        SyscallHandler(
            operation="context.inspect",
            required_capability=Capability.NETWORK_FETCH,
            argument_schema=UntargetedArgumentsSchema(
                allowed_fields=("query",),
            ),
            invoke=lambda _arguments, _context: SyscallResult(
                output={}, usage=ResourceUsage()
            ),
        )
    )

    with pytest.raises(SyscallPolicyError, match="operation_capability_mismatch"):
        broker.execute(_request())


@pytest.mark.parametrize(
    ("process_changes", "request_changes", "error"),
    [
        ({"state": ProcessState.QUEUED}, {}, "process_not_running"),
        ({}, {"lease_id": "lease_other"}, "lease_mismatch"),
        ({}, {"dossier_id": "dossier_other"}, "dossier_mismatch"),
        (
            {},
            {
                "estimated_usage": ResourceUsage(
                    model_cost_usd=5.1,
                    wall_seconds=10,
                )
            },
            "process_model_budget_exhausted",
        ),
        (
            {},
            {
                "estimated_usage": ResourceUsage(
                    compute_cost_usd=2.1,
                    wall_seconds=10,
                )
            },
            "process_compute_budget_exhausted",
        ),
        (
            {},
            {"estimated_usage": ResourceUsage(wall_seconds=7201)},
            "process_wall_budget_exhausted",
        ),
    ],
)
def test_syscall_binding_and_budget_fail_closed(
    process_changes,
    request_changes,
    error,
) -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    _frontier_lease(repository)
    repository.create_process(replace(_running_process(), **process_changes))
    broker = _broker(
        repository,
        lambda _arguments: SyscallResult(output={}, usage=ResourceUsage()),
    )
    with pytest.raises(SyscallPolicyError, match=error):
        broker.execute(replace(_request(), **request_changes))


def test_unknown_capability_fails_closed_at_request_boundary() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    _frontier_lease(repository)
    repository.create_process(_running_process())
    broker = _broker(
        repository,
        lambda _arguments: SyscallResult(output={}, usage=ResourceUsage()),
    )

    with pytest.raises(SyscallPolicyError, match="unknown_capability"):
        broker.execute(replace(_request(), capability="unknown.capability"))


def test_untrusted_driver_usage_cannot_charge_or_exhaust_budget() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    _frontier_lease(repository)
    repository.create_process(_running_process())
    receipt = _broker(
        repository,
        lambda _arguments: SyscallResult(
            output={"ok": True},
            usage=ResourceUsage(model_cost_usd=0.75, wall_seconds=12),
        ),
    ).execute(_request())

    assert receipt.status == "completed"
    assert receipt.error_type is None
    assert receipt.output == {"ok": True}
    assert receipt.usage.model_cost_usd == 0.0
    assert receipt.usage.compute_cost_usd == 0.0
    process = repository.get_process("process_1")
    assert process.checkpoint["budget_usage"] == {
        "model_cost_usd": 0.0,
        "compute_cost_usd": 0.0,
        "wall_seconds": receipt.usage.wall_seconds,
    }
    assert process.checkpoint["syscall_v1"]["reservation"] is None
    lease = repository.get_lease("lease_1")
    assert lease.raw["reservations"] == {}
    assert lease.raw["usage"] == process.checkpoint["budget_usage"]


def test_diagnostic_compute_usage_does_not_exhaust_zero_limit_lease() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    LeaseBroker(
        repository,
        now=lambda: NOW,
        id_factory=lambda: "lease_1",
        allowed_network_scopes=("openai.com",),
    ).issue_frontier_lease(
        principal="research_director",
        purpose="zero compute allowance",
        dossier_ids=("dossier_1",),
        rollback_anchor="git:abc123",
        max_model_cost_usd=5.0,
        max_compute_cost_usd=0.0,
        max_wall_seconds=7200,
    )
    repository.create_process(_running_process())
    receipt = _broker(
        repository,
        lambda _arguments: SyscallResult(
            output={},
            usage=ResourceUsage(compute_cost_usd=0.1),
        ),
    ).execute(_request())

    assert receipt.status == "completed"
    assert receipt.usage.compute_cost_usd == 0.0
    assert repository.get_lease("lease_1").state is LeaseState.ACTIVE


def test_diagnostic_model_usage_does_not_reduce_delegable_budget() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    stale_parent = _frontier_lease(repository)
    repository.create_process(_running_process())
    broker = _broker(
        repository,
        lambda _arguments: SyscallResult(
            output={"ok": True},
            usage=ResourceUsage(model_cost_usd=1.0),
        ),
    )
    broker.execute(
        replace(
            _request(),
            estimated_usage=ResourceUsage(model_cost_usd=1.0, wall_seconds=10),
        )
    )

    child = LeaseBroker(
        repository,
        now=lambda: NOW,
        id_factory=lambda: "child_stale_parent",
    ).derive_child_lease(
        stale_parent,
        principal="worker",
        purpose="diagnostic usage does not consume allowance",
        dossier_ids=("dossier_1",),
        capabilities=(Capability.NETWORK_SEARCH,),
        allowed_paths=(),
        allowed_services=(),
        allowed_network_scopes=("openai.com",),
        privacy_scopes=("public",),
        max_model_cost_usd=4.5,
        max_compute_cost_usd=0.0,
        max_wall_seconds=60,
        expires_at="2026-07-18T00:01:00Z",
    )
    assert child.max_model_cost_usd == 4.5


def test_sibling_child_leases_cannot_reuse_delegated_parent_budget() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    parent = _frontier_lease(repository)
    child_ids = iter(("child_1", "child_2"))
    broker = LeaseBroker(
        repository,
        now=lambda: NOW,
        id_factory=lambda: next(child_ids),
    )
    kwargs = {
        "principal": "worker",
        "purpose": "delegated child",
        "dossier_ids": ("dossier_1",),
        "capabilities": (Capability.NETWORK_SEARCH,),
        "allowed_paths": (),
        "allowed_services": (),
        "allowed_network_scopes": ("openai.com",),
        "privacy_scopes": ("public",),
        "max_model_cost_usd": 3.0,
        "max_compute_cost_usd": 0.0,
        "max_wall_seconds": 60,
        "expires_at": "2026-07-18T00:01:00Z",
    }

    first = broker.derive_child_lease(parent, **kwargs)
    assert first.parent_lease_id == parent.id
    assert repository.get_lease(parent.id).raw["child_delegations"] == {
        first.id: {
            "model_cost_usd": 3.0,
            "compute_cost_usd": 0.0,
            "wall_seconds": 60,
        }
    }
    with pytest.raises(PrivilegeAmplificationError, match="privilege_amplification"):
        broker.derive_child_lease(parent, **kwargs)


def test_request_and_receipt_payloads_are_immutable() -> None:
    request = _request()
    with pytest.raises(TypeError):
        request.arguments["query"] = "changed"  # type: ignore[index]

    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    _frontier_lease(repository)
    repository.create_process(_running_process())
    receipt = _broker(
        repository,
        lambda _arguments: SyscallResult(
            output={"items": ["evidence_1"]}, usage=ResourceUsage()
        ),
    ).execute(request)
    with pytest.raises(TypeError):
        receipt.output["items"] = ()  # type: ignore[index]


@pytest.mark.parametrize(
    "output",
    (
        {"details": {"paragraphs": ["unbounded source prose"]}},
        {"details": {"evidence_id": "unbounded source prose"}},
        {"items": ["unbounded source prose"]},
        {"items": [{"id": "evidence_1", "document": "full source document"}]},
    ),
)
def test_output_metadata_rejects_arbitrary_nested_document_content(output) -> None:
    with pytest.raises(ValueError, match="output_field"):
        SyscallResult(output=output)


def test_output_metadata_allows_bounded_nested_reference_records() -> None:
    result = SyscallResult(
        output={
            "details": {
                "evidence_id": "evidence_1",
                "status": "verified",
            },
            "items": [
                {
                    "source_id": "source_1",
                    "url": "https://example.com/source/1",
                }
            ],
        }
    )

    assert result.output == {
        "details": {
            "evidence_id": "evidence_1",
            "status": "verified",
        },
        "items": (
            {
                "source_id": "source_1",
                "url": "https://example.com/source/1",
            },
        ),
    }


@pytest.mark.parametrize(
    "url",
    (
        "https://example.com:8443/source/1",
        "http://127.0.0.1:8080/source/1",
        "https://[2001:db8::1]:443/source/1",
        "https://例子.测试/source/1",
    ),
)
def test_nested_reference_url_accepts_valid_http_references(url: str) -> None:
    assert SyscallResult(output={"details": {"url": url}}).output == {
        "details": {"url": url}
    }


@pytest.mark.parametrize(
    "output",
    (
        {"details": {"status": "x" * 640}},
        {"details": {"status": "verified\nfull source paragraph"}},
        {"details": {"type": "paper excerpt with several words"}},
        {"details": {"name": "n" * 129}},
        {"details": {"url": "javascript:alert(1)"}},
        {"details": {"url": "file:///tmp/private-source.md"}},
        {"details": {"url": "https://user:password@example.com/source"}},
        {"details": {"url": "https://example.com/source\nforged"}},
        {"details": {"url": "https://example.com/source\tforged"}},
        {"details": {"url": "https://exa mple.com/source"}},
        {"details": {"url": "https://example.com:/source"}},
        {"details": {"url": "https://[v1.alpha]/source"}},
        {"details": {"url": "https://[::1]evil/source"}},
        {"details": {"url": "https://[::1]evil:8443/source"}},
        {"details": {"name": "safe\u2028forged"}},
        {"details": {"name": "safe\u2029forged"}},
    ),
)
def test_nested_reference_values_reject_document_or_unsafe_content(output) -> None:
    with pytest.raises(ValueError, match="output|reference|url"):
        SyscallResult(output=output)
