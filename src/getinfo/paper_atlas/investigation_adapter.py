from __future__ import annotations

import hashlib
from decimal import Decimal
from typing import Protocol, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from getinfo.harness.blackboard import ResearchBlackboard
from getinfo.harness.contracts import Observation
from getinfo.investigation.evidence_gain import (
    EvidenceSet,
    canonical_source_identity,
)
from getinfo.investigation.loop import (
    InvestigationContract,
    InvestigationLoop,
    InvestigationReceipt,
    audit_investigation_receipt,
)
from getinfo.paper_atlas.contracts import digest
from getinfo.paper_atlas.integrity import EvidenceAuthorityPort
from getinfo.paper_atlas.investigation_outbox import (
    AuthoritativeObservation,
    frontier_for,
)


_HEX_64 = r"^[a-f0-9]{64}$"


class StrictModel(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        arbitrary_types_allowed=True,
    )


class InvestigationCommand(StrictModel):
    build_id: str = Field(min_length=1)
    operation_key: str = Field(min_length=1)
    request_sha256: str = Field(pattern=_HEX_64)
    dossier_id: str = Field(min_length=1)
    focal_paper_id: str = Field(min_length=1)
    objective: str = Field(min_length=1)
    query: str = Field(min_length=1)
    expected_evidence_kind: str = Field(min_length=1)
    gap_sha256s: tuple[str, ...] = Field(min_length=1)
    parent_context_receipt_sha256: str = Field(pattern=_HEX_64)
    initial_blackboard_frontier_sha256: str = Field(pattern=_HEX_64)
    remaining_rounds: int = Field(ge=1)
    remaining_wall_seconds: Decimal = Field(gt=Decimal("0"))
    remaining_cost_usd: Decimal = Field(ge=Decimal("0"))

    @property
    def command_sha256(self) -> str:
        return digest(self)


class AuditedInvestigationOutcome(StrictModel):
    command_sha256: str = Field(pattern=_HEX_64)
    receipt: InvestigationReceipt
    receipt_sha256: str = Field(pattern=_HEX_64)
    receipt_hmac_sha256: str = Field(pattern=_HEX_64)
    new_evidence_ids: tuple[str, ...]
    resolved_gap_sha256s: tuple[str, ...]
    final_evidence_anchor: str = Field(min_length=1)

    @model_validator(mode="after")
    def receipt_binding(self) -> Self:
        if (
            self.receipt_sha256 != digest(self.receipt.to_dict())
            or self.receipt_hmac_sha256
            != self.receipt.receipt_hmac_sha256
            or self.final_evidence_anchor
            != self.receipt.final_evidence.anchor_sha256
        ):
            raise ValueError("audited investigation outcome receipt mismatch")
        return self


class InvestigationWorkflow(Protocol):
    def execute(
        self,
        command: InvestigationCommand,
    ) -> AuditedInvestigationOutcome: ...


class InvestigationObservationResolver(Protocol):
    def resolve(
        self,
        *,
        command: InvestigationCommand,
        outcome: AuditedInvestigationOutcome,
    ) -> tuple[AuthoritativeObservation, ...]: ...


class RepositoryInvestigationObservationResolver:
    def __init__(
        self,
        *,
        dossier_repository: object,
        evidence_authority: EvidenceAuthorityPort,
    ) -> None:
        if not callable(getattr(dossier_repository, "_read_one", None)):
            raise TypeError("observation resolver requires SQL dossier repository")
        if not callable(
            getattr(
                dossier_repository,
                "canonical_source_identity_for_document",
                None,
            )
        ):
            raise TypeError("observation resolver requires source identities")
        if not getattr(evidence_authority, "repository_backed", False):
            raise TypeError("observation resolver requires repository authority")
        self.dossier_repository = dossier_repository
        self.evidence_authority = evidence_authority

    def resolve(
        self,
        *,
        command: InvestigationCommand,
        outcome: AuditedInvestigationOutcome,
    ) -> tuple[AuthoritativeObservation, ...]:
        observations: list[AuthoritativeObservation] = []
        for evidence_id in outcome.new_evidence_ids:
            receipt = self.evidence_authority.get_receipt(evidence_id)
            if (
                receipt is None
                or not receipt.authorized
                or receipt.dossier_id != command.dossier_id
                or receipt.source_document_id is None
                or receipt.document_chunk_id is None
                or receipt.source_content_sha256 is None
                or receipt.receipt_sha256 is None
            ):
                raise ValueError(
                    f"investigation evidence is not importable: {evidence_id}"
                )
            row = self.dossier_repository._read_one(
                """
                SELECT dc.id AS chunk_id, dc.document_id, dc.text,
                       sd.source_url, sd.privacy_scope
                FROM document_chunks dc
                JOIN source_documents sd ON sd.id = dc.document_id
                WHERE dc.id=? AND dc.document_id=?
                """,
                (
                    receipt.document_chunk_id,
                    receipt.source_document_id,
                ),
            )
            identity = (
                self.dossier_repository
                .canonical_source_identity_for_document(
                    receipt.source_document_id
                )
            )
            if (
                row is None
                or not str(row.get("text") or "").strip()
                or str(row.get("privacy_scope") or "")
                != receipt.privacy_scope
                or identity is None
            ):
                raise ValueError(
                    f"investigation source binding is invalid: {evidence_id}"
                )
            observation = Observation(
                dossier_id=command.dossier_id,
                observation_id="paper-atlas-investigation-"
                + digest(
                    {
                        "command_sha256": outcome.command_sha256,
                        "evidence_id": evidence_id,
                        "chunk_id": receipt.document_chunk_id,
                    }
                )[:24],
                evidence_ids=(evidence_id,),
                chunk_id=receipt.document_chunk_id,
                text=str(row["text"]),
                source_ref=str(row["source_url"]),
                observation_type=command.expected_evidence_kind,
            )
            observations.append(
                AuthoritativeObservation.create(
                    observation=observation,
                    evidence_receipt_sha256s=(receipt.receipt_sha256,),
                    source_content_sha256=receipt.source_content_sha256,
                    canonical_source_identity_sha256=identity.identity_sha256,
                )
            )
        return tuple(
            sorted(observations, key=lambda item: item.observation_sha256)
        )


class InvestigationLoopAdapter:
    def __init__(
        self,
        *,
        loop: InvestigationLoop,
        blackboard: ResearchBlackboard,
        evidence_authority: EvidenceAuthorityPort,
    ) -> None:
        if type(loop) is not InvestigationLoop:
            raise TypeError("production adapter requires concrete InvestigationLoop")
        if type(blackboard) is not ResearchBlackboard:
            raise TypeError("production adapter requires concrete ResearchBlackboard")
        if not getattr(evidence_authority, "repository_backed", False):
            raise TypeError("production adapter requires repository evidence authority")
        self.loop = loop
        self.blackboard = blackboard
        self.evidence_authority = evidence_authority

    @staticmethod
    def _context_anchor(evidence_ids: tuple[str, ...]) -> str:
        return hashlib.sha256(
            "\0".join(sorted(evidence_ids)).encode("utf-8")
        ).hexdigest()

    def _initial_evidence(
        self,
        command: InvestigationCommand,
    ) -> EvidenceSet:
        frontier = frontier_for(self.blackboard, command.dossier_id)
        if (
            frontier.snapshot_sha256
            != command.initial_blackboard_frontier_sha256
        ):
            raise ValueError("investigation blackboard frontier changed")
        snapshot = self.blackboard.snapshot(
            command.dossier_id, sequence_no=frontier.sequence_no
        )
        sources = []
        seen_evidence: set[str] = set()
        for observation in snapshot.observations:
            for evidence_id in observation.evidence_ids:
                if evidence_id in seen_evidence:
                    raise ValueError(
                        "blackboard evidence ID is globally ambiguous"
                    )
                receipt = self.evidence_authority.get_receipt(evidence_id)
                if (
                    receipt is None
                    or not receipt.authorized
                    or receipt.dossier_id != command.dossier_id
                    or receipt.subject_id != command.focal_paper_id
                    or receipt.receipt_sha256 is None
                ):
                    raise ValueError(
                        "investigation initial evidence is not authoritative"
                    )
                seen_evidence.add(evidence_id)
                source_family = receipt.kind or "source_document"
                source = canonical_source_identity(
                    {
                        "url": observation.source_ref,
                        "source_type": source_family,
                        "provider": receipt.canonical_source_id
                        or receipt.issuer_id,
                        "evidence_id": evidence_id,
                        "document_id": receipt.source_document_id
                        or observation.chunk_id,
                        "content_hash": receipt.source_content_sha256
                        or digest(observation.text),
                        "raw": {
                            "identity_verification": {
                                "authority": receipt.issuer_id,
                                "verified": True,
                                "independent": True,
                                "source_family": source_family,
                                "source_family_verified": True,
                                "canonical_work_id": (
                                    receipt.canonical_work_id
                                    or receipt.source_document_id
                                    or observation.source_ref
                                ),
                                "independence_group": (
                                    receipt.canonical_source_id
                                    or receipt.source_document_id
                                    or observation.source_ref
                                ),
                            }
                        },
                    }
                )
                sources.append(source)
        evidence_ids = tuple(sorted(seen_evidence))
        return EvidenceSet(
            sources=tuple(sources),
            claims=(),
            contradictions=(),
            critical_gaps=command.gap_sha256s,
            blackboard_anchor=frontier.snapshot_sha256,
            context_anchor=self._context_anchor(evidence_ids),
        )

    def execute(
        self,
        command: InvestigationCommand,
    ) -> AuditedInvestigationOutcome:
        initial = self._initial_evidence(command)
        contract = InvestigationContract(
            contract_id="paper-atlas-investigation-"
            + command.request_sha256[:20],
            dossier_id=command.dossier_id,
            objective=command.objective,
            initial_questions=(command.query,),
            minimum_independent_sources=1,
            minimum_verified_source_families=1,
            zero_gain_patience=2,
            max_rounds_budget=command.remaining_rounds,
            max_wall_seconds=float(command.remaining_wall_seconds),
            max_cost_usd=float(command.remaining_cost_usd),
            allow_noncritical_gaps=False,
            allow_bounded_negative_findings=(
                command.expected_evidence_kind
                == "bounded_negative_finding"
            ),
        )
        receipt = self.loop.run(
            command.dossier_id,
            contract,
            initial_evidence=initial,
        )
        failures = audit_investigation_receipt(
            receipt, integrity_key=self.loop.integrity_key
        )
        if failures:
            raise ValueError(
                "investigation receipt audit failed: " + ",".join(failures)
            )
        initial_ids = set(initial.evidence_ids)
        final_ids = set(receipt.final_evidence.evidence_ids)
        if not initial_ids <= final_ids:
            raise ValueError("investigation removed source evidence")
        successful = receipt.status in {
            "completed_validated",
            "completed_with_gaps",
        }
        new_ids = (
            tuple(sorted(final_ids - initial_ids)) if successful else ()
        )
        remaining_gaps = set(receipt.final_evidence.critical_gaps)
        resolved = (
            tuple(sorted(set(command.gap_sha256s) - remaining_gaps))
            if successful
            else ()
        )
        if resolved and not new_ids and not any(
            item.resolved
            for item in receipt.final_evidence.contradictions
        ):
            raise ValueError(
                "investigation cannot resolve gaps without authoritative change"
            )
        return AuditedInvestigationOutcome(
            command_sha256=command.command_sha256,
            receipt=receipt,
            receipt_sha256=digest(receipt.to_dict()),
            receipt_hmac_sha256=receipt.receipt_hmac_sha256,
            new_evidence_ids=new_ids,
            resolved_gap_sha256s=resolved,
            final_evidence_anchor=receipt.final_evidence.anchor_sha256,
        )


__all__ = [
    "AuditedInvestigationOutcome",
    "InvestigationCommand",
    "InvestigationObservationResolver",
    "InvestigationLoopAdapter",
    "InvestigationWorkflow",
    "RepositoryInvestigationObservationResolver",
]
