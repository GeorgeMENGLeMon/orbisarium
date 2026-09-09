from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from typing import Any, Mapping, Protocol

from getinfo.harness.invocation_journal import (
    GovernedInvocationJournal,
    InvocationExpectation,
)


def _canonical_json(value: object) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _sha256(value: object) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _expectation_payload(value: InvocationExpectation) -> dict[str, object]:
    return {
        "stage": value.stage,
        "dossier_id": value.dossier_id,
        "snapshot_id": value.snapshot_id,
        "snapshot_sha256": value.snapshot_sha256,
        "context_receipt_sha256": value.context_receipt_sha256,
        "required_evidence_ids": list(value.required_evidence_ids),
        "allowed_evidence_ids": list(value.allowed_evidence_ids),
        "candidate_sha256": value.candidate_sha256,
        "require_critic_pass": value.require_critic_pass,
        "provider": value.provider,
        "model": value.model,
        "capability_contract_sha256": value.capability_contract_sha256,
        "config_revision": value.config_revision,
        "permit_id": value.permit_id,
        "context_created_at": value.context_created_at,
        "permit_issued_at": value.permit_issued_at,
        "permit_expires_at": value.permit_expires_at,
        "validated_at": value.validated_at,
        "gateway_id": value.gateway_id,
    }


def _expectation(value: Mapping[str, object]) -> InvocationExpectation:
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


class _EnvelopeRepository(Protocol):
    def _read_one(
        self,
        statement: str,
        params: tuple[Any, ...] = (),
    ) -> dict[str, Any] | None: ...


@dataclass(frozen=True)
class ContractEnvelope:
    record_type: str
    record_id: str
    dossier_id: str
    payload_sha256: str
    invocation_receipt_id: str
    invocation_expectation_json: str
    envelope_hmac_sha256: str
    created_at: str


class GovernedContractIntegrity:
    """HMAC-seal canonical records and revalidate their model receipt on replay."""

    def __init__(
        self,
        repository: _EnvelopeRepository,
        journal: GovernedInvocationJournal,
    ) -> None:
        self.repository = repository
        self.journal = journal

    def seal(
        self,
        *,
        record_type: str,
        record_id: str,
        dossier_id: str,
        payload: object,
        invocation_receipt_id: str,
        expectation: InvocationExpectation,
        created_at: str,
    ) -> ContractEnvelope:
        validation = self.journal.resolve(
            invocation_receipt_id,
            expectation,
        )
        if validation.status != "completed_validated":
            raise ValueError(
                "cannot seal a canonical record without a valid governed "
                "invocation receipt"
            )
        expectation_json = _canonical_json(_expectation_payload(expectation))
        unsigned = {
            "record_type": record_type,
            "record_id": record_id,
            "dossier_id": dossier_id,
            "payload_sha256": _sha256(payload),
            "invocation_receipt_id": invocation_receipt_id,
            "invocation_expectation_json": expectation_json,
            "created_at": created_at,
        }
        signature = hmac.new(
            self.journal.integrity_key,
            _canonical_json(unsigned).encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return ContractEnvelope(**unsigned, envelope_hmac_sha256=signature)

    def verify(
        self,
        *,
        record_type: str,
        record_id: str,
        dossier_id: str,
        payload: object,
        invocation_receipt_id: str,
    ) -> bool:
        row = self.repository._read_one(
            """
            SELECT * FROM foresight_contract_envelopes
            WHERE record_type=? AND record_id=?
            """,
            (record_type, record_id),
        )
        if row is None:
            return False
        try:
            envelope = ContractEnvelope(
                record_type=str(row.get("record_type") or ""),
                record_id=str(row.get("record_id") or ""),
                dossier_id=str(row.get("dossier_id") or ""),
                payload_sha256=str(row.get("payload_sha256") or ""),
                invocation_receipt_id=str(
                    row.get("invocation_receipt_id") or ""
                ),
                invocation_expectation_json=str(
                    row.get("invocation_expectation_json") or ""
                ),
                envelope_hmac_sha256=str(
                    row.get("envelope_hmac_sha256") or ""
                ),
                created_at=str(row.get("created_at") or ""),
            )
        except (TypeError, ValueError):
            return False
        return self.validate_envelope(
            envelope,
            record_type=record_type,
            record_id=record_id,
            dossier_id=dossier_id,
            payload=payload,
            invocation_receipt_id=invocation_receipt_id,
        )

    def validate_envelope(
        self,
        envelope: ContractEnvelope,
        *,
        record_type: str,
        record_id: str,
        dossier_id: str,
        payload: object,
        invocation_receipt_id: str,
    ) -> bool:
        """Verify an envelope before persistence as well as during replay."""

        unsigned = {
            "record_type": envelope.record_type,
            "record_id": envelope.record_id,
            "dossier_id": envelope.dossier_id,
            "payload_sha256": envelope.payload_sha256,
            "invocation_receipt_id": envelope.invocation_receipt_id,
            "invocation_expectation_json": (
                envelope.invocation_expectation_json
            ),
            "created_at": envelope.created_at,
        }
        expected_hmac = hmac.new(
            self.journal.integrity_key,
            _canonical_json(unsigned).encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        if (
            unsigned["record_type"] != record_type
            or unsigned["record_id"] != record_id
            or unsigned["dossier_id"] != dossier_id
            or unsigned["payload_sha256"] != _sha256(payload)
            or unsigned["invocation_receipt_id"] != invocation_receipt_id
            or not hmac.compare_digest(
                envelope.envelope_hmac_sha256,
                expected_hmac,
            )
        ):
            return False
        try:
            raw_expectation = json.loads(
                str(unsigned["invocation_expectation_json"])
            )
            expectation = _expectation(raw_expectation)
        except (TypeError, ValueError, json.JSONDecodeError):
            return False
        validation = self.journal.resolve(
            invocation_receipt_id,
            expectation,
        )
        return validation.status == "completed_validated"


__all__ = [
    "ContractEnvelope",
    "GovernedContractIntegrity",
]
