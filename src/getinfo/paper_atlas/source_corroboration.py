from __future__ import annotations

from collections.abc import Mapping
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from getinfo.paper_atlas.contracts import digest
from getinfo.paper_atlas.integrity import EvidenceAuthorityPort


_HEX_64 = r"^[a-f0-9]{64}$"


class StrictModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class EvidenceProvenance(StrictModel):
    evidence_id: str = Field(min_length=1)
    evidence_receipt_sha256: str = Field(pattern=_HEX_64)
    source_document_id: str = Field(min_length=1)
    document_chunk_id: str = Field(min_length=1)
    source_content_sha256: str = Field(pattern=_HEX_64)
    canonical_source_id: str = Field(min_length=1)
    canonical_work_id: str = Field(min_length=1)
    independence_group: str = Field(min_length=1)
    source_family: str = Field(min_length=1)
    source_identity_sha256: str = Field(pattern=_HEX_64)
    counts_as_independent: bool


class CorroboratedClaim(StrictModel):
    claim_sha256: str = Field(pattern=_HEX_64)
    evidence_ids: tuple[str, ...] = Field(min_length=1)


class ClaimCorroboration(StrictModel):
    claim_sha256: str = Field(pattern=_HEX_64)
    evidence_ids: tuple[str, ...]
    independent_group_ids: tuple[str, ...]
    canonical_work_ids: tuple[str, ...]
    verified_source_families: tuple[str, ...]


class SourceCorroborationReport(StrictModel):
    eligible_claim_count: int = Field(ge=0)
    claim_reports: tuple[ClaimCorroboration, ...]
    independent_group_ids: tuple[str, ...]
    verified_source_families: tuple[str, ...]
    source_independence_count: int = Field(ge=0)
    report_sha256: str = Field(pattern=_HEX_64)

    @model_validator(mode="after")
    def verify_report(self) -> Self:
        if self.eligible_claim_count != len(self.claim_reports):
            raise ValueError("corroboration eligible claim count mismatch")
        if self.source_independence_count != len(
            self.independent_group_ids
        ):
            raise ValueError("corroboration source count mismatch")
        expected = digest(
            self.model_dump(mode="json", exclude={"report_sha256"})
        )
        if self.report_sha256 != expected:
            raise ValueError("corroboration report hash mismatch")
        return self


def _claim_report(
    claim: CorroboratedClaim,
    provenance_by_evidence: Mapping[str, EvidenceProvenance],
) -> ClaimCorroboration:
    resolved: list[EvidenceProvenance] = []
    for evidence_id in claim.evidence_ids:
        provenance = provenance_by_evidence.get(evidence_id)
        if provenance is None:
            raise ValueError(
                f"claim evidence is not authority-resolved: {evidence_id}"
            )
        if provenance.evidence_id != evidence_id:
            raise ValueError("evidence provenance identity mismatch")
        resolved.append(provenance)
    independent = [item for item in resolved if item.counts_as_independent]
    by_work: dict[str, EvidenceProvenance] = {}
    for item in sorted(
        independent,
        key=lambda value: (
            value.canonical_work_id,
            value.independence_group,
            value.evidence_id,
        ),
    ):
        by_work.setdefault(item.canonical_work_id, item)
    by_group: dict[str, EvidenceProvenance] = {}
    for item in by_work.values():
        by_group.setdefault(item.independence_group, item)
    selected = tuple(by_group.values())
    return ClaimCorroboration(
        claim_sha256=claim.claim_sha256,
        evidence_ids=tuple(sorted(set(claim.evidence_ids))),
        independent_group_ids=tuple(sorted(by_group)),
        canonical_work_ids=tuple(sorted(by_work)),
        verified_source_families=tuple(
            sorted({item.source_family for item in selected})
        ),
    )


def evaluate_corroboration(
    *,
    claims: tuple[CorroboratedClaim, ...],
    provenance_by_evidence: Mapping[str, EvidenceProvenance],
) -> SourceCorroborationReport:
    if len(provenance_by_evidence) != len(
        {item.evidence_id for item in provenance_by_evidence.values()}
    ):
        raise ValueError("evidence IDs are globally ambiguous")
    reports = tuple(
        sorted(
            (
                _claim_report(claim, provenance_by_evidence)
                for claim in claims
            ),
            key=lambda item: item.claim_sha256,
        )
    )
    groups = tuple(
        sorted(
            {
                group
                for report in reports
                for group in report.independent_group_ids
            }
        )
    )
    families = tuple(
        sorted(
            {
                family
                for report in reports
                for family in report.verified_source_families
            }
        )
    )
    payload = {
        "eligible_claim_count": len(reports),
        "claim_reports": reports,
        "independent_group_ids": groups,
        "verified_source_families": families,
        "source_independence_count": len(groups),
    }
    return SourceCorroborationReport(
        **payload, report_sha256=digest(payload)
    )


class SourceCorroborationEvaluator:
    def __init__(
        self,
        *,
        evidence_authority: EvidenceAuthorityPort,
        dossier_repository: object,
    ) -> None:
        if not getattr(evidence_authority, "repository_backed", False):
            raise TypeError("corroboration requires repository evidence authority")
        if not callable(
            getattr(
                dossier_repository,
                "canonical_source_identity_for_document",
                None,
            )
        ):
            raise TypeError("corroboration requires canonical source repository")
        self.evidence_authority = evidence_authority
        self.dossier_repository = dossier_repository

    def resolve_provenance(
        self,
        evidence_ids: tuple[str, ...],
        *,
        dossier_id: str,
        privacy_scope: str,
    ) -> dict[str, EvidenceProvenance]:
        resolved: dict[str, EvidenceProvenance] = {}
        for evidence_id in sorted(set(evidence_ids)):
            receipt = self.evidence_authority.get_receipt(evidence_id)
            if (
                receipt is None
                or not receipt.authorized
                or receipt.dossier_id != dossier_id
                or receipt.privacy_scope != privacy_scope
                or receipt.receipt_sha256 is None
                or receipt.source_document_id is None
                or receipt.document_chunk_id is None
                or receipt.source_content_sha256 is None
            ):
                raise ValueError(
                    f"evidence is not independently resolvable: {evidence_id}"
                )
            identity = (
                self.dossier_repository
                .canonical_source_identity_for_document(
                    receipt.source_document_id
                )
            )
            if identity is None:
                raise ValueError(
                    f"canonical source identity is missing: {evidence_id}"
                )
            resolved[evidence_id] = EvidenceProvenance(
                evidence_id=evidence_id,
                evidence_receipt_sha256=receipt.receipt_sha256,
                source_document_id=receipt.source_document_id,
                document_chunk_id=receipt.document_chunk_id,
                source_content_sha256=receipt.source_content_sha256,
                canonical_source_id=receipt.canonical_source_id
                or identity.source_id,
                canonical_work_id=receipt.canonical_work_id
                or identity.canonical_work_id,
                independence_group=identity.independence_group,
                source_family=identity.provenance_kind,
                source_identity_sha256=identity.identity_sha256,
                counts_as_independent=identity.counts_as_independent,
            )
        return resolved

    def evaluate(
        self,
        *,
        claims: tuple[CorroboratedClaim, ...],
        dossier_id: str,
        privacy_scope: str,
    ) -> SourceCorroborationReport:
        evidence_ids = tuple(
            sorted(
                {
                    evidence_id
                    for claim in claims
                    for evidence_id in claim.evidence_ids
                }
            )
        )
        return evaluate_corroboration(
            claims=claims,
            provenance_by_evidence=self.resolve_provenance(
                evidence_ids,
                dossier_id=dossier_id,
                privacy_scope=privacy_scope,
            ),
        )


__all__ = [
    "ClaimCorroboration",
    "CorroboratedClaim",
    "EvidenceProvenance",
    "SourceCorroborationEvaluator",
    "SourceCorroborationReport",
    "evaluate_corroboration",
]
