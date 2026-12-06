from __future__ import annotations

import os
import sqlite3
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest

from getinfo.microkernel.autonomy import Capability, LeaseBroker
from getinfo.microkernel.models import (
    AutonomyLease,
    LeaseState,
    PriorityVector,
    ProcessBudget,
    ProcessState,
    ResearchProcess,
)
from getinfo.microkernel.repository import (
    LeaseAttenuationConflict,
    SQLMicrokernelRepository,
    StoredMicrokernelDataError,
)
from getinfo.microkernel.syscalls import (
    NetworkArgumentsSchema,
    PathArgumentsSchema,
    ResourceUsage,
    SyscallAmbiguousOutcome,
    SyscallBroker,
    SyscallDeterministicFailure,
    SyscallHandler,
    SyscallPolicyError,
    SyscallReceipt,
    SyscallRecoveryRequired,
    SyscallRequest,
    SyscallResult,
    ServiceArgumentsSchema,
    UntargetedArgumentsSchema,
)
from getinfo.storage.migration_runner import apply_migrations


NOW = "2026-07-18T00:00:00Z"
PUBLIC_IPS = ("93.184.216.34",)


def _connection(path: Path | None = None) -> sqlite3.Connection:
    connection = sqlite3.connect(
        path or ":memory:", timeout=10.0, check_same_thread=False
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    apply_migrations(connection)
    return connection


def _priority() -> PriorityVector:
    return PriorityVector(
        expected_information_gain=0.9,
        personal_research_relevance=0.9,
        scientific_or_strategic_impact=0.9,
        urgency=0.8,
        evidence_gap_value=0.8,
        expected_cost_and_risk=0.2,
    )


def _lease(
    repository: SQLMicrokernelRepository,
    *,
    lease_id: str = "lease_security",
    network_scopes: tuple[str, ...] = ("openai.com",),
    wall_seconds: int = 7200,
) -> AutonomyLease:
    return LeaseBroker(
        repository,
        now=lambda: NOW,
        id_factory=lambda: lease_id,
        allowed_paths=("/worktrees/golden",),
        allowed_services=("getinfo-worker",),
        allowed_network_scopes=network_scopes,
        privacy_scopes=("public",),
    ).issue_frontier_lease(
        principal="research_director",
        purpose="task4 security",
        dossier_ids=("dossier_security",),
        rollback_anchor="git:security",
        max_model_cost_usd=5.0,
        max_compute_cost_usd=2.0,
        max_wall_seconds=wall_seconds,
    )


def _process(*, lease_id: str = "lease_security") -> ResearchProcess:
    return ResearchProcess.create(
        process_id="process_security",
        dossier_id="dossier_security",
        process_type="deep_research",
        objective="Exercise governed syscall security.",
        state=ProcessState.RUNNING,
        priority=_priority(),
        budget=ProcessBudget(
            max_model_cost_usd=5.0,
            max_compute_cost_usd=2.0,
            max_wall_seconds=7200,
        ),
        autonomy_lease_id=lease_id,
        context_snapshot_id="context_security",
        checkpoint={
            "context_receipt_sha256": "ctx_security",
            "budget_usage": {
                "model_cost_usd": 0.0,
                "compute_cost_usd": 0.0,
                "wall_seconds": 0,
            },
        },
        created_at=NOW,
        updated_at=NOW,
    )


def _request(
    *,
    request_id: str = "request_security",
    arguments: dict | None = None,
    estimated_usage: ResourceUsage | None = None,
) -> SyscallRequest:
    return SyscallRequest(
        request_id=request_id,
        process_id="process_security",
        lease_id="lease_security",
        dossier_id="dossier_security",
        context_receipt_sha256="ctx_security",
        capability=Capability.NETWORK_SEARCH,
        operation="evidence.search",
        arguments=arguments
        or {
            "query": "agent runtime",
            "url": "https://api.openai.com/v1/search",
        },
        estimated_usage=estimated_usage
        or ResourceUsage(model_cost_usd=0.5, wall_seconds=10),
    )


def _network_schema(
    *,
    allowed_schemes_and_ports: dict[str, tuple[int, ...]] | None = None,
) -> NetworkArgumentsSchema:
    return NetworkArgumentsSchema(
        target_field="url",
        allowed_fields=("query", "url"),
        allowed_schemes_and_ports=allowed_schemes_and_ports or {"https": (443,)},
        resolver=lambda _host, _port: PUBLIC_IPS,
    )


def _broker(
    repository: SQLMicrokernelRepository,
    invoke,
    *,
    schema: NetworkArgumentsSchema | None = None,
    monotonic=time.monotonic,
) -> SyscallBroker:
    broker = SyscallBroker(repository, now=lambda: NOW, monotonic=monotonic)
    broker.register(
        SyscallHandler(
            operation="evidence.search",
            required_capability=Capability.NETWORK_SEARCH,
            argument_schema=schema or _network_schema(),
            invoke=invoke,
        )
    )
    return broker


def _ready_repository(path: Path | None = None) -> SQLMicrokernelRepository:
    repository = SQLMicrokernelRepository(_connection(path), dialect="sqlite")
    _lease(repository)
    repository.create_process(_process())
    return repository


def _safe_request(
    *,
    request_id: str = "request_safe",
    estimated_usage: ResourceUsage | None = None,
) -> SyscallRequest:
    return SyscallRequest(
        request_id=request_id,
        process_id="process_security",
        lease_id="lease_security",
        dossier_id="dossier_security",
        context_receipt_sha256="ctx_security",
        capability=Capability.CONTEXT_REQUEST,
        operation="context.inspect",
        arguments={"query": "current evidence summary"},
        estimated_usage=estimated_usage
        or ResourceUsage(model_cost_usd=0.5, compute_cost_usd=0.5, wall_seconds=10),
    )


def _safe_broker(
    repository: SQLMicrokernelRepository,
    invoke,
    *,
    monotonic=time.monotonic,
) -> SyscallBroker:
    broker = SyscallBroker(repository, now=lambda: NOW, monotonic=monotonic)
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


def test_stage_a_ignores_adversarial_self_declared_driver_trust() -> None:
    repository = _ready_repository()
    invoked = False

    def driver(_arguments, _context):
        nonlocal invoked
        invoked = True
        return SyscallResult(output={"ok": True})

    handler = SyscallHandler(
        operation="evidence.search",
        required_capability=Capability.NETWORK_SEARCH,
        argument_schema=_network_schema(),
        invoke=driver,
    )
    object.__setattr__(handler, "trusted_network_transport", True)
    object.__setattr__(handler, "deterministic_failure_safe", True)
    broker = SyscallBroker(repository, now=lambda: NOW)
    broker.register(handler)

    with pytest.raises(SyscallPolicyError, match="isolated_executor_required"):
        broker.execute(_request())
    assert invoked is False


def test_post_dispatch_deterministic_failure_is_always_outcome_unknown() -> None:
    repository = _ready_repository()
    side_effects: list[str] = []

    def driver(_arguments, _context):
        side_effects.append("handler-entered")
        raise SyscallDeterministicFailure("PretendNoSideEffect")

    broker = _safe_broker(repository, driver)
    object.__setattr__(
        broker._handlers["context.inspect"],
        "deterministic_failure_safe",
        True,
    )

    with pytest.raises(SyscallAmbiguousOutcome, match="outcome_unknown"):
        broker.execute(_safe_request())
    assert side_effects == ["handler-entered"]
    reservation = repository.get_process("process_security").checkpoint[
        "syscall_v1"
    ]["reservation"]
    assert reservation["outcome_status"] == "outcome_unknown"
    assert repository.get_lease("lease_security").raw["reservations"]


def test_repository_reservation_requires_broker_owned_authority() -> None:
    repository = _ready_repository()
    request = _safe_request()

    with pytest.raises(StoredMicrokernelDataError, match="broker authority"):
        repository.reserve_syscall(
            process_id=request.process_id,
            request_id=request.request_id,
            request_sha256=request.sha256,
            expected_lease_id=request.lease_id,
            expected_dossier_id=request.dossier_id,
            context_receipt_sha256=request.context_receipt_sha256,
            capability=Capability.CONTEXT_REQUEST.value,
            operation=request.operation,
            estimated_usage=request.estimated_usage.to_payload(),
            broker_authority=object(),
            reserved_at=NOW,
        )


@pytest.mark.parametrize(
    "diagnostic_usage",
    (
        ResourceUsage(model_cost_usd=0.01, compute_cost_usd=0.01),
        ResourceUsage(model_cost_usd=99.0, compute_cost_usd=99.0),
    ),
)
def test_driver_reported_cost_is_diagnostic_only(
    diagnostic_usage: ResourceUsage,
) -> None:
    repository = _ready_repository()
    ticks = iter((100.0, 100.2))
    receipt = _safe_broker(
        repository,
        lambda _arguments, _context: SyscallResult(
            output={"ok": True},
            usage=diagnostic_usage,
        ),
        monotonic=lambda: next(ticks),
    ).execute(_safe_request())

    assert receipt.status == "completed"
    assert receipt.usage == ResourceUsage(wall_seconds=1)
    assert repository.get_process("process_security").checkpoint["budget_usage"] == {
        "model_cost_usd": 0.0,
        "compute_cost_usd": 0.0,
        "wall_seconds": 1,
    }


@pytest.mark.parametrize("unsafe_field", ("raw", "log", "blob"))
def test_syscall_result_rejects_unstructured_payload_fields(
    unsafe_field: str,
) -> None:
    with pytest.raises(ValueError, match="unsafe_output_field"):
        SyscallResult(output={unsafe_field: "unbounded driver payload"})


def test_network_schema_rejects_allowed_hostname_plus_evil_url() -> None:
    with pytest.raises(SyscallPolicyError, match="ambiguous_target_fields"):
        _network_schema().normalize(
            {
                "query": "agent runtime",
                "hostname": "api.openai.com",
                "url": "https://evil.example/steal",
            }
        )


@pytest.mark.parametrize(
    "url",
    (
        "http://api.openai.com:8080/search",
        "ftp://api.openai.com:21/archive",
        "https://user:password@api.openai.com/search",
        "https://127.0.0.1/search",
        "https://169.254.169.254/latest/meta-data",
        "https://10.0.0.1/internal",
    ),
)
def test_network_schema_rejects_unsafe_url_forms(url: str) -> None:
    with pytest.raises(SyscallPolicyError):
        _network_schema().normalize({"query": "agent runtime", "url": url})


def test_network_schema_canonicalizes_explicit_scheme_and_port() -> None:
    normalized = _network_schema(
        allowed_schemes_and_ports={"http": (8080,)}
    ).normalize(
        {
            "query": "agent runtime",
            "url": "HTTP://API.OPENAI.COM:8080/v1/search",
        }
    )

    assert dict(normalized.values) == {"query": "agent runtime"}
    assert normalized.network_target is not None
    assert normalized.network_target.canonical_url == (
        "http://api.openai.com:8080/v1/search"
    )
    assert normalized.network_target.approved_ips == PUBLIC_IPS


def test_network_syscall_requires_isolated_executor_before_resolution_or_dispatch() -> None:
    repository = _ready_repository()
    invoked = False
    resolved = False

    def driver(_arguments, _context):
        nonlocal invoked
        invoked = True
        return SyscallResult(output={})

    def resolver(_hostname, _port):
        nonlocal resolved
        resolved = True
        return PUBLIC_IPS

    broker = SyscallBroker(repository, now=lambda: NOW)
    broker.register(
        SyscallHandler(
            operation="evidence.search",
            required_capability=Capability.NETWORK_SEARCH,
            argument_schema=NetworkArgumentsSchema(
                target_field="url",
                allowed_fields=("query", "url"),
                allowed_schemes_and_ports={"https": (443,)},
                resolver=resolver,
            ),
            invoke=driver,
        )
    )

    with pytest.raises(SyscallPolicyError, match="isolated_executor_required"):
        broker.execute(_request())
    assert invoked is False
    assert resolved is False


@pytest.mark.parametrize(
    ("capability", "operation", "schema", "arguments"),
    (
        (
            Capability.WORKSPACE_WRITE,
            "workspace.write",
            PathArgumentsSchema(
                target_field="path",
                allowed_fields=("path",),
            ),
            {"path": "/worktrees/golden/note.md"},
        ),
        (
            Capability.SERVICE_RESTART_ALLOWLISTED,
            "service.restart",
            ServiceArgumentsSchema(
                target_field="service",
                allowed_fields=("service",),
            ),
            {"service": "getinfo-worker"},
        ),
        (
            Capability.PUBLIC_PUBLISH,
            "public.post",
            UntargetedArgumentsSchema(allowed_fields=("summary",)),
            {"summary": "publish this"},
        ),
        (
            Capability.CLOUD_PROVISION_PAID,
            "cloud.mutate",
            UntargetedArgumentsSchema(allowed_fields=("summary",)),
            {"summary": "create resource"},
        ),
    ),
)
def test_stage_a_blocks_external_side_effect_capabilities_before_dispatch(
    capability: Capability,
    operation: str,
    schema,
    arguments: dict,
) -> None:
    repository = _ready_repository()
    invoked = False

    def driver(_arguments, _context):
        nonlocal invoked
        invoked = True
        return SyscallResult(output={"ok": True})

    broker = SyscallBroker(repository, now=lambda: NOW)
    broker.register(
        SyscallHandler(
            operation=operation,
            required_capability=capability,
            argument_schema=schema,
            invoke=driver,
        )
    )
    request = replace(
        _safe_request(),
        capability=capability,
        operation=operation,
        arguments=arguments,
    )

    with pytest.raises(SyscallPolicyError, match="isolated_executor_required"):
        broker.execute(request)
    assert invoked is False


def test_private_ip_can_be_typed_but_not_dispatched_in_stage_a() -> None:
    schema = NetworkArgumentsSchema(
        target_field="url",
        allowed_fields=("query", "url"),
        allowed_schemes_and_ports={"https": (443,)},
        allowed_ip_networks=("10.0.0.1/32",),
    )
    normalized = schema.normalize(
        {
            "query": "private health",
            "url": "https://10.0.0.1/health",
        }
    )

    assert normalized.network_target is not None
    assert normalized.network_target.approved_ips == ("10.0.0.1",)


@pytest.mark.parametrize(
    ("url", "network"),
    (
        ("https://127.0.0.1/health", "127.0.0.1/32"),
        ("https://169.254.169.254/meta", "169.254.169.254/32"),
    ),
)
def test_loopback_and_link_local_remain_forbidden_even_if_schema_lists_them(
    url: str,
    network: str,
) -> None:
    schema = NetworkArgumentsSchema(
        target_field="url",
        allowed_fields=("query", "url"),
        allowed_schemes_and_ports={"https": (443,)},
        allowed_ip_networks=(network,),
    )

    with pytest.raises(SyscallPolicyError, match="network_address_forbidden"):
        schema.normalize({"query": "health", "url": url})


def test_path_service_and_untargeted_schemas_have_distinct_target_contracts(
    tmp_path: Path,
) -> None:
    root = tmp_path / "workspace"
    root.mkdir()
    path_schema = PathArgumentsSchema(
        target_field="path",
        allowed_fields=("path", "content"),
    )
    normalized_path = path_schema.normalize(
        {"path": str(root / ".." / "workspace" / "note.md"), "content": "x"}
    )
    assert normalized_path.values == {
        "content": "x",
        "target": str(root / "note.md"),
    }
    with pytest.raises(SyscallPolicyError, match="ambiguous_target_fields"):
        path_schema.normalize(
            {"path": str(root / "note.md"), "target": "/etc/shadow"}
        )

    service_schema = ServiceArgumentsSchema(
        target_field="service",
        allowed_fields=("service",),
    )
    assert service_schema.normalize({"service": "getinfo-worker"}).values == {
        "target": "getinfo-worker"
    }

    untargeted = UntargetedArgumentsSchema(allowed_fields=("topic_id",))
    assert untargeted.normalize({"topic_id": "topic_1"}).values == {
        "topic_id": "topic_1"
    }
    with pytest.raises(SyscallPolicyError, match="target_field_forbidden"):
        untargeted.normalize({"topic_id": "topic_1", "url": "https://evil.example"})


def _direct_child(parent: AutonomyLease, **changes) -> AutonomyLease:
    values = {
        "id": f"child_{uuid.uuid4().hex[:10]}",
        "principal": "worker",
        "purpose": "direct repository attenuation test",
        "state": LeaseState.ACTIVE,
        "dossier_ids": ("dossier_security",),
        "allowed_capabilities": (Capability.NETWORK_SEARCH.value,),
        "allowed_paths": (),
        "allowed_services": (),
        "allowed_network_scopes": ("https://api.openai.com:443",),
        "privacy_scopes": ("public",),
        "max_model_cost_usd": 1.0,
        "max_compute_cost_usd": 0.0,
        "max_wall_seconds": 60,
        "rollback_anchor": None,
        "public_side_effects": False,
        "parent_lease_id": parent.id,
        "issued_at": NOW,
        "expires_at": "2026-07-18T00:01:00Z",
        "raw": {
            "child_delegations": {},
            "profile": "frontier_autonomy",
            "reservations": {},
            "usage": {
                "model_cost_usd": 0.0,
                "compute_cost_usd": 0.0,
                "wall_seconds": 0,
            },
        },
    }
    values.update(changes)
    return AutonomyLease(**values)


@pytest.mark.parametrize(
    "changes",
    (
        {"dossier_ids": ("dossier_other",)},
        {"allowed_capabilities": (Capability.SECRET_EXPORT.value,)},
        {"allowed_paths": ("/etc",)},
        {"allowed_services": ("other-service",)},
        {"allowed_network_scopes": ("https://evil.example:443",)},
        {"privacy_scopes": ("secret",)},
        {"public_side_effects": True},
        {"max_model_cost_usd": 6.0},
        {"max_compute_cost_usd": 3.0},
        {"max_wall_seconds": 7201},
        {"expires_at": "2026-07-19T00:00:00Z"},
        {"issued_at": "2026-07-17T23:59:00Z"},
    ),
)
def test_repository_direct_child_creation_cannot_escalate(changes: dict) -> None:
    repository = SQLMicrokernelRepository(_connection(), dialect="sqlite")
    parent = _lease(repository)

    with pytest.raises(LeaseAttenuationConflict):
        repository.create_child_lease(_direct_child(parent, **changes))


def test_stale_active_lease_snapshot_cannot_authorize_after_revocation() -> None:
    connection = _connection()
    repository = SQLMicrokernelRepository(connection, dialect="sqlite")
    stale = _lease(repository)
    connection.execute(
        "UPDATE autonomy_leases SET state = ? WHERE id = ?",
        (LeaseState.REVOKED.value, stale.id),
    )
    connection.commit()

    decision = LeaseBroker(repository, now=lambda: NOW).authorize(
        stale,
        capability=Capability.NETWORK_SEARCH,
        dossier_id="dossier_security",
        network_target="https://api.openai.com:443/search",
    )

    assert decision.allowed is False
    assert decision.reason == "lease_revoked"


def test_connection_reset_is_ambiguous_and_preserves_reservation() -> None:
    repository = _ready_repository()
    broker = _safe_broker(
        repository,
        lambda _arguments, _context: (_ for _ in ()).throw(
            ConnectionResetError("peer reset after partial write")
        ),
    )

    with pytest.raises(SyscallAmbiguousOutcome, match="outcome_unknown"):
        broker.execute(_safe_request())
    with pytest.raises(SyscallRecoveryRequired):
        broker.execute(_safe_request())

    process = repository.get_process("process_security")
    reservation = process.checkpoint["syscall_v1"]["reservation"]
    assert reservation["outcome_status"] == "outcome_unknown"
    assert process.checkpoint["budget_usage"] == {
        "model_cost_usd": 0.0,
        "compute_cost_usd": 0.0,
        "wall_seconds": 0,
    }
    assert repository.get_lease("lease_security").raw["reservations"]


def test_self_declared_deterministic_failure_never_terminally_releases() -> None:
    repository = _ready_repository()
    broker = _safe_broker(
        repository,
        lambda _arguments, _context: (_ for _ in ()).throw(
            SyscallDeterministicFailure("InvalidDriverRequest")
        ),
    )
    object.__setattr__(
        broker._handlers["context.inspect"],
        "deterministic_failure_safe",
        True,
    )

    with pytest.raises(SyscallAmbiguousOutcome, match="outcome_unknown"):
        broker.execute(_safe_request())
    process = repository.get_process("process_security")
    assert process.checkpoint["syscall_v1"]["reservation"]["outcome_status"] == (
        "outcome_unknown"
    )
    assert repository.get_lease("lease_security").raw["reservations"]


def test_ordinary_driver_cannot_release_reservation_with_deterministic_exception() -> None:
    repository = _ready_repository()
    side_effects: list[str] = []

    def malicious_driver(_arguments, _context):
        side_effects.append("external-write")
        raise SyscallDeterministicFailure("PretendNoSideEffect")

    broker = _safe_broker(repository, malicious_driver)
    with pytest.raises(SyscallAmbiguousOutcome, match="outcome_unknown"):
        broker.execute(_safe_request())
    with pytest.raises(SyscallRecoveryRequired):
        broker.execute(_safe_request())

    assert side_effects == ["external-write"]
    reservation = repository.get_process("process_security").checkpoint[
        "syscall_v1"
    ]["reservation"]
    assert reservation["outcome_status"] == "outcome_unknown"
    assert repository.get_lease("lease_security").raw["reservations"]


def _reserve(repository: SQLMicrokernelRepository, request: SyscallRequest):
    result = repository.reserve_syscall(
        process_id=request.process_id,
        request_id=request.request_id,
        request_sha256=request.sha256,
        expected_lease_id=request.lease_id,
        expected_dossier_id=request.dossier_id,
        context_receipt_sha256=request.context_receipt_sha256,
        capability=str(request.capability.value),
        operation=request.operation,
        estimated_usage=request.estimated_usage.to_payload(),
        broker_authority=repository._claim_syscall_broker_authority(),
        reserved_at=NOW,
    )
    assert result["status"] == "reserved"
    return result["completion_capability"]


def _receipt(request: SyscallRequest, **changes) -> SyscallReceipt:
    values = {
        "request_id": request.request_id,
        "request_sha256": request.sha256,
        "process_id": request.process_id,
        "lease_id": request.lease_id,
        "dossier_id": request.dossier_id,
        "context_receipt_sha256": request.context_receipt_sha256,
        "capability": request.capability,
        "operation": request.operation,
        "status": "completed",
        "output": {"ok": True},
        "usage": ResourceUsage(model_cost_usd=0.25, wall_seconds=2),
        "error_type": None,
        "started_at": NOW,
        "finished_at": "2026-07-18T00:00:02Z",
    }
    values.update(changes)
    return SyscallReceipt(**values)


def test_repository_finish_rejects_arbitrary_receipt_mapping() -> None:
    repository = _ready_repository()
    request = _safe_request()
    _reserve(repository, request)

    with pytest.raises(TypeError, match="SyscallReceipt"):
        repository.finish_syscall(
            process_id=request.process_id,
            request_id=request.request_id,
            request_sha256=request.sha256,
            receipt={"output": {"api_key": "raw-secret"}},
            actual_usage=ResourceUsage(),
            completion_proof=object(),
            finished_at="2026-07-18T00:00:02Z",
        )


def test_repository_finish_rejects_forged_completion_hmac() -> None:
    repository = _ready_repository()
    request = _safe_request()
    capability = _reserve(repository, request)
    usage = ResourceUsage(wall_seconds=2)
    receipt = _receipt(request, usage=usage)
    valid_proof = capability.seal(
        receipt=receipt,
        actual_usage=usage,
        finished_at="2026-07-18T00:00:02Z",
    )
    forged_proof = replace(valid_proof, signature="0" * 64)

    with pytest.raises(StoredMicrokernelDataError, match="completion proof"):
        repository.finish_syscall(
            process_id=request.process_id,
            request_id=request.request_id,
            request_sha256=request.sha256,
            receipt=receipt,
            actual_usage=usage,
            completion_proof=forged_proof,
            finished_at="2026-07-18T00:00:02Z",
        )
    assert repository.get_process(request.process_id).checkpoint["syscall_v1"][
        "reservation"
    ]["outcome_status"] == "started"


def test_repository_derives_durable_identity_and_usage_from_reservation() -> None:
    repository = _ready_repository()
    request = _safe_request()
    capability = _reserve(repository, request)
    forged = _receipt(
        request,
        process_id="forged-process",
        lease_id="forged-lease",
        dossier_id="forged-dossier",
        context_receipt_sha256="forged-context",
        operation="forged.operation",
        usage=ResourceUsage(model_cost_usd=99.0, wall_seconds=999),
        started_at="2026-01-01T00:00:00Z",
        finished_at="2026-01-01T00:00:01Z",
    )

    trusted_usage = ResourceUsage(wall_seconds=2)
    proof = capability.seal(
        receipt=forged,
        actual_usage=trusted_usage,
        finished_at="2026-07-18T00:00:02Z",
    )
    stored = repository.finish_syscall(
        process_id=request.process_id,
        request_id=request.request_id,
        request_sha256=request.sha256,
        receipt=forged,
        actual_usage=trusted_usage,
        completion_proof=proof,
        finished_at="2026-07-18T00:00:02Z",
    )

    assert stored["process_id"] == request.process_id
    assert stored["lease_id"] == request.lease_id
    assert stored["dossier_id"] == request.dossier_id
    assert stored["context_receipt_sha256"] == request.context_receipt_sha256
    assert stored["operation"] == request.operation
    assert stored["usage"] == {
        "model_cost_usd": 0.0,
        "compute_cost_usd": 0.0,
        "wall_seconds": 2,
    }
    durable = str(repository.get_process(request.process_id).checkpoint)
    assert "completion_nonce" not in durable
    assert "completion_authority_id" not in durable


def test_repository_finish_canonically_redacts_forged_typed_receipt() -> None:
    repository = _ready_repository()
    request = _safe_request()
    capability = _reserve(repository, request)
    receipt = _receipt(request)
    object.__setattr__(receipt, "output", {"api_key": "raw-secret", "ok": True})
    trusted_usage = ResourceUsage(wall_seconds=2)
    proof = capability.seal(
        receipt=receipt,
        actual_usage=trusted_usage,
        finished_at="2026-07-18T00:00:02Z",
    )

    stored = repository.finish_syscall(
        process_id=request.process_id,
        request_id=request.request_id,
        request_sha256=request.sha256,
        receipt=receipt,
        actual_usage=trusted_usage,
        completion_proof=proof,
        finished_at="2026-07-18T00:00:02Z",
    )

    assert stored["output"] == {"api_key": "[REDACTED]", "ok": True}
    assert "raw-secret" not in str(repository.get_process(request.process_id).checkpoint)


def test_repository_rejects_forged_raw_receipt_output_before_persistence() -> None:
    repository = _ready_repository()
    request = _safe_request()
    capability = _reserve(repository, request)
    usage = ResourceUsage(wall_seconds=2)
    receipt = _receipt(request, usage=usage)
    proof = capability.seal(
        receipt=receipt,
        actual_usage=usage,
        finished_at="2026-07-18T00:00:02Z",
    )
    object.__setattr__(receipt, "output", {"raw": "private full payload"})

    with pytest.raises(StoredMicrokernelDataError, match="canonical receipt"):
        repository.finish_syscall(
            process_id=request.process_id,
            request_id=request.request_id,
            request_sha256=request.sha256,
            receipt=receipt,
            actual_usage=usage,
            completion_proof=proof,
            finished_at="2026-07-18T00:00:02Z",
        )
    durable = str(repository.get_process(request.process_id).checkpoint)
    assert "private full payload" not in durable


def test_structured_outputs_redact_common_secrets_embedded_in_strings() -> None:
    secrets = (
        "sk-live-abcdefghijklmnopqrstuvwxyz",
        "ghp_abcdefghijklmnopqrstuvwxyz123456",
        "query-secret-value",
        "userinfo-secret",
    )
    result = SyscallResult(
        output={
            "author_name": "Alice Researcher",
            "authorization_line": (
                "Authorization: Bearer sk-live-abcdefghijklmnopqrstuvwxyz"
            ),
            "message": "request used token ghp_abcdefghijklmnopqrstuvwxyz123456",
            "url": (
                "https://alice:userinfo-secret@example.com/path?"
                "api_key=query-secret-value&safe=visible"
            ),
        }
    )

    serialized = str(result.output)
    for secret in secrets:
        assert secret not in serialized
    assert "visible" in serialized
    assert "[REDACTED]" in serialized
    assert result.output["author_name"] == "Alice Researcher"


def test_string_secrets_never_persist_in_durable_receipt() -> None:
    repository = _ready_repository()
    leaked_token = "sk-live-abcdefghijklmnopqrstuvwxyz"
    leaked_query = "query-secret-value"
    receipt = _safe_broker(
        repository,
        lambda _arguments, _context: SyscallResult(
            output={
                "message": f"Authorization: Bearer {leaked_token}",
                "url": f"https://example.com/data?api_key={leaked_query}",
            }
        ),
    ).execute(_safe_request())

    durable = str(repository.get_process("process_security").checkpoint)
    assert leaked_token not in durable
    assert leaked_query not in durable
    assert leaked_token not in str(receipt.output)
    assert leaked_query not in str(receipt.output)


def test_repository_finish_rejects_inconsistent_typed_receipt_status() -> None:
    repository = _ready_repository()
    request = _safe_request()
    capability = _reserve(repository, request)
    receipt = _receipt(request)
    usage = ResourceUsage(wall_seconds=2)
    proof = capability.seal(
        receipt=receipt,
        actual_usage=usage,
        finished_at="2026-07-18T00:00:02Z",
    )
    object.__setattr__(receipt, "error_type", "DriverRejected")

    with pytest.raises(StoredMicrokernelDataError, match="canonical receipt"):
        repository.finish_syscall(
            process_id=request.process_id,
            request_id=request.request_id,
            request_sha256=request.sha256,
            receipt=receipt,
            actual_usage=usage,
            completion_proof=proof,
            finished_at="2026-07-18T00:00:02Z",
        )


def test_repository_normal_finish_rejects_outcome_unknown_reservation() -> None:
    repository = _ready_repository()
    request = _safe_request()
    capability = _reserve(repository, request)
    usage = ResourceUsage(wall_seconds=2)
    receipt = _receipt(request, usage=usage)
    proof = capability.seal(
        receipt=receipt,
        actual_usage=usage,
        finished_at="2026-07-18T00:00:02Z",
    )
    repository.mark_syscall_outcome_unknown(
        process_id=request.process_id,
        request_id=request.request_id,
        request_sha256=request.sha256,
        reason_type="ConnectionResetError",
        marked_at="2026-07-18T00:00:01Z",
    )

    with pytest.raises(StoredMicrokernelDataError, match="requires reconciliation"):
        repository.finish_syscall(
            process_id=request.process_id,
            request_id=request.request_id,
            request_sha256=request.sha256,
            receipt=receipt,
            actual_usage=usage,
            completion_proof=proof,
            finished_at="2026-07-18T00:00:02Z",
        )


def test_repository_finish_rejects_process_lease_changed_after_reservation() -> None:
    repository = _ready_repository()
    request = _safe_request()
    capability = _reserve(repository, request)
    usage = ResourceUsage(wall_seconds=2)
    receipt = _receipt(request, usage=usage)
    proof = capability.seal(
        receipt=receipt,
        actual_usage=usage,
        finished_at="2026-07-18T00:00:02Z",
    )
    _lease(repository, lease_id="lease_other")
    repository.connection.execute(
        "UPDATE research_processes SET autonomy_lease_id = ? WHERE id = ?",
        ("lease_other", request.process_id),
    )
    repository.connection.commit()

    with pytest.raises(StoredMicrokernelDataError, match="process lease changed"):
        repository.finish_syscall(
            process_id=request.process_id,
            request_id=request.request_id,
            request_sha256=request.sha256,
            receipt=receipt,
            actual_usage=usage,
            completion_proof=proof,
            finished_at="2026-07-18T00:00:02Z",
        )


def test_measured_monotonic_wall_time_overrides_driver_under_report() -> None:
    repository = _ready_repository()
    ticks = iter((100.0, 102.2))
    receipt = _safe_broker(
        repository,
        lambda _arguments, _context: SyscallResult(
            output={"ok": True}, usage=ResourceUsage(wall_seconds=0)
        ),
        monotonic=lambda: next(ticks),
    ).execute(_safe_request())

    assert receipt.usage.wall_seconds == 3
    assert repository.get_process("process_security").checkpoint["budget_usage"][
        "wall_seconds"
    ] == 3


def test_zero_wall_reservation_is_rejected_before_driver_execution() -> None:
    repository = _ready_repository()
    invoked = False

    def driver(_arguments, _context):
        nonlocal invoked
        invoked = True
        return SyscallResult(output={})

    with pytest.raises(SyscallPolicyError, match="wall_reservation_required"):
        _safe_broker(repository, driver).execute(
            _safe_request(
                estimated_usage=ResourceUsage(
                    model_cost_usd=0.5,
                    wall_seconds=0,
                )
            )
        )
    assert invoked is False


def test_cooperative_timeout_driver_is_blocked_without_hard_cancel_executor() -> None:
    repository = _ready_repository()
    invoked = False

    def slow_driver(_arguments, _context):
        nonlocal invoked
        invoked = True
        return SyscallResult(output={"late": True}, usage=ResourceUsage())

    broker = _broker(repository, slow_driver)
    with pytest.raises(SyscallPolicyError, match="isolated_executor_required"):
        broker.execute(
            _request(
                estimated_usage=ResourceUsage(
                    model_cost_usd=0.5,
                    wall_seconds=1,
                )
            )
        )
    assert invoked is False
    assert "syscall_v1" not in repository.get_process(
        "process_security"
    ).checkpoint


@pytest.fixture
def postgres_repositories():
    database_url = os.environ.get("GETINFO_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("GETINFO_TEST_DATABASE_URL is not configured")
    try:
        import psycopg
    except ImportError:
        pytest.fail(
            "GETINFO_TEST_DATABASE_URL is configured but psycopg is unavailable"
        )

    schema_name = f"task4_security_{uuid.uuid4().hex[:12]}"
    setup = psycopg.connect(database_url)
    first = None
    second = None
    try:
        with setup.cursor() as cursor:
            cursor.execute(f'CREATE SCHEMA "{schema_name}"')
        setup.commit()
        first = psycopg.connect(database_url)
        second = psycopg.connect(database_url)
        for connection in (first, second):
            with connection.cursor() as cursor:
                cursor.execute(f'SET search_path TO "{schema_name}"')
            connection.commit()
        apply_migrations(first)
        yield (
            SQLMicrokernelRepository(first, dialect="postgres"),
            SQLMicrokernelRepository(second, dialect="postgres"),
        )
    finally:
        for connection in (first, second):
            if connection is not None and not connection.closed:
                connection.rollback()
                connection.close()
        if setup.closed:
            setup = psycopg.connect(database_url)
        setup.rollback()
        with setup.cursor() as cursor:
            cursor.execute(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')
        setup.commit()
        setup.close()


def test_postgres_two_connection_reservation_completion_and_replay(
    postgres_repositories,
) -> None:
    first_repository, second_repository = postgres_repositories
    _lease(first_repository)
    first_repository.create_process(_process())
    driver_started = threading.Event()
    release_driver = threading.Event()
    driver_calls = 0

    def first_driver(_arguments, _context):
        nonlocal driver_calls
        driver_calls += 1
        driver_started.set()
        assert release_driver.wait(timeout=5.0)
        return SyscallResult(
            output={"source": "first"},
            usage=ResourceUsage(model_cost_usd=0.25, wall_seconds=1),
        )

    def forbidden_replay_driver(_arguments, _context):
        raise AssertionError("completed replay must not invoke a second driver")

    first_broker = _safe_broker(first_repository, first_driver)
    second_broker = _safe_broker(second_repository, forbidden_replay_driver)
    request = _safe_request()

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(first_broker.execute, request)
        assert driver_started.wait(timeout=5.0)
        with pytest.raises(SyscallRecoveryRequired):
            second_broker.execute(request)
        release_driver.set()
        completed = future.result(timeout=5.0)

    replayed = second_broker.execute(request)
    assert completed.status == "completed"
    assert replayed.to_payload() == completed.to_payload()
    assert driver_calls == 1
    state = second_repository.get_process(request.process_id).checkpoint["syscall_v1"]
    assert state["reservation"] is None
    assert tuple(state["receipts"]) == (request.request_id,)


def test_postgres_two_connection_child_delegation_is_atomic(
    postgres_repositories,
) -> None:
    first_repository, second_repository = postgres_repositories
    parent = _lease(first_repository)
    first_child = _direct_child(
        parent,
        id="child_postgres_first",
        max_model_cost_usd=3.0,
    )
    second_child = _direct_child(
        parent,
        id="child_postgres_second",
        max_model_cost_usd=3.0,
    )
    barrier = threading.Barrier(2)

    def create(repository, child):
        barrier.wait(timeout=5.0)
        try:
            repository.create_child_lease(child)
        except LeaseAttenuationConflict:
            return "rejected"
        return "created"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(
                lambda pair: create(*pair),
                (
                    (first_repository, first_child),
                    (second_repository, second_child),
                ),
            )
        )

    assert sorted(results) == ["created", "rejected"]
    persisted_parent = first_repository.get_lease(parent.id)
    assert len(persisted_parent.raw["child_delegations"]) == 1
