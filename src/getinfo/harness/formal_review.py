from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Iterable

from getinfo.harness.invocation_journal import (
    GovernedInvocationJournal,
    InvocationExpectation,
)


def _canonical_sha256(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _strings(value: object) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(dict.fromkeys(str(item).strip() for item in value if str(item).strip()))


@dataclass(frozen=True)
class ValidatedFormalRevision:
    round_id: str
    round_index: int
    candidate_sha256: str
    revised_candidate_sha256: str
    critic_invocation_receipt_id: str
    re_review_invocation_receipt_id: str
    revision_requirements: tuple[str, ...]
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class FormalRevisionValidation:
    rounds: tuple[ValidatedFormalRevision, ...]
    final_candidate_sha256: str
    final_candidate: object | None
    blockers: tuple[str, ...]


def _authorized_expectation(
    *,
    journal: GovernedInvocationJournal,
    receipt_id: str,
    stage: str,
    candidate_sha256: str,
    allowed_evidence_ids: tuple[str, ...],
) -> InvocationExpectation | None:
    record = journal.authorized_record(receipt_id)
    if record is None:
        return None
    receipt, permit = record
    if receipt.stage != stage or receipt.candidate_sha256 != candidate_sha256:
        return None
    return InvocationExpectation(
        stage=stage,
        dossier_id=permit.dossier_id,
        snapshot_id=permit.snapshot_id,
        snapshot_sha256=permit.snapshot_sha256,
        context_receipt_sha256=permit.context_receipt_sha256,
        required_evidence_ids=permit.evidence_ids,
        allowed_evidence_ids=allowed_evidence_ids,
        candidate_sha256=candidate_sha256,
        require_critic_pass=True,
        provider=permit.provider,
        model=permit.model,
        capability_contract_sha256=permit.capability_contract_sha256,
        config_revision=permit.config_revision,
        permit_id=permit.permit_id,
        context_created_at=permit.context_created_at,
        permit_issued_at=permit.issued_at,
        permit_expires_at=permit.expires_at,
        validated_at=receipt.created_at,
        gateway_id=permit.gateway_id,
    )


def validate_formal_revision_chain(
    *,
    initial_candidate: object,
    raw_rounds: Iterable[dict[str, Any]],
    dossier_id: str,
    snapshot_id: str,
    snapshot_sha256: str,
    allowed_evidence_ids: tuple[str, ...],
    journal: GovernedInvocationJournal,
) -> FormalRevisionValidation:
    """Validate linked revise-and-rereview rounds against governed receipts."""

    revisions = [
        row["formal_revision"]
        for row in raw_rounds
        if isinstance(row, dict) and isinstance(row.get("formal_revision"), dict)
    ]
    initial_sha256 = _canonical_sha256(initial_candidate)
    if not revisions:
        return FormalRevisionValidation(
            (),
            initial_sha256,
            initial_candidate,
            ("formal_review_revision_chain_missing",),
        )

    allowed = tuple(dict.fromkeys(allowed_evidence_ids))
    expected_candidate_sha256 = initial_sha256
    final_candidate = initial_candidate
    validated: list[ValidatedFormalRevision] = []
    blockers: list[str] = []
    for index, raw in enumerate(revisions, start=1):
        round_id = str(raw.get("round_id") or "").strip()
        candidate = raw.get("candidate")
        revised_candidate = raw.get("revised_candidate")
        candidate_sha256 = str(raw.get("candidate_sha256") or "").strip()
        revised_sha256 = str(raw.get("revised_candidate_sha256") or "").strip()
        critic_receipt_id = str(
            raw.get("critic_invocation_receipt_id") or ""
        ).strip()
        rereview_receipt_id = str(
            raw.get("re_review_invocation_receipt_id") or ""
        ).strip()
        context_sha256 = str(raw.get("context_receipt_sha256") or "").strip()
        evidence_ids = _strings(raw.get("evidence_ids"))
        requirements = _strings(raw.get("revision_requirements"))
        if (
            not round_id
            or not isinstance(candidate, (dict, list))
            or not isinstance(revised_candidate, (dict, list))
            or not requirements
            or not critic_receipt_id
            or not rereview_receipt_id
        ):
            blockers.append(f"formal_review_round_contract_invalid:{round_id or index}")
            break
        if (
            candidate_sha256 != _canonical_sha256(candidate)
            or candidate_sha256 != expected_candidate_sha256
        ):
            blockers.append(f"formal_review_candidate_chain_broken:{round_id}")
            break
        if (
            revised_sha256 != _canonical_sha256(revised_candidate)
            or revised_sha256 == candidate_sha256
        ):
            blockers.append(f"formal_review_revised_candidate_invalid:{round_id}")
            break
        if not evidence_ids or not set(evidence_ids).issubset(allowed):
            blockers.append(f"formal_review_evidence_outside_snapshot:{round_id}")
            break
        critic_expectation = _authorized_expectation(
            journal=journal,
            receipt_id=critic_receipt_id,
            stage="formal_critic",
            candidate_sha256=candidate_sha256,
            allowed_evidence_ids=allowed,
        )
        rereview_expectation = _authorized_expectation(
            journal=journal,
            receipt_id=rereview_receipt_id,
            stage="formal_re_review",
            candidate_sha256=revised_sha256,
            allowed_evidence_ids=allowed,
        )
        if critic_expectation is None or rereview_expectation is None:
            blockers.append(f"formal_review_context_invalid:{round_id}")
            break
        if (
            critic_expectation.dossier_id != dossier_id
            or critic_expectation.snapshot_id != snapshot_id
            or critic_expectation.snapshot_sha256 != snapshot_sha256
            or critic_expectation.context_receipt_sha256 != context_sha256
            or critic_expectation.required_evidence_ids != evidence_ids
            or rereview_expectation.dossier_id != dossier_id
            or rereview_expectation.snapshot_id != snapshot_id
            or rereview_expectation.snapshot_sha256 != snapshot_sha256
            or rereview_expectation.context_receipt_sha256 != context_sha256
            or rereview_expectation.required_evidence_ids != evidence_ids
        ):
            blockers.append(f"formal_review_context_invalid:{round_id}")
            break
        critic = journal.resolve(critic_receipt_id, critic_expectation)
        if critic.status != "completed_validated":
            blockers.append(f"formal_review_critic_{critic.status}:{round_id}")
            break
        rereview = journal.resolve(rereview_receipt_id, rereview_expectation)
        if rereview.status != "completed_validated":
            blockers.append(f"formal_review_rereview_{rereview.status}:{round_id}")
            break
        validated.append(
            ValidatedFormalRevision(
                round_id=round_id,
                round_index=index,
                candidate_sha256=candidate_sha256,
                revised_candidate_sha256=revised_sha256,
                critic_invocation_receipt_id=critic_receipt_id,
                re_review_invocation_receipt_id=rereview_receipt_id,
                revision_requirements=requirements,
                evidence_ids=evidence_ids,
            )
        )
        expected_candidate_sha256 = revised_sha256
        final_candidate = revised_candidate
    return FormalRevisionValidation(
        tuple(validated),
        expected_candidate_sha256,
        final_candidate,
        tuple(dict.fromkeys(blockers)),
    )
