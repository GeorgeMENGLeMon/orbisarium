from __future__ import annotations

import datetime as dt
import hmac
import json
from dataclasses import dataclass
from typing import Any, Mapping, Protocol

from filelock import FileLock

from getinfo.foresight.actions import (
    ActionAccessClass,
    ActionBudget,
    CompiledAction,
)
from getinfo.foresight.orchestration_context import digest, plain
from getinfo.foresight.operation_integrity import (
    canonical_operation_result_seal_payload,
    seal_operation_result,
)
from getinfo.foresight.orchestration_types import ForesightOrchestrationRequest
from getinfo.harness.invocation_journal import InvocationExpectation


class _OperationRepository(Protocol):
    dialect: str

    def _sql(self, statement: str) -> str: ...

    def _read_one(
        self,
        statement: str,
        params: tuple[Any, ...] = (),
    ) -> dict[str, Any] | None: ...

    def _transaction(self) -> Any: ...


@dataclass(frozen=True)
class ForesightOperation:
    operation_key: str
    dossier_id: str
    request_sha256: str
    source_snapshot_id: str
    source_snapshot_sha256: str
    candidate_sha256: str
    status: str
    forecast_id: str
    action_id: str
    completion_event_id: str
    successor_snapshot_id: str
    result: dict[str, object]
    result_sha256: str
    result_hmac_sha256: str
    completed_at: str
    integrity_valid: bool
    error_type: str
    created_at: str
    updated_at: str

    @property
    def completed(self) -> bool:
        return self.status == "completed_validated"


def canonical_operation_identity(
    request: ForesightOrchestrationRequest,
) -> tuple[str, str]:
    request_sha256 = digest(
        {
            "schema": "foresight.orchestration_request.v1",
            "request": plain(request),
        }
    )
    return "foresight_operation_" + request_sha256[:32], request_sha256


def operation_result_payload(
    *,
    action: CompiledAction,
    expectation: InvocationExpectation,
) -> dict[str, object]:
    return {
        "schema": "foresight.operation_result.v1",
        "action": {
            "action_id": action.action_id,
            "opportunity_id": action.opportunity_id,
            "action_type": action.action_type,
            "dossier_id": action.dossier_id,
            "evidence_ids": list(action.evidence_ids),
            "source_ids": list(action.source_ids),
            "objective": action.objective,
            "expected_information_gain": action.expected_information_gain,
            "budget": plain(action.budget),
            "success_criteria": list(action.success_criteria),
            "failure_criteria": list(action.failure_criteria),
            "approval_policy": action.approval_policy,
            "status": action.status,
            "details": plain(action.details),
            "expires_at": action.expires_at.isoformat(),
            "access_class": action.access_class.value,
            "private_browser": action.private_browser,
            "login_required": action.login_required,
            "private_feed": action.private_feed,
        },
        "invocation_expectation": plain(expectation),
    }


def verify_operation_result(
    operation: ForesightOperation,
    *,
    integrity_key: bytes,
) -> bool:
    if not operation.completed:
        return True
    if (
        not operation.result_sha256
        or not operation.result_hmac_sha256
        or not operation.completed_at
        or digest(operation.result) != operation.result_sha256
    ):
        return False
    expected_sha256, expected_hmac = seal_operation_result(
        integrity_key=integrity_key,
        result=operation.result,
        operation_key=operation.operation_key,
        dossier_id=operation.dossier_id,
        request_sha256=operation.request_sha256,
        source_snapshot_id=operation.source_snapshot_id,
        source_snapshot_sha256=operation.source_snapshot_sha256,
        candidate_sha256=operation.candidate_sha256,
        forecast_id=operation.forecast_id,
        action_id=operation.action_id,
        completion_event_id=operation.completion_event_id,
        successor_snapshot_id=operation.successor_snapshot_id,
        completed_at=operation.completed_at,
    )
    return (
        hmac.compare_digest(operation.result_sha256, expected_sha256)
        and hmac.compare_digest(operation.result_hmac_sha256, expected_hmac)
    )


def replay_action(value: object) -> CompiledAction:
    if not isinstance(value, Mapping):
        raise ValueError("foresight operation action payload is missing")
    budget = value.get("budget")
    if not isinstance(budget, Mapping):
        raise ValueError("foresight operation action budget is missing")
    details = value.get("details")
    if not isinstance(details, Mapping):
        raise ValueError("foresight operation action details are missing")
    return CompiledAction(
        action_id=str(value.get("action_id") or ""),
        opportunity_id=str(value.get("opportunity_id") or ""),
        action_type=str(value.get("action_type") or ""),
        dossier_id=str(value.get("dossier_id") or ""),
        evidence_ids=tuple(value.get("evidence_ids") or ()),
        source_ids=tuple(value.get("source_ids") or ()),
        objective=str(value.get("objective") or ""),
        expected_information_gain=float(
            value.get("expected_information_gain") or 0
        ),
        budget=ActionBudget(
            max_minutes=int(budget.get("max_minutes") or 0),
            max_cost_usd=float(budget.get("max_cost_usd") or 0),
            max_external_calls=int(budget.get("max_external_calls") or 0),
        ),
        success_criteria=tuple(value.get("success_criteria") or ()),
        failure_criteria=tuple(value.get("failure_criteria") or ()),
        approval_policy=str(value.get("approval_policy") or ""),
        status=str(value.get("status") or ""),
        details=dict(details),
        expires_at=dt.datetime.fromisoformat(str(value.get("expires_at") or "")),
        access_class=ActionAccessClass(str(value.get("access_class") or "")),
        private_browser=bool(value.get("private_browser")),
        login_required=bool(value.get("login_required")),
        private_feed=bool(value.get("private_feed")),
    )


def replay_expectation(value: object) -> InvocationExpectation:
    if not isinstance(value, Mapping):
        raise ValueError("foresight operation expectation payload is missing")
    return InvocationExpectation(
        stage=str(value.get("stage") or ""),
        dossier_id=str(value.get("dossier_id") or ""),
        snapshot_id=str(value.get("snapshot_id") or ""),
        snapshot_sha256=str(value.get("snapshot_sha256") or ""),
        context_receipt_sha256=str(
            value.get("context_receipt_sha256") or ""
        ),
        required_evidence_ids=tuple(value.get("required_evidence_ids") or ()),
        allowed_evidence_ids=tuple(value.get("allowed_evidence_ids") or ()),
        candidate_sha256=str(value.get("candidate_sha256") or ""),
        require_critic_pass=bool(value.get("require_critic_pass", True)),
        provider=str(value.get("provider") or ""),
        model=str(value.get("model") or ""),
        capability_contract_sha256=str(
            value.get("capability_contract_sha256") or ""
        ),
        config_revision=str(value.get("config_revision") or ""),
        permit_id=str(value.get("permit_id") or ""),
        context_created_at=str(value.get("context_created_at") or ""),
        permit_issued_at=str(value.get("permit_issued_at") or ""),
        permit_expires_at=str(value.get("permit_expires_at") or ""),
        validated_at=str(value.get("validated_at") or ""),
        gateway_id=str(value.get("gateway_id") or ""),
    )


class ForesightOperationRegistry:
    """Durable exact-request registry plus a cross-process coalescing lock."""

    def __init__(
        self,
        repository: _OperationRepository,
        *,
        lock_root: str,
        integrity_key: bytes,
        stale_after_seconds: int = 900,
    ) -> None:
        self.repository = repository
        self.lock_root = lock_root
        self.integrity_key = bytes(integrity_key)
        self.stale_after_seconds = int(stale_after_seconds)

    def lock(self, operation_key: str) -> FileLock:
        return FileLock(f"{self.lock_root}.{operation_key}.lock")

    def get(self, operation_key: str) -> ForesightOperation | None:
        row = self.repository._read_one(
            "SELECT * FROM foresight_operations WHERE operation_key=?",
            (operation_key,),
        )
        if row is None:
            return None
        record = self._record(row)
        return ForesightOperation(
            **{
                **record.__dict__,
                "integrity_valid": verify_operation_result(
                    record,
                    integrity_key=self.integrity_key,
                ),
            }
        )

    def claim(
        self,
        request: ForesightOrchestrationRequest,
        *,
        now: dt.datetime,
    ) -> tuple[ForesightOperation, bool]:
        operation_key, request_sha256 = canonical_operation_identity(request)
        timestamp = now.astimezone(dt.UTC).isoformat()
        with self.repository._transaction() as executor:
            executor.execute(
                self.repository._sql(
                    """
                    INSERT INTO foresight_operations
                      (operation_key, dossier_id, request_sha256,
                       source_snapshot_id, source_snapshot_sha256,
                       candidate_sha256, status, forecast_id, action_id,
                       completion_event_id, successor_snapshot_id, result_json,
                       error_type, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, NULL, 'running', NULL, NULL, NULL,
                            NULL, '{}', NULL, ?, ?)
                    ON CONFLICT(operation_key) DO NOTHING
                    """
                ),
                (
                    operation_key,
                    request.dossier_id,
                    request_sha256,
                    request.snapshot_id,
                    request.snapshot_sha256,
                    timestamp,
                    timestamp,
                ),
            )
        record = self.get(operation_key)
        if record is None:
            raise RuntimeError("foresight operation claim was not persisted")
        if (
            record.request_sha256 != request_sha256
            or record.dossier_id != request.dossier_id
            or record.source_snapshot_id != request.snapshot_id
            or record.source_snapshot_sha256 != request.snapshot_sha256
        ):
            raise RuntimeError("foresight operation key collision")
        if record.completed:
            return record, False
        if record.status == "running" and record.created_at == timestamp:
            return record, True
        updated_at = dt.datetime.fromisoformat(
            record.updated_at.replace("Z", "+00:00")
        ).astimezone(dt.UTC)
        reclaimable = (
            record.status in {"failed", "blocked"}
            or now.astimezone(dt.UTC) - updated_at
            >= dt.timedelta(seconds=self.stale_after_seconds)
        )
        if not reclaimable:
            return record, False
        with self.repository._transaction() as executor:
            executor.execute(
                self.repository._sql(
                    """
                    UPDATE foresight_operations
                    SET status='running', error_type=NULL, updated_at=?
                    WHERE operation_key=? AND status!='completed_validated'
                    """
                ),
                (timestamp, operation_key),
            )
        refreshed = self.get(operation_key)
        if refreshed is None:
            raise RuntimeError("foresight operation disappeared during reclaim")
        return refreshed, True

    def mark_failed(
        self,
        operation_key: str,
        *,
        error_type: str,
        now: dt.datetime,
    ) -> None:
        with self.repository._transaction() as executor:
            executor.execute(
                self.repository._sql(
                    """
                    UPDATE foresight_operations
                    SET status='failed', error_type=?, updated_at=?
                    WHERE operation_key=? AND status='running'
                    """
                ),
                (
                    str(error_type),
                    now.astimezone(dt.UTC).isoformat(),
                    operation_key,
                ),
            )

    @staticmethod
    def _record(row: Mapping[str, object]) -> ForesightOperation:
        try:
            result = json.loads(str(row.get("result_json") or "{}"))
        except (TypeError, ValueError, json.JSONDecodeError):
            result = {}
        return ForesightOperation(
            operation_key=str(row.get("operation_key") or ""),
            dossier_id=str(row.get("dossier_id") or ""),
            request_sha256=str(row.get("request_sha256") or ""),
            source_snapshot_id=str(row.get("source_snapshot_id") or ""),
            source_snapshot_sha256=str(
                row.get("source_snapshot_sha256") or ""
            ),
            candidate_sha256=str(row.get("candidate_sha256") or ""),
            status=str(row.get("status") or ""),
            forecast_id=str(row.get("forecast_id") or ""),
            action_id=str(row.get("action_id") or ""),
            completion_event_id=str(row.get("completion_event_id") or ""),
            successor_snapshot_id=str(row.get("successor_snapshot_id") or ""),
            result=result if isinstance(result, dict) else {},
            result_sha256=str(row.get("result_sha256") or ""),
            result_hmac_sha256=str(row.get("result_hmac_sha256") or ""),
            completed_at=str(row.get("completed_at") or ""),
            integrity_valid=False,
            error_type=str(row.get("error_type") or ""),
            created_at=str(row.get("created_at") or ""),
            updated_at=str(row.get("updated_at") or ""),
        )


__all__ = [
    "ForesightOperation",
    "ForesightOperationRegistry",
    "canonical_operation_identity",
    "operation_result_payload",
    "replay_action",
    "replay_expectation",
    "verify_operation_result",
]
