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
    blockers: tuple[str, ...]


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
            ("formal_review_revision_chain_missing",),
        )

    allowed = tuple(dict.fromkeys(allowed_evidence_ids))
    expected_candidate_sha256 = initial_sha256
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
        try:
            critic_expectation = InvocationExpectation(
                stage="formal_critic",
                dossier_id=dossier_id,
                snapshot_id=snapshot_id,
                snapshot_sha256=snapshot_sha256,
                context_receipt_sha256=context_sha256,
                required_evidence_ids=evidence_ids,
                allowed_evidence_ids=allowed,
                candidate_sha256=candidate_sha256,
                require_critic_pass=True,
            )
            rereview_expectation = InvocationExpectation(
                stage="formal_re_review",
                dossier_id=dossier_id,
                snapshot_id=snapshot_id,
                snapshot_sha256=snapshot_sha256,
                context_receipt_sha256=context_sha256,
                required_evidence_ids=evidence_ids,
                allowed_evidence_ids=allowed,
                candidate_sha256=revised_sha256,
                require_critic_pass=True,
            )
        except ValueError:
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
    return FormalRevisionValidation(
        tuple(validated),
        expected_candidate_sha256,
        tuple(dict.fromkeys(blockers)),
    )
