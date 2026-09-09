from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping

from filelock import FileLock

from getinfo.harness.invocation_expectation import InvocationExpectation


_VALID_RECEIPT_STATUSES = {"completed", "blocked", "failed"}
_VALID_CRITIC_STATUSES = {"pass", "fail", "not_required"}


def _required(value: str, name: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{name} is required")
    return normalized


def _ids(values: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(str(value).strip() for value in values if str(value).strip())
    )


def _sha256(value: str, name: str) -> str:
    normalized = _required(value, name)
    if len(normalized) != 64 or any(
        char not in "0123456789abcdef" for char in normalized
    ):
        raise ValueError(f"{name} must be a lowercase SHA-256 digest")
    return normalized


def _canonical_json(value: object) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _hmac_digest(key: bytes, value: object) -> str:
    return hmac.new(
        key,
        _canonical_json(value).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _aware(value: str, name: str) -> dt.datetime:
    normalized = _required(value, name).replace("Z", "+00:00")
    try:
        parsed = dt.datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(f"{name} must be an ISO-8601 datetime") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{name} must be timezone-aware")
    return parsed.astimezone(dt.UTC)


@dataclass(frozen=True)
class InvocationPermit:
    permit_id: str
    stage: str
    dossier_id: str
    snapshot_id: str
    snapshot_sha256: str
    context_id: str
    context_receipt_sha256: str
    evidence_ids: tuple[str, ...]
    provider: str
    model: str
    capability_contract_sha256: str
    config_revision: str
    candidate_sha256: str
    context_created_at: str
    issued_at: str
    expires_at: str
    gateway_id: str
    signature: str

    def __post_init__(self) -> None:
        for name in (
            "permit_id",
            "stage",
            "dossier_id",
            "snapshot_id",
            "context_id",
            "provider",
            "model",
            "config_revision",
            "gateway_id",
        ):
            object.__setattr__(self, name, _required(getattr(self, name), name))
        for name in (
            "snapshot_sha256",
            "context_receipt_sha256",
            "capability_contract_sha256",
        ):
            object.__setattr__(self, name, _sha256(getattr(self, name), name))
        if self.candidate_sha256:
            object.__setattr__(
                self,
                "candidate_sha256",
                _sha256(self.candidate_sha256, "candidate_sha256"),
            )
        evidence_ids = _ids(self.evidence_ids)
        if not evidence_ids:
            raise ValueError("invocation permit requires evidence_ids")
        object.__setattr__(self, "evidence_ids", evidence_ids)
        context_created = _aware(self.context_created_at, "context_created_at")
        issued = _aware(self.issued_at, "issued_at")
        expires = _aware(self.expires_at, "expires_at")
        if issued < context_created or expires <= issued:
            raise ValueError("invocation permit time window is invalid")

    def unsigned_dict(self) -> dict[str, Any]:
        payload = self.to_dict()
        payload.pop("signature", None)
        return payload

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["evidence_ids"] = list(self.evidence_ids)
        return payload

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> InvocationPermit:
        return cls(
            permit_id=str(value.get("permit_id") or ""),
            stage=str(value.get("stage") or ""),
            dossier_id=str(value.get("dossier_id") or ""),
            snapshot_id=str(value.get("snapshot_id") or ""),
            snapshot_sha256=str(value.get("snapshot_sha256") or ""),
            context_id=str(value.get("context_id") or ""),
            context_receipt_sha256=str(
                value.get("context_receipt_sha256") or ""
            ),
            evidence_ids=tuple(
                str(item) for item in value.get("evidence_ids") or ()  # type: ignore[union-attr]
            ),
            provider=str(value.get("provider") or ""),
            model=str(value.get("model") or ""),
            capability_contract_sha256=str(
                value.get("capability_contract_sha256") or ""
            ),
            config_revision=str(value.get("config_revision") or ""),
            candidate_sha256=str(value.get("candidate_sha256") or ""),
            context_created_at=str(value.get("context_created_at") or ""),
            issued_at=str(value.get("issued_at") or ""),
            expires_at=str(value.get("expires_at") or ""),
            gateway_id=str(value.get("gateway_id") or ""),
            signature=str(value.get("signature") or ""),
        )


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
    capability_contract_sha256: str = ""
    config_revision: str = ""
    gateway_id: str = ""
    permit_signature: str = ""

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
        for name in ("snapshot_sha256", "context_receipt_sha256"):
            object.__setattr__(self, name, _sha256(getattr(self, name), name))
        evidence_ids = _ids(self.evidence_ids)
        if not evidence_ids:
            raise ValueError("governed invocation requires evidence_ids")
        object.__setattr__(self, "evidence_ids", evidence_ids)
        if self.status not in _VALID_RECEIPT_STATUSES:
            raise ValueError("governed invocation status is invalid")
        if self.critic_status not in _VALID_CRITIC_STATUSES:
            raise ValueError("governed invocation critic_status is invalid")
        if self.candidate_sha256:
            object.__setattr__(
                self,
                "candidate_sha256",
                _sha256(self.candidate_sha256, "candidate_sha256"),
            )
        if self.capability_contract_sha256:
            object.__setattr__(
                self,
                "capability_contract_sha256",
                _sha256(
                    self.capability_contract_sha256,
                    "capability_contract_sha256",
                ),
            )
        _aware(self.created_at, "created_at")

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["evidence_ids"] = list(self.evidence_ids)
        return payload

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> GovernedInvocationReceipt:
        return cls(
            receipt_id=str(value.get("receipt_id") or ""),
            stage=str(value.get("stage") or ""),
            dossier_id=str(value.get("dossier_id") or ""),
            snapshot_id=str(value.get("snapshot_id") or ""),
            snapshot_sha256=str(value.get("snapshot_sha256") or ""),
            context_id=str(value.get("context_id") or ""),
            context_receipt_sha256=str(
                value.get("context_receipt_sha256") or ""
            ),
            evidence_ids=tuple(
                str(item) for item in value.get("evidence_ids") or ()  # type: ignore[union-attr]
            ),
            provider=str(value.get("provider") or ""),
            model=str(value.get("model") or ""),
            model_call_id=str(value.get("model_call_id") or ""),
            permit_id=str(value.get("permit_id") or ""),
            status=str(value.get("status") or ""),
            fallback_used=bool(value.get("fallback_used")),
            critic_status=str(value.get("critic_status") or ""),
            candidate_sha256=str(value.get("candidate_sha256") or ""),
            created_at=str(value.get("created_at") or ""),
            capability_contract_sha256=str(
                value.get("capability_contract_sha256") or ""
            ),
            config_revision=str(value.get("config_revision") or ""),
            gateway_id=str(value.get("gateway_id") or ""),
            permit_signature=str(value.get("permit_signature") or ""),
        )


@dataclass(frozen=True)
class InvocationValidationResult:
    status: str
    blockers: tuple[str, ...]
    receipt: GovernedInvocationReceipt | None = None


@dataclass(frozen=True)
class _JournalState:
    permits: dict[str, InvocationPermit]
    receipts: dict[str, GovernedInvocationReceipt]
    offsets: dict[str, dict[str, object]]
    previous_hmac: str
    row_count: int
    file_size: int
    file_mtime_ns: int


class GovernedInvocationJournal:
    """Gateway-issued permit and receipt journal with signed tail anchoring."""

    def __init__(self, path: str | Path, integrity_key: bytes) -> None:
        if not isinstance(integrity_key, bytes) or len(integrity_key) < 32:
            raise ValueError(
                "governed invocation journal requires a 32-byte integrity key"
            )
        self.path = Path(path)
        self.integrity_key = integrity_key
        self._lock = FileLock(str(self.path) + ".lock")
        self._anchor_path = Path(str(self.path) + ".anchor.json")
        self._index_path = Path(str(self.path) + ".index.json")
        self._output_dir = Path(str(self.path) + ".outputs")
        self._cache: _JournalState | None = None

    def issue_permit(self, **values: object) -> InvocationPermit:
        unsigned = {**values, "signature": ""}
        unsigned_permit = InvocationPermit(**unsigned)  # type: ignore[arg-type]
        signature = _hmac_digest(
            self.integrity_key,
            {
                "kind": "gateway_invocation_permit",
                "permit": unsigned_permit.unsigned_dict(),
            },
        )
        permit = InvocationPermit(
            **(unsigned_permit.unsigned_dict() | {"signature": signature})
        )
        with self._lock:
            state = self._state_locked()
            existing = state.permits.get(permit.permit_id)
            if existing is not None:
                if existing != permit:
                    raise ValueError("invocation permit_id already exists with conflict")
                return existing
            self._append_event_locked(
                kind="gateway_invocation_permit",
                payload_key="permit",
                payload=permit.to_dict(),
                state=state,
            )
        return permit

    def get_permit(self, permit_id: str) -> InvocationPermit | None:
        with self._lock:
            state = self._state_locked()
        permit = state.permits.get(str(permit_id or "").strip())
        if permit is None or not self._permit_signature_valid(permit):
            return None
        return permit

    @staticmethod
    def _receipt_for_permit(
        permit: InvocationPermit,
        **values: object,
    ) -> GovernedInvocationReceipt:
        return GovernedInvocationReceipt(
            stage=permit.stage,
            dossier_id=permit.dossier_id,
            snapshot_id=permit.snapshot_id,
            snapshot_sha256=permit.snapshot_sha256,
            context_id=permit.context_id,
            context_receipt_sha256=permit.context_receipt_sha256,
            evidence_ids=permit.evidence_ids,
            provider=permit.provider,
            model=permit.model,
            permit_id=permit.permit_id,
            capability_contract_sha256=permit.capability_contract_sha256,
            config_revision=permit.config_revision,
            gateway_id=permit.gateway_id,
            permit_signature=permit.signature,
            **values,  # type: ignore[arg-type]
        )

    def record_gateway_receipt(
        self,
        permit: InvocationPermit,
        **values: object,
    ) -> GovernedInvocationReceipt:
        receipt = self._receipt_for_permit(permit, **values)
        self.append(receipt)
        return receipt

    def stage_gateway_output(
        self,
        permit: InvocationPermit,
        *,
        output: Mapping[str, object],
        **receipt_values: object,
    ) -> GovernedInvocationReceipt:
        receipt = self._receipt_for_permit(permit, **receipt_values)
        output_payload = dict(output)
        body: dict[str, object] = {
            "schema_version": 1,
            "receipt_id": receipt.receipt_id,
            "receipt": receipt.to_dict(),
            "output": output_payload,
            "output_sha256": hashlib.sha256(
                _canonical_json(output_payload).encode("utf-8")
            ).hexdigest(),
        }
        body["envelope_hmac_sha256"] = _hmac_digest(
            self.integrity_key,
            body,
        )
        self._output_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(self._output_dir, 0o700)
        self._atomic_write(self._output_path(receipt.receipt_id), body)
        return receipt

    def recover_gateway_output(
        self,
        receipt_id: str,
        permit: InvocationPermit,
    ) -> tuple[GovernedInvocationReceipt, dict[str, object]] | None:
        loaded = self._load_output_envelope(receipt_id)
        if loaded is None:
            return None
        receipt, output = loaded
        if receipt.permit_id != permit.permit_id or not self._receipt_matches_permit(
            receipt,
            permit,
        ):
            raise ValueError("governed model output violates invocation permit")
        return receipt, output

    def load_gateway_output(
        self,
        receipt_id: str,
    ) -> dict[str, object] | None:
        authorized = self.authorized_record(receipt_id)
        if authorized is None:
            return None
        receipt, permit = authorized
        loaded = self.recover_gateway_output(receipt_id, permit)
        if loaded is None or loaded[0] != receipt:
            return None
        return loaded[1]

    def _output_path(self, receipt_id: str) -> Path:
        normalized = _required(receipt_id, "receipt_id")
        filename = hashlib.sha256(normalized.encode("utf-8")).hexdigest() + ".json"
        return self._output_dir / filename

    def _load_output_envelope(
        self,
        receipt_id: str,
    ) -> tuple[GovernedInvocationReceipt, dict[str, object]] | None:
        path = self._output_path(receipt_id)
        if not path.exists():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError("governed model output envelope is invalid") from exc
        if not isinstance(raw, dict):
            raise ValueError("governed model output envelope is invalid")
        signature = str(raw.get("envelope_hmac_sha256") or "")
        unsigned = dict(raw)
        unsigned.pop("envelope_hmac_sha256", None)
        output = unsigned.get("output")
        receipt_payload = unsigned.get("receipt")
        if (
            not isinstance(output, dict)
            or not isinstance(receipt_payload, dict)
            or str(unsigned.get("receipt_id") or "") != receipt_id
            or str(unsigned.get("output_sha256") or "")
            != hashlib.sha256(
                _canonical_json(output).encode("utf-8")
            ).hexdigest()
            or not hmac.compare_digest(
                signature,
                _hmac_digest(self.integrity_key, unsigned),
            )
        ):
            raise ValueError("governed model output envelope mismatch")
        receipt = GovernedInvocationReceipt.from_dict(receipt_payload)
        if receipt.receipt_id != receipt_id:
            raise ValueError("governed model output receipt mismatch")
        return receipt, dict(output)

    def append(self, receipt: GovernedInvocationReceipt) -> None:
        with self._lock:
            state = self._state_locked()
            existing = state.receipts.get(receipt.receipt_id)
            if existing is not None:
                if existing == receipt:
                    return
                raise ValueError("governed invocation receipt_id already exists")
            permit = state.permits.get(receipt.permit_id)
            if permit is None or not self._permit_signature_valid(permit):
                raise ValueError("governed invocation receipt has no valid permit")
            if not self._receipt_matches_permit(receipt, permit):
                raise ValueError("governed invocation receipt violates permit")
            self._append_event_locked(
                kind="governed_model_invocation",
                payload_key="receipt",
                payload=receipt.to_dict(),
                state=state,
            )

    def resolve(
        self,
        receipt_id: str,
        expectation: InvocationExpectation,
    ) -> InvocationValidationResult:
        try:
            with self._lock:
                state = self._state_locked()
        except (OSError, ValueError, json.JSONDecodeError):
            return InvocationValidationResult(
                "blocked_unverified_invocation",
                ("invocation_journal_integrity_failed",),
            )
        receipt = state.receipts.get(str(receipt_id or "").strip())
        if receipt is None:
            return InvocationValidationResult(
                "blocked_unverified_invocation",
                ("invocation_receipt_missing",),
            )
        permit = state.permits.get(receipt.permit_id)
        if (
            permit is None
            or not self._permit_signature_valid(permit)
            or not self._receipt_matches_permit(receipt, permit)
        ):
            return InvocationValidationResult(
                "blocked_unverified_invocation",
                ("invocation_permit_invalid",),
                receipt,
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
            or receipt.context_receipt_sha256
            != expectation.context_receipt_sha256
        ):
            return InvocationValidationResult(
                "blocked_unbound_context",
                ("invocation_context_mismatch",),
                receipt,
            )
        if (
            receipt.evidence_ids != expectation.required_evidence_ids
            or not set(receipt.evidence_ids).issubset(
                expectation.allowed_evidence_ids
            )
        ):
            return InvocationValidationResult(
                "blocked_missing_evidence",
                ("invocation_evidence_mismatch",),
                receipt,
            )
        if (
            expectation.candidate_sha256
            and receipt.candidate_sha256 != expectation.candidate_sha256
        ):
            return InvocationValidationResult(
                "failed_quality_gate",
                ("invocation_candidate_mismatch",),
                receipt,
            )
        if (
            receipt.provider != expectation.provider
            or receipt.model != expectation.model
            or receipt.capability_contract_sha256
            != expectation.capability_contract_sha256
            or receipt.config_revision != expectation.config_revision
            or receipt.permit_id != expectation.permit_id
            or receipt.gateway_id != expectation.gateway_id
            or permit.issued_at != expectation.permit_issued_at
            or permit.expires_at != expectation.permit_expires_at
            or permit.context_created_at != expectation.context_created_at
        ):
            return InvocationValidationResult(
                "blocked_unverified_invocation",
                ("invocation_authorization_mismatch",),
                receipt,
            )
        if _aware(expectation.validated_at, "validated_at") > _aware(
            permit.expires_at,
            "permit.expires_at",
        ):
            return InvocationValidationResult(
                "blocked_unverified_invocation",
                ("invocation_permit_expired",),
                receipt,
            )
        if (
            receipt.status != "completed"
            or receipt.fallback_used
            or expectation.require_critic_pass
            and receipt.critic_status != "pass"
        ):
            blocker = (
                "invocation_critic_failed"
                if expectation.require_critic_pass
                and receipt.critic_status != "pass"
                else "invocation_model_result_unavailable"
            )
            status = (
                "failed_quality_gate"
                if blocker == "invocation_critic_failed"
                else "blocked_model_unavailable"
            )
            return InvocationValidationResult(status, (blocker,), receipt)
        return InvocationValidationResult("completed_validated", (), receipt)

    def verify_full_chain(self) -> None:
        with self._lock:
            self._cache = self._read_verified_full()

    def authorized_record(
        self,
        receipt_id: str,
    ) -> tuple[GovernedInvocationReceipt, InvocationPermit] | None:
        with self._lock:
            state = self._state_locked()
        receipt = state.receipts.get(str(receipt_id or "").strip())
        permit = state.permits.get(receipt.permit_id) if receipt is not None else None
        if (
            receipt is None
            or permit is None
            or not self._permit_signature_valid(permit)
            or not self._receipt_matches_permit(receipt, permit)
        ):
            return None
        return receipt, permit

    def _permit_signature_valid(self, permit: InvocationPermit) -> bool:
        expected = _hmac_digest(
            self.integrity_key,
            {
                "kind": "gateway_invocation_permit",
                "permit": permit.unsigned_dict(),
            },
        )
        return hmac.compare_digest(permit.signature, expected)

    @staticmethod
    def _receipt_matches_permit(
        receipt: GovernedInvocationReceipt,
        permit: InvocationPermit,
    ) -> bool:
        created = _aware(receipt.created_at, "receipt.created_at")
        issued = _aware(permit.issued_at, "permit.issued_at")
        expires = _aware(permit.expires_at, "permit.expires_at")
        return (
            receipt.stage == permit.stage
            and receipt.dossier_id == permit.dossier_id
            and receipt.snapshot_id == permit.snapshot_id
            and receipt.snapshot_sha256 == permit.snapshot_sha256
            and receipt.context_id == permit.context_id
            and receipt.context_receipt_sha256
            == permit.context_receipt_sha256
            and receipt.evidence_ids == permit.evidence_ids
            and receipt.provider == permit.provider
            and receipt.model == permit.model
            and receipt.capability_contract_sha256
            == permit.capability_contract_sha256
            and receipt.config_revision == permit.config_revision
            and receipt.gateway_id == permit.gateway_id
            and receipt.permit_signature == permit.signature
            and receipt.candidate_sha256 == permit.candidate_sha256
            and issued <= created <= expires
        )

    def _state_locked(self) -> _JournalState:
        if self._cache is not None and self.path.exists():
            stat = self.path.stat()
            if (
                stat.st_size == self._cache.file_size
                and stat.st_mtime_ns == self._cache.file_mtime_ns
                and self._anchor_matches(self._cache)
            ):
                return self._cache
        state = self._read_verified_full()
        self._cache = state
        return state

    def _read_verified_full(
        self,
        *,
        verify_anchor: bool = True,
    ) -> _JournalState:
        if not self.path.exists():
            if self._anchor_path.exists() or self._index_path.exists():
                raise ValueError("journal anchor exists without journal")
            return _JournalState({}, {}, {}, "", 0, 0, 0)
        permits: dict[str, InvocationPermit] = {}
        receipts: dict[str, GovernedInvocationReceipt] = {}
        previous = ""
        row_count = 0
        offsets: dict[str, dict[str, object]] = {}
        offset = 0
        with self.path.open("rb") as handle:
            for index, raw_line in enumerate(handle):
                line = raw_line.decode("utf-8").strip()
                if not line:
                    offset += len(raw_line)
                    continue
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError("governed invocation journal row must be object")
                supplied = str(row.get("event_hmac_sha256") or "")
                unsigned = dict(row)
                unsigned.pop("event_hmac_sha256", None)
                if (
                    int(row.get("sequence", -1)) != row_count
                    or str(row.get("previous_event_hmac_sha256") or "") != previous
                    or not hmac.compare_digest(
                        supplied,
                        _hmac_digest(self.integrity_key, unsigned),
                    )
                ):
                    raise ValueError("governed invocation journal HMAC mismatch")
                kind = str(row.get("kind") or "")
                if kind == "gateway_invocation_permit":
                    payload = row.get("permit")
                    if not isinstance(payload, dict):
                        raise ValueError("invocation permit row is invalid")
                    permit = InvocationPermit.from_dict(payload)
                    if (
                        permit.permit_id in permits
                        or not self._permit_signature_valid(permit)
                    ):
                        raise ValueError("duplicate or invalid invocation permit")
                    permits[permit.permit_id] = permit
                    entry_id = f"permit:{permit.permit_id}"
                elif kind == "governed_model_invocation":
                    payload = row.get("receipt")
                    if not isinstance(payload, dict):
                        raise ValueError("invocation receipt row is invalid")
                    receipt = GovernedInvocationReceipt.from_dict(payload)
                    permit = permits.get(receipt.permit_id)
                    if (
                        receipt.receipt_id in receipts
                        or permit is None
                        or not self._receipt_matches_permit(receipt, permit)
                    ):
                        raise ValueError("duplicate or unauthorized invocation receipt")
                    receipts[receipt.receipt_id] = receipt
                    entry_id = f"receipt:{receipt.receipt_id}"
                else:
                    raise ValueError("governed invocation journal kind is invalid")
                offsets[entry_id] = {
                    "offset": offset,
                    "length": len(raw_line),
                    "sequence": row_count,
                    "event_hmac_sha256": supplied,
                }
                row_count += 1
                previous = supplied
                offset += len(raw_line)
        stat = self.path.stat()
        state = _JournalState(
            permits,
            receipts,
            offsets,
            previous,
            row_count,
            stat.st_size,
            stat.st_mtime_ns,
        )
        if verify_anchor:
            self._verify_or_initialize_anchor(state)
        self._verify_index(state, offsets)
        self._write_index(state, offsets)
        return state

    def _append_event_locked(
        self,
        *,
        kind: str,
        payload_key: str,
        payload: Mapping[str, object],
        state: _JournalState,
    ) -> None:
        row: dict[str, Any] = {
            "schema_version": 2,
            "sequence": state.row_count,
            "kind": kind,
            payload_key: dict(payload),
            "previous_event_hmac_sha256": state.previous_hmac,
        }
        row["event_hmac_sha256"] = _hmac_digest(self.integrity_key, row)
        encoded = (_canonical_json(row) + "\n").encode("utf-8")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("ab") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        permits = dict(state.permits)
        receipts = dict(state.receipts)
        if kind == "gateway_invocation_permit":
            permit = InvocationPermit.from_dict(payload)
            permits[permit.permit_id] = permit
            entry_id = f"permit:{permit.permit_id}"
        else:
            receipt = GovernedInvocationReceipt.from_dict(payload)
            receipts[receipt.receipt_id] = receipt
            entry_id = f"receipt:{receipt.receipt_id}"
        offsets = dict(state.offsets)
        offsets[entry_id] = {
            "offset": state.file_size,
            "length": len(encoded),
            "sequence": state.row_count,
            "event_hmac_sha256": row["event_hmac_sha256"],
        }
        stat = self.path.stat()
        refreshed = _JournalState(
            permits,
            receipts,
            offsets,
            str(row["event_hmac_sha256"]),
            state.row_count + 1,
            stat.st_size,
            stat.st_mtime_ns,
        )
        self._write_anchor(refreshed)
        self._write_index(refreshed, refreshed.offsets)
        self._cache = refreshed

    def _anchor_payload(self, state: _JournalState) -> dict[str, object]:
        return {
            "schema_version": 1,
            "journal_path": self.path.name,
            "row_count": state.row_count,
            "head_hmac_sha256": state.previous_hmac,
            "file_size": state.file_size,
        }

    def _anchor_matches(self, state: _JournalState) -> bool:
        try:
            raw = json.loads(self._anchor_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            return False
        if not isinstance(raw, dict):
            return False
        signature = str(raw.get("anchor_hmac_sha256") or "")
        unsigned = dict(raw)
        unsigned.pop("anchor_hmac_sha256", None)
        return (
            unsigned == self._anchor_payload(state)
            and hmac.compare_digest(
                signature,
                _hmac_digest(self.integrity_key, unsigned),
            )
        )

    def _verify_or_initialize_anchor(self, state: _JournalState) -> None:
        if not self._anchor_path.exists():
            if state.row_count:
                raise ValueError(
                    "governed invocation journal anchor is missing"
                )
            return
        if not self._anchor_matches(state):
            raise ValueError("governed invocation journal anchor mismatch")

    def _write_anchor(self, state: _JournalState) -> None:
        payload = self._anchor_payload(state)
        payload["anchor_hmac_sha256"] = _hmac_digest(self.integrity_key, payload)
        self._atomic_write(self._anchor_path, payload)

    def _write_index(
        self,
        state: _JournalState,
        entries: Mapping[str, Mapping[str, object]],
    ) -> None:
        payload = self._index_payload(state, entries)
        payload["index_hmac_sha256"] = _hmac_digest(self.integrity_key, payload)
        self._atomic_write(self._index_path, payload)

    @staticmethod
    def _index_payload(
        state: _JournalState,
        entries: Mapping[str, Mapping[str, object]],
    ) -> dict[str, object]:
        return {
            "schema_version": 1,
            "row_count": state.row_count,
            "head_hmac_sha256": state.previous_hmac,
            "file_size": state.file_size,
            "entries": {key: dict(value) for key, value in sorted(entries.items())},
        }

    def _verify_index(
        self,
        state: _JournalState,
        entries: Mapping[str, Mapping[str, object]],
    ) -> None:
        if not self._index_path.exists():
            return
        try:
            raw = json.loads(self._index_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError("governed invocation index is invalid") from exc
        if not isinstance(raw, dict):
            raise ValueError("governed invocation index is invalid")
        signature = str(raw.get("index_hmac_sha256") or "")
        unsigned = dict(raw)
        unsigned.pop("index_hmac_sha256", None)
        if (
            unsigned != self._index_payload(state, entries)
            or not hmac.compare_digest(
                signature,
                _hmac_digest(self.integrity_key, unsigned),
            )
        ):
            raise ValueError("governed invocation index mismatch")

    @staticmethod
    def _atomic_write(path: Path, payload: Mapping[str, object]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
        try:
            with temporary.open("w", encoding="utf-8") as handle:
                handle.write(_canonical_json(payload) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
            os.chmod(path, 0o600)
            directory_fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            temporary.unlink(missing_ok=True)


__all__ = ["GovernedInvocationJournal", "GovernedInvocationReceipt",
           "InvocationExpectation", "InvocationPermit",
           "InvocationValidationResult"]
