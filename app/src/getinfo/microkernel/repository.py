from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from math import isfinite
from typing import Any, Literal, TypeVar

from getinfo.microkernel.models import (
    ORCHESTRATION_STATUS_TO_PROCESS_STATE,
    AutonomyLease,
    CognitiveDecision,
    InterruptState,
    LeaseState,
    PriorityVector,
    ProcessBudget,
    ProcessEvent,
    ProcessState,
    ResearchInterrupt,
    ResearchProcess,
    to_plain_json,
)
from getinfo.utils import utc_now


class MicrokernelRepositoryError(RuntimeError):
    pass


class ProcessNotFound(MicrokernelRepositoryError):
    pass


class ConcurrentProcessUpdate(MicrokernelRepositoryError):
    pass


class IllegalProcessTransition(MicrokernelRepositoryError):
    def __init__(
        self,
        source_state: ProcessState,
        target_state: ProcessState,
        reason: str,
    ) -> None:
        self.source_state = source_state
        self.target_state = target_state
        self.reason = reason
        super().__init__(
            f"illegal process transition {source_state.value} -> "
            f"{target_state.value}: {reason}"
        )


class ProcessEventConflict(MicrokernelRepositoryError):
    pass


class DecisionNotFound(MicrokernelRepositoryError):
    pass


class InterruptNotFound(MicrokernelRepositoryError):
    pass


class InterruptAdmissionConflict(MicrokernelRepositoryError):
    pass


class LeaseNotFound(MicrokernelRepositoryError):
    pass


class LeaseAttenuationConflict(MicrokernelRepositoryError):
    pass


class StoredMicrokernelDataError(MicrokernelRepositoryError):
    pass


class TransactionOwnershipError(MicrokernelRepositoryError):
    pass


_SYSCALL_COMPLETION_RESERVATION_FIELDS = (
    "capability",
    "completion_authority_id",
    "completion_nonce",
    "context_receipt_sha256",
    "dossier_id",
    "lease_id",
    "operation",
    "process_id",
    "request_id",
    "request_sha256",
    "reservation_key",
    "reserved_at",
    "usage",
)


def _syscall_completion_payload(
    *,
    reservation: Mapping[str, Any],
    receipt_payload: Mapping[str, Any],
    trusted_usage: Mapping[str, Any],
) -> dict[str, Any]:
    try:
        canonical_reservation = {
            name: to_plain_json(reservation[name])
            for name in _SYSCALL_COMPLETION_RESERVATION_FIELDS
        }
    except KeyError as exc:
        raise StoredMicrokernelDataError(
            "syscall reservation integrity fields are missing"
        ) from exc
    return {
        "receipt": to_plain_json(receipt_payload),
        "reservation": canonical_reservation,
        "trusted_usage": to_plain_json(trusted_usage),
    }


def _canonical_integrity_bytes(payload: Mapping[str, Any]) -> bytes:
    return json.dumps(
        to_plain_json(payload),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")


@dataclass(frozen=True)
class _SyscallCompletionProof:
    authority_id: str
    nonce: str
    signature: str

    def __post_init__(self) -> None:
        for name in ("authority_id", "signature"):
            value = getattr(self, name)
            if not isinstance(value, str) or len(value) != 64:
                raise ValueError(f"{name} must be SHA-256 hex")
            try:
                int(value, 16)
            except ValueError as exc:
                raise ValueError(f"{name} must be SHA-256 hex") from exc
        if not isinstance(self.nonce, str) or len(self.nonce) != 64:
            raise ValueError("nonce must be 32-byte hex")
        try:
            int(self.nonce, 16)
        except ValueError as exc:
            raise ValueError("nonce must be 32-byte hex") from exc


class _SyscallCompletionCapability:
    """Opaque one-shot completion authority retained only by the broker TCB."""

    __slots__ = ("_reservation", "_sign", "_used")

    def __init__(
        self,
        reservation: Mapping[str, Any],
        sign: Callable[[Mapping[str, Any]], str],
    ) -> None:
        self._reservation = to_plain_json(reservation)
        self._sign = sign
        self._used = False

    def seal(
        self,
        *,
        receipt: Any,
        actual_usage: Any,
        finished_at: str,
    ) -> _SyscallCompletionProof:
        from getinfo.microkernel.syscalls import (
            ResourceUsage,
            SyscallReceipt,
            syscall_usage_payload,
        )

        if self._used:
            raise StoredMicrokernelDataError(
                "syscall completion capability has already been used"
            )
        if not isinstance(receipt, SyscallReceipt):
            raise TypeError("receipt must be SyscallReceipt")
        if not isinstance(actual_usage, ResourceUsage):
            raise TypeError("actual_usage must be ResourceUsage")
        reservation = self._reservation
        try:
            canonical_receipt = SyscallReceipt(
                request_id=str(reservation["request_id"]),
                request_sha256=str(reservation["request_sha256"]),
                process_id=str(reservation["process_id"]),
                lease_id=str(reservation["lease_id"]),
                dossier_id=str(reservation["dossier_id"]),
                context_receipt_sha256=str(
                    reservation["context_receipt_sha256"]
                ),
                capability=str(reservation["capability"]),
                operation=str(reservation["operation"]),
                status=receipt.status,
                output=receipt.output,
                usage=actual_usage,
                error_type=receipt.error_type,
                started_at=str(reservation["reserved_at"]),
                finished_at=finished_at,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise StoredMicrokernelDataError("invalid canonical receipt") from exc
        trusted_usage = syscall_usage_payload(actual_usage)
        payload = _syscall_completion_payload(
            reservation=reservation,
            receipt_payload=canonical_receipt.to_payload(),
            trusted_usage=trusted_usage,
        )
        self._used = True
        return _SyscallCompletionProof(
            authority_id=str(reservation["completion_authority_id"]),
            nonce=str(reservation["completion_nonce"]),
            signature=self._sign(payload),
        )


T = TypeVar("T")
LEGACY_INTERRUPT_PRIORITY_SENTINEL = -1.0
LEGACY_PROCESS_UPDATED_EPOCH_SENTINEL = -1.0


@dataclass(frozen=True)
class QueuedProcessRecord:
    process: ResearchProcess
    updated_at_epoch: float


def _json(value: Any) -> str:
    return json.dumps(
        to_plain_json(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _strict_json(value: Any, *, field: str, expected: type[T]) -> T:
    if not isinstance(value, (str, bytes, bytearray)):
        raise StoredMicrokernelDataError(f"{field} is not stored JSON text")
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise StoredMicrokernelDataError(f"{field} contains malformed JSON") from exc
    if not isinstance(parsed, expected):
        raise StoredMicrokernelDataError(
            f"{field} must decode to {expected.__name__}, got {type(parsed).__name__}"
        )
    return parsed


def _string_tuple(value: Any, *, field: str) -> tuple[str, ...]:
    items = _strict_json(value, field=field, expected=list)
    if not all(isinstance(item, str) for item in items):
        raise StoredMicrokernelDataError(f"{field} must contain only strings")
    return tuple(items)


def _row_dict(cursor: Any, row: Sequence[Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    if isinstance(row, sqlite3.Row):
        return dict(row)
    columns = [str(item[0]) for item in cursor.description or ()]
    return dict(zip(columns, row, strict=False))


def _priority_payload(priority: PriorityVector) -> dict[str, float]:
    return {
        "evidence_gap_value": priority.evidence_gap_value,
        "expected_cost_and_risk": priority.expected_cost_and_risk,
        "expected_information_gain": priority.expected_information_gain,
        "personal_research_relevance": priority.personal_research_relevance,
        "scientific_or_strategic_impact": priority.scientific_or_strategic_impact,
        "urgency": priority.urgency,
    }


def _priority_from(value: Any, *, field: str) -> PriorityVector:
    payload = _strict_json(value, field=field, expected=dict)
    required = set(_priority_payload(PriorityVector.unit()))
    if set(payload) != required:
        raise StoredMicrokernelDataError(
            f"{field} has keys {sorted(payload)}, expected {sorted(required)}"
        )
    try:
        return PriorityVector(**payload)
    except (TypeError, ValueError) as exc:
        raise StoredMicrokernelDataError(f"{field} is not a valid priority") from exc


def _budget_payload(budget: ProcessBudget) -> dict[str, float | int]:
    return {
        "max_compute_cost_usd": budget.max_compute_cost_usd,
        "max_model_cost_usd": budget.max_model_cost_usd,
        "max_wall_seconds": budget.max_wall_seconds,
    }


def _budget_from(value: Any, *, field: str) -> ProcessBudget:
    payload = _strict_json(value, field=field, expected=dict)
    required = {"max_compute_cost_usd", "max_model_cost_usd", "max_wall_seconds"}
    if set(payload) != required:
        raise StoredMicrokernelDataError(
            f"{field} has keys {sorted(payload)}, expected {sorted(required)}"
        )
    try:
        return ProcessBudget(**payload)
    except (TypeError, ValueError) as exc:
        raise StoredMicrokernelDataError(f"{field} is not a valid process budget") from exc


def _timestamp_order(value: str) -> datetime:
    normalized = f"{value[:-1]}+00:00" if value.endswith("Z") else value
    parsed = datetime.fromisoformat(normalized)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamp must include a timezone")
    return parsed


def _timestamp_epoch(value: str) -> float:
    epoch = _timestamp_order(value).timestamp()
    if not isfinite(epoch):
        raise ValueError("timestamp epoch must be finite")
    return epoch


def _finite_epoch(value: Any, *, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a finite number")
    epoch = float(value)
    if not isfinite(epoch):
        raise ValueError(f"{field} must be a finite number")
    return epoch


def _is_unique_violation(exc: Exception) -> bool:
    if isinstance(exc, sqlite3.IntegrityError):
        message = str(exc).lower()
        return "unique" in message or "primary key" in message
    return getattr(exc, "sqlstate", None) == "23505"


def _connection_in_transaction(connection: Any) -> bool | None:
    in_transaction = getattr(connection, "in_transaction", None)
    if isinstance(in_transaction, bool):
        return in_transaction

    info = getattr(connection, "info", None)
    status = getattr(info, "transaction_status", None)
    if status is None:
        return None
    status_name = str(getattr(status, "name", "")).upper()
    if status_name == "IDLE":
        return False
    if status_name in {"ACTIVE", "INTRANS", "INERROR"}:
        return True
    try:
        status_value = int(status)
    except (TypeError, ValueError):
        return None
    if status_value == 0:
        return False
    if status_value in {1, 2, 3}:
        return True
    return None


class SQLMicrokernelRepository:
    """Durable microkernel state over portable DB-API SQLite/PostgreSQL calls."""

    def __init__(
        self,
        connection: Any,
        *,
        dialect: Literal["sqlite", "postgres"],
        syscall_integrity_key: bytes | None = None,
    ) -> None:
        if dialect not in {"sqlite", "postgres"}:
            raise ValueError(f"unsupported SQL dialect: {dialect}")
        self.connection = connection
        self.dialect = dialect
        integrity_key = syscall_integrity_key or secrets.token_bytes(32)
        if not isinstance(integrity_key, bytes) or len(integrity_key) < 32:
            raise ValueError("syscall_integrity_key must contain at least 32 bytes")
        self.__syscall_integrity_key = bytes(integrity_key)
        self.__syscall_completion_authority_id = hmac.new(
            self.__syscall_integrity_key,
            b"getinfo-stage-a-syscall-completion-authority-v1",
            hashlib.sha256,
        ).hexdigest()
        self.__syscall_broker_authority = object()

    def _claim_syscall_broker_authority(self) -> object:
        """TCB-only handoff; untrusted workers never receive repository access."""
        return self.__syscall_broker_authority

    def __sign_syscall_completion(self, payload: Mapping[str, Any]) -> str:
        return hmac.new(
            self.__syscall_integrity_key,
            _canonical_integrity_bytes(payload),
            hashlib.sha256,
        ).hexdigest()

    def _sql(self, statement: str) -> str:
        return statement if self.dialect == "sqlite" else statement.replace("?", "%s")

    @contextmanager
    def _transaction(self) -> Iterator[Any]:
        if self.dialect == "sqlite":
            if self.connection.in_transaction:
                raise TransactionOwnershipError(
                    "caller-owned SQLite transactions cannot preserve the repository's "
                    "BEGIN IMMEDIATE guarantee"
                )
            self.connection.execute("BEGIN IMMEDIATE")
            try:
                yield self.connection
                self.connection.commit()
            except Exception:
                if self.connection.in_transaction:
                    self.connection.rollback()
                raise
            return

        transaction_factory = getattr(self.connection, "transaction", None)
        if callable(transaction_factory):
            with transaction_factory():
                with self.connection.cursor() as cursor:
                    yield cursor
            return

        caller_owns_transaction = _connection_in_transaction(self.connection)
        if caller_owns_transaction is None:
            raise TransactionOwnershipError(
                "PostgreSQL DB-API fallback cannot determine transaction ownership"
            )
        if caller_owns_transaction:
            raise TransactionOwnershipError(
                "caller-owned PostgreSQL transactions require connection.transaction() "
                "for safe savepoint nesting"
            )
        cursor = self.connection.cursor()
        try:
            yield cursor
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            raise
        finally:
            cursor.close()

    def _read_one(
        self,
        statement: str,
        params: Sequence[Any] = (),
    ) -> dict[str, Any] | None:
        if self.dialect == "sqlite":
            cursor = self.connection.execute(self._sql(statement), tuple(params))
            return _row_dict(cursor, cursor.fetchone())
        with self._transaction() as cursor:
            cursor.execute(self._sql(statement), tuple(params))
            return _row_dict(cursor, cursor.fetchone())

    def _read_all(
        self,
        statement: str,
        params: Sequence[Any] = (),
    ) -> list[dict[str, Any]]:
        if self.dialect == "sqlite":
            cursor = self.connection.execute(self._sql(statement), tuple(params))
            return [_row_dict(cursor, row) or {} for row in cursor.fetchall()]
        with self._transaction() as cursor:
            cursor.execute(self._sql(statement), tuple(params))
            return [_row_dict(cursor, row) or {} for row in cursor.fetchall()]

    def _backfill_interrupt_priority_scores(self) -> None:
        pending = self._read_one(
            "SELECT id FROM research_interrupts WHERE priority_score = ? LIMIT 1",
            (LEGACY_INTERRUPT_PRIORITY_SENTINEL,),
        )
        if pending is None:
            return

        with self._transaction() as executor:
            lock_suffix = " FOR UPDATE" if self.dialect == "postgres" else ""
            cursor = executor.execute(
                self._sql(
                    "SELECT id, priority_json FROM research_interrupts "
                    "WHERE priority_score = ? ORDER BY id" + lock_suffix
                ),
                (LEGACY_INTERRUPT_PRIORITY_SENTINEL,),
            )
            rows = [
                _row_dict(cursor, row) or {}
                for row in cursor.fetchall()
            ]
            scores = [
                (
                    str(row["id"]),
                    _priority_from(
                        row["priority_json"],
                        field="research_interrupts.priority_json",
                    ).score,
                )
                for row in rows
            ]
            for interrupt_id, priority_score in scores:
                updated = executor.execute(
                    self._sql(
                        "UPDATE research_interrupts SET priority_score = ? "
                        "WHERE id = ? AND priority_score = ?"
                    ),
                    (
                        priority_score,
                        interrupt_id,
                        LEGACY_INTERRUPT_PRIORITY_SENTINEL,
                    ),
                )
                if int(updated.rowcount or 0) != 1:
                    raise StoredMicrokernelDataError(
                        f"legacy interrupt {interrupt_id!r} priority backfill conflicted"
                    )

    def _backfill_process_updated_epochs(self) -> None:
        pending = self._read_one(
            "SELECT id FROM research_processes WHERE updated_at_epoch = ? LIMIT 1",
            (LEGACY_PROCESS_UPDATED_EPOCH_SENTINEL,),
        )
        if pending is None:
            return

        with self._transaction() as executor:
            lock_suffix = " FOR UPDATE" if self.dialect == "postgres" else ""
            cursor = executor.execute(
                self._sql(
                    "SELECT id, updated_at FROM research_processes "
                    "WHERE updated_at_epoch = ? ORDER BY id" + lock_suffix
                ),
                (LEGACY_PROCESS_UPDATED_EPOCH_SENTINEL,),
            )
            rows = [_row_dict(cursor, row) or {} for row in cursor.fetchall()]
            epochs: list[tuple[str, float]] = []
            for row in rows:
                process_id = str(row.get("id"))
                try:
                    epoch = _timestamp_epoch(str(row["updated_at"]))
                except (KeyError, TypeError, ValueError, OverflowError) as exc:
                    raise StoredMicrokernelDataError(
                        f"legacy process {process_id!r} has malformed updated_at"
                    ) from exc
                epochs.append((process_id, epoch))

            for process_id, epoch in epochs:
                updated = executor.execute(
                    self._sql(
                        "UPDATE research_processes SET updated_at_epoch = ? "
                        "WHERE id = ? AND updated_at_epoch = ?"
                    ),
                    (
                        epoch,
                        process_id,
                        LEGACY_PROCESS_UPDATED_EPOCH_SENTINEL,
                    ),
                )
                if int(updated.rowcount or 0) != 1:
                    raise StoredMicrokernelDataError(
                        f"legacy process {process_id!r} epoch backfill conflicted"
                    )

    @staticmethod
    def _decode_record(
        record_type: str,
        record_id: Any,
        factory: Callable[[], T],
    ) -> T:
        try:
            return factory()
        except StoredMicrokernelDataError:
            raise
        except (KeyError, TypeError, ValueError) as exc:
            raise StoredMicrokernelDataError(
                f"stored {record_type} {record_id!r} is invalid"
            ) from exc

    @staticmethod
    def _process(row: Mapping[str, Any]) -> ResearchProcess:
        def build() -> ResearchProcess:
            envelope = _strict_json(
                row["raw_json"], field="research_processes.raw_json", expected=dict
            )
            if set(envelope) != {"priority", "raw"}:
                raise StoredMicrokernelDataError(
                    "research_processes.raw_json must contain priority and raw"
                )
            priority = _priority_from(
                _json(envelope["priority"]), field="research_processes.raw_json.priority"
            )
            if float(row["priority_score"]) != priority.score:
                raise StoredMicrokernelDataError("stored process priority score drifted")
            if str(row["priority_tier"]) != priority.tier:
                raise StoredMicrokernelDataError("stored process priority tier drifted")
            raw = envelope["raw"]
            if not isinstance(raw, dict):
                raise StoredMicrokernelDataError("stored process raw payload must be an object")
            return ResearchProcess(
                id=str(row["id"]),
                dossier_id=str(row["dossier_id"]),
                parent_process_id=(
                    str(row["parent_process_id"])
                    if row.get("parent_process_id") is not None
                    else None
                ),
                process_type=str(row["process_type"]),
                objective=str(row["objective"]),
                state=ProcessState(str(row["state"])),
                priority=priority,
                autonomy_lease_id=(
                    str(row["autonomy_lease_id"])
                    if row.get("autonomy_lease_id") is not None
                    else None
                ),
                context_snapshot_id=(
                    str(row["context_snapshot_id"])
                    if row.get("context_snapshot_id") is not None
                    else None
                ),
                evidence_ids=_string_tuple(
                    row["evidence_ids_json"], field="research_processes.evidence_ids_json"
                ),
                dependencies=_string_tuple(
                    row["dependencies_json"], field="research_processes.dependencies_json"
                ),
                budget=_budget_from(
                    row["budget_json"], field="research_processes.budget_json"
                ),
                deadline=str(row["deadline"]) if row.get("deadline") is not None else None,
                checkpoint=_strict_json(
                    row["checkpoint_json"],
                    field="research_processes.checkpoint_json",
                    expected=dict,
                ),
                attempts=int(row["attempts"]),
                blockers=_string_tuple(
                    row["blockers_json"], field="research_processes.blockers_json"
                ),
                result_refs=_string_tuple(
                    row["result_refs_json"], field="research_processes.result_refs_json"
                ),
                version=int(row["version"]),
                created_at=str(row["created_at"]),
                updated_at=str(row["updated_at"]),
                raw=raw,
            )

        return SQLMicrokernelRepository._decode_record("process", row.get("id"), build)

    @staticmethod
    def _queued_process_record(row: Mapping[str, Any]) -> QueuedProcessRecord:
        try:
            epoch = _finite_epoch(
                row.get("updated_at_epoch"),
                field="research_processes.updated_at_epoch",
            )
        except ValueError as exc:
            raise StoredMicrokernelDataError(str(exc)) from exc
        if epoch == LEGACY_PROCESS_UPDATED_EPOCH_SENTINEL:
            raise StoredMicrokernelDataError(
                "research process epoch sentinel remained after backfill"
            )
        return QueuedProcessRecord(
            process=SQLMicrokernelRepository._process(row),
            updated_at_epoch=epoch,
        )

    @staticmethod
    def _interrupt(row: Mapping[str, Any]) -> ResearchInterrupt:
        def build() -> ResearchInterrupt:
            priority = _priority_from(
                row["priority_json"], field="research_interrupts.priority_json"
            )
            if float(row["priority_score"]) != priority.score:
                raise StoredMicrokernelDataError("stored interrupt priority score drifted")
            return ResearchInterrupt(
                id=str(row["id"]),
                dedupe_key=str(row["dedupe_key"]),
                dossier_id=str(row["dossier_id"]) if row.get("dossier_id") is not None else None,
                interrupt_type=str(row["interrupt_type"]),
                source_ref=str(row["source_ref"]),
                state=InterruptState(str(row["state"])),
                priority=priority,
                payload=_strict_json(
                    row["payload_json"], field="research_interrupts.payload_json", expected=dict
                ),
                first_seen_at=str(row["first_seen_at"]),
                last_seen_at=str(row["last_seen_at"]),
                occurrence_count=int(row["occurrence_count"]),
                consumed_by_process_id=(
                    str(row["consumed_by_process_id"])
                    if row.get("consumed_by_process_id") is not None
                    else None
                ),
            )

        return SQLMicrokernelRepository._decode_record("interrupt", row.get("id"), build)

    @staticmethod
    def _lease(row: Mapping[str, Any]) -> AutonomyLease:
        def build() -> AutonomyLease:
            public_side_effects = int(row["public_side_effects"])
            if public_side_effects not in {0, 1}:
                raise StoredMicrokernelDataError(
                    "autonomy_leases.public_side_effects must be 0 or 1"
                )
            return AutonomyLease(
                id=str(row["id"]),
                principal=str(row["principal"]),
                purpose=str(row["purpose"]),
                state=LeaseState(str(row["state"])),
                dossier_ids=_string_tuple(
                    row["dossier_ids_json"], field="autonomy_leases.dossier_ids_json"
                ),
                allowed_capabilities=_string_tuple(
                    row["allowed_capabilities_json"],
                    field="autonomy_leases.allowed_capabilities_json",
                ),
                allowed_paths=_string_tuple(
                    row["allowed_paths_json"], field="autonomy_leases.allowed_paths_json"
                ),
                allowed_services=_string_tuple(
                    row["allowed_services_json"], field="autonomy_leases.allowed_services_json"
                ),
                allowed_network_scopes=_string_tuple(
                    row["allowed_network_scopes_json"],
                    field="autonomy_leases.allowed_network_scopes_json",
                ),
                privacy_scopes=_string_tuple(
                    row["privacy_scopes_json"], field="autonomy_leases.privacy_scopes_json"
                ),
                max_model_cost_usd=float(row["max_model_cost_usd"]),
                max_compute_cost_usd=float(row["max_compute_cost_usd"]),
                max_wall_seconds=int(row["max_wall_seconds"]),
                rollback_anchor=(
                    str(row["rollback_anchor"])
                    if row.get("rollback_anchor") is not None
                    else None
                ),
                public_side_effects=bool(public_side_effects),
                parent_lease_id=(
                    str(row["parent_lease_id"])
                    if row.get("parent_lease_id") is not None
                    else None
                ),
                issued_at=str(row["issued_at"]),
                expires_at=str(row["expires_at"]),
                raw=_strict_json(
                    row["raw_json"], field="autonomy_leases.raw_json", expected=dict
                ),
            )

        return SQLMicrokernelRepository._decode_record("lease", row.get("id"), build)

    @staticmethod
    def _event(row: Mapping[str, Any]) -> ProcessEvent:
        def build() -> ProcessEvent:
            return ProcessEvent(
                id=str(row["id"]),
                process_id=str(row["process_id"]),
                sequence_no=int(row["sequence_no"]),
                event_type=str(row["event_type"]),
                actor_type=str(row["actor_type"]),
                actor_id=str(row["actor_id"]) if row.get("actor_id") is not None else None,
                payload=_strict_json(
                    row["payload_json"],
                    field="research_process_events.payload_json",
                    expected=dict,
                ),
                created_at=str(row["created_at"]),
            )

        return SQLMicrokernelRepository._decode_record("event", row.get("id"), build)

    @staticmethod
    def _decision(row: Mapping[str, Any]) -> CognitiveDecision:
        def build() -> CognitiveDecision:
            return CognitiveDecision(
                id=str(row["id"]),
                process_id=str(row["process_id"]),
                operation=str(row["operation"]),
                decision_summary=str(row["decision_summary"]),
                evidence_ids=_string_tuple(
                    row["evidence_ids_json"],
                    field="cognitive_decisions.evidence_ids_json",
                ),
                uncertainty=float(row["uncertainty"]),
                proposed_syscalls=tuple(
                    _strict_json(
                        row["proposed_syscalls_json"],
                        field="cognitive_decisions.proposed_syscalls_json",
                        expected=list,
                    )
                ),
                child_workflow_requests=tuple(
                    _strict_json(
                        row["child_workflow_requests_json"],
                        field="cognitive_decisions.child_workflow_requests_json",
                        expected=list,
                    )
                ),
                expected_information_gain=float(row["expected_information_gain"]),
                stop_or_continue=str(row["stop_or_continue"]),
                created_at=str(row["created_at"]),
                raw=_strict_json(
                    row["raw_json"],
                    field="cognitive_decisions.raw_json",
                    expected=dict,
                ),
            )

        return SQLMicrokernelRepository._decode_record("decision", row.get("id"), build)

    @staticmethod
    def _process_values(process: ResearchProcess) -> tuple[Any, ...]:
        envelope = {"priority": _priority_payload(process.priority), "raw": process.raw}
        return (
            process.id,
            process.dossier_id,
            process.parent_process_id,
            process.process_type,
            process.objective,
            process.state.value,
            process.priority.score,
            process.priority.tier,
            process.autonomy_lease_id,
            process.context_snapshot_id,
            _json(process.evidence_ids),
            _json(process.dependencies),
            _json(_budget_payload(process.budget)),
            process.deadline,
            _json(process.checkpoint),
            process.attempts,
            _json(process.blockers),
            _json(process.result_refs),
            process.version,
            process.created_at,
            process.updated_at,
            _timestamp_epoch(process.updated_at),
            _json(envelope),
        )

    def _require_process(self, executor: Any, process_id: str, *, lock: bool) -> None:
        suffix = " FOR UPDATE" if lock and self.dialect == "postgres" else ""
        cursor = executor.execute(
            self._sql(f"SELECT id FROM research_processes WHERE id = ?{suffix}"),
            (process_id,),
        )
        if cursor.fetchone() is None:
            raise ProcessNotFound(process_id)

    def _next_event_sequence(self, executor: Any, process_id: str) -> int:
        suffix = " FOR UPDATE" if self.dialect == "postgres" else ""
        cursor = executor.execute(
            self._sql(
                "SELECT sequence_no FROM research_process_events "
                "WHERE process_id = ? ORDER BY sequence_no DESC LIMIT 1" + suffix
            ),
            (process_id,),
        )
        row = cursor.fetchone()
        return 1 if row is None else int(row[0]) + 1

    def _append_event_in_transaction(
        self,
        executor: Any,
        process_id: str,
        *,
        event_type: str,
        actor_type: str,
        actor_id: str | None,
        payload: Mapping[str, Any],
        event_id: str | None,
        created_at: str | None,
        lock_process: bool,
    ) -> ProcessEvent:
        if lock_process:
            self._require_process(executor, process_id, lock=True)
        event = ProcessEvent(
            id=event_id or f"process_event_{uuid.uuid4().hex}",
            process_id=process_id,
            sequence_no=self._next_event_sequence(executor, process_id),
            event_type=event_type,
            actor_type=actor_type,
            actor_id=actor_id,
            payload=payload,
            created_at=created_at or utc_now(),
        )
        try:
            executor.execute(
                self._sql(
                    """
                    INSERT INTO research_process_events
                      (id, process_id, sequence_no, event_type, actor_type, actor_id,
                       payload_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """
                ),
                (
                    event.id,
                    event.process_id,
                    event.sequence_no,
                    event.event_type,
                    event.actor_type,
                    event.actor_id,
                    _json(event.payload),
                    event.created_at,
                ),
            )
        except Exception as exc:
            if _is_unique_violation(exc):
                raise ProcessEventConflict(
                    f"event identity or sequence conflict for process {process_id}"
                ) from exc
            raise
        return event

    def create_process(self, process: ResearchProcess) -> ResearchProcess:
        if process.version != 1:
            raise ValueError("new process version must be 1")
        with self._transaction() as executor:
            executor.execute(
                self._sql(
                    """
                    INSERT INTO research_processes
                      (id, dossier_id, parent_process_id, process_type, objective, state,
                       priority_score, priority_tier, autonomy_lease_id, context_snapshot_id,
                       evidence_ids_json, dependencies_json, budget_json, deadline,
                       checkpoint_json, attempts, blockers_json, result_refs_json, version,
                       created_at, updated_at, updated_at_epoch, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """
                ),
                self._process_values(process),
            )
            self._append_event_in_transaction(
                executor,
                process.id,
                event_type="process.created",
                actor_type="system",
                actor_id="microkernel.repository",
                payload={"state": process.state.value, "version": process.version},
                event_id=None,
                created_at=process.created_at,
                lock_process=False,
            )
        return self.get_process(process.id)

    def create_process_if_absent(
        self,
        process: ResearchProcess,
    ) -> tuple[ResearchProcess, bool]:
        """Idempotently create one deterministically identified process."""
        if process.version != 1:
            raise ValueError("new process version must be 1")
        created = False
        with self._transaction() as executor:
            cursor = executor.execute(
                self._sql(
                    """
                    INSERT INTO research_processes
                      (id, dossier_id, parent_process_id, process_type, objective, state,
                       priority_score, priority_tier, autonomy_lease_id, context_snapshot_id,
                       evidence_ids_json, dependencies_json, budget_json, deadline,
                       checkpoint_json, attempts, blockers_json, result_refs_json, version,
                       created_at, updated_at, updated_at_epoch, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO NOTHING
                    """
                ),
                self._process_values(process),
            )
            created = int(cursor.rowcount or 0) == 1
            if created:
                self._append_event_in_transaction(
                    executor,
                    process.id,
                    event_type="process.created",
                    actor_type="system",
                    actor_id="microkernel.repository",
                    payload={"state": process.state.value, "version": process.version},
                    event_id=None,
                    created_at=process.created_at,
                    lock_process=False,
                )
        return self.get_process(process.id), created

    def get_process(self, process_id: str) -> ResearchProcess:
        row = self._read_one(
            "SELECT * FROM research_processes WHERE id = ?", (process_id,)
        )
        if row is None:
            raise ProcessNotFound(process_id)
        return self._process(row)

    def update_process(
        self,
        process: ResearchProcess,
        *,
        expected_version: int,
        blocker_cleared: bool = False,
        event_type: str = "process.updated",
        actor_type: str = "system",
        actor_id: str | None = "microkernel.repository",
        event_payload: Mapping[str, Any] | None = None,
        event_id: str | None = None,
        event_created_at: str | None = None,
    ) -> ResearchProcess:
        if process.version not in {expected_version, expected_version + 1}:
            raise ValueError(
                "updated process input version must equal expected_version or expected_version + 1"
            )
        with self._transaction() as executor:
            lock_suffix = " FOR UPDATE" if self.dialect == "postgres" else ""
            cursor = executor.execute(
                self._sql(
                    f"SELECT state, version FROM research_processes WHERE id = ?{lock_suffix}"
                ),
                (process.id,),
            )
            row = cursor.fetchone()
            if row is None:
                raise ProcessNotFound(process.id)
            current_state = str(row[0])
            current_version = int(row[1])
            if current_version != expected_version:
                raise ConcurrentProcessUpdate(
                    f"process {process.id} has version {current_version}, not {expected_version}"
                )

            persisted_state = ProcessState(current_state)
            if process.state is not persisted_state:
                from getinfo.microkernel.state_machine import validate_process_transition

                transition = validate_process_transition(
                    persisted_state,
                    process.state,
                    blocker_cleared=blocker_cleared,
                )
                if not transition.allowed:
                    raise IllegalProcessTransition(
                        persisted_state,
                        process.state,
                        transition.reason,
                    )

            persisted = replace(process, version=expected_version + 1)
            values = self._process_values(persisted)
            update_cursor = executor.execute(
                self._sql(
                    """
                    UPDATE research_processes
                    SET dossier_id = ?, parent_process_id = ?, process_type = ?, objective = ?,
                        state = ?, priority_score = ?, priority_tier = ?, autonomy_lease_id = ?,
                        context_snapshot_id = ?, evidence_ids_json = ?, dependencies_json = ?,
                        budget_json = ?, deadline = ?, checkpoint_json = ?, attempts = ?,
                        blockers_json = ?, result_refs_json = ?, version = ?, created_at = ?,
                        updated_at = ?, updated_at_epoch = ?, raw_json = ?
                    WHERE id = ? AND version = ?
                    """
                ),
                values[1:] + (persisted.id, expected_version),
            )
            if int(update_cursor.rowcount or 0) != 1:
                raise ConcurrentProcessUpdate(
                    f"process {process.id} no longer has version {expected_version}"
                )
            payload = event_payload or {
                "from_state": current_state,
                "to_state": persisted.state.value,
                "version": persisted.version,
            }
            self._append_event_in_transaction(
                executor,
                persisted.id,
                event_type=event_type,
                actor_type=actor_type,
                actor_id=actor_id,
                payload=payload,
                event_id=event_id,
                created_at=event_created_at or persisted.updated_at,
                lock_process=False,
            )
        return self.get_process(process.id)

    def list_runnable_process_records(
        self,
        *,
        limit: int,
    ) -> list[QueuedProcessRecord]:
        if isinstance(limit, bool) or limit <= 0:
            raise ValueError("limit must be a positive integer")
        self._backfill_process_updated_epochs()
        rows = self._read_all(
            """
            SELECT * FROM research_processes
            WHERE state = ?
            ORDER BY priority_score DESC, updated_at_epoch ASC, id ASC
            LIMIT ?
            """,
            (ProcessState.QUEUED.value, limit),
        )
        return [self._queued_process_record(row) for row in rows]

    def list_runnable_processes(self, *, limit: int) -> list[ResearchProcess]:
        return [
            record.process
            for record in self.list_runnable_process_records(limit=limit)
        ]

    def list_active_recovery_processes(
        self,
        *,
        limit: int,
        states: tuple[ProcessState, ...] | None = None,
    ) -> list[ResearchProcess]:
        """Return a bounded deterministic window of non-terminal runtime work."""
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ValueError("limit must be a positive integer")
        self._backfill_process_updated_epochs()
        selected_states = states or (
            ProcessState.RUNNING,
            ProcessState.WAITING_FOR_EVIDENCE,
            ProcessState.WAITING_FOR_CHILD,
            ProcessState.WAITING_FOR_LEASE,
        )
        if not selected_states or any(
            not isinstance(state, ProcessState) for state in selected_states
        ):
            raise ValueError("states must contain ProcessState values")
        state_values = tuple(dict.fromkeys(state.value for state in selected_states))
        placeholders = ", ".join("?" for _item in state_values)
        rows = self._read_all(
            f"""
            SELECT * FROM research_processes
            WHERE state IN ({placeholders})
            ORDER BY updated_at_epoch ASC, id ASC
            LIMIT ?
            """,
            (*state_values, limit),
        )
        return [self._process(row) for row in rows]

    def list_oldest_queued_process_records(
        self,
        *,
        limit: int,
    ) -> list[QueuedProcessRecord]:
        if isinstance(limit, bool) or limit <= 0:
            raise ValueError("limit must be a positive integer")
        self._backfill_process_updated_epochs()
        rows = self._read_all(
            """
            SELECT * FROM research_processes
            WHERE state = ?
            ORDER BY updated_at_epoch ASC, id ASC
            LIMIT ?
            """,
            (ProcessState.QUEUED.value, limit),
        )
        return [self._queued_process_record(row) for row in rows]

    def list_oldest_queued_processes(self, *, limit: int) -> list[ResearchProcess]:
        return [
            record.process
            for record in self.list_oldest_queued_process_records(limit=limit)
        ]

    def list_starved_queued_processes(
        self,
        *,
        cutoff_epoch: float,
        limit: int,
        after_updated_epoch: float | None = None,
        after_id: str | None = None,
    ) -> list[QueuedProcessRecord]:
        if isinstance(limit, bool) or limit <= 0:
            raise ValueError("limit must be a positive integer")
        cutoff = _finite_epoch(cutoff_epoch, field="cutoff_epoch")
        if (after_updated_epoch is None) != (after_id is None):
            raise ValueError("keyset cursor requires both updated epoch and id")
        cursor_epoch: float | None = None
        if after_updated_epoch is not None:
            cursor_epoch = _finite_epoch(
                after_updated_epoch,
                field="after_updated_epoch",
            )
            if not isinstance(after_id, str) or not after_id.strip():
                raise ValueError("keyset cursor id must be a nonempty string")
            if cursor_epoch > cutoff:
                raise ValueError("keyset cursor epoch must not exceed cutoff")

        self._backfill_process_updated_epochs()
        if cursor_epoch is None:
            rows = self._read_all(
                """
                SELECT * FROM research_processes
                WHERE state = ? AND updated_at_epoch <= ?
                ORDER BY updated_at_epoch ASC, id ASC
                LIMIT ?
                """,
                (ProcessState.QUEUED.value, cutoff, limit),
            )
        else:
            rows = self._read_all(
                """
                SELECT * FROM research_processes
                WHERE state = ? AND updated_at_epoch <= ?
                  AND (updated_at_epoch > ? OR (updated_at_epoch = ? AND id > ?))
                ORDER BY updated_at_epoch ASC, id ASC
                LIMIT ?
                """,
                (
                    ProcessState.QUEUED.value,
                    cutoff,
                    cursor_epoch,
                    cursor_epoch,
                    after_id,
                    limit,
                ),
            )
        return [self._queued_process_record(row) for row in rows]

    def upsert_interrupt(self, interrupt: ResearchInterrupt) -> ResearchInterrupt:
        self._backfill_interrupt_priority_scores()
        with self._transaction() as executor:
            insert_cursor = executor.execute(
                self._sql(
                    """
                    INSERT INTO research_interrupts
                      (id, dedupe_key, dossier_id, interrupt_type, source_ref, state,
                       priority_json, priority_score, payload_json, first_seen_at,
                       last_seen_at, occurrence_count, consumed_by_process_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(dedupe_key) DO NOTHING
                    """
                ),
                (
                    interrupt.id,
                    interrupt.dedupe_key,
                    interrupt.dossier_id,
                    interrupt.interrupt_type,
                    interrupt.source_ref,
                    interrupt.state.value,
                    _json(_priority_payload(interrupt.priority)),
                    interrupt.priority.score,
                    _json(interrupt.payload),
                    interrupt.first_seen_at,
                    interrupt.last_seen_at,
                    interrupt.occurrence_count,
                    interrupt.consumed_by_process_id,
                ),
            )
            if int(insert_cursor.rowcount or 0) == 1:
                result_id = interrupt.id
            else:
                suffix = " FOR UPDATE" if self.dialect == "postgres" else ""
                cursor = executor.execute(
                    self._sql(
                        f"SELECT * FROM research_interrupts WHERE dedupe_key = ?{suffix}"
                    ),
                    (interrupt.dedupe_key,),
                )
                row = _row_dict(cursor, cursor.fetchone())
                if row is None:
                    raise StoredMicrokernelDataError(
                        f"interrupt dedupe row {interrupt.dedupe_key!r} disappeared"
                    )
                existing = self._interrupt(row)
                last_seen_at = max(
                    (existing.last_seen_at, interrupt.last_seen_at), key=_timestamp_order
                )
                merged = replace(
                    existing,
                    priority=interrupt.priority,
                    payload=interrupt.payload,
                    last_seen_at=last_seen_at,
                    occurrence_count=existing.occurrence_count + interrupt.occurrence_count,
                )
                executor.execute(
                    self._sql(
                        """
                        UPDATE research_interrupts
                        SET priority_json = ?, priority_score = ?, payload_json = ?,
                            last_seen_at = ?, occurrence_count = ?
                        WHERE id = ?
                        """
                    ),
                    (
                        _json(_priority_payload(merged.priority)),
                        merged.priority.score,
                        _json(merged.payload),
                        merged.last_seen_at,
                        merged.occurrence_count,
                        merged.id,
                    ),
                )
                result_id = merged.id
        result = self._read_one(
            "SELECT * FROM research_interrupts WHERE id = ?", (result_id,)
        )
        if result is None:
            raise StoredMicrokernelDataError(f"interrupt {result_id!r} disappeared")
        return self._interrupt(result)

    def list_pending_interrupts(self, *, limit: int) -> list[ResearchInterrupt]:
        if isinstance(limit, bool) or limit <= 0:
            raise ValueError("limit must be a positive integer")
        self._backfill_interrupt_priority_scores()
        rows = self._read_all(
            """
            SELECT * FROM research_interrupts
            WHERE state IN (?, ?)
            ORDER BY priority_score DESC, first_seen_at ASC, id ASC
            LIMIT ?
            """,
            (InterruptState.CANDIDATE.value, InterruptState.QUEUED.value, limit),
        )
        return [self._interrupt(row) for row in rows]

    def get_interrupt(self, interrupt_id: str) -> ResearchInterrupt:
        row = self._read_one(
            "SELECT * FROM research_interrupts WHERE id = ?",
            (interrupt_id,),
        )
        if row is None:
            raise InterruptNotFound(interrupt_id)
        return self._interrupt(row)

    def admit_interrupt_process(
        self,
        interrupt_id: str,
        process: ResearchProcess,
    ) -> tuple[ResearchInterrupt, ResearchProcess]:
        """Atomically persist a queued process and consume its queued interrupt."""
        if process.version != 1:
            raise ValueError("new process version must be 1")
        if process.state is not ProcessState.QUEUED:
            raise ValueError("admitted process must start queued")

        from getinfo.microkernel.state_machine import (
            validate_interrupt_transition,
            validate_process_transition,
        )

        process_transition = validate_process_transition(
            ProcessState.CANDIDATE,
            ProcessState.QUEUED,
        )
        if not process_transition.allowed:
            raise InterruptAdmissionConflict(process_transition.reason)

        with self._transaction() as executor:
            lock_suffix = " FOR UPDATE" if self.dialect == "postgres" else ""
            cursor = executor.execute(
                self._sql(
                    f"SELECT * FROM research_interrupts WHERE id = ?{lock_suffix}"
                ),
                (interrupt_id,),
            )
            row = _row_dict(cursor, cursor.fetchone())
            if row is None:
                raise InterruptNotFound(interrupt_id)
            interrupt = self._interrupt(row)

            if interrupt.state is InterruptState.CONSUMED:
                if interrupt.consumed_by_process_id is None:
                    raise StoredMicrokernelDataError(
                        f"consumed interrupt {interrupt.id!r} has no process binding"
                    )
                process_cursor = executor.execute(
                    self._sql("SELECT * FROM research_processes WHERE id = ?"),
                    (interrupt.consumed_by_process_id,),
                )
                process_row = _row_dict(process_cursor, process_cursor.fetchone())
                if process_row is None:
                    raise StoredMicrokernelDataError(
                        f"consumed interrupt {interrupt.id!r} references a missing process"
                    )
                return interrupt, self._process(process_row)

            transition = validate_interrupt_transition(
                interrupt.state,
                InterruptState.CONSUMED,
            )
            if not transition.allowed:
                raise InterruptAdmissionConflict(transition.reason)
            if interrupt.dossier_id is None:
                raise InterruptAdmissionConflict("interrupt has unresolved dossier")
            if process.dossier_id != interrupt.dossier_id:
                raise InterruptAdmissionConflict(
                    "process dossier does not match interrupt dossier"
                )

            executor.execute(
                self._sql(
                    """
                    INSERT INTO research_processes
                      (id, dossier_id, parent_process_id, process_type, objective, state,
                       priority_score, priority_tier, autonomy_lease_id, context_snapshot_id,
                       evidence_ids_json, dependencies_json, budget_json, deadline,
                       checkpoint_json, attempts, blockers_json, result_refs_json, version,
                       created_at, updated_at, updated_at_epoch, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """
                ),
                self._process_values(process),
            )
            self._append_event_in_transaction(
                executor,
                process.id,
                event_type="process.created",
                actor_type="system",
                actor_id="microkernel.scheduler",
                payload={
                    "interrupt_id": interrupt.id,
                    "state": process.state.value,
                    "version": process.version,
                },
                event_id=None,
                created_at=process.created_at,
                lock_process=False,
            )
            update_cursor = executor.execute(
                self._sql(
                    """
                    UPDATE research_interrupts
                    SET state = ?, consumed_by_process_id = ?
                    WHERE id = ? AND state = ?
                    """
                ),
                (
                    InterruptState.CONSUMED.value,
                    process.id,
                    interrupt.id,
                    InterruptState.QUEUED.value,
                ),
            )
            if int(update_cursor.rowcount or 0) != 1:
                raise InterruptAdmissionConflict(
                    f"interrupt {interrupt.id!r} changed during admission"
                )

        return self.get_interrupt(interrupt_id), self.get_process(process.id)

    def _insert_lease(self, executor: Any, lease: AutonomyLease) -> None:
        executor.execute(
            self._sql(
                """
                INSERT INTO autonomy_leases
                  (id, principal, purpose, state, dossier_ids_json,
                   allowed_capabilities_json, allowed_paths_json, allowed_services_json,
                   allowed_network_scopes_json, privacy_scopes_json,
                   max_model_cost_usd, max_compute_cost_usd, max_wall_seconds,
                   rollback_anchor, public_side_effects, parent_lease_id,
                   issued_at, expires_at, raw_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """
            ),
            (
                lease.id,
                lease.principal,
                lease.purpose,
                lease.state.value,
                _json(lease.dossier_ids),
                _json(lease.allowed_capabilities),
                _json(lease.allowed_paths),
                _json(lease.allowed_services),
                _json(lease.allowed_network_scopes),
                _json(lease.privacy_scopes),
                lease.max_model_cost_usd,
                lease.max_compute_cost_usd,
                lease.max_wall_seconds,
                lease.rollback_anchor,
                int(lease.public_side_effects),
                lease.parent_lease_id,
                lease.issued_at,
                lease.expires_at,
                _json(lease.raw),
            ),
        )

    def create_lease(self, lease: AutonomyLease) -> AutonomyLease:
        with self._transaction() as executor:
            self._insert_lease(executor, lease)
        return self.get_lease(lease.id)

    def create_child_lease(self, lease: AutonomyLease) -> AutonomyLease:
        """Atomically reserve parent allowance and persist an attenuated child lease."""
        from getinfo.microkernel.autonomy import (
            _ROLLBACK_REQUIRED,
            _canonical_network_scopes,
            _canonical_paths,
            _network_scope_contains,
            _path_is_contained,
        )
        from getinfo.microkernel.syscalls import syscall_usage_payload

        parent_id = lease.parent_lease_id
        if parent_id is None:
            raise LeaseAttenuationConflict("child lease must name its parent")
        delegated_usage = {
            "model_cost_usd": lease.max_model_cost_usd,
            "compute_cost_usd": lease.max_compute_cost_usd,
            "wall_seconds": lease.max_wall_seconds,
        }
        with self._transaction() as executor:
            lock_suffix = " FOR UPDATE" if self.dialect == "postgres" else ""
            cursor = executor.execute(
                self._sql(f"SELECT * FROM autonomy_leases WHERE id = ?{lock_suffix}"),
                (parent_id,),
            )
            row = _row_dict(cursor, cursor.fetchone())
            if row is None:
                raise LeaseNotFound(parent_id)
            parent = self._lease(row)
            if parent.state is not LeaseState.ACTIVE:
                raise LeaseAttenuationConflict("parent lease is not active")
            if lease.state is not LeaseState.ACTIVE:
                raise LeaseAttenuationConflict("child lease must start active")
            if _timestamp_order(lease.issued_at) < _timestamp_order(parent.issued_at):
                raise LeaseAttenuationConflict("child issuance predates parent")
            if _timestamp_order(parent.expires_at) <= _timestamp_order(lease.issued_at):
                raise LeaseAttenuationConflict("parent lease is expired")
            if _timestamp_order(lease.expires_at) > _timestamp_order(parent.expires_at):
                raise LeaseAttenuationConflict("child expiry exceeds parent expiry")
            if (
                _timestamp_order(lease.expires_at)
                - _timestamp_order(lease.issued_at)
            ).total_seconds() > lease.max_wall_seconds:
                raise LeaseAttenuationConflict("child expiry exceeds its wall budget")

            if not set(lease.dossier_ids).issubset(parent.dossier_ids):
                raise LeaseAttenuationConflict("child dossier scope expands parent")
            if not set(lease.allowed_capabilities).issubset(
                parent.allowed_capabilities
            ):
                raise LeaseAttenuationConflict("child capability scope expands parent")
            child_paths = _canonical_paths(lease.allowed_paths)
            if child_paths != lease.allowed_paths or any(
                not any(
                    _path_is_contained(child_path, parent_path)
                    for parent_path in parent.allowed_paths
                )
                for child_path in child_paths
            ):
                raise LeaseAttenuationConflict("child path scope expands parent")
            if not set(lease.allowed_services).issubset(parent.allowed_services):
                raise LeaseAttenuationConflict("child service scope expands parent")
            child_network_scopes = _canonical_network_scopes(
                lease.allowed_network_scopes
            )
            if child_network_scopes != lease.allowed_network_scopes or any(
                not any(
                    _network_scope_contains(child_scope, parent_scope)
                    for parent_scope in parent.allowed_network_scopes
                )
                for child_scope in child_network_scopes
            ):
                raise LeaseAttenuationConflict("child network scope expands parent")
            if not set(lease.privacy_scopes).issubset(parent.privacy_scopes):
                raise LeaseAttenuationConflict("child privacy scope expands parent")
            if lease.public_side_effects and not parent.public_side_effects:
                raise LeaseAttenuationConflict("child public side effects expand parent")
            child_capabilities = set(lease.allowed_capabilities)
            if child_capabilities.intersection(
                capability.value for capability in _ROLLBACK_REQUIRED
            ) and lease.rollback_anchor != parent.rollback_anchor:
                raise LeaseAttenuationConflict("child rollback anchor is invalid")

            child_raw = to_plain_json(lease.raw)
            try:
                child_usage = syscall_usage_payload(child_raw.get("usage"))
            except (TypeError, ValueError) as exc:
                raise LeaseAttenuationConflict("child usage is malformed") from exc
            if any(value != 0 for value in child_usage.values()):
                raise LeaseAttenuationConflict("child lease cannot start with usage")
            for bucket_name in ("reservations", "child_delegations"):
                bucket = child_raw.get(bucket_name)
                if not isinstance(bucket, dict) or bucket:
                    raise LeaseAttenuationConflict(
                        f"child {bucket_name} must start empty"
                    )

            parent_raw = to_plain_json(parent.raw)
            try:
                allocated = syscall_usage_payload(parent_raw.get("usage"))
            except (TypeError, ValueError) as exc:
                raise StoredMicrokernelDataError("parent lease usage is malformed") from exc
            for bucket_name in ("reservations", "child_delegations"):
                bucket = parent_raw.get(bucket_name, {})
                if not isinstance(bucket, dict):
                    raise StoredMicrokernelDataError(
                        f"parent lease {bucket_name} are malformed"
                    )
                for item in bucket.values():
                    try:
                        item_usage = syscall_usage_payload(item)
                    except (TypeError, ValueError) as exc:
                        raise StoredMicrokernelDataError(
                            f"parent lease {bucket_name} are malformed"
                        ) from exc
                    for name, value in item_usage.items():
                        allocated[name] += value
            limits = {
                "model_cost_usd": parent.max_model_cost_usd,
                "compute_cost_usd": parent.max_compute_cost_usd,
                "wall_seconds": parent.max_wall_seconds,
            }
            if any(
                allocated[name] + delegated_usage[name] > limits[name]
                for name in delegated_usage
            ):
                raise LeaseAttenuationConflict("child lease exceeds parent allowance")

            delegations = parent_raw.setdefault("child_delegations", {})
            if not isinstance(delegations, dict):
                raise StoredMicrokernelDataError(
                    "parent lease child_delegations are malformed"
                )
            delegations[lease.id] = delegated_usage
            executor.execute(
                self._sql("UPDATE autonomy_leases SET raw_json = ? WHERE id = ?"),
                (_json(parent_raw), parent.id),
            )
            self._insert_lease(executor, lease)
        return self.get_lease(lease.id)

    def get_lease(self, lease_id: str) -> AutonomyLease:
        row = self._read_one("SELECT * FROM autonomy_leases WHERE id = ?", (lease_id,))
        if row is None:
            raise LeaseNotFound(lease_id)
        return self._lease(row)

    def inspect_syscall_request(
        self,
        *,
        process_id: str,
        request_id: str,
        request_sha256: str,
    ) -> Mapping[str, Any]:
        """Inspect durable idempotency state before applying current execution policy."""
        try:
            process = self.get_process(process_id)
        except ProcessNotFound:
            return {"status": "process_not_found"}
        syscall_state = process.checkpoint.get("syscall_v1")
        if syscall_state is None:
            return {"status": "new"}
        if not isinstance(syscall_state, Mapping):
            return {"status": "malformed_syscall_checkpoint"}
        receipts = syscall_state.get("receipts")
        if not isinstance(receipts, Mapping):
            return {"status": "malformed_syscall_checkpoint"}
        stored_receipt = receipts.get(request_id)
        if stored_receipt is not None:
            if not isinstance(stored_receipt, Mapping):
                return {"status": "malformed_syscall_checkpoint"}
            if stored_receipt.get("request_sha256") != request_sha256:
                return {"status": "request_id_conflict"}
            return {"status": "replay", "receipt": stored_receipt}
        reservation = syscall_state.get("reservation")
        if reservation is None:
            return {"status": "new"}
        if not isinstance(reservation, Mapping):
            return {"status": "malformed_syscall_checkpoint"}
        if reservation.get("request_id") != request_id:
            return {"status": "in_flight"}
        if reservation.get("request_sha256") != request_sha256:
            return {"status": "request_id_conflict"}
        if reservation.get("outcome_status") == "outcome_unknown":
            return {"status": "outcome_unknown"}
        return {"status": "recovery_required"}

    def reserve_syscall(
        self,
        *,
        process_id: str,
        request_id: str,
        request_sha256: str,
        expected_lease_id: str,
        expected_dossier_id: str,
        context_receipt_sha256: str,
        capability: str,
        operation: str,
        estimated_usage: Mapping[str, float | int],
        broker_authority: object,
        reserved_at: str,
    ) -> Mapping[str, Any]:
        """Atomically reserve one governed syscall in a process checkpoint."""
        from getinfo.microkernel.syscalls import syscall_usage_payload

        reservation_usage = syscall_usage_payload(estimated_usage)
        if broker_authority is not self.__syscall_broker_authority:
            raise StoredMicrokernelDataError(
                "syscall broker authority is invalid"
            )
        completion_nonce = secrets.token_hex(32)
        with self._transaction() as executor:
            lock_suffix = " FOR UPDATE" if self.dialect == "postgres" else ""
            process_cursor = executor.execute(
                self._sql(
                    f"SELECT * FROM research_processes WHERE id = ?{lock_suffix}"
                ),
                (process_id,),
            )
            process_row = _row_dict(process_cursor, process_cursor.fetchone())
            if process_row is None:
                return {"status": "process_not_found"}
            process = self._process(process_row)
            checkpoint = to_plain_json(process.checkpoint)
            syscall_state = checkpoint.get("syscall_v1")
            if syscall_state is None:
                syscall_state = {
                    "receipts": {},
                    "reservation": None,
                }
            if not isinstance(syscall_state, dict):
                return {"status": "malformed_syscall_checkpoint"}
            receipts = syscall_state.get("receipts")
            if not isinstance(receipts, dict):
                return {"status": "malformed_syscall_checkpoint"}
            stored_receipt = receipts.get(request_id)
            if stored_receipt is not None:
                if not isinstance(stored_receipt, dict):
                    return {"status": "malformed_syscall_checkpoint"}
                if stored_receipt.get("request_sha256") != request_sha256:
                    return {"status": "request_id_conflict"}
                return {"status": "replay", "receipt": stored_receipt}

            existing_reservation = syscall_state.get("reservation")
            if existing_reservation is not None:
                if not isinstance(existing_reservation, dict):
                    return {"status": "malformed_syscall_checkpoint"}
                if existing_reservation.get("request_id") == request_id:
                    if existing_reservation.get("request_sha256") != request_sha256:
                        return {"status": "request_id_conflict"}
                    if existing_reservation.get("outcome_status") == "outcome_unknown":
                        return {"status": "outcome_unknown"}
                    return {"status": "recovery_required"}
                return {"status": "in_flight"}

            if process.state is not ProcessState.RUNNING:
                return {"status": "process_not_running"}
            if process.autonomy_lease_id is None:
                return {"status": "process_lease_missing"}
            if process.autonomy_lease_id != expected_lease_id:
                return {"status": "lease_mismatch"}
            if process.dossier_id != expected_dossier_id:
                return {"status": "dossier_mismatch"}
            if checkpoint.get("context_receipt_sha256") != context_receipt_sha256:
                return {"status": "context_receipt_mismatch"}

            lease_cursor = executor.execute(
                self._sql(
                    f"SELECT * FROM autonomy_leases WHERE id = ?{lock_suffix}"
                ),
                (expected_lease_id,),
            )
            lease_row = _row_dict(lease_cursor, lease_cursor.fetchone())
            if lease_row is None:
                return {"status": "lease_not_found"}
            lease = self._lease(lease_row)
            if lease.state is not LeaseState.ACTIVE:
                return {"status": f"lease_{lease.state.value}"}
            if _timestamp_order(lease.expires_at) <= _timestamp_order(reserved_at):
                return {"status": "lease_expired"}
            if expected_dossier_id not in lease.dossier_ids:
                return {"status": "dossier_outside_lease"}
            if capability not in lease.allowed_capabilities:
                return {"status": "capability_outside_lease"}

            process_usage = checkpoint.get("budget_usage")
            try:
                current_process_usage = syscall_usage_payload(process_usage)
            except (TypeError, ValueError):
                return {"status": "malformed_process_budget_usage"}
            process_limits = {
                "model_cost_usd": process.budget.max_model_cost_usd,
                "compute_cost_usd": process.budget.max_compute_cost_usd,
                "wall_seconds": process.budget.max_wall_seconds,
            }
            for name, requested in reservation_usage.items():
                if current_process_usage[name] + requested > process_limits[name]:
                    return {"status": f"process_budget_exhausted:{name}"}

            lease_raw = to_plain_json(lease.raw)
            lease_usage_value = lease_raw.get("usage")
            lease_reservations = lease_raw.get("reservations")
            child_delegations = lease_raw.get("child_delegations", {})
            try:
                lease_usage = syscall_usage_payload(lease_usage_value)
            except (TypeError, ValueError):
                return {"status": "malformed_lease_usage"}
            if not isinstance(lease_reservations, dict):
                return {"status": "malformed_lease_usage"}
            if not isinstance(child_delegations, dict):
                return {"status": "malformed_lease_usage"}
            for allocations in (lease_reservations, child_delegations):
                for existing in allocations.values():
                    try:
                        existing_usage = syscall_usage_payload(existing)
                    except (TypeError, ValueError):
                        return {"status": "malformed_lease_usage"}
                    for name in existing_usage:
                        lease_usage[name] += existing_usage[name]
            lease_limits = {
                "model_cost_usd": lease.max_model_cost_usd,
                "compute_cost_usd": lease.max_compute_cost_usd,
                "wall_seconds": lease.max_wall_seconds,
            }
            for name, requested in reservation_usage.items():
                if lease_usage[name] + requested > lease_limits[name]:
                    return {"status": f"lease_budget_exhausted:{name}"}

            reservation_key = f"{process_id}:{request_id}"
            reservation = {
                "capability": capability,
                "completion_authority_id": self.__syscall_completion_authority_id,
                "completion_nonce": completion_nonce,
                "context_receipt_sha256": context_receipt_sha256,
                "dossier_id": expected_dossier_id,
                "lease_id": expected_lease_id,
                "operation": operation,
                "outcome_status": "started",
                "process_id": process_id,
                "request_id": request_id,
                "request_sha256": request_sha256,
                "reservation_key": reservation_key,
                "reserved_at": reserved_at,
                "usage": reservation_usage,
            }
            syscall_state["reservation"] = reservation
            checkpoint["syscall_v1"] = syscall_state
            lease_reservations[reservation_key] = reservation_usage
            lease_raw["reservations"] = lease_reservations

            persisted = replace(
                process,
                checkpoint=checkpoint,
                version=process.version + 1,
                updated_at=reserved_at,
            )
            values = self._process_values(persisted)
            updated = executor.execute(
                self._sql(
                    """
                    UPDATE research_processes
                    SET dossier_id = ?, parent_process_id = ?, process_type = ?, objective = ?,
                        state = ?, priority_score = ?, priority_tier = ?, autonomy_lease_id = ?,
                        context_snapshot_id = ?, evidence_ids_json = ?, dependencies_json = ?,
                        budget_json = ?, deadline = ?, checkpoint_json = ?, attempts = ?,
                        blockers_json = ?, result_refs_json = ?, version = ?, created_at = ?,
                        updated_at = ?, updated_at_epoch = ?, raw_json = ?
                    WHERE id = ? AND version = ?
                    """
                ),
                values[1:] + (persisted.id, process.version),
            )
            if int(updated.rowcount or 0) != 1:
                raise ConcurrentProcessUpdate(
                    f"process {process.id} changed during syscall reservation"
                )
            executor.execute(
                self._sql("UPDATE autonomy_leases SET raw_json = ? WHERE id = ?"),
                (_json(lease_raw), lease.id),
            )
            self._append_event_in_transaction(
                executor,
                process.id,
                event_type="syscall.started",
                actor_type="system",
                actor_id="microkernel.syscalls",
                payload={
                    "capability": capability,
                    "operation": operation,
                    "request_id": request_id,
                    "request_sha256": request_sha256,
                    "reserved_usage": reservation_usage,
                },
                event_id=None,
                created_at=reserved_at,
                lock_process=False,
            )
            return {
                "status": "reserved",
                "completion_capability": _SyscallCompletionCapability(
                    reservation,
                    self.__sign_syscall_completion,
                ),
            }

    def mark_syscall_outcome_unknown(
        self,
        *,
        process_id: str,
        request_id: str,
        request_sha256: str,
        reason_type: str,
        marked_at: str,
    ) -> None:
        """Durably preserve an ambiguous reservation for explicit reconciliation."""
        if not isinstance(reason_type, str) or not reason_type.isidentifier():
            raise ValueError("reason_type must be a safe identifier")
        with self._transaction() as executor:
            lock_suffix = " FOR UPDATE" if self.dialect == "postgres" else ""
            cursor = executor.execute(
                self._sql(
                    f"SELECT * FROM research_processes WHERE id = ?{lock_suffix}"
                ),
                (process_id,),
            )
            row = _row_dict(cursor, cursor.fetchone())
            if row is None:
                raise ProcessNotFound(process_id)
            process = self._process(row)
            checkpoint = to_plain_json(process.checkpoint)
            syscall_state = checkpoint.get("syscall_v1")
            if not isinstance(syscall_state, dict):
                raise StoredMicrokernelDataError("syscall checkpoint is missing")
            reservation = syscall_state.get("reservation")
            if not isinstance(reservation, dict):
                raise StoredMicrokernelDataError("syscall reservation is missing")
            if (
                reservation.get("request_id") != request_id
                or reservation.get("request_sha256") != request_sha256
            ):
                raise StoredMicrokernelDataError("syscall reservation does not match")
            blocker = f"reconcile_syscall_outcome:{request_id}"
            target_state = ProcessState.BLOCKED_UNKNOWN_EXTERNAL_OUTCOME
            if (
                reservation.get("outcome_status") == "outcome_unknown"
                and process.state is target_state
                and blocker in process.blockers
            ):
                return
            if process.state is not target_state:
                from getinfo.microkernel.state_machine import (
                    validate_process_transition,
                )

                transition = validate_process_transition(process.state, target_state)
                if not transition.allowed:
                    raise StoredMicrokernelDataError(
                        "process cannot enter unknown external outcome state"
                    )
            reservation["outcome_status"] = "outcome_unknown"
            reservation["outcome_unknown_reason_type"] = reason_type
            reservation["outcome_unknown_at"] = marked_at
            syscall_state["reservation"] = reservation
            checkpoint["syscall_v1"] = syscall_state
            persisted = replace(
                process,
                state=target_state,
                checkpoint=checkpoint,
                blockers=tuple(dict.fromkeys((*process.blockers, blocker))),
                version=process.version + 1,
                updated_at=marked_at,
            )
            values = self._process_values(persisted)
            updated = executor.execute(
                self._sql(
                    """
                    UPDATE research_processes
                    SET dossier_id = ?, parent_process_id = ?, process_type = ?, objective = ?,
                        state = ?, priority_score = ?, priority_tier = ?, autonomy_lease_id = ?,
                        context_snapshot_id = ?, evidence_ids_json = ?, dependencies_json = ?,
                        budget_json = ?, deadline = ?, checkpoint_json = ?, attempts = ?,
                        blockers_json = ?, result_refs_json = ?, version = ?, created_at = ?,
                        updated_at = ?, updated_at_epoch = ?, raw_json = ?
                    WHERE id = ? AND version = ?
                    """
                ),
                values[1:] + (persisted.id, process.version),
            )
            if int(updated.rowcount or 0) != 1:
                raise ConcurrentProcessUpdate(
                    f"process {process.id} changed during ambiguous outcome marking"
                )
            self._append_event_in_transaction(
                executor,
                process.id,
                event_type="syscall.outcome_unknown",
                actor_type="system",
                actor_id="microkernel.syscalls",
                payload={
                    "blocker": blocker,
                    "from_state": process.state.value,
                    "reason_type": reason_type,
                    "request_id": request_id,
                    "request_sha256": request_sha256,
                    "to_state": target_state.value,
                },
                event_id=None,
                created_at=marked_at,
                lock_process=False,
            )

    def finish_syscall(
        self,
        *,
        process_id: str,
        request_id: str,
        request_sha256: str,
        receipt: Any,
        actual_usage: Any,
        completion_proof: Any,
        finished_at: str,
    ) -> Mapping[str, Any]:
        """Persist a broker-authenticated receipt and reconcile its reservation."""
        from getinfo.microkernel.syscalls import (
            ResourceUsage,
            SyscallReceipt,
            syscall_usage_payload,
        )

        if not isinstance(receipt, SyscallReceipt):
            raise TypeError("receipt must be SyscallReceipt")
        if not isinstance(actual_usage, ResourceUsage):
            raise TypeError("actual_usage must be ResourceUsage")
        if not isinstance(completion_proof, _SyscallCompletionProof):
            raise StoredMicrokernelDataError(
                "syscall completion proof is invalid"
            )

        with self._transaction() as executor:
            lock_suffix = " FOR UPDATE" if self.dialect == "postgres" else ""
            process_cursor = executor.execute(
                self._sql(
                    f"SELECT * FROM research_processes WHERE id = ?{lock_suffix}"
                ),
                (process_id,),
            )
            process_row = _row_dict(process_cursor, process_cursor.fetchone())
            if process_row is None:
                raise ProcessNotFound(process_id)
            process = self._process(process_row)
            checkpoint = to_plain_json(process.checkpoint)
            syscall_state = checkpoint.get("syscall_v1")
            if not isinstance(syscall_state, dict):
                raise StoredMicrokernelDataError("syscall checkpoint is missing")
            receipts = syscall_state.get("receipts")
            reservation = syscall_state.get("reservation")
            if not isinstance(receipts, dict) or not isinstance(reservation, dict):
                raise StoredMicrokernelDataError("syscall reservation is missing")
            if (
                reservation.get("request_id") != request_id
                or reservation.get("request_sha256") != request_sha256
            ):
                raise StoredMicrokernelDataError("syscall reservation does not match")
            if reservation.get("outcome_status") != "started":
                raise StoredMicrokernelDataError(
                    "ambiguous syscall outcome requires reconciliation"
                )
            if (
                completion_proof.authority_id
                != reservation.get("completion_authority_id")
                or completion_proof.nonce != reservation.get("completion_nonce")
            ):
                raise StoredMicrokernelDataError(
                    "syscall completion proof is invalid"
                )
            try:
                canonical_receipt = SyscallReceipt(
                    request_id=request_id,
                    request_sha256=request_sha256,
                    process_id=process_id,
                    lease_id=str(reservation["lease_id"]),
                    dossier_id=str(reservation["dossier_id"]),
                    context_receipt_sha256=str(
                        reservation["context_receipt_sha256"]
                    ),
                    capability=str(reservation["capability"]),
                    operation=str(reservation["operation"]),
                    status=receipt.status,
                    output=receipt.output,
                    usage=actual_usage,
                    error_type=receipt.error_type,
                    started_at=str(reservation["reserved_at"]),
                    finished_at=finished_at,
                )
            except (KeyError, TypeError, ValueError) as exc:
                raise StoredMicrokernelDataError(
                    "invalid canonical receipt"
                ) from exc
            trusted_usage = syscall_usage_payload(actual_usage)
            completion_payload = _syscall_completion_payload(
                reservation=reservation,
                receipt_payload=canonical_receipt.to_payload(),
                trusted_usage=trusted_usage,
            )
            expected_signature = self.__sign_syscall_completion(
                completion_payload
            )
            if not hmac.compare_digest(
                completion_proof.signature,
                expected_signature,
            ):
                raise StoredMicrokernelDataError(
                    "syscall completion proof is invalid"
                )
            lease_id = reservation.get("lease_id")
            if not isinstance(lease_id, str) or not lease_id:
                raise StoredMicrokernelDataError("reserved syscall has no lease")
            if process.autonomy_lease_id != lease_id:
                raise StoredMicrokernelDataError(
                    "process lease changed after syscall reservation"
                )
            lease_cursor = executor.execute(
                self._sql(
                    f"SELECT * FROM autonomy_leases WHERE id = ?{lock_suffix}"
                ),
                (lease_id,),
            )
            lease_row = _row_dict(lease_cursor, lease_cursor.fetchone())
            if lease_row is None:
                raise LeaseNotFound(lease_id)
            lease = self._lease(lease_row)
            lease_raw = to_plain_json(lease.raw)
            lease_reservations = lease_raw.get("reservations")
            if not isinstance(lease_reservations, dict):
                raise StoredMicrokernelDataError("lease reservations are malformed")
            reservation_key = reservation.get("reservation_key")
            if not isinstance(reservation_key, str):
                raise StoredMicrokernelDataError("syscall reservation key is missing")
            lease_reservations.pop(reservation_key, None)
            lease_raw["reservations"] = lease_reservations

            reconciled_usage = trusted_usage
            process_usage = syscall_usage_payload(checkpoint.get("budget_usage"))
            lease_usage = syscall_usage_payload(lease_raw.get("usage"))
            for name, value in reconciled_usage.items():
                process_usage[name] += value
                lease_usage[name] += value
            checkpoint["budget_usage"] = process_usage
            lease_raw["usage"] = lease_usage

            stored_receipt = canonical_receipt.to_payload()
            receipts[request_id] = stored_receipt
            syscall_state["receipts"] = receipts
            syscall_state["reservation"] = None
            checkpoint["syscall_v1"] = syscall_state
            persisted = replace(
                process,
                checkpoint=checkpoint,
                version=process.version + 1,
                updated_at=finished_at,
            )
            values = self._process_values(persisted)
            updated = executor.execute(
                self._sql(
                    """
                    UPDATE research_processes
                    SET dossier_id = ?, parent_process_id = ?, process_type = ?, objective = ?,
                        state = ?, priority_score = ?, priority_tier = ?, autonomy_lease_id = ?,
                        context_snapshot_id = ?, evidence_ids_json = ?, dependencies_json = ?,
                        budget_json = ?, deadline = ?, checkpoint_json = ?, attempts = ?,
                        blockers_json = ?, result_refs_json = ?, version = ?, created_at = ?,
                        updated_at = ?, updated_at_epoch = ?, raw_json = ?
                    WHERE id = ? AND version = ?
                    """
                ),
                values[1:] + (persisted.id, process.version),
            )
            if int(updated.rowcount or 0) != 1:
                raise ConcurrentProcessUpdate(
                    f"process {process.id} changed during syscall completion"
                )
            lease_state = lease.state
            positive_limits = (
                (lease.max_model_cost_usd, lease_raw["usage"]["model_cost_usd"]),
                (lease.max_compute_cost_usd, lease_raw["usage"]["compute_cost_usd"]),
                (lease.max_wall_seconds, lease_raw["usage"]["wall_seconds"]),
            )
            if any(
                (limit == 0 and used > 0) or (limit > 0 and used >= limit)
                for limit, used in positive_limits
            ):
                lease_state = LeaseState.EXHAUSTED
            executor.execute(
                self._sql(
                    "UPDATE autonomy_leases SET state = ?, raw_json = ? WHERE id = ?"
                ),
                (lease_state.value, _json(lease_raw), lease.id),
            )
            event_type = (
                "syscall.completed"
                if stored_receipt.get("status") == "completed"
                else "syscall.failed"
            )
            self._append_event_in_transaction(
                executor,
                process.id,
                event_type=event_type,
                actor_type="system",
                actor_id="microkernel.syscalls",
                payload={
                    "request_id": request_id,
                    "request_sha256": request_sha256,
                    "status": stored_receipt.get("status"),
                    "usage": reconciled_usage,
                },
                event_id=None,
                created_at=finished_at,
                lock_process=False,
            )
            return stored_receipt

    def reconcile_orchestration_receipt(
        self,
        *,
        process_id: str,
        expected_version: int,
        receipt: Any,
        reconciled_at: str,
    ) -> ResearchProcess:
        """Atomically settle one trusted orchestration attempt exactly once."""
        from getinfo.microkernel.runtime import OrchestrationExecutionReceipt
        from getinfo.microkernel.state_machine import validate_process_transition
        from getinfo.microkernel.syscalls import syscall_usage_payload

        if not isinstance(receipt, OrchestrationExecutionReceipt):
            raise TypeError("receipt must be OrchestrationExecutionReceipt")
        target_state = ORCHESTRATION_STATUS_TO_PROCESS_STATE.get(receipt.status)
        if target_state is None:
            raise StoredMicrokernelDataError(
                "orchestration receipt has unknown terminal status"
            )
        if isinstance(expected_version, bool) or expected_version <= 0:
            raise ValueError("expected_version must be a positive integer")

        with self._transaction() as executor:
            lock_suffix = " FOR UPDATE" if self.dialect == "postgres" else ""
            process_cursor = executor.execute(
                self._sql(
                    f"SELECT * FROM research_processes WHERE id = ?{lock_suffix}"
                ),
                (process_id,),
            )
            process_row = _row_dict(process_cursor, process_cursor.fetchone())
            if process_row is None:
                raise ProcessNotFound(process_id)
            process = self._process(process_row)
            checkpoint = to_plain_json(process.checkpoint)
            durable_receipt = checkpoint.get("orchestration_receipt")
            if isinstance(durable_receipt, dict):
                if durable_receipt.get("receipt_sha256") != receipt.receipt_sha256:
                    raise StoredMicrokernelDataError(
                        "orchestration run already has a different receipt"
                    )
                return process
            if process.version != expected_version:
                raise ConcurrentProcessUpdate(
                    f"process {process.id} has version {process.version}, not "
                    f"{expected_version}"
                )
            if process.state is not ProcessState.RUNNING:
                raise StoredMicrokernelDataError(
                    "only a running process can reconcile orchestration"
                )
            if receipt.process_id != process.id:
                raise StoredMicrokernelDataError("receipt process anchor mismatch")

            expected_anchors = {
                "orchestration_run_id": receipt.run_id,
                "attempt_id": receipt.attempt_id,
                "contract_id": receipt.contract_id,
                "contract_anchor": receipt.contract_anchor,
                "blackboard_anchor": receipt.blackboard_anchor,
                "context_receipt_sha256": receipt.context_receipt_sha256,
                "checkpoint_sha256": receipt.checkpoint_sha256,
            }
            for name, expected in expected_anchors.items():
                if checkpoint.get(name) != expected:
                    raise StoredMicrokernelDataError(
                        f"orchestration receipt {name} anchor mismatch"
                    )
            if receipt.trusted_model_cost_usd > 0 and not receipt.gateway_receipt_ids:
                raise StoredMicrokernelDataError(
                    "charged orchestration receipt has no gateway anchor"
                )
            if process.autonomy_lease_id is None:
                raise StoredMicrokernelDataError(
                    "running orchestration process has no autonomy lease"
                )

            lease_cursor = executor.execute(
                self._sql(
                    f"SELECT * FROM autonomy_leases WHERE id = ?{lock_suffix}"
                ),
                (process.autonomy_lease_id,),
            )
            lease_row = _row_dict(lease_cursor, lease_cursor.fetchone())
            if lease_row is None:
                raise LeaseNotFound(process.autonomy_lease_id)
            lease = self._lease(lease_row)
            if process.dossier_id not in lease.dossier_ids:
                raise StoredMicrokernelDataError(
                    "process dossier is outside orchestration lease"
                )

            process_usage = syscall_usage_payload(
                checkpoint.get(
                    "budget_usage",
                    {
                        "model_cost_usd": 0.0,
                        "compute_cost_usd": 0.0,
                        "wall_seconds": 0,
                    },
                )
            )
            lease_raw = to_plain_json(lease.raw)
            lease_usage = syscall_usage_payload(
                lease_raw.get(
                    "usage",
                    {
                        "model_cost_usd": 0.0,
                        "compute_cost_usd": 0.0,
                        "wall_seconds": 0,
                    },
                )
            )
            usage_delta = {
                "model_cost_usd": float(receipt.trusted_model_cost_usd),
                "compute_cost_usd": 0.0,
                "wall_seconds": receipt.measured_wall_seconds,
            }
            for name, value in usage_delta.items():
                process_usage[name] += value
                lease_usage[name] += value

            process_limits = {
                "model_cost_usd": process.budget.max_model_cost_usd,
                "compute_cost_usd": process.budget.max_compute_cost_usd,
                "wall_seconds": process.budget.max_wall_seconds,
            }
            lease_limits = {
                "model_cost_usd": lease.max_model_cost_usd,
                "compute_cost_usd": lease.max_compute_cost_usd,
                "wall_seconds": lease.max_wall_seconds,
            }
            overrun = any(
                process_usage[name] > process_limits[name]
                or lease_usage[name] > lease_limits[name]
                for name in usage_delta
            )
            blockers = receipt.blockers
            result_refs = (
                receipt.result_refs
                if target_state
                in {
                    ProcessState.COMPLETED_VALIDATED,
                    ProcessState.COMPLETED_WITH_GAPS,
                }
                else ()
            )
            if overrun:
                target_state = ProcessState.DEFERRED_BUDGET
                blockers = tuple(
                    dict.fromkeys((*blockers, "orchestration_budget_overrun"))
                )
                result_refs = ()
            transition = validate_process_transition(process.state, target_state)
            if not transition.allowed:
                raise IllegalProcessTransition(
                    process.state,
                    target_state,
                    transition.reason,
                )

            receipt_payload = receipt.to_payload()
            receipt_payload["receipt_sha256"] = receipt.receipt_sha256
            checkpoint["budget_usage"] = process_usage
            checkpoint["orchestration_receipt"] = receipt_payload
            checkpoint["last_orchestration_receipt_sha256"] = receipt.receipt_sha256
            persisted = replace(
                process,
                state=target_state,
                checkpoint=checkpoint,
                blockers=blockers,
                result_refs=result_refs,
                version=process.version + 1,
                updated_at=reconciled_at,
            )
            values = self._process_values(persisted)
            updated = executor.execute(
                self._sql(
                    """
                    UPDATE research_processes
                    SET dossier_id = ?, parent_process_id = ?, process_type = ?, objective = ?,
                        state = ?, priority_score = ?, priority_tier = ?, autonomy_lease_id = ?,
                        context_snapshot_id = ?, evidence_ids_json = ?, dependencies_json = ?,
                        budget_json = ?, deadline = ?, checkpoint_json = ?, attempts = ?,
                        blockers_json = ?, result_refs_json = ?, version = ?, created_at = ?,
                        updated_at = ?, updated_at_epoch = ?, raw_json = ?
                    WHERE id = ? AND version = ?
                    """
                ),
                values[1:] + (persisted.id, process.version),
            )
            if int(updated.rowcount or 0) != 1:
                raise ConcurrentProcessUpdate(
                    f"process {process.id} changed during orchestration reconciliation"
                )

            lease_raw["usage"] = lease_usage
            lease_state = lease.state
            if lease.state is LeaseState.ACTIVE and any(
                (lease_limits[name] == 0 and lease_usage[name] > 0)
                or (
                    lease_limits[name] > 0
                    and lease_usage[name] >= lease_limits[name]
                )
                for name in usage_delta
            ):
                lease_state = LeaseState.EXHAUSTED
            executor.execute(
                self._sql(
                    "UPDATE autonomy_leases SET state = ?, raw_json = ? WHERE id = ?"
                ),
                (lease_state.value, _json(lease_raw), lease.id),
            )
            self._append_event_in_transaction(
                executor,
                process.id,
                event_type="orchestration.receipt_reconciled",
                actor_type="system",
                actor_id="microkernel.runtime",
                payload={
                    "receipt_sha256": receipt.receipt_sha256,
                    "run_id": receipt.run_id,
                    "status": target_state.value,
                    "usage": usage_delta,
                },
                event_id=None,
                created_at=reconciled_at,
                lock_process=False,
            )
        return self.get_process(process_id)

    def append_decision(self, decision: CognitiveDecision) -> CognitiveDecision:
        with self._transaction() as executor:
            self._require_process(executor, decision.process_id, lock=False)
            executor.execute(
                self._sql(
                    """
                    INSERT INTO cognitive_decisions
                      (id, process_id, operation, decision_summary, evidence_ids_json,
                       uncertainty, proposed_syscalls_json, child_workflow_requests_json,
                       expected_information_gain, stop_or_continue, created_at, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """
                ),
                (
                    decision.id,
                    decision.process_id,
                    decision.operation,
                    decision.decision_summary,
                    _json(decision.evidence_ids),
                    decision.uncertainty,
                    _json(decision.proposed_syscalls),
                    _json(decision.child_workflow_requests),
                    decision.expected_information_gain,
                    decision.stop_or_continue,
                    decision.created_at,
                    _json(decision.raw),
                ),
            )
        return self.get_decision(decision.id)

    def get_decision(self, decision_id: str) -> CognitiveDecision:
        row = self._read_one(
            "SELECT * FROM cognitive_decisions WHERE id = ?",
            (decision_id,),
        )
        if row is None:
            raise DecisionNotFound(decision_id)
        return self._decision(row)

    def list_decisions(
        self,
        process_id: str,
        *,
        limit: int | None = None,
    ) -> list[CognitiveDecision]:
        if limit is not None and (isinstance(limit, bool) or limit <= 0):
            raise ValueError("limit must be a positive integer when provided")
        statement = (
            "SELECT * FROM cognitive_decisions WHERE process_id = ? "
            "ORDER BY created_at ASC, id ASC"
        )
        params: tuple[Any, ...] = (process_id,)
        if limit is not None:
            statement += " LIMIT ?"
            params += (limit,)
        return [self._decision(row) for row in self._read_all(statement, params)]

    def append_event(
        self,
        process_id: str,
        *,
        event_type: str,
        actor_type: str,
        actor_id: str | None = None,
        payload: Mapping[str, Any] | None = None,
        event_id: str | None = None,
        created_at: str | None = None,
    ) -> ProcessEvent:
        with self._transaction() as executor:
            return self._append_event_in_transaction(
                executor,
                process_id,
                event_type=event_type,
                actor_type=actor_type,
                actor_id=actor_id,
                payload=payload or {},
                event_id=event_id,
                created_at=created_at,
                lock_process=True,
            )

    def list_events(self, process_id: str) -> list[ProcessEvent]:
        rows = self._read_all(
            """
            SELECT * FROM research_process_events
            WHERE process_id = ? ORDER BY sequence_no ASC
            """,
            (process_id,),
        )
        return [self._event(row) for row in rows]


__all__ = [
    "ConcurrentProcessUpdate",
    "DecisionNotFound",
    "IllegalProcessTransition",
    "InterruptAdmissionConflict",
    "InterruptNotFound",
    "LeaseAttenuationConflict",
    "LeaseNotFound",
    "MicrokernelRepositoryError",
    "ProcessEventConflict",
    "ProcessNotFound",
    "QueuedProcessRecord",
    "SQLMicrokernelRepository",
    "StoredMicrokernelDataError",
    "TransactionOwnershipError",
]
