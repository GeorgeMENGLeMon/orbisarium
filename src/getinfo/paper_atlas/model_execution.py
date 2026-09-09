from __future__ import annotations

from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from decimal import Decimal
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from getinfo.harness.contracts import (
    ExecutionPermit,
    GatewayReplayRecord,
    ModelCallReceipt,
    WorkerExecution,
)
from getinfo.harness.orchestrator import GovernedExecutionGateway
from getinfo.paper_atlas.contracts import PaperAtlasContextReceipt, digest


_HEX_64 = r"^[a-f0-9]{64}$"
ParseStatus = Literal[
    "not_parseable",
    "schema_invalid",
    "semantic_invalid",
    "accepted",
    "provider_blocked",
]
AttemptDecision = Literal[
    "accepted",
    "retryable_blocked",
    "terminal_quality_failure",
    "waiting_investigation",
]


class StrictModel(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", protected_namespaces=()
    )


class RequestReplayManifest(StrictModel):
    attempt_id: str = Field(min_length=1)
    operation_key: str = Field(min_length=1)
    attempt_no: int = Field(ge=1)
    pinned_route_sha256: str = Field(pattern=_HEX_64)
    operation_contract_version: str = Field(min_length=1)
    operation_schema_sha256: str = Field(pattern=_HEX_64)
    instruction_sha256: str = Field(pattern=_HEX_64)
    context_receipt_sha256: str = Field(pattern=_HEX_64)
    context_receipt: PaperAtlasContextReceipt | None = None
    analysis_binding_sha256s: tuple[str, ...]
    permit_sha256: str = Field(pattern=_HEX_64)
    gateway_request_hmac_sha256: str = Field(pattern=_HEX_64)
    manifest_sha256: str = Field(pattern=_HEX_64)

    @model_validator(mode="after")
    def verify_manifest(self) -> Self:
        if (
            self.context_receipt is not None
            and self.context_receipt.receipt_sha256
            != self.context_receipt_sha256
        ):
            raise ValueError("request replay context receipt mismatch")
        expected = digest(
            self.model_dump(mode="json", exclude={"manifest_sha256"})
        )
        if self.manifest_sha256 != expected:
            raise ValueError("request replay manifest hash mismatch")
        return self

    @classmethod
    def create(cls, **values: object) -> RequestReplayManifest:
        payload = dict(values)
        payload.setdefault("context_receipt", None)
        payload["analysis_binding_sha256s"] = tuple(
            sorted(set(payload.get("analysis_binding_sha256s", ())))  # type: ignore[arg-type]
        )
        payload["manifest_sha256"] = digest(payload)
        return cls.model_validate(payload)


class ResponseReplayManifest(StrictModel):
    attempt_id: str = Field(min_length=1)
    gateway_replay_record_sha256: str = Field(pattern=_HEX_64)
    retained_response_sha256: str | None = Field(
        default=None, pattern=_HEX_64
    )
    worker_execution_sha256: str = Field(pattern=_HEX_64)
    model_call_receipt_sha256: str | None = Field(
        default=None, pattern=_HEX_64
    )
    failure_kind: str | None
    parse_status: ParseStatus
    parsed_output_sha256: str | None = Field(default=None, pattern=_HEX_64)
    charged_cost_usd: Decimal = Field(ge=Decimal("0"))
    accounting_uncertain: bool = False
    manifest_sha256: str = Field(pattern=_HEX_64)

    @model_validator(mode="after")
    def verify_manifest(self) -> Self:
        expected = digest(
            self.model_dump(mode="json", exclude={"manifest_sha256"})
        )
        if self.manifest_sha256 != expected:
            raise ValueError("response replay manifest hash mismatch")
        if self.parse_status == "accepted" and self.parsed_output_sha256 is None:
            raise ValueError("accepted response requires parsed output hash")
        return self

    @classmethod
    def create(cls, **values: object) -> ResponseReplayManifest:
        payload = dict(values)
        payload.setdefault("accounting_uncertain", False)
        payload["manifest_sha256"] = digest(payload)
        return cls.model_validate(payload)


class ModelAttemptRecord(StrictModel):
    attempt_id: str
    operation_key: str
    attempt_no: int = Field(ge=1)
    request: RequestReplayManifest
    response: ResponseReplayManifest
    decision: AttemptDecision
    record_sha256: str = Field(pattern=_HEX_64)

    @model_validator(mode="after")
    def verify_record(self) -> Self:
        if (
            self.request.attempt_id != self.attempt_id
            or self.response.attempt_id != self.attempt_id
            or self.request.operation_key != self.operation_key
            or self.request.attempt_no != self.attempt_no
        ):
            raise ValueError("model attempt manifest binding mismatch")
        expected = digest(
            self.model_dump(mode="json", exclude={"record_sha256"})
        )
        if self.record_sha256 != expected:
            raise ValueError("model attempt record hash mismatch")
        return self

    @classmethod
    def create(
        cls,
        *,
        request: RequestReplayManifest,
        response: ResponseReplayManifest,
        decision: AttemptDecision,
    ) -> ModelAttemptRecord:
        payload = {
            "attempt_id": request.attempt_id,
            "operation_key": request.operation_key,
            "attempt_no": request.attempt_no,
            "request": request,
            "response": response,
            "decision": decision,
        }
        return cls(**payload, record_sha256=digest(payload))


class GatewayAttemptCapture(StrictModel):
    attempt_id: str
    gateway_replay_record_sha256: str = Field(pattern=_HEX_64)
    retained_response_sha256: str | None = Field(
        default=None, pattern=_HEX_64
    )
    worker_execution_sha256: str = Field(pattern=_HEX_64)
    model_call_receipt_sha256: str | None = Field(
        default=None, pattern=_HEX_64
    )
    charged_cost_usd: Decimal = Field(ge=Decimal("0"))
    accounting_uncertain: bool
    failure_kind: str | None
    capture_sha256: str = Field(pattern=_HEX_64)

    @model_validator(mode="after")
    def verify_capture(self) -> Self:
        expected = digest(
            self.model_dump(mode="json", exclude={"capture_sha256"})
        )
        if self.capture_sha256 != expected:
            raise ValueError("gateway attempt capture hash mismatch")
        return self


def _receipt_sha256(receipt: ModelCallReceipt | None) -> str | None:
    return digest(receipt) if receipt is not None else None


def _plain_execution(value: object) -> object:
    if is_dataclass(value):
        return {
            field.name: _plain_execution(getattr(value, field.name))
            for field in fields(value)
        }
    if isinstance(value, Mapping):
        return {
            str(key): _plain_execution(item)
            for key, item in value.items()
        }
    if isinstance(value, (tuple, list)):
        return [_plain_execution(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted(
            (_plain_execution(item) for item in value),
            key=lambda item: repr(item),
        )
    return value


def gateway_replay_payload(record: GatewayReplayRecord) -> dict[str, object]:
    return {
        "permit_id": record.permit_id,
        "call_id": record.call_id,
        "request_hmac_sha256": record.request_hmac_sha256,
        "retained_response_sha256": record.retained_response_sha256,
        "external_call_tail_hmac_sha256": (
            record.external_call_tail_hmac_sha256
        ),
        "execution_sha256": record.execution_sha256,
        "execution": _plain_execution(record.execution),
        "started_at_utc": (
            record.started_at_utc.isoformat()
            if record.started_at_utc is not None
            else None
        ),
        "completed_at_utc": (
            record.completed_at_utc.isoformat()
            if record.completed_at_utc is not None
            else None
        ),
    }


def capture_gateway_attempt(
    *,
    attempt_id: str,
    gateway: GovernedExecutionGateway,
    permit: ExecutionPermit,
    execution: WorkerExecution,
) -> GatewayAttemptCapture:
    replay = gateway.load_recorded_execution(permit=permit)
    if replay is None or replay.execution != execution:
        raise ValueError("gateway did not retain the attempted execution")
    model_receipt = execution.model_receipt
    charged = Decimal(
        str(model_receipt.cost_usd if model_receipt is not None else 0)
    )
    payload = {
        "attempt_id": attempt_id,
        "gateway_replay_record_sha256": digest(
            gateway_replay_payload(replay)
        ),
        "retained_response_sha256": replay.retained_response_sha256,
        "worker_execution_sha256": replay.execution_sha256,
        "model_call_receipt_sha256": _receipt_sha256(model_receipt),
        "charged_cost_usd": charged,
        "accounting_uncertain": bool(
            model_receipt.accounting_uncertain
            if model_receipt is not None
            else True
        ),
        "failure_kind": execution.failure_kind,
    }
    return GatewayAttemptCapture(
        **payload, capture_sha256=digest(payload)
    )


def response_from_capture(
    capture: GatewayAttemptCapture,
    *,
    parse_status: ParseStatus,
    parsed_output_sha256: str | None,
) -> ResponseReplayManifest:
    return ResponseReplayManifest.create(
        attempt_id=capture.attempt_id,
        gateway_replay_record_sha256=(
            capture.gateway_replay_record_sha256
        ),
        retained_response_sha256=capture.retained_response_sha256,
        worker_execution_sha256=capture.worker_execution_sha256,
        model_call_receipt_sha256=capture.model_call_receipt_sha256,
        failure_kind=capture.failure_kind,
        parse_status=parse_status,
        parsed_output_sha256=parsed_output_sha256,
        charged_cost_usd=capture.charged_cost_usd,
        accounting_uncertain=capture.accounting_uncertain,
    )


def ordered_replay_hashes(
    attempts: tuple[ModelAttemptRecord, ...],
) -> tuple[str, str]:
    ordered = tuple(
        sorted(attempts, key=lambda item: (item.operation_key, item.attempt_no))
    )
    return (
        digest(tuple(item.request.model_dump(mode="json") for item in ordered)),
        digest(tuple(item.response.model_dump(mode="json") for item in ordered)),
    )


def verify_offline_replay(
    attempts: tuple[ModelAttemptRecord, ...],
    gateway_records: dict[str, GatewayReplayRecord],
) -> tuple[str, str]:
    for attempt in attempts:
        record = gateway_records.get(attempt.attempt_id)
        if record is None:
            raise ValueError(f"missing gateway replay record: {attempt.attempt_id}")
        if (
            digest(gateway_replay_payload(record))
            != attempt.response.gateway_replay_record_sha256
            or record.execution_sha256
            != attempt.response.worker_execution_sha256
            or record.retained_response_sha256
            != attempt.response.retained_response_sha256
        ):
            raise ValueError("offline replay manifest mismatch")
    return ordered_replay_hashes(attempts)


__all__ = [
    "GatewayAttemptCapture",
    "ModelAttemptRecord",
    "RequestReplayManifest",
    "ResponseReplayManifest",
    "capture_gateway_attempt",
    "gateway_replay_payload",
    "ordered_replay_hashes",
    "response_from_capture",
    "verify_offline_replay",
]
