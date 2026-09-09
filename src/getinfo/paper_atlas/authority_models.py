from __future__ import annotations

from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, model_validator


HARD_ID_KINDS = ("doi", "arxiv", "openreview", "openalex")


class IdentityAuthorityIntegrityError(RuntimeError):
    pass


class IdentityAuthorityConflict(RuntimeError):
    pass


class EvidenceAuthorityIntegrityError(RuntimeError):
    pass


class EvidenceAuthorityConflict(RuntimeError):
    pass


class RepositoryAuthorityAttestation(BaseModel):
    """Instance-bound proof that an authority opened a migrated repository."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    capability_version: Literal["paper-authority-v1"] = "paper-authority-v1"
    issuer_id: str
    dialect: Literal["sqlite", "postgres"]
    schema_version: int = Field(ge=16)
    repository_uuid: str = Field(
        min_length=36,
        max_length=36,
        pattern=(
            r"^[a-f0-9]{8}-[a-f0-9]{4}-[1-5][a-f0-9]{3}-"
            r"[89ab][a-f0-9]{3}-[a-f0-9]{12}$"
        ),
    )
    database_name: str
    schema_name: str
    search_path: str
    authority_instance_id: str
    repository_binding_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    attestation_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    signature_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class IdentityRecordClaim(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    record_id: str
    claim_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    title: str = ""
    normalized_title: str
    authors: tuple[str, ...] = ()
    normalized_authors: tuple[str, ...]
    publication_date: str = ""
    publication_year: int
    external_ids: tuple[tuple[str, str], ...]
    arxiv_version: str | None = None
    evidence_ids: tuple[str, ...] = ()


class IdentityComponentClaim(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    dossier_id: str
    privacy_scope: str
    candidate_paper_id: str
    external_ids: tuple[tuple[str, str], ...]
    source_record_ids: tuple[str, ...]
    record_external_ids: tuple[
        tuple[str, tuple[tuple[str, str], ...]],
        ...,
    ]
    identity_receipt_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    record_claims: tuple[IdentityRecordClaim, ...]
    record_claim_sha256s: tuple[str, ...]
    evidence_receipt_ids: tuple[str, ...] = ()
    evidence_claim_sha256s: tuple[str, ...]
    bridge_claim_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class IdentityAuthorityReceipt(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    issuer_id: str
    dossier_id: str
    privacy_scope: str
    paper_id: str
    external_ids: tuple[tuple[str, str], ...]
    titles: tuple[str, ...]
    authors: tuple[str, ...]
    publication_dates: tuple[str, ...]
    version_history: tuple[str, ...]
    source_record_ids: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    identity_receipt_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    record_claims: tuple[IdentityRecordClaim, ...]
    record_claim_sha256s: tuple[str, ...]
    evidence_claim_sha256s: tuple[str, ...]
    created_sequence: int = Field(ge=1)
    revision: int = Field(ge=1)
    predecessor_receipt_sha256: str | None = Field(
        default=None,
        pattern=r"^[a-f0-9]{64}$",
    )
    authority_receipt_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    authority_signature_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def one_value_per_hard_identifier_kind(
        self,
    ) -> IdentityAuthorityReceipt:
        values_by_kind: dict[str, set[str]] = {}
        for kind, value in self.external_ids:
            if kind in HARD_ID_KINDS:
                values_by_kind.setdefault(kind, set()).add(value)
        conflicts = sorted(
            kind
            for kind, values in values_by_kind.items()
            if len(values) > 1
        )
        if conflicts:
            raise ValueError(
                "canonical identity contains multiple values for hard "
                f"identifier kind: {conflicts[0]}"
            )
        return self


class IdentityRedirectReceipt(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    issuer_id: str
    dossier_id: str
    privacy_scope: str
    source_paper_id: str
    target_paper_id: str
    source_authority_receipt_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    target_authority_receipt_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    bridge_claim_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    record_claim_sha256s: tuple[str, ...]
    evidence_claim_sha256s: tuple[str, ...]
    authority_receipt_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    authority_signature_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class IdentityAuthorityDecision(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    paper_id: str
    identity_receipt: IdentityAuthorityReceipt
    redirect_receipts: tuple[IdentityRedirectReceipt, ...] = ()


@runtime_checkable
class PaperIdentityAuthorityPort(Protocol):
    issuer_id: str
    repository_backed: bool

    def assign(self, claim: IdentityComponentClaim) -> IdentityAuthorityDecision: ...

    def get_identity_receipt(
        self,
        paper_id: str,
        *,
        dossier_id: str,
        privacy_scope: str,
    ) -> IdentityAuthorityReceipt | None: ...


__all__ = [
    "EvidenceAuthorityConflict",
    "EvidenceAuthorityIntegrityError",
    "IdentityAuthorityConflict",
    "IdentityAuthorityDecision",
    "IdentityAuthorityIntegrityError",
    "IdentityAuthorityReceipt",
    "IdentityComponentClaim",
    "IdentityRecordClaim",
    "IdentityRedirectReceipt",
    "HARD_ID_KINDS",
    "PaperIdentityAuthorityPort",
    "RepositoryAuthorityAttestation",
]
