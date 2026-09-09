from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Callable, Iterator, Mapping, Protocol, Sequence, TypeAlias

from getinfo.dossiers.models import (
    DossierAction,
    DossierEvent,
    DossierForecast,
    DossierSnapshot,
)
from getinfo.foresight.contract_integrity import (
    ContractEnvelope,
    GovernedContractIntegrity,
)
from getinfo.foresight.resolution_outbox import ResolutionOutboxMessage
from getinfo.foresight.operation_integrity import seal_operation_result
from getinfo.harness.invocation_journal import InvocationExpectation

try:
    from psycopg import Error as PsycopgError
except ImportError:  # pragma: no cover - optional production dependency
    class PsycopgError(Exception):
        pass


_ENTRY_SCHEMA = "foresight.forecast_entry.v1"
_RESOLUTION_SCHEMA = "foresight.forecast_resolution.v1"
_RESOLUTION_STATUSES = {"confirmed", "disconfirmed", "expired_unresolved"}


def _required(value: str, name: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{name} is required")
    return normalized


def _unique(values: object) -> tuple[str, ...]:
    if values in (None, ""):
        items: tuple[object, ...] = ()
    elif isinstance(values, (str, bytes)):
        items = (values,)
    else:
        try:
            items = tuple(values)  # type: ignore[arg-type]
        except TypeError:
            items = (values,)
    return tuple(sorted({str(value).strip() for value in items if str(value).strip()}))


def _aware(value: dt.datetime, name: str) -> dt.datetime:
    if not isinstance(value, dt.datetime) or value.tzinfo is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(dt.UTC)


def _parse_time(value: object, name: str) -> dt.datetime:
    if isinstance(value, dt.datetime):
        return _aware(value, name)
    try:
        return _aware(dt.datetime.fromisoformat(str(value)), name)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be an ISO timestamp") from exc


def _probability(value: float, name: str) -> float:
    normalized = float(value)
    if not math.isfinite(normalized) or not 0 <= normalized <= 1:
        raise ValueError(f"{name} must be between 0 and 1")
    return normalized


def _nonnegative(value: float, name: str) -> float:
    normalized = float(value)
    if not math.isfinite(normalized) or normalized < 0:
        raise ValueError(f"{name} must be finite and nonnegative")
    return normalized


def _digest(*values: object) -> str:
    payload = "\0".join(str(value) for value in values)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _freeze(value: object) -> object:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return MappingProxyType({str(key): _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    raise ValueError("forecast metadata must be JSON-compatible")


def _confidence_bucket(probability: float) -> str:
    index = min(9, int(math.floor(probability * 10 + 1e-12)))
    return f"{index / 10:.1f}-{(index + 1) / 10:.1f}"


def _horizon_bucket(entry: "ForecastEntry") -> str:
    days = (entry.horizon - entry.created_at).total_seconds() / 86400
    if days <= 30:
        return "0-30d"
    if days <= 90:
        return "31-90d"
    if days <= 150:
        return "91-150d"
    return "151d+"


def _evidence_quality_bucket(value: float) -> str:
    if value < 0.4:
        return "low"
    if value < 0.8:
        return "medium"
    return "high"


def canonical_payload_sha256(payload: Mapping[str, object]) -> str:
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def canonical_forecast_contract_payload(
    *,
    forecast_id: str,
    root_forecast_id: str,
    previous_revision_id: str | None,
    dossier_id: str,
    snapshot_id: str,
    snapshot_sha256: str,
    context_receipt_sha256: str,
    model_receipt_id: str,
    hypothesis_id: str,
    domain: str,
    statement: str,
    probability: float,
    horizon: dt.datetime,
    created_at: dt.datetime,
    confirmation_triggers: object,
    falsifiers: object,
    resolution_rule: str,
    reference_class: str,
    base_rate: float,
    evidence_ids: object,
    source_ids: object,
    evidence_quality: float,
    outcome_kind: str,
    scoring_rule: str,
) -> dict[str, object]:
    return {
        "schema": "foresight.forecast_contract.v1",
        "forecast_id": _required(forecast_id, "forecast_id"),
        "root_forecast_id": _required(root_forecast_id, "root_forecast_id"),
        "previous_revision_id": str(previous_revision_id).strip()
        if previous_revision_id
        else None,
        "dossier_id": _required(dossier_id, "dossier_id"),
        "snapshot_id": _required(snapshot_id, "snapshot_id"),
        "snapshot_sha256": _required(snapshot_sha256, "snapshot_sha256"),
        "context_receipt_sha256": _required(
            context_receipt_sha256,
            "context_receipt_sha256",
        ),
        "model_receipt_id": _required(model_receipt_id, "model_receipt_id"),
        "hypothesis_id": _required(hypothesis_id, "hypothesis_id"),
        "domain": _required(domain, "domain"),
        "statement": _required(statement, "statement"),
        "probability": _probability(probability, "probability"),
        "horizon": _aware(horizon, "horizon").isoformat(),
        "created_at": _aware(created_at, "created_at").isoformat(),
        "confirmation_triggers": list(_unique(confirmation_triggers)),
        "falsifiers": list(_unique(falsifiers)),
        "resolution_rule": _required(resolution_rule, "resolution_rule"),
        "reference_class": _required(reference_class, "reference_class"),
        "base_rate": _probability(base_rate, "base_rate"),
        "evidence_ids": list(_unique(evidence_ids)),
        "source_ids": list(_unique(source_ids)),
        "evidence_quality": _probability(evidence_quality, "evidence_quality"),
        "outcome_kind": _required(outcome_kind, "outcome_kind"),
        "scoring_rule": _required(scoring_rule, "scoring_rule"),
    }


def canonical_supersession_payload(
    *,
    previous_forecast_id: str,
    replacement_forecast_id: str,
    root_forecast_id: str,
    replacement_contract_sha256: str,
) -> dict[str, object]:
    return {
        "schema": "foresight.forecast_supersession.v1",
        "operation": "supersede",
        "previous_forecast_id": _required(
            previous_forecast_id,
            "previous_forecast_id",
        ),
        "replacement_forecast_id": _required(
            replacement_forecast_id,
            "replacement_forecast_id",
        ),
        "root_forecast_id": _required(root_forecast_id, "root_forecast_id"),
        "replacement_contract_sha256": _required(
            replacement_contract_sha256,
            "replacement_contract_sha256",
        ),
    }


def canonical_resolution_payload(
    *,
    forecast_id: str,
    root_forecast_id: str,
    forecast_contract_sha256: str,
    status: str,
    outcome: bool | float | str | None,
    resolution_evidence_ids: object,
    source_ids: object,
    resolved_at: dt.datetime,
    brier_score: float | None,
    score: float | None,
    scoring_rule: str,
) -> dict[str, object]:
    return {
        "schema": "foresight.forecast_resolution.v1",
        "operation": "resolve",
        "forecast_id": _required(forecast_id, "forecast_id"),
        "root_forecast_id": _required(root_forecast_id, "root_forecast_id"),
        "forecast_contract_sha256": _required(
            forecast_contract_sha256,
            "forecast_contract_sha256",
        ),
        "status": _required(status, "status"),
        "outcome": outcome,
        "resolution_evidence_ids": list(_unique(resolution_evidence_ids)),
        "source_ids": list(_unique(source_ids)),
        "resolved_at": _aware(resolved_at, "resolved_at").isoformat(),
        "brier_score": brier_score,
        "score": score,
        "scoring_rule": _required(scoring_rule, "scoring_rule"),
    }


@dataclass(frozen=True)
class ForecastContractReceipt:
    receipt_id: str
    contract_id: str
    contract_sha256: str
    verification_receipt_id: str
    dossier_id: str
    snapshot_id: str
    snapshot_sha256: str
    context_receipt_sha256: str
    model_receipt_id: str
    status: str
    provider: str
    model: str
    evidence_ids: tuple[str, ...]
    issued_at: dt.datetime
    critic_status: str = "pass"
    fallback_used: bool = False
    error_type: str | None = None

    def __post_init__(self) -> None:
        for value, name in (
            (self.receipt_id, "receipt_id"),
            (self.contract_id, "contract_id"),
            (self.verification_receipt_id, "verification_receipt_id"),
            (self.dossier_id, "dossier_id"),
            (self.snapshot_id, "snapshot_id"),
            (self.model_receipt_id, "model_receipt_id"),
            (self.status, "status"),
            (self.provider, "provider"),
            (self.model, "model"),
        ):
            _required(value, name)
        digest = str(self.contract_sha256 or "").strip().lower()
        if len(digest) != 64 or any(character not in "0123456789abcdef" for character in digest):
            raise ValueError("contract sha256 must be a 64-character hexadecimal digest")
        for value, name in (
            (self.snapshot_sha256, "snapshot_sha256"),
            (self.context_receipt_sha256, "context_receipt_sha256"),
        ):
            bound_digest = str(value or "").strip().lower()
            if len(bound_digest) != 64 or any(
                character not in "0123456789abcdef" for character in bound_digest
            ):
                raise ValueError(f"{name} must be a 64-character hexadecimal digest")
            object.__setattr__(self, name, bound_digest)
        if self.critic_status != "pass":
            raise ValueError("forecast contract receipt requires a passed critic")
        evidence_ids = _unique(self.evidence_ids)
        if not evidence_ids:
            raise ValueError("contract receipt requires evidence_ids")
        object.__setattr__(self, "contract_sha256", digest)
        object.__setattr__(self, "evidence_ids", evidence_ids)
        object.__setattr__(self, "issued_at", _aware(self.issued_at, "issued_at"))
        object.__setattr__(
            self,
            "error_type",
            str(self.error_type).strip() if self.error_type else None,
        )

    @property
    def verified(self) -> bool:
        model = self.model.lower()
        provider = self.provider.lower()
        return (
            self.status == "completed_validated"
            and not self.fallback_used
            and not self.error_type
            and self.critic_status == "pass"
            and "fallback" not in model
            and "unavailable" not in model
            and "failed" not in model
            and "fallback" not in provider
            and "unavailable" not in provider
            and "failed" not in provider
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "receipt_id": self.receipt_id,
            "contract_id": self.contract_id,
            "contract_sha256": self.contract_sha256,
            "verification_receipt_id": self.verification_receipt_id,
            "dossier_id": self.dossier_id,
            "snapshot_id": self.snapshot_id,
            "snapshot_sha256": self.snapshot_sha256,
            "context_receipt_sha256": self.context_receipt_sha256,
            "model_receipt_id": self.model_receipt_id,
            "status": self.status,
            "provider": self.provider,
            "model": self.model,
            "evidence_ids": list(self.evidence_ids),
            "issued_at": self.issued_at.isoformat(),
            "critic_status": self.critic_status,
            "fallback_used": self.fallback_used,
            "error_type": self.error_type,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> "ForecastContractReceipt":
        return cls(
            receipt_id=str(value["receipt_id"]),
            contract_id=str(value["contract_id"]),
            contract_sha256=str(value["contract_sha256"]),
            verification_receipt_id=str(value["verification_receipt_id"]),
            dossier_id=str(value["dossier_id"]),
            snapshot_id=str(value["snapshot_id"]),
            snapshot_sha256=str(value["snapshot_sha256"]),
            context_receipt_sha256=str(value["context_receipt_sha256"]),
            model_receipt_id=str(value["model_receipt_id"]),
            status=str(value["status"]),
            provider=str(value["provider"]),
            model=str(value["model"]),
            evidence_ids=_unique(value.get("evidence_ids")),
            issued_at=_parse_time(value["issued_at"], "issued_at"),
            critic_status=str(value.get("critic_status") or ""),
            fallback_used=bool(value.get("fallback_used")),
            error_type=str(value["error_type"]) if value.get("error_type") else None,
        )


@dataclass(frozen=True)
class ForecastOperationReceipt:
    receipt_id: str
    operation: str
    payload_sha256: str
    verification_receipt_id: str
    status: str
    issued_at: dt.datetime
    fallback_used: bool = False
    error_type: str | None = None

    def __post_init__(self) -> None:
        for value, name in (
            (self.receipt_id, "receipt_id"),
            (self.operation, "operation"),
            (self.verification_receipt_id, "verification_receipt_id"),
            (self.status, "status"),
        ):
            _required(value, name)
        if self.operation not in {"supersede", "resolve"}:
            raise ValueError("forecast operation receipt type is invalid")
        digest = str(self.payload_sha256 or "").strip().lower()
        if len(digest) != 64 or any(
            character not in "0123456789abcdef" for character in digest
        ):
            raise ValueError("operation payload sha256 must be a hexadecimal digest")
        object.__setattr__(self, "payload_sha256", digest)
        object.__setattr__(self, "issued_at", _aware(self.issued_at, "issued_at"))
        object.__setattr__(
            self,
            "error_type",
            str(self.error_type).strip() if self.error_type else None,
        )

    @property
    def verified(self) -> bool:
        return (
            self.status == "completed_validated"
            and not self.fallback_used
            and not self.error_type
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "receipt_id": self.receipt_id,
            "operation": self.operation,
            "payload_sha256": self.payload_sha256,
            "verification_receipt_id": self.verification_receipt_id,
            "status": self.status,
            "issued_at": self.issued_at.isoformat(),
            "fallback_used": self.fallback_used,
            "error_type": self.error_type,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> "ForecastOperationReceipt":
        return cls(
            receipt_id=str(value["receipt_id"]),
            operation=str(value["operation"]),
            payload_sha256=str(value["payload_sha256"]),
            verification_receipt_id=str(value["verification_receipt_id"]),
            status=str(value["status"]),
            issued_at=_parse_time(value["issued_at"], "issued_at"),
            fallback_used=bool(value.get("fallback_used")),
            error_type=str(value["error_type"]) if value.get("error_type") else None,
        )


@dataclass(frozen=True)
class ForecastEntry:
    forecast_id: str
    root_forecast_id: str
    previous_revision_id: str | None
    dossier_id: str
    snapshot_id: str
    snapshot_sha256: str
    context_receipt_sha256: str
    model_receipt_id: str
    hypothesis_id: str
    statement: str
    probability: float
    horizon: dt.datetime
    confirmation_triggers: tuple[str, ...]
    falsifiers: tuple[str, ...]
    resolution_rule: str
    reference_class: str
    base_rate: float
    evidence_ids: tuple[str, ...]
    source_ids: tuple[str, ...]
    domain: str
    authoring_model: str
    contract_receipt_id: str
    created_at: dt.datetime
    evidence_quality: float
    outcome_kind: str = "binary"
    scoring_rule: str = "brier"
    authoring_status: str = "completed_validated"
    fallback_used: bool = False
    contract_receipt: ForecastContractReceipt | None = None
    supersession_receipt: ForecastOperationReceipt | None = None

    def __post_init__(self) -> None:
        for value, name in (
            (self.forecast_id, "forecast_id"),
            (self.root_forecast_id, "root_forecast_id"),
            (self.dossier_id, "dossier_id"),
            (self.snapshot_id, "snapshot_id"),
            (self.model_receipt_id, "model_receipt_id"),
            (self.hypothesis_id, "hypothesis_id"),
            (self.statement, "statement"),
            (self.resolution_rule, "resolution_rule"),
            (self.reference_class, "reference_class"),
            (self.domain, "domain"),
            (self.authoring_model, "authoring_model"),
            (self.contract_receipt_id, "contract_receipt_id"),
            (self.outcome_kind, "outcome_kind"),
            (self.scoring_rule, "scoring_rule"),
        ):
            _required(value, name)
        previous = str(self.previous_revision_id or "").strip() or None
        for value, name in (
            (self.snapshot_sha256, "snapshot_sha256"),
            (self.context_receipt_sha256, "context_receipt_sha256"),
        ):
            digest = str(value or "").strip().lower()
            if len(digest) != 64 or any(
                character not in "0123456789abcdef" for character in digest
            ):
                raise ValueError(f"{name} must be a 64-character hexadecimal digest")
            object.__setattr__(self, name, digest)
        if previous is None and self.root_forecast_id != self.forecast_id:
            raise ValueError("root forecast must use its own forecast_id")
        if previous is not None and (
            previous == self.forecast_id or self.root_forecast_id == self.forecast_id
        ):
            raise ValueError("forecast revision links are invalid")
        created_at = _aware(self.created_at, "created_at")
        horizon = _aware(self.horizon, "horizon")
        if horizon <= created_at:
            raise ValueError("forecast horizon must follow creation time")
        triggers = _unique(self.confirmation_triggers)
        falsifiers = _unique(self.falsifiers)
        evidence_ids = _unique(self.evidence_ids)
        source_ids = _unique(self.source_ids)
        if not triggers:
            raise ValueError("forecast requires confirmation triggers")
        if not falsifiers:
            raise ValueError("forecast requires falsifiers")
        if not evidence_ids or not source_ids:
            raise ValueError("forecast requires evidence and source identities")
        receipt = self.contract_receipt
        if self.authoring_status != "completed_validated" or self.fallback_used:
            raise ValueError(
                "forecast requires validated authoring receipt, not fallback/model failure"
            )
        if not isinstance(receipt, ForecastContractReceipt) or not receipt.verified:
            raise ValueError(
                "forecast requires validated authoring with a verifiable "
                "completed_validated contract receipt"
            )
        if (
            receipt.receipt_id != self.contract_receipt_id
            or receipt.dossier_id != self.dossier_id
            or receipt.snapshot_id != self.snapshot_id
            or receipt.snapshot_sha256 != self.snapshot_sha256
            or receipt.context_receipt_sha256 != self.context_receipt_sha256
            or receipt.model_receipt_id != self.model_receipt_id
            or receipt.verification_receipt_id != self.model_receipt_id
            or receipt.model != self.authoring_model
            or receipt.status != self.authoring_status
            or not set(evidence_ids) <= set(receipt.evidence_ids)
            or receipt.issued_at > created_at
        ):
            raise ValueError("forecast contract receipt does not match the authored forecast")
        contract_payload = canonical_forecast_contract_payload(
            forecast_id=self.forecast_id,
            root_forecast_id=self.root_forecast_id,
            previous_revision_id=previous,
            dossier_id=self.dossier_id,
            snapshot_id=self.snapshot_id,
            snapshot_sha256=self.snapshot_sha256,
            context_receipt_sha256=self.context_receipt_sha256,
            model_receipt_id=self.model_receipt_id,
            hypothesis_id=self.hypothesis_id,
            domain=self.domain,
            statement=self.statement,
            probability=self.probability,
            horizon=horizon,
            created_at=created_at,
            confirmation_triggers=triggers,
            falsifiers=falsifiers,
            resolution_rule=self.resolution_rule,
            reference_class=self.reference_class,
            base_rate=self.base_rate,
            evidence_ids=evidence_ids,
            source_ids=source_ids,
            evidence_quality=self.evidence_quality,
            outcome_kind=self.outcome_kind,
            scoring_rule=self.scoring_rule,
        )
        if receipt.contract_sha256 != canonical_payload_sha256(contract_payload):
            raise ValueError("forecast contract receipt payload hash does not match")
        supersession_receipt = self.supersession_receipt
        if previous is None:
            if supersession_receipt is not None:
                raise ValueError("root forecast cannot carry a supersession receipt")
        else:
            if (
                not isinstance(supersession_receipt, ForecastOperationReceipt)
                or not supersession_receipt.verified
                or supersession_receipt.operation != "supersede"
            ):
                raise ValueError(
                    "forecast revision requires a validated supersession receipt"
                )
            supersession_payload = canonical_supersession_payload(
                previous_forecast_id=previous,
                replacement_forecast_id=self.forecast_id,
                root_forecast_id=self.root_forecast_id,
                replacement_contract_sha256=receipt.contract_sha256,
            )
            if (
                supersession_receipt.payload_sha256
                != canonical_payload_sha256(supersession_payload)
            ):
                raise ValueError("supersession receipt payload hash does not match")
            if supersession_receipt.issued_at > created_at:
                raise ValueError("supersession receipt cannot postdate the revision")
            if supersession_receipt.issued_at < receipt.issued_at:
                raise ValueError("supersession receipt predates forecast validation")
        if self.outcome_kind == "binary":
            if self.scoring_rule != "brier":
                raise ValueError("binary forecast scoring_rule must be brier")
        elif self.scoring_rule in {"", "brier", "none", "unspecified"}:
            raise ValueError("nonbinary forecast requires an explicit scoring rule")
        object.__setattr__(self, "previous_revision_id", previous)
        object.__setattr__(self, "created_at", created_at)
        object.__setattr__(self, "horizon", horizon)
        object.__setattr__(self, "confirmation_triggers", triggers)
        object.__setattr__(self, "falsifiers", falsifiers)
        object.__setattr__(self, "evidence_ids", evidence_ids)
        object.__setattr__(self, "source_ids", source_ids)
        object.__setattr__(self, "probability", _probability(self.probability, "probability"))
        object.__setattr__(self, "base_rate", _probability(self.base_rate, "base_rate"))
        object.__setattr__(
            self,
            "evidence_quality",
            _probability(self.evidence_quality, "evidence_quality"),
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "forecast_id": self.forecast_id,
            "root_forecast_id": self.root_forecast_id,
            "previous_revision_id": self.previous_revision_id,
            "dossier_id": self.dossier_id,
            "snapshot_id": self.snapshot_id,
            "snapshot_sha256": self.snapshot_sha256,
            "context_receipt_sha256": self.context_receipt_sha256,
            "model_receipt_id": self.model_receipt_id,
            "hypothesis_id": self.hypothesis_id,
            "statement": self.statement,
            "probability": self.probability,
            "horizon": self.horizon.isoformat(),
            "confirmation_triggers": list(self.confirmation_triggers),
            "falsifiers": list(self.falsifiers),
            "resolution_rule": self.resolution_rule,
            "reference_class": self.reference_class,
            "base_rate": self.base_rate,
            "evidence_ids": list(self.evidence_ids),
            "source_ids": list(self.source_ids),
            "domain": self.domain,
            "authoring_model": self.authoring_model,
            "contract_receipt_id": self.contract_receipt_id,
            "created_at": self.created_at.isoformat(),
            "evidence_quality": self.evidence_quality,
            "outcome_kind": self.outcome_kind,
            "scoring_rule": self.scoring_rule,
            "authoring_status": self.authoring_status,
            "fallback_used": self.fallback_used,
            "contract_receipt": self.contract_receipt.to_dict(),
            "supersession_receipt": (
                self.supersession_receipt.to_dict()
                if self.supersession_receipt is not None
                else None
            ),
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> "ForecastEntry":
        return cls(
            forecast_id=str(value["forecast_id"]),
            root_forecast_id=str(value["root_forecast_id"]),
            previous_revision_id=(
                str(value["previous_revision_id"])
                if value.get("previous_revision_id")
                else None
            ),
            dossier_id=str(value["dossier_id"]),
            snapshot_id=str(value["snapshot_id"]),
            snapshot_sha256=str(value["snapshot_sha256"]),
            context_receipt_sha256=str(value["context_receipt_sha256"]),
            model_receipt_id=str(value["model_receipt_id"]),
            hypothesis_id=str(value["hypothesis_id"]),
            statement=str(value["statement"]),
            probability=float(value["probability"]),
            horizon=_parse_time(value["horizon"], "horizon"),
            confirmation_triggers=_unique(value.get("confirmation_triggers")),
            falsifiers=_unique(value.get("falsifiers")),
            resolution_rule=str(value["resolution_rule"]),
            reference_class=str(value["reference_class"]),
            base_rate=float(value["base_rate"]),
            evidence_ids=_unique(value.get("evidence_ids")),
            source_ids=_unique(value.get("source_ids")),
            domain=str(value["domain"]),
            authoring_model=str(value["authoring_model"]),
            contract_receipt_id=str(value["contract_receipt_id"]),
            created_at=_parse_time(value["created_at"], "created_at"),
            evidence_quality=float(value["evidence_quality"]),
            outcome_kind=str(value.get("outcome_kind") or "binary"),
            scoring_rule=str(value.get("scoring_rule") or "brier"),
            authoring_status=str(value.get("authoring_status") or ""),
            fallback_used=bool(value.get("fallback_used")),
            contract_receipt=(
                ForecastContractReceipt.from_dict(value["contract_receipt"])
                if isinstance(value.get("contract_receipt"), Mapping)
                else None
            ),
            supersession_receipt=(
                ForecastOperationReceipt.from_dict(value["supersession_receipt"])
                if isinstance(value.get("supersession_receipt"), Mapping)
                else None
            ),
        )


@dataclass(frozen=True)
class LegacyForecast:
    forecast_id: str
    dossier_id: str
    statement: str
    probability: float
    horizon: str
    hypothesis_id: str | None
    evidence_ids: tuple[str, ...]
    created_at: dt.datetime | str | None
    validation_reasons: tuple[str, ...]
    raw: Mapping[str, object]
    status: str = field(init=False, default="legacy_unvalidated")
    created_at_status: str = field(init=False, default="valid")

    def __post_init__(self) -> None:
        _required(self.forecast_id, "forecast_id")
        _required(self.dossier_id, "dossier_id")
        reasons = list(_unique(self.validation_reasons))
        if not reasons:
            raise ValueError("legacy forecast requires validation reasons")
        try:
            created_at = _parse_time(self.created_at, "legacy created_at")
            created_at_status = "valid"
        except ValueError:
            created_at = None
            created_at_status = "malformed"
            reasons.append("malformed_created_at")
        object.__setattr__(self, "probability", float(self.probability))
        object.__setattr__(self, "evidence_ids", _unique(self.evidence_ids))
        object.__setattr__(self, "created_at", created_at)
        object.__setattr__(self, "created_at_status", created_at_status)
        object.__setattr__(self, "validation_reasons", _unique(reasons))
        object.__setattr__(self, "raw", _freeze(self.raw))


@dataclass(frozen=True)
class ForecastResolution:
    resolution_id: str
    forecast_id: str
    root_forecast_id: str
    status: str
    outcome: bool | float | str | None
    resolution_evidence_ids: tuple[str, ...]
    source_ids: tuple[str, ...]
    resolved_at: dt.datetime
    brier_score: float | None
    score: float | None
    scoring_rule: str
    calibration_bucket: str
    review_receipt_id: str
    forecast_contract_sha256: str
    operation_receipt: ForecastOperationReceipt

    def __post_init__(self) -> None:
        for value, name in (
            (self.resolution_id, "resolution_id"),
            (self.forecast_id, "forecast_id"),
            (self.root_forecast_id, "root_forecast_id"),
            (self.scoring_rule, "scoring_rule"),
            (self.calibration_bucket, "calibration_bucket"),
            (self.review_receipt_id, "review_receipt_id"),
        ):
            _required(value, name)
        if self.status not in _RESOLUTION_STATUSES:
            raise ValueError("forecast resolution status is invalid")
        evidence_ids = _unique(self.resolution_evidence_ids)
        source_ids = _unique(self.source_ids)
        resolved_at = _aware(self.resolved_at, "resolved_at")
        if not evidence_ids or not source_ids:
            raise ValueError("forecast resolution requires evidence and source identities")
        if self.status == "expired_unresolved" and (
            self.outcome is not None or self.brier_score is not None or self.score is not None
        ):
            raise ValueError("unknown outcome must remain unscored")
        if self.brier_score is not None:
            object.__setattr__(self, "brier_score", _nonnegative(self.brier_score, "brier_score"))
        if self.score is not None:
            object.__setattr__(self, "score", _nonnegative(self.score, "score"))
        digest = str(self.forecast_contract_sha256 or "").strip().lower()
        if len(digest) != 64 or any(
            character not in "0123456789abcdef" for character in digest
        ):
            raise ValueError("resolution forecast contract sha256 is invalid")
        receipt = self.operation_receipt
        if (
            not isinstance(receipt, ForecastOperationReceipt)
            or not receipt.verified
            or receipt.operation != "resolve"
            or receipt.receipt_id != self.review_receipt_id
        ):
            raise ValueError("resolution requires a validated operation receipt")
        payload = canonical_resolution_payload(
            forecast_id=self.forecast_id,
            root_forecast_id=self.root_forecast_id,
            forecast_contract_sha256=digest,
            status=self.status,
            outcome=self.outcome,
            resolution_evidence_ids=evidence_ids,
            source_ids=source_ids,
            resolved_at=resolved_at,
            brier_score=self.brier_score,
            score=self.score,
            scoring_rule=self.scoring_rule,
        )
        if receipt.payload_sha256 != canonical_payload_sha256(payload):
            raise ValueError("resolution receipt payload hash does not match")
        if receipt.issued_at > resolved_at:
            raise ValueError("resolution receipt cannot postdate the resolution")
        object.__setattr__(self, "resolution_evidence_ids", evidence_ids)
        object.__setattr__(self, "source_ids", source_ids)
        object.__setattr__(self, "resolved_at", resolved_at)
        object.__setattr__(self, "forecast_contract_sha256", digest)

    def to_dict(self) -> dict[str, object]:
        return {
            "resolution_id": self.resolution_id,
            "forecast_id": self.forecast_id,
            "root_forecast_id": self.root_forecast_id,
            "status": self.status,
            "outcome": self.outcome,
            "resolution_evidence_ids": list(self.resolution_evidence_ids),
            "source_ids": list(self.source_ids),
            "resolved_at": self.resolved_at.isoformat(),
            "brier_score": self.brier_score,
            "score": self.score,
            "scoring_rule": self.scoring_rule,
            "calibration_bucket": self.calibration_bucket,
            "review_receipt_id": self.review_receipt_id,
            "forecast_contract_sha256": self.forecast_contract_sha256,
            "operation_receipt": self.operation_receipt.to_dict(),
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> "ForecastResolution":
        return cls(
            resolution_id=str(value["resolution_id"]),
            forecast_id=str(value["forecast_id"]),
            root_forecast_id=str(value["root_forecast_id"]),
            status=str(value["status"]),
            outcome=value.get("outcome"),  # type: ignore[arg-type]
            resolution_evidence_ids=_unique(value.get("resolution_evidence_ids")),
            source_ids=_unique(value.get("source_ids")),
            resolved_at=_parse_time(value["resolved_at"], "resolved_at"),
            brier_score=(
                float(value["brier_score"])
                if value.get("brier_score") is not None
                else None
            ),
            score=float(value["score"]) if value.get("score") is not None else None,
            scoring_rule=str(value["scoring_rule"]),
            calibration_bucket=str(value["calibration_bucket"]),
            review_receipt_id=str(value["review_receipt_id"]),
            forecast_contract_sha256=str(value["forecast_contract_sha256"]),
            operation_receipt=ForecastOperationReceipt.from_dict(
                value["operation_receipt"]  # type: ignore[arg-type]
            ),
        )


ForecastRecord: TypeAlias = ForecastEntry | LegacyForecast


@dataclass(frozen=True)
class ForecastHistory:
    root_forecast_id: str
    entries: tuple[ForecastRecord, ...]
    resolutions: tuple[ForecastResolution, ...]


@dataclass(frozen=True)
class CalibrationAggregate:
    domain: str
    horizon_bucket: str
    confidence_bucket: str
    evidence_quality_bucket: str
    count: int
    mean_brier_score: float


class ForecastLedgerProtocol(Protocol):
    def append(self, entry: ForecastEntry) -> ForecastEntry: ...

    def supersede(self, previous_forecast_id: str, replacement: ForecastEntry) -> ForecastEntry: ...

    def resolve(self, forecast_id: str, **kwargs: object) -> ForecastResolution: ...

    def get_forecast(self, forecast_id: str) -> ForecastRecord: ...

    def history(self, root_forecast_id: str) -> ForecastHistory: ...

    def calibration(self) -> tuple[CalibrationAggregate, ...]: ...


class InMemoryForecastLedger:
    def __init__(self) -> None:
        self._entries: dict[str, ForecastEntry] = {}
        self._legacy: dict[str, LegacyForecast] = {}
        self._resolutions: dict[str, ForecastResolution] = {}

    def _ensure_unused_id(self, forecast_id: str) -> None:
        if forecast_id in self._entries or forecast_id in self._legacy:
            raise ValueError(f"forecast_id already exists: {forecast_id}")

    def append(self, entry: ForecastEntry) -> ForecastEntry:
        if not isinstance(entry, ForecastEntry):
            raise TypeError("forecast ledger accepts typed ForecastEntry values")
        existing = self._entries.get(entry.forecast_id)
        if existing is not None:
            if existing == entry:
                return existing
            raise ValueError("forecast_id conflicts with an immutable record")
        self._ensure_unused_id(entry.forecast_id)
        if entry.previous_revision_id is not None:
            raise ValueError("forecast revisions must use supersede")
        self._entries[entry.forecast_id] = entry
        return entry

    def import_legacy(self, legacy: LegacyForecast) -> LegacyForecast:
        if not isinstance(legacy, LegacyForecast):
            raise TypeError("legacy import requires LegacyForecast")
        existing = self._legacy.get(legacy.forecast_id)
        if existing is not None:
            if existing == legacy:
                return existing
            raise ValueError("legacy forecast_id conflicts with an immutable record")
        self._ensure_unused_id(legacy.forecast_id)
        self._legacy[legacy.forecast_id] = legacy
        return legacy

    def _import_entry(self, entry: ForecastEntry) -> ForecastEntry:
        if entry.previous_revision_id is None:
            return self.append(entry)
        existing = self._entries.get(entry.forecast_id)
        if existing is not None:
            if existing == entry:
                return existing
            raise ValueError("forecast_id conflicts with an immutable record")
        self._ensure_unused_id(entry.forecast_id)
        try:
            previous = self.get_forecast(entry.previous_revision_id)
        except KeyError as exc:
            raise ValueError(
                "forecast revision references a missing previous revision"
            ) from exc
        if any(
            item.previous_revision_id == entry.previous_revision_id
            for item in self._entries.values()
        ):
            raise ValueError("forecast revision would branch immutable history")
        expected_root = (
            previous.root_forecast_id
            if isinstance(previous, ForecastEntry)
            else previous.forecast_id
        )
        if entry.root_forecast_id != expected_root:
            raise ValueError("forecast revision changed root_forecast_id")
        if entry.dossier_id != previous.dossier_id:
            raise ValueError("forecast revision changed dossier_id")
        if isinstance(previous, ForecastEntry):
            if entry.hypothesis_id != previous.hypothesis_id:
                raise ValueError("forecast revision changed hypothesis_id")
            previous_created_at = previous.created_at
        else:
            previous_created_at = previous.created_at
        if previous_created_at is not None and entry.created_at <= previous_created_at:
            raise ValueError("forecast revision predates its previous record")
        self._entries[entry.forecast_id] = entry
        return entry

    def _import_resolution(self, resolution: ForecastResolution) -> ForecastResolution:
        entry = self._entries.get(resolution.forecast_id)
        if entry is None or entry.root_forecast_id != resolution.root_forecast_id:
            raise ValueError("forecast resolution references an invalid forecast")
        if (
            entry.contract_receipt is None
            or resolution.forecast_contract_sha256
            != entry.contract_receipt.contract_sha256
        ):
            raise ValueError("forecast resolution changed its contract target")
        if resolution.operation_receipt.issued_at < entry.created_at:
            raise ValueError("forecast resolution receipt predates the forecast")
        if self.status_of(resolution.forecast_id) == "superseded":
            raise ValueError("superseded forecast cannot import a resolution")
        if resolution.resolved_at < entry.created_at:
            raise ValueError("forecast resolution predates the forecast")
        if resolution.status == "expired_unresolved":
            if resolution.resolved_at < entry.horizon:
                raise ValueError("expired resolution predates the forecast horizon")
        elif entry.outcome_kind == "binary":
            if not isinstance(resolution.outcome, bool):
                raise ValueError("binary resolution outcome is invalid")
            if (resolution.status == "confirmed") != resolution.outcome:
                raise ValueError("binary resolution status conflicts with outcome")
            expected = round((entry.probability - float(resolution.outcome)) ** 2, 12)
            if resolution.brier_score != expected or resolution.score != expected:
                raise ValueError("persisted Brier score does not match the forecast")
        elif resolution.brier_score is not None or resolution.score is None:
            raise ValueError("persisted nonbinary score is invalid")
        if resolution.scoring_rule != entry.scoring_rule:
            raise ValueError("persisted resolution scoring rule changed")
        if resolution.calibration_bucket != _confidence_bucket(entry.probability):
            raise ValueError("persisted calibration bucket changed")
        existing = self._resolutions.get(resolution.forecast_id)
        if existing is not None:
            if existing == resolution:
                return existing
            raise ValueError("conflicting resolution for forecast")
        self._resolutions[resolution.forecast_id] = resolution
        return resolution

    def supersede(
        self,
        previous_forecast_id: str,
        replacement: ForecastEntry,
    ) -> ForecastEntry:
        existing = self._entries.get(replacement.forecast_id)
        if existing is not None:
            if existing == replacement and replacement.previous_revision_id == previous_forecast_id:
                return existing
            raise ValueError("forecast_id conflicts with an immutable record")
        self._ensure_unused_id(replacement.forecast_id)
        previous = self.get_forecast(previous_forecast_id)
        if self.status_of(previous_forecast_id) not in {"pending", "legacy_unvalidated"}:
            raise ValueError("only a pending or legacy_unvalidated forecast can be superseded")
        if replacement.previous_revision_id != previous_forecast_id:
            raise ValueError("replacement must link previous_revision_id")
        expected_root = (
            previous.root_forecast_id
            if isinstance(previous, ForecastEntry)
            else previous.forecast_id
        )
        if replacement.root_forecast_id != expected_root:
            raise ValueError("replacement must preserve root_forecast_id")
        if replacement.dossier_id != previous.dossier_id:
            raise ValueError("replacement must preserve dossier_id")
        if (
            isinstance(previous, ForecastEntry)
            and replacement.hypothesis_id != previous.hypothesis_id
        ):
            raise ValueError("replacement must preserve hypothesis_id")
        if isinstance(previous, ForecastEntry):
            previous_created_at = previous.created_at
        else:
            previous_created_at = previous.created_at
        if previous_created_at is not None and replacement.created_at <= previous_created_at:
            raise ValueError("replacement must be created after the previous revision")
        self._entries[replacement.forecast_id] = replacement
        return replacement

    def get_forecast(self, forecast_id: str) -> ForecastRecord:
        if forecast_id in self._entries:
            return self._entries[forecast_id]
        if forecast_id in self._legacy:
            return self._legacy[forecast_id]
        raise KeyError(forecast_id)

    def validated_forecasts(self) -> tuple[ForecastEntry, ...]:
        return tuple(
            sorted(
                self._entries.values(),
                key=lambda item: (item.created_at, item.forecast_id),
            )
        )

    def list_records(self) -> tuple[ForecastRecord, ...]:
        typed: list[ForecastRecord] = [*self._entries.values(), *self._legacy.values()]
        return tuple(sorted(typed, key=lambda item: item.forecast_id))

    def history(self, root_forecast_id: str) -> ForecastHistory:
        records: list[ForecastRecord] = [
            item for item in self._entries.values() if item.root_forecast_id == root_forecast_id
        ]
        if root_forecast_id in self._legacy:
            records.append(self._legacy[root_forecast_id])
        if not records:
            raise KeyError(root_forecast_id)
        by_id = {item.forecast_id: item for item in records}
        current = by_id.get(root_forecast_id)
        if current is None:
            raise ValueError("forecast history is missing its root record")
        entries: list[ForecastRecord] = []
        while current is not None:
            entries.append(current)
            children = [
                item
                for item in self._entries.values()
                if item.previous_revision_id == current.forecast_id
            ]
            if len(children) > 1:
                raise ValueError("forecast history contains a revision branch")
            current = children[0] if children else None
        if {item.forecast_id for item in entries} != set(by_id):
            raise ValueError("forecast history contains an unlinked revision")
        resolutions = tuple(
            sorted(
                (
                    item
                    for item in self._resolutions.values()
                    if item.root_forecast_id == root_forecast_id
                    and self.status_of(item.forecast_id) != "superseded"
                ),
                key=lambda item: (item.resolved_at, item.resolution_id),
            )
        )
        return ForecastHistory(root_forecast_id, tuple(entries), resolutions)

    def latest(self, root_forecast_id: str) -> ForecastRecord:
        return self.history(root_forecast_id).entries[-1]

    def status_of(self, forecast_id: str) -> str:
        record = self.get_forecast(forecast_id)
        if any(item.previous_revision_id == forecast_id for item in self._entries.values()):
            return "superseded"
        if isinstance(record, LegacyForecast):
            return record.status
        resolution = self._resolutions.get(forecast_id)
        return resolution.status if resolution is not None else "pending"

    def resolve(
        self,
        forecast_id: str,
        *,
        status: str,
        outcome: bool | float | str | None,
        resolution_evidence_ids: tuple[str, ...],
        source_ids: tuple[str, ...],
        resolved_at: dt.datetime,
        review_receipt_id: str,
        score: float | None = None,
        operation_receipt: ForecastOperationReceipt,
    ) -> ForecastResolution:
        entry = self._entries.get(forecast_id)
        if entry is None:
            if forecast_id in self._legacy:
                raise ValueError("legacy_unvalidated forecast cannot be resolved for calibration")
            raise KeyError(forecast_id)
        if status not in _RESOLUTION_STATUSES:
            raise ValueError("forecast resolution status is invalid")
        resolved_at = _aware(resolved_at, "resolved_at")
        if resolved_at < entry.created_at:
            raise ValueError("forecast resolution predates forecast creation")
        if status == "expired_unresolved" and resolved_at < entry.horizon:
            raise ValueError("expired_unresolved requires the forecast horizon to pass")
        evidence_ids = _unique(resolution_evidence_ids)
        sources = _unique(source_ids)
        if not evidence_ids or not sources:
            raise ValueError("forecast resolution requires resolution evidence")
        review_receipt_id = _required(review_receipt_id, "review_receipt_id")

        if self.status_of(forecast_id) == "superseded":
            raise ValueError("superseded forecast cannot be resolved")
        brier_score: float | None = None
        scored: float | None = None
        if status == "expired_unresolved":
            if outcome is not None or score is not None:
                raise ValueError("unknown outcome must remain unscored")
        elif entry.outcome_kind == "binary":
            if not isinstance(outcome, bool):
                raise ValueError("binary forecast resolution requires a boolean outcome")
            if (status == "confirmed") != outcome:
                raise ValueError("binary resolution status conflicts with outcome")
            brier_score = round((entry.probability - float(outcome)) ** 2, 12)
            scored = brier_score
        else:
            if outcome is None or score is None:
                raise ValueError("nonbinary resolution requires an outcome and explicit score")
            scored = _nonnegative(score, "score")

        if entry.contract_receipt is None:
            raise ValueError("forecast is missing its bound contract receipt")
        if not isinstance(operation_receipt, ForecastOperationReceipt):
            raise TypeError("forecast resolution requires a typed operation receipt")
        if operation_receipt.issued_at < entry.created_at:
            raise ValueError("forecast resolution receipt predates the forecast")
        resolution = ForecastResolution(
            resolution_id="resolution_" + _digest(
                forecast_id,
                operation_receipt.receipt_id,
                operation_receipt.payload_sha256,
            ),
            forecast_id=forecast_id,
            root_forecast_id=entry.root_forecast_id,
            status=status,
            outcome=outcome,
            resolution_evidence_ids=evidence_ids,
            source_ids=sources,
            resolved_at=resolved_at,
            brier_score=brier_score,
            score=scored,
            scoring_rule=entry.scoring_rule,
            calibration_bucket=_confidence_bucket(entry.probability),
            review_receipt_id=review_receipt_id,
            forecast_contract_sha256=entry.contract_receipt.contract_sha256,
            operation_receipt=operation_receipt,
        )
        existing = self._resolutions.get(forecast_id)
        if existing is not None:
            if existing == resolution:
                return existing
            raise ValueError("conflicting resolution for forecast")
        self._resolutions[forecast_id] = resolution
        return resolution

    def calibration(self) -> tuple[CalibrationAggregate, ...]:
        grouped: dict[tuple[str, str, str, str], list[float]] = {}
        for forecast_id, resolution in self._resolutions.items():
            if resolution.brier_score is None:
                continue
            if self.status_of(forecast_id) == "superseded":
                continue
            entry = self._entries[forecast_id]
            key = (
                entry.domain,
                _horizon_bucket(entry),
                _confidence_bucket(entry.probability),
                _evidence_quality_bucket(entry.evidence_quality),
            )
            grouped.setdefault(key, []).append(resolution.brier_score)
        return tuple(
            CalibrationAggregate(
                domain=key[0],
                horizon_bucket=key[1],
                confidence_bucket=key[2],
                evidence_quality_bucket=key[3],
                count=len(scores),
                mean_brier_score=round(sum(scores) / len(scores), 12),
            )
            for key, scores in sorted(grouped.items())
        )


class ForecastPersistenceConflict(RuntimeError):
    pass


class ForecastTransactionUnavailable(RuntimeError):
    pass


class ForecastPersistenceFailure(RuntimeError):
    pass


class DossierForecastStore(Protocol):
    connection: Any
    dialect: str


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _loads(value: object, default: object) -> object:
    if value in (None, ""):
        return default
    try:
        return json.loads(str(value))
    except (TypeError, ValueError, json.JSONDecodeError):
        return default


def _row_dict(cursor: Any, row: Sequence[object] | None) -> dict[str, object] | None:
    if row is None:
        return None
    if isinstance(row, sqlite3.Row):
        return dict(row)
    if isinstance(row, Mapping):
        return {str(key): value for key, value in row.items()}
    columns = [str(item[0]) for item in cursor.description or ()]
    return dict(zip(columns, row, strict=False))


def _forecast_row(value: Mapping[str, object]) -> DossierForecast:
    return DossierForecast(
        id=str(value["id"]),
        dossier_id=str(value["dossier_id"]),
        hypothesis_id=(
            str(value["hypothesis_id"])
            if value.get("hypothesis_id") is not None
            else None
        ),
        title=str(value["title"]),
        forecast_text=str(value["forecast_text"]),
        horizon=str(value["horizon"]),
        status=str(value["status"]),
        confidence=float(value["confidence"]),
        trigger_conditions=tuple(_loads(value.get("trigger_conditions_json"), [])),
        disconfirming_conditions=tuple(
            _loads(value.get("disconfirming_conditions_json"), [])
        ),
        evidence_ids=tuple(_loads(value.get("evidence_ids_json"), [])),
        version=int(value["version"]),
        created_at=str(value["created_at"]),
        updated_at=str(value["updated_at"]),
        raw=dict(_loads(value.get("raw_json"), {})),
    )


def _action_row(value: Mapping[str, object]) -> DossierAction:
    return DossierAction(
        id=str(value["id"]),
        dossier_id=str(value["dossier_id"]),
        action_type=str(value["action_type"]),
        status=str(value["status"]),
        priority=str(value["priority"]),
        objective=str(value["objective"]),
        target_ref_type=(
            str(value["target_ref_type"])
            if value.get("target_ref_type") is not None
            else None
        ),
        target_ref_id=(
            str(value["target_ref_id"])
            if value.get("target_ref_id") is not None
            else None
        ),
        assigned_agent_id=(
            str(value["assigned_agent_id"])
            if value.get("assigned_agent_id") is not None
            else None
        ),
        privacy_scope=str(value["privacy_scope"]),
        success_criteria=tuple(_loads(value.get("success_criteria_json"), [])),
        due_at=str(value["due_at"]) if value.get("due_at") is not None else None,
        version=int(value["version"]),
        created_at=str(value["created_at"]),
        updated_at=str(value["updated_at"]),
        raw=dict(_loads(value.get("raw_json"), {})),
    )


def _event_row(value: Mapping[str, object]) -> DossierEvent:
    return DossierEvent(
        id=str(value["id"]),
        dossier_id=str(value["dossier_id"]),
        sequence_no=int(value["sequence_no"]),
        event_type=str(value["event_type"]),
        actor_type=str(value["actor_type"]),
        actor_id=(
            str(value["actor_id"])
            if value.get("actor_id") is not None
            else None
        ),
        payload=dict(_loads(value.get("payload_json"), {})),
        created_at=str(value["created_at"]),
    )


class _ForecastTransaction:
    def __init__(self, executor: Any, *, dialect: str) -> None:
        self.executor = executor
        self.dialect = dialect

    def _sql(self, statement: str) -> str:
        return statement if self.dialect == "sqlite" else statement.replace("?", "%s")

    def lock_dossier(self, dossier_id: str) -> None:
        if self.dialect == "postgres":
            self.executor.execute(
                self._sql(
                    "SELECT pg_advisory_xact_lock("
                    "hashtext(?)::bigint)"
                ),
                (f"getinfo-foresight:{dossier_id}",),
            )
        suffix = " FOR UPDATE" if self.dialect != "sqlite" else ""
        cursor = self.executor.execute(
            self._sql(f"SELECT id FROM research_dossiers WHERE id = ?{suffix}"),
            (dossier_id,),
        )
        if cursor.fetchone() is None:
            raise ValueError(f"unknown dossier: {dossier_id}")

    def list_forecasts(self, dossier_id: str) -> list[DossierForecast]:
        suffix = " FOR UPDATE" if self.dialect != "sqlite" else ""
        cursor = self.executor.execute(
            self._sql(
                "SELECT * FROM dossier_forecasts "
                f"WHERE dossier_id = ? ORDER BY id{suffix}"
            ),
            (dossier_id,),
        )
        return [
            _forecast_row(row)
            for raw in cursor.fetchall()
            if (row := _row_dict(cursor, raw)) is not None
        ]

    def get_forecast(self, forecast_id: str) -> DossierForecast | None:
        cursor = self.executor.execute(
            self._sql("SELECT * FROM dossier_forecasts WHERE id = ?"),
            (forecast_id,),
        )
        row = _row_dict(cursor, cursor.fetchone())
        return _forecast_row(row) if row is not None else None

    def insert_forecast(self, forecast: DossierForecast) -> bool:
        cursor = self.executor.execute(
            self._sql(
                """
                INSERT INTO dossier_forecasts
                  (id, dossier_id, hypothesis_id, title, forecast_text, horizon,
                   status, confidence, trigger_conditions_json,
                   disconfirming_conditions_json, evidence_ids_json, version,
                   created_at, updated_at, raw_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO NOTHING
                """
            ),
            (
                forecast.id,
                forecast.dossier_id,
                forecast.hypothesis_id,
                forecast.title,
                forecast.forecast_text,
                forecast.horizon,
                forecast.status,
                forecast.confidence,
                _json(forecast.trigger_conditions),
                _json(forecast.disconfirming_conditions),
                _json(forecast.evidence_ids),
                forecast.version,
                forecast.created_at,
                forecast.updated_at,
                _json(forecast.raw),
            ),
        )
        return int(cursor.rowcount or 0) == 1

    def get_action(self, action_id: str) -> DossierAction | None:
        cursor = self.executor.execute(
            self._sql("SELECT * FROM dossier_actions WHERE id = ?"),
            (action_id,),
        )
        row = _row_dict(cursor, cursor.fetchone())
        return _action_row(row) if row is not None else None

    def insert_action(self, action: DossierAction) -> bool:
        cursor = self.executor.execute(
            self._sql(
                """
                INSERT INTO dossier_actions
                  (id, dossier_id, action_type, status, priority, objective,
                   target_ref_type, target_ref_id, assigned_agent_id, privacy_scope,
                   success_criteria_json, due_at, version, created_at, updated_at,
                   raw_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO NOTHING
                """
            ),
            (
                action.id,
                action.dossier_id,
                action.action_type,
                action.status,
                action.priority,
                action.objective,
                action.target_ref_type,
                action.target_ref_id,
                action.assigned_agent_id,
                action.privacy_scope,
                _json(action.success_criteria),
                action.due_at,
                action.version,
                action.created_at,
                action.updated_at,
                _json(action.raw),
            ),
        )
        return int(cursor.rowcount or 0) == 1

    def get_event(self, event_id: str) -> DossierEvent | None:
        cursor = self.executor.execute(
            self._sql("SELECT * FROM dossier_events WHERE id = ?"),
            (event_id,),
        )
        row = _row_dict(cursor, cursor.fetchone())
        return _event_row(row) if row is not None else None

    def insert_event(
        self,
        *,
        event_id: str,
        dossier_id: str,
        event_type: str,
        actor_type: str,
        actor_id: str | None,
        payload: Mapping[str, object],
        created_at: str,
    ) -> DossierEvent:
        existing = self.get_event(event_id)
        if existing is not None:
            return existing
        cursor = self.executor.execute(
            self._sql(
                """
                SELECT COALESCE(MAX(sequence_no), 0)
                FROM dossier_events
                WHERE dossier_id = ?
                """
            ),
            (dossier_id,),
        )
        sequence_no = int(cursor.fetchone()[0]) + 1
        self.executor.execute(
            self._sql(
                """
                INSERT INTO dossier_events
                  (id, dossier_id, sequence_no, event_type, actor_type, actor_id,
                   payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """
            ),
            (
                event_id,
                dossier_id,
                sequence_no,
                event_type,
                actor_type,
                actor_id,
                _json(payload),
                created_at,
            ),
        )
        persisted = self.get_event(event_id)
        if persisted is None:
            raise ForecastPersistenceConflict(
                f"completion event was not persisted: {event_id}"
            )
        return persisted

    def touch_dossier(self, dossier_id: str, timestamp: str) -> None:
        self.executor.execute(
            self._sql(
                """
                UPDATE research_dossiers
                SET version = version + 1, updated_at = ?
                WHERE id = ?
                """
            ),
            (timestamp, dossier_id),
        )

    def complete_operation(
        self,
        *,
        operation_key: str,
        candidate_sha256: str,
        forecast_id: str,
        action_id: str,
        completion_event_id: str,
        successor_snapshot_id: str,
        result: Mapping[str, object],
        integrity_key: bytes,
        updated_at: str,
    ) -> None:
        current_cursor = self.executor.execute(
            self._sql(
                """
                SELECT * FROM foresight_operations
                WHERE operation_key=? AND status='running'
                """
            ),
            (operation_key,),
        )
        current = _row_dict(current_cursor, current_cursor.fetchone())
        if current is None:
            raise ForecastPersistenceConflict(
                f"foresight operation cannot be completed: {operation_key}"
            )
        result_sha256, result_hmac_sha256 = seal_operation_result(
            integrity_key=integrity_key,
            result=result,
            operation_key=operation_key,
            dossier_id=str(current.get("dossier_id") or ""),
            request_sha256=str(current.get("request_sha256") or ""),
            source_snapshot_id=str(current.get("source_snapshot_id") or ""),
            source_snapshot_sha256=str(
                current.get("source_snapshot_sha256") or ""
            ),
            candidate_sha256=candidate_sha256,
            forecast_id=forecast_id,
            action_id=action_id,
            completion_event_id=completion_event_id,
            successor_snapshot_id=successor_snapshot_id,
            completed_at=updated_at,
        )
        cursor = self.executor.execute(
            self._sql(
                """
                UPDATE foresight_operations
                SET candidate_sha256=?, status='completed_validated',
                    forecast_id=?, action_id=?, completion_event_id=?,
                    successor_snapshot_id=?, result_json=?, result_sha256=?,
                    result_hmac_sha256=?, completed_at=?, error_type=NULL,
                    updated_at=?
                WHERE operation_key=? AND status='running'
                """
            ),
            (
                candidate_sha256,
                forecast_id,
                action_id,
                completion_event_id,
                successor_snapshot_id,
                _json(result),
                result_sha256,
                result_hmac_sha256,
                updated_at,
                updated_at,
                operation_key,
            ),
        )
        if int(cursor.rowcount or 0) != 1:
            raise ForecastPersistenceConflict(
                f"foresight operation cannot be completed: {operation_key}"
            )

    def insert_contract_envelope(self, envelope: ContractEnvelope) -> None:
        cursor = self.executor.execute(
            self._sql(
                """
                SELECT * FROM foresight_contract_envelopes
                WHERE record_type=? AND record_id=?
                """
            ),
            (envelope.record_type, envelope.record_id),
        )
        existing = _row_dict(cursor, cursor.fetchone())
        expected = {
            "record_type": envelope.record_type,
            "record_id": envelope.record_id,
            "dossier_id": envelope.dossier_id,
            "payload_sha256": envelope.payload_sha256,
            "invocation_receipt_id": envelope.invocation_receipt_id,
            "invocation_expectation_json": envelope.invocation_expectation_json,
            "envelope_hmac_sha256": envelope.envelope_hmac_sha256,
            "created_at": envelope.created_at,
        }
        if existing is not None:
            if any(str(existing.get(key) or "") != value for key, value in expected.items()):
                raise ForecastPersistenceConflict(
                    f"governed envelope conflict: {envelope.record_type}:{envelope.record_id}"
                )
            return
        self.executor.execute(
            self._sql(
                """
                INSERT INTO foresight_contract_envelopes
                  (record_type, record_id, dossier_id, payload_sha256,
                   invocation_receipt_id, invocation_expectation_json,
                   envelope_hmac_sha256, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """
            ),
            tuple(expected.values()),
        )

    def insert_resolution_outbox(
        self,
        message: ResolutionOutboxMessage,
    ) -> None:
        cursor = self.executor.execute(
            self._sql(
                """
                SELECT * FROM foresight_resolution_outbox
                WHERE outbox_id=?
                """
            ),
            (message.outbox_id,),
        )
        existing = _row_dict(cursor, cursor.fetchone())
        expected = {
            "outbox_id": message.outbox_id,
            "dossier_id": message.dossier_id,
            "forecast_id": message.forecast_id,
            "resolution_id": message.resolution_id,
            "event_type": message.event_type,
            "event_payload_json": _json(message.event_payload),
            "event_payload_sha256": message.event_payload_sha256,
            "outbox_hmac_sha256": message.outbox_hmac_sha256,
            "status": "pending",
            "created_at": message.created_at,
        }
        if existing is not None:
            if any(
                str(existing.get(key) or "") != value
                for key, value in expected.items()
                if key != "status"
            ):
                raise ForecastPersistenceConflict(
                    f"resolution outbox conflict: {message.outbox_id}"
                )
            return
        self.executor.execute(
            self._sql(
                """
                INSERT INTO foresight_resolution_outbox
                  (outbox_id, dossier_id, forecast_id, resolution_id,
                   event_type, event_payload_json, event_payload_sha256,
                   outbox_hmac_sha256, status, created_at, published_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, NULL)
                """
            ),
            (
                message.outbox_id,
                message.dossier_id,
                message.forecast_id,
                message.resolution_id,
                message.event_type,
                _json(message.event_payload),
                message.event_payload_sha256,
                message.outbox_hmac_sha256,
                message.created_at,
            ),
        )

    def replace_calibration(
        self,
        dossier_id: str,
        aggregates: tuple[CalibrationAggregate, ...],
        *,
        updated_at: str,
    ) -> None:
        self.executor.execute(
            self._sql(
                "DELETE FROM foresight_calibration_aggregates WHERE dossier_id = ?"
            ),
            (dossier_id,),
        )
        for aggregate in aggregates:
            self.executor.execute(
                self._sql(
                    """
                    INSERT INTO foresight_calibration_aggregates
                      (dossier_id, domain, horizon_bucket, confidence_bucket,
                       evidence_quality_bucket, resolved_count, mean_brier_score,
                       updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """
                ),
                (
                    dossier_id,
                    aggregate.domain,
                    aggregate.horizon_bucket,
                    aggregate.confidence_bucket,
                    aggregate.evidence_quality_bucket,
                    aggregate.count,
                    aggregate.mean_brier_score,
                    updated_at,
                ),
            )


class DBAPIForecastStore:
    """DB-API transaction boundary for append-only dossier forecast rows."""

    def __init__(self, connection: Any, *, dialect: str) -> None:
        if dialect not in {"sqlite", "postgres"}:
            raise ValueError("forecast store dialect must be sqlite or postgres")
        self.connection = connection
        self.dialect = dialect

    @contextmanager
    def locked(self, dossier_id: str) -> Iterator[_ForecastTransaction]:
        if self.dialect == "sqlite":
            if self.connection.in_transaction:
                raise ForecastTransactionUnavailable(
                    "SQLite forecast writes require ownership of the outer transaction"
                )
            self.connection.execute("BEGIN IMMEDIATE")
            transaction = _ForecastTransaction(self.connection, dialect="sqlite")
            try:
                transaction.lock_dossier(dossier_id)
                yield transaction
                self.connection.commit()
            except Exception:
                if self.connection.in_transaction:
                    self.connection.rollback()
                raise
            return

        with self.connection.transaction():
            with self.connection.cursor() as cursor:
                transaction = _ForecastTransaction(cursor, dialect="postgres")
                transaction.lock_dossier(dossier_id)
                yield transaction


class DossierForecastLedgerAdapter:
    """Append-only adapter over the legacy dossier_forecasts compatibility surface."""

    def __init__(
        self,
        repository: DossierForecastStore | DBAPIForecastStore,
        *,
        dossier_id: str,
        contract_integrity: GovernedContractIntegrity | None = None,
    ) -> None:
        self.repository = repository
        self.dossier_id = _required(dossier_id, "dossier_id")
        self.contract_integrity = contract_integrity
        if isinstance(repository, DBAPIForecastStore):
            self.store = repository
        else:
            connection = getattr(repository, "connection", None)
            dialect = str(getattr(repository, "dialect", ""))
            if connection is None or dialect not in {"sqlite", "postgres"}:
                raise TypeError("dossier forecast adapter requires a DB-API repository")
            self.store = DBAPIForecastStore(connection, dialect=dialect)

    @staticmethod
    def _legacy(row: DossierForecast, *extra_reasons: str) -> LegacyForecast:
        reasons = [*extra_reasons]
        if not row.evidence_ids:
            reasons.append("missing_evidence")
        if not row.hypothesis_id:
            reasons.append("missing_hypothesis_linkage")
        if not reasons:
            reasons.append("untyped_legacy_payload")
        if row.confidence == 0.62 and row.raw.get("source") == "research_institute_loop":
            reasons.append("generic_legacy_forecast")
        return LegacyForecast(
            forecast_id=row.id,
            dossier_id=row.dossier_id,
            statement=row.forecast_text,
            probability=row.confidence,
            horizon=row.horizon,
            hypothesis_id=row.hypothesis_id,
            evidence_ids=row.evidence_ids,
            created_at=row.created_at,
            validation_reasons=tuple(reasons),
            raw=row.raw,
        )

    def _decode(
        self,
        row: DossierForecast,
    ) -> ForecastEntry | ForecastResolution | LegacyForecast:
        schema = str(row.raw.get("foresight_schema") or "")
        payload: object
        try:
            if schema == _ENTRY_SCHEMA:
                payload = row.raw.get("entry")
                if not isinstance(payload, Mapping):
                    raise ValueError("missing typed entry payload")
                entry = ForecastEntry.from_dict(payload)
                if entry.forecast_id != row.id or entry.dossier_id != row.dossier_id:
                    raise ValueError("typed entry identity mismatch")
                if self.contract_integrity is not None and not self.contract_integrity.verify(
                    record_type="forecast",
                    record_id=entry.forecast_id,
                    dossier_id=entry.dossier_id,
                    payload=entry.to_dict(),
                    invocation_receipt_id=entry.model_receipt_id,
                ):
                    return self._legacy(
                        row,
                        "governed_contract_envelope_mismatch",
                    )
                if (
                    self.contract_integrity is not None
                    and entry.previous_revision_id is not None
                ):
                    supersession = entry.supersession_receipt
                    contract = entry.contract_receipt
                    if (
                        supersession is None
                        or contract is None
                        or not self.contract_integrity.verify(
                            record_type="supersession",
                            record_id=entry.forecast_id,
                            dossier_id=entry.dossier_id,
                            payload=canonical_supersession_payload(
                                previous_forecast_id=entry.previous_revision_id,
                                replacement_forecast_id=entry.forecast_id,
                                root_forecast_id=entry.root_forecast_id,
                                replacement_contract_sha256=(
                                    contract.contract_sha256
                                ),
                            ),
                            invocation_receipt_id=(
                                supersession.verification_receipt_id
                            ),
                        )
                    ):
                        return self._legacy(
                            row,
                            "governed_supersession_envelope_mismatch",
                        )
                return entry
            if schema == _RESOLUTION_SCHEMA:
                payload = row.raw.get("resolution")
                if not isinstance(payload, Mapping):
                    raise ValueError("missing typed resolution payload")
                resolution = ForecastResolution.from_dict(payload)
                if resolution.resolution_id != row.id:
                    raise ValueError("typed resolution identity mismatch")
                if self.contract_integrity is not None and not self.contract_integrity.verify(
                    record_type="resolution",
                    record_id=resolution.resolution_id,
                    dossier_id=row.dossier_id,
                    payload=resolution.to_dict(),
                    invocation_receipt_id=(
                        resolution.operation_receipt.verification_receipt_id
                    ),
                ):
                    return self._legacy(
                        row,
                        "governed_contract_envelope_mismatch",
                    )
                return resolution
        except (KeyError, TypeError, ValueError):
            return self._legacy(row, "malformed_typed_payload")
        return self._legacy(row, "untyped_legacy_payload")

    def _snapshot(self, rows: Sequence[DossierForecast]) -> InMemoryForecastLedger:
        ledger = InMemoryForecastLedger()
        decoded = [
            (row, self._decode(row))
            for row in rows
        ]
        for _row, item in decoded:
            if isinstance(item, LegacyForecast):
                ledger.import_legacy(item)
        entries = sorted(
            (
                (row, item)
                for row, item in decoded
                if isinstance(item, ForecastEntry)
            ),
            key=lambda pair: (pair[1].created_at, pair[1].forecast_id),
        )
        deferred: list[tuple[DossierForecast, ForecastEntry]] = []
        for row, entry in entries:
            try:
                if entry.previous_revision_id is None:
                    ledger.append(entry)
                else:
                    deferred.append((row, entry))
            except ValueError:
                ledger.import_legacy(self._legacy(row, "invalid_typed_entry_chain"))
        while deferred:
            progressed = False
            remaining: list[tuple[DossierForecast, ForecastEntry]] = []
            for row, entry in deferred:
                try:
                    ledger._import_entry(entry)
                    progressed = True
                except ValueError:
                    remaining.append((row, entry))
            if not progressed:
                for row, _entry in remaining:
                    ledger.import_legacy(self._legacy(row, "invalid_typed_entry_chain"))
                break
            deferred = remaining

        for row, item in decoded:
            if isinstance(item, ForecastResolution):
                try:
                    ledger._import_resolution(item)
                except ValueError:
                    ledger.import_legacy(self._legacy(row, "invalid_typed_resolution_link"))
        return ledger

    @staticmethod
    def _persist_exact(
        transaction: _ForecastTransaction,
        expected: DossierForecast,
        *,
        touch_dossier: bool = True,
    ) -> DossierForecast:
        inserted = transaction.insert_forecast(expected)
        persisted = transaction.get_forecast(expected.id)
        if persisted != expected:
            raise ForecastPersistenceConflict(
                f"persisted row differs from immutable forecast record: {expected.id}"
            )
        if inserted and touch_dossier:
            transaction.touch_dossier(expected.dossier_id, expected.updated_at)
        return persisted

    @staticmethod
    def _entry_row(entry: ForecastEntry, *, version: int) -> DossierForecast:
        return DossierForecast(
            id=entry.forecast_id,
            dossier_id=entry.dossier_id,
            hypothesis_id=entry.hypothesis_id,
            title=entry.statement[:240],
            forecast_text=entry.statement,
            horizon=entry.horizon.isoformat(),
            status="pending",
            confidence=entry.probability,
            trigger_conditions=entry.confirmation_triggers,
            disconfirming_conditions=entry.falsifiers,
            evidence_ids=entry.evidence_ids,
            version=version,
            created_at=entry.created_at.isoformat(),
            updated_at=entry.created_at.isoformat(),
            raw={
                "foresight_schema": _ENTRY_SCHEMA,
                "record_type": "forecast_entry",
                "root_forecast_id": entry.root_forecast_id,
                "previous_revision_id": entry.previous_revision_id,
                "entry": entry.to_dict(),
            },
        )

    @staticmethod
    def _resolution_row(
        entry: ForecastEntry,
        resolution: ForecastResolution,
    ) -> DossierForecast:
        return DossierForecast(
            id=resolution.resolution_id,
            dossier_id=entry.dossier_id,
            hypothesis_id=entry.hypothesis_id,
            title=f"Resolution: {entry.statement[:220]}",
            forecast_text=f"{resolution.status}: {entry.statement}",
            horizon=entry.horizon.isoformat(),
            status=resolution.status,
            confidence=entry.probability,
            trigger_conditions=entry.confirmation_triggers,
            disconfirming_conditions=entry.falsifiers,
            evidence_ids=resolution.resolution_evidence_ids,
            version=1,
            created_at=resolution.resolved_at.isoformat(),
            updated_at=resolution.resolved_at.isoformat(),
            raw={
                "foresight_schema": _RESOLUTION_SCHEMA,
                "record_type": "forecast_resolution",
                "root_forecast_id": resolution.root_forecast_id,
                "forecast_id": resolution.forecast_id,
                "resolution": resolution.to_dict(),
            },
        )

    def append(self, entry: ForecastEntry) -> ForecastEntry:
        if entry.dossier_id != self.dossier_id:
            raise ValueError("forecast belongs to a different dossier ledger")
        if self.contract_integrity is not None:
            raise ForecastPersistenceConflict(
                "governed forecasts must use the atomic append_bundle path"
            )
        with self.store.locked(self.dossier_id) as transaction:
            ledger = self._snapshot(transaction.list_forecasts(self.dossier_id))
            persisted = ledger.append(entry)
            self._persist_exact(transaction, self._entry_row(persisted, version=1))
            return persisted

    def append_bundle(
        self,
        entry: ForecastEntry,
        action: DossierAction,
        *,
        event_id: str,
        event_type: str,
        actor_type: str,
        actor_id: str | None,
        event_payload: Mapping[str, object],
        event_created_at: str,
        contract_envelope: ContractEnvelope | None = None,
        operation_key: str | None = None,
        candidate_sha256: str = "",
        successor_snapshot_factory: Callable[[], DossierSnapshot] | None = None,
        operation_result_factory: (
            Callable[[DossierSnapshot], Mapping[str, object]] | None
        ) = None,
    ) -> tuple[ForecastEntry, DossierAction, DossierEvent]:
        """Persist forecast, required action, and completion event atomically."""

        if entry.dossier_id != self.dossier_id:
            raise ValueError("forecast belongs to a different dossier ledger")
        if action.dossier_id != self.dossier_id:
            raise ValueError("action belongs to a different dossier ledger")
        if (
            action.target_ref_type != "forecast"
            or action.target_ref_id != entry.forecast_id
        ):
            raise ValueError("bounded action must target the canonical forecast")
        try:
            with self.store.locked(self.dossier_id) as transaction:
                ledger = self._snapshot(
                    transaction.list_forecasts(self.dossier_id)
                )
                persisted_entry = ledger.append(entry)
                forecast_was_present = (
                    transaction.get_forecast(entry.forecast_id) is not None
                )
                self._persist_exact(
                    transaction,
                    self._entry_row(persisted_entry, version=1),
                    touch_dossier=False,
                )
                inserted_forecast = not forecast_was_present
                inserted_action = transaction.insert_action(action)
                persisted_action = transaction.get_action(action.id)
                if persisted_action != action:
                    raise ForecastPersistenceConflict(
                        "persisted row differs from immutable bounded action: "
                        f"{action.id}"
                    )
                if inserted_forecast or inserted_action:
                    transaction.touch_dossier(
                        action.dossier_id,
                        action.updated_at,
                    )
                persisted_event = transaction.insert_event(
                    event_id=event_id,
                    dossier_id=self.dossier_id,
                    event_type=event_type,
                    actor_type=actor_type,
                    actor_id=actor_id,
                    payload=event_payload,
                    created_at=event_created_at,
                )
                if (
                    persisted_event.dossier_id != self.dossier_id
                    or persisted_event.event_type != event_type
                    or persisted_event.actor_type != actor_type
                    or persisted_event.actor_id != actor_id
                    or persisted_event.payload != dict(event_payload)
                    or persisted_event.created_at != event_created_at
                ):
                    raise ForecastPersistenceConflict(
                        "persisted completion event conflicts with immutable event: "
                        f"{event_id}"
                    )
                if self.contract_integrity is not None:
                    if contract_envelope is None:
                        raise ForecastPersistenceConflict(
                            "governed forecast envelope is required"
                        )
                    if not self.contract_integrity.validate_envelope(
                        contract_envelope,
                        record_type="forecast",
                        record_id=entry.forecast_id,
                        dossier_id=self.dossier_id,
                        payload=entry.to_dict(),
                        invocation_receipt_id=entry.model_receipt_id,
                    ):
                        raise ForecastPersistenceConflict(
                            "governed forecast envelope is invalid"
                        )
                    transaction.insert_contract_envelope(contract_envelope)
                if operation_key is not None:
                    if (
                        not candidate_sha256
                        or successor_snapshot_factory is None
                        or operation_result_factory is None
                    ):
                        raise ValueError(
                            "governed operation completion requires candidate, "
                            "successor snapshot, and result factories"
                        )
                    successor = successor_snapshot_factory()
                    transaction.complete_operation(
                        operation_key=operation_key,
                        candidate_sha256=candidate_sha256,
                        forecast_id=entry.forecast_id,
                        action_id=action.id,
                        completion_event_id=event_id,
                        successor_snapshot_id=successor.id,
                        result=operation_result_factory(successor),
                        integrity_key=(
                            self.contract_integrity.journal.integrity_key
                        ),
                        updated_at=event_created_at,
                    )
                return persisted_entry, persisted_action, persisted_event
        except (sqlite3.DatabaseError, PsycopgError) as exc:
            raise ForecastPersistenceFailure(
                "atomic forecast/action persistence failed"
            ) from exc

    def supersede(
        self,
        previous_forecast_id: str,
        replacement: ForecastEntry,
        *,
        authoring_expectation: InvocationExpectation | None = None,
        supersession_expectation: InvocationExpectation | None = None,
    ) -> ForecastEntry:
        if replacement.dossier_id != self.dossier_id:
            raise ValueError("forecast belongs to a different dossier ledger")
        forecast_envelope: ContractEnvelope | None = None
        supersession_envelope: ContractEnvelope | None = None
        if self.contract_integrity is not None:
            if (
                authoring_expectation is None
                or supersession_expectation is None
                or replacement.supersession_receipt is None
                or replacement.contract_receipt is None
            ):
                raise ForecastPersistenceConflict(
                    "governed supersession requires signed authoring and "
                    "supersession expectations"
                )
            if (
                authoring_expectation.candidate_sha256
                != replacement.contract_receipt.contract_sha256
                or supersession_expectation.candidate_sha256
                != replacement.supersession_receipt.payload_sha256
            ):
                raise ForecastPersistenceConflict(
                    "governed supersession expectation does not bind replacement"
                )
            forecast_envelope = self.contract_integrity.seal(
                record_type="forecast",
                record_id=replacement.forecast_id,
                dossier_id=replacement.dossier_id,
                payload=replacement.to_dict(),
                invocation_receipt_id=replacement.model_receipt_id,
                expectation=authoring_expectation,
                created_at=replacement.created_at.isoformat(),
            )
            supersession_payload = canonical_supersession_payload(
                previous_forecast_id=previous_forecast_id,
                replacement_forecast_id=replacement.forecast_id,
                root_forecast_id=replacement.root_forecast_id,
                replacement_contract_sha256=(
                    replacement.contract_receipt.contract_sha256
                ),
            )
            supersession_envelope = self.contract_integrity.seal(
                record_type="supersession",
                record_id=replacement.forecast_id,
                dossier_id=replacement.dossier_id,
                payload=supersession_payload,
                invocation_receipt_id=(
                    replacement.supersession_receipt.verification_receipt_id
                ),
                expectation=supersession_expectation,
                created_at=replacement.created_at.isoformat(),
            )
        with self.store.locked(self.dossier_id) as transaction:
            ledger = self._snapshot(transaction.list_forecasts(self.dossier_id))
            persisted = ledger.supersede(previous_forecast_id, replacement)
            history = ledger.history(replacement.root_forecast_id).entries
            version = next(
                index
                for index, record in enumerate(history, start=1)
                if record.forecast_id == persisted.forecast_id
            )
            self._persist_exact(
                transaction,
                self._entry_row(persisted, version=version),
            )
            if forecast_envelope is not None:
                transaction.insert_contract_envelope(forecast_envelope)
            if supersession_envelope is not None:
                transaction.insert_contract_envelope(supersession_envelope)
            return persisted

    def resolve(
        self,
        forecast_id: str,
        *,
        invocation_expectation: InvocationExpectation | None = None,
        outbox_factory: (
            Callable[[ForecastResolution], ResolutionOutboxMessage] | None
        ) = None,
        **kwargs: Any,
    ) -> ForecastResolution:
        with self.store.locked(self.dossier_id) as transaction:
            ledger = self._snapshot(transaction.list_forecasts(self.dossier_id))
            resolution = ledger.resolve(forecast_id, **kwargs)
            entry = ledger.get_forecast(forecast_id)
            if not isinstance(entry, ForecastEntry):
                raise ValueError("legacy forecast cannot be persisted as a typed resolution")
            envelope: ContractEnvelope | None = None
            outbox: ResolutionOutboxMessage | None = None
            if self.contract_integrity is not None:
                if invocation_expectation is None or outbox_factory is None:
                    raise ForecastPersistenceConflict(
                        "governed resolution requires an invocation expectation "
                        "and transactional outbox"
                    )
                envelope = self.contract_integrity.seal(
                    record_type="resolution",
                    record_id=resolution.resolution_id,
                    dossier_id=self.dossier_id,
                    payload=resolution.to_dict(),
                    invocation_receipt_id=(
                        resolution.operation_receipt.verification_receipt_id
                    ),
                    expectation=invocation_expectation,
                    created_at=resolution.resolved_at.isoformat(),
                )
                outbox = outbox_factory(resolution)
                if (
                    outbox.dossier_id != self.dossier_id
                    or outbox.forecast_id != forecast_id
                    or outbox.resolution_id != resolution.resolution_id
                ):
                    raise ForecastPersistenceConflict(
                        "resolution outbox identity does not match resolution"
                    )
            self._persist_exact(transaction, self._resolution_row(entry, resolution))
            if envelope is not None:
                transaction.insert_contract_envelope(envelope)
            if outbox is not None:
                transaction.insert_resolution_outbox(outbox)
            transaction.replace_calibration(
                self.dossier_id,
                ledger.calibration(),
                updated_at=resolution.resolved_at.isoformat(),
            )
            return resolution

    def _read_ledger(self) -> InMemoryForecastLedger:
        with self.store.locked(self.dossier_id) as transaction:
            return self._snapshot(transaction.list_forecasts(self.dossier_id))

    def get_forecast(self, forecast_id: str) -> ForecastRecord:
        return self._read_ledger().get_forecast(forecast_id)

    def validated_forecasts(self) -> tuple[ForecastEntry, ...]:
        return self._read_ledger().validated_forecasts()

    def list_records(self) -> tuple[ForecastRecord, ...]:
        return self._read_ledger().list_records()

    def history(self, root_forecast_id: str) -> ForecastHistory:
        return self._read_ledger().history(root_forecast_id)

    def latest(self, root_forecast_id: str) -> ForecastRecord:
        return self._read_ledger().latest(root_forecast_id)

    def status_of(self, forecast_id: str) -> str:
        return self._read_ledger().status_of(forecast_id)

    def calibration(self) -> tuple[CalibrationAggregate, ...]:
        return self._read_ledger().calibration()


__all__ = [
    "CalibrationAggregate",
    "canonical_forecast_contract_payload",
    "canonical_payload_sha256",
    "canonical_resolution_payload",
    "canonical_supersession_payload",
    "DBAPIForecastStore",
    "DossierForecastLedgerAdapter",
    "DossierForecastStore",
    "ForecastContractReceipt",
    "ForecastEntry",
    "ForecastHistory",
    "ForecastLedgerProtocol",
    "ForecastOperationReceipt",
    "ForecastPersistenceConflict",
    "ForecastRecord",
    "ForecastResolution",
    "ForecastTransactionUnavailable",
    "InMemoryForecastLedger",
    "LegacyForecast",
]
