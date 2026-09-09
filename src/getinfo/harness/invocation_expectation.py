from __future__ import annotations

import datetime as dt
from dataclasses import dataclass


def _required(value: str, name: str) -> str:
    normalized = str(value or "").strip()
    if not normalized:
        raise ValueError(f"{name} is required")
    return normalized


def _sha256(value: str, name: str) -> str:
    normalized = _required(value, name)
    if len(normalized) != 64 or any(
        character not in "0123456789abcdef" for character in normalized
    ):
        raise ValueError(f"{name} must be a lowercase SHA-256 digest")
    return normalized


def _ids(values: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            str(value).strip() for value in values if str(value).strip()
        )
    )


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
    provider: str = ""
    model: str = ""
    capability_contract_sha256: str = ""
    config_revision: str = ""
    permit_id: str = ""
    context_created_at: str = ""
    permit_issued_at: str = ""
    permit_expires_at: str = ""
    validated_at: str = ""
    gateway_id: str = ""

    def __post_init__(self) -> None:
        for name in (
            "stage",
            "dossier_id",
            "snapshot_id",
            "provider",
            "model",
            "config_revision",
            "permit_id",
            "context_created_at",
            "permit_issued_at",
            "permit_expires_at",
            "validated_at",
            "gateway_id",
        ):
            object.__setattr__(
                self,
                name,
                _required(getattr(self, name), name),
            )
        for name in (
            "snapshot_sha256",
            "context_receipt_sha256",
            "capability_contract_sha256",
        ):
            object.__setattr__(
                self,
                name,
                _sha256(getattr(self, name), name),
            )
        required = _ids(self.required_evidence_ids)
        allowed = _ids(self.allowed_evidence_ids)
        if not required or not allowed or not set(required).issubset(allowed):
            raise ValueError(
                "invocation expectation requires bound snapshot evidence"
            )
        object.__setattr__(self, "required_evidence_ids", required)
        object.__setattr__(self, "allowed_evidence_ids", allowed)
        if self.candidate_sha256:
            object.__setattr__(
                self,
                "candidate_sha256",
                _sha256(self.candidate_sha256, "candidate_sha256"),
            )
        context_created = _aware(
            self.context_created_at,
            "context_created_at",
        )
        permit_issued = _aware(self.permit_issued_at, "permit_issued_at")
        permit_expires = _aware(self.permit_expires_at, "permit_expires_at")
        _aware(self.validated_at, "validated_at")
        if permit_issued < context_created or permit_expires <= permit_issued:
            raise ValueError("invocation expectation permit window is invalid")


__all__ = ["InvocationExpectation"]
