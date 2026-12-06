from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from filelock import FileLock


_VALID_RECEIPT_STATUSES = {"completed", "blocked", "failed"}
_VALID_CRITIC_STATUSES = {"pass", "fail", "not_required"}


def _required(value: str, name: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{name} is required")
    return normalized


def _ids(values: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(str(value).strip() for value in values if str(value).strip()))


def _sha256(value: str, name: str) -> str:
    normalized = _required(value, name)
    if len(normalized) != 64 or any(char not in "0123456789abcdef" for char in normalized):
        raise ValueError(f"{name} must be a lowercase SHA-256 digest")
    return normalized


def _canonical_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _hmac_digest(key: bytes, value: object) -> str:
    return hmac.new(
        key,
        _canonical_json(value).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


@dataclass(frozen=True)
class GovernedInvocationReceipt:
    receipt_id: str
    stage: str
    dossier_id: str
    snapshot_id: str
    snapshot_sha256: str
    context_id: str
    context_receipt_sha256: str
    evidence_ids: tuple[str, ...]
    provider: str
    model: str
    model_call_id: str
    permit_id: str
    status: str
    fallback_used: bool
    critic_status: str
    candidate_sha256: str
    created_at: str

    def __post_init__(self) -> None:
        for name in (
            "receipt_id",
            "stage",
            "dossier_id",
            "snapshot_id",
            "context_id",
            "provider",
            "model",
            "model_call_id",
            "permit_id",
            "created_at",
        ):
            object.__setattr__(self, name, _required(getattr(self, name), name))
        object.__setattr__(
            self,
            "snapshot_sha256",
            _sha256(self.snapshot_sha256, "snapshot_sha256"),
        )
        object.__setattr__(
            self,
            "context_receipt_sha256",
            _sha256(self.context_receipt_sha256, "context_receipt_sha256"),
        )
        evidence_ids = _ids(self.evidence_ids)
        if not evidence_ids:
            raise ValueError("governed invocation requires evidence_ids")
        object.__setattr__(self, "evidence_ids", evidence_ids)
        status = _required(self.status, "status")
        if status not in _VALID_RECEIPT_STATUSES:
            raise ValueError("governed invocation status is invalid")
        critic_status = _required(self.critic_status, "critic_status")
        if critic_status not in _VALID_CRITIC_STATUSES:
            raise ValueError("governed invocation critic_status is invalid")
        if self.candidate_sha256:
            object.__setattr__(
                self,
                "candidate_sha256",
                _sha256(self.candidate_sha256, "candidate_sha256"),
            )

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["evidence_ids"] = list(self.evidence_ids)
        return payload

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> GovernedInvocationReceipt:
        return cls(
            receipt_id=str(value.get("receipt_id") or ""),
            stage=str(value.get("stage") or ""),
            dossier_id=str(value.get("dossier_id") or ""),
            snapshot_id=str(value.get("snapshot_id") or ""),
            snapshot_sha256=str(value.get("snapshot_sha256") or ""),
            context_id=str(value.get("context_id") or ""),
            context_receipt_sha256=str(value.get("context_receipt_sha256") or ""),
            evidence_ids=tuple(str(item) for item in value.get("evidence_ids") or ()),
            provider=str(value.get("provider") or ""),
            model=str(value.get("model") or ""),
            model_call_id=str(value.get("model_call_id") or ""),
            permit_id=str(value.get("permit_id") or ""),
            status=str(value.get("status") or ""),
            fallback_used=bool(value.get("fallback_used")),
            critic_status=str(value.get("critic_status") or ""),
            candidate_sha256=str(value.get("candidate_sha256") or ""),
            created_at=str(value.get("created_at") or ""),
        )


@dataclass(frozen=True)
class InvocationExpectation:
    stage: str
    dossier_id: str
    snapshot_id: str
    snapshot_sha256: str
    context_receipt_sha256: str
    required_evidence_ids: tuple[str, ...]
    allowed_evidence_ids: tuple[str, ...]
    candidate_sha256: str = ""
    require_critic_pass: bool = True

    def __post_init__(self) -> None:
        for name in ("stage", "dossier_id", "snapshot_id"):
            object.__setattr__(self, name, _required(getattr(self, name), name))
        object.__setattr__(
            self,
            "snapshot_sha256",
            _sha256(self.snapshot_sha256, "snapshot_sha256"),
        )
        object.__setattr__(
            self,
            "context_receipt_sha256",
            _sha256(self.context_receipt_sha256, "context_receipt_sha256"),
        )
        required = _ids(self.required_evidence_ids)
        allowed = _ids(self.allowed_evidence_ids)
        if not required or not allowed or not set(required).issubset(allowed):
            raise ValueError("invocation expectation requires bound snapshot evidence")
        object.__setattr__(self, "required_evidence_ids", required)
        object.__setattr__(self, "allowed_evidence_ids", allowed)
        if self.candidate_sha256:
            object.__setattr__(
                self,
                "candidate_sha256",
                _sha256(self.candidate_sha256, "candidate_sha256"),
            )


@dataclass(frozen=True)
class InvocationValidationResult:
    status: str
    blockers: tuple[str, ...]
    receipt: GovernedInvocationReceipt | None = None


class GovernedInvocationJournal:
    """Append-only HMAC journal for snapshot-bound model invocation receipts."""

    def __init__(self, path: str | Path, integrity_key: bytes) -> None:
        if not isinstance(integrity_key, bytes) or len(integrity_key) < 32:
            raise ValueError("governed invocation journal requires a 32-byte integrity key")
        self.path = Path(path)
        self.integrity_key = integrity_key
        self._lock = FileLock(str(self.path) + ".lock")

    def append(self, receipt: GovernedInvocationReceipt) -> None:
        with self._lock:
            receipts, previous = self._read_verified()
            if any(item.receipt_id == receipt.receipt_id for item in receipts):
                raise ValueError("governed invocation receipt_id already exists")
            row: dict[str, Any] = {
                "schema_version": 1,
                "sequence": len(receipts),
                "kind": "governed_model_invocation",
                "receipt": receipt.to_dict(),
                "previous_event_hmac_sha256": previous,
            }
            row["event_hmac_sha256"] = _hmac_digest(self.integrity_key, row)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(_canonical_json(row) + "\n")

    def resolve(
        self,
        receipt_id: str,
        expectation: InvocationExpectation,
    ) -> InvocationValidationResult:
        try:
            receipts, _ = self._read_verified()
        except (OSError, ValueError, json.JSONDecodeError):
            return InvocationValidationResult(
                "blocked_unverified_invocation",
                ("invocation_journal_integrity_failed",),
            )
        receipt = next(
            (item for item in receipts if item.receipt_id == str(receipt_id or "").strip()),
            None,
        )
        if receipt is None:
            return InvocationValidationResult(
                "blocked_unverified_invocation",
                ("invocation_receipt_missing",),
            )
        if (
            receipt.snapshot_id != expectation.snapshot_id
            or receipt.snapshot_sha256 != expectation.snapshot_sha256
        ):
            return InvocationValidationResult(
                "deferred_stale_snapshot",
                ("invocation_snapshot_mismatch",),
                receipt,
            )
        if (
            receipt.stage != expectation.stage
            or receipt.dossier_id != expectation.dossier_id
            or receipt.context_receipt_sha256 != expectation.context_receipt_sha256
        ):
            return InvocationValidationResult(
                "blocked_unbound_context",
                ("invocation_context_mismatch",),
                receipt,
            )
        if (
            receipt.evidence_ids != expectation.required_evidence_ids
            or not set(receipt.evidence_ids).issubset(expectation.allowed_evidence_ids)
        ):
            return InvocationValidationResult(
                "blocked_missing_evidence",
                ("invocation_evidence_mismatch",),
                receipt,
            )
        if expectation.candidate_sha256 and (
            receipt.candidate_sha256 != expectation.candidate_sha256
        ):
            return InvocationValidationResult(
                "failed_quality_gate",
                ("invocation_candidate_mismatch",),
                receipt,
            )
        if (
            receipt.status != "completed"
            or receipt.fallback_used
            or receipt.provider in {"gateway", "unavailable", "fallback"}
            or receipt.model in {"unavailable", "fallback"}
        ):
            return InvocationValidationResult(
                "blocked_model_unavailable",
                ("invocation_model_result_unavailable",),
                receipt,
            )
        if expectation.require_critic_pass and receipt.critic_status != "pass":
            return InvocationValidationResult(
                "failed_quality_gate",
                ("invocation_critic_failed",),
                receipt,
            )
        return InvocationValidationResult("completed_validated", (), receipt)

    def _read_verified(
        self,
    ) -> tuple[tuple[GovernedInvocationReceipt, ...], str]:
        if not self.path.exists():
            return (), ""
        rows = [
            json.loads(line)
            for line in self.path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        receipts: list[GovernedInvocationReceipt] = []
        previous = ""
        seen_ids: set[str] = set()
        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                raise ValueError("governed invocation journal row must be an object")
            supplied = str(row.get("event_hmac_sha256") or "")
            unsigned = dict(row)
            unsigned.pop("event_hmac_sha256", None)
            expected = _hmac_digest(self.integrity_key, unsigned)
            if (
                int(row.get("sequence", -1)) != index
                or str(row.get("kind") or "") != "governed_model_invocation"
                or str(row.get("previous_event_hmac_sha256") or "") != previous
                or not hmac.compare_digest(supplied, expected)
            ):
                raise ValueError("governed invocation journal HMAC mismatch")
            raw_receipt = row.get("receipt")
            if not isinstance(raw_receipt, dict):
                raise ValueError("governed invocation journal receipt is invalid")
            receipt = GovernedInvocationReceipt.from_dict(raw_receipt)
            if receipt.receipt_id in seen_ids:
                raise ValueError("duplicate governed invocation receipt_id")
            seen_ids.add(receipt.receipt_id)
            receipts.append(receipt)
            previous = supplied
        return tuple(receipts), previous
