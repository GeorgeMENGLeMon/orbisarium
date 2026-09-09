from __future__ import annotations

import hashlib
import json
from pathlib import Path

from getinfo.harness.formal_review import validate_formal_revision_chain
from getinfo.harness.invocation_journal import GovernedInvocationJournal


KEY = b"task-12-formal-review-journal-key!"
SNAPSHOT_SHA = "a" * 64
CONTEXT_SHA = "b" * 64
EVIDENCE_IDS = ("evidence_1", "evidence_2")


def _digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _append_receipt(
    journal: GovernedInvocationJournal,
    *,
    receipt_id: str,
    stage: str,
    candidate: object,
) -> None:
    permit = journal.issue_permit(
        permit_id=f"permit_{receipt_id}",
        stage=stage,
        dossier_id="dossier_1",
        snapshot_id="snapshot_1",
        snapshot_sha256=SNAPSHOT_SHA,
        context_id="context_1",
        context_receipt_sha256=CONTEXT_SHA,
        evidence_ids=EVIDENCE_IDS,
        provider="cpa_chatgpt",
        model="gpt-xhigh",
        capability_contract_sha256="c" * 64,
        config_revision="d" * 64,
        candidate_sha256=_digest(candidate),
        context_created_at="2026-07-14T23:59:00Z",
        issued_at="2026-07-15T00:00:00Z",
        expires_at="2026-07-15T00:05:00Z",
        gateway_id="formal_review_gateway",
    )
    journal.record_gateway_receipt(
        permit,
        receipt_id=receipt_id,
        model_call_id=f"call_{receipt_id}",
        status="completed",
        fallback_used=False,
        critic_status="pass",
        candidate_sha256=_digest(candidate),
        created_at="2026-07-15T00:01:00Z",
    )


def test_two_independent_lane_outputs_are_not_formal_revision_rounds(
    tmp_path: Path,
) -> None:
    result = validate_formal_revision_chain(
        initial_candidate={"answer": "initial"},
        raw_rounds=(
            {"lane_id": "skeptical_qa_agent", "status": "completed"},
            {"lane_id": "synthesis_forecast_agent", "status": "completed"},
        ),
        dossier_id="dossier_1",
        snapshot_id="snapshot_1",
        snapshot_sha256=SNAPSHOT_SHA,
        allowed_evidence_ids=EVIDENCE_IDS,
        journal=GovernedInvocationJournal(tmp_path / "invocations.jsonl", KEY),
    )

    assert result.rounds == ()
    assert result.blockers == ("formal_review_revision_chain_missing",)


def test_two_linked_revision_rounds_require_critic_revision_and_rereview(
    tmp_path: Path,
) -> None:
    initial = {"answer": "initial"}
    revised_1 = {"answer": "mechanism and evidence added"}
    revised_2 = {"answer": "mechanism, evidence, and falsifier added"}
    journal = GovernedInvocationJournal(tmp_path / "invocations.jsonl", KEY)
    _append_receipt(
        journal,
        receipt_id="critic_1",
        stage="formal_critic",
        candidate=initial,
    )
    _append_receipt(
        journal,
        receipt_id="rereview_1",
        stage="formal_re_review",
        candidate=revised_1,
    )
    _append_receipt(
        journal,
        receipt_id="critic_2",
        stage="formal_critic",
        candidate=revised_1,
    )
    _append_receipt(
        journal,
        receipt_id="rereview_2",
        stage="formal_re_review",
        candidate=revised_2,
    )
    raw_rounds = (
        {
            "formal_revision": {
                "round_id": "round_1",
                "candidate": initial,
                "candidate_sha256": _digest(initial),
                "critic_invocation_receipt_id": "critic_1",
                "revision_requirements": ["add mechanism", "bind evidence"],
                "revised_candidate": revised_1,
                "revised_candidate_sha256": _digest(revised_1),
                "re_review_invocation_receipt_id": "rereview_1",
                "context_receipt_sha256": CONTEXT_SHA,
                "evidence_ids": list(EVIDENCE_IDS),
            }
        },
        {
            "formal_revision": {
                "round_id": "round_2",
                "candidate": revised_1,
                "candidate_sha256": _digest(revised_1),
                "critic_invocation_receipt_id": "critic_2",
                "revision_requirements": ["add falsification criterion"],
                "revised_candidate": revised_2,
                "revised_candidate_sha256": _digest(revised_2),
                "re_review_invocation_receipt_id": "rereview_2",
                "context_receipt_sha256": CONTEXT_SHA,
                "evidence_ids": list(EVIDENCE_IDS),
            }
        },
    )

    result = validate_formal_revision_chain(
        initial_candidate=initial,
        raw_rounds=raw_rounds,
        dossier_id="dossier_1",
        snapshot_id="snapshot_1",
        snapshot_sha256=SNAPSHOT_SHA,
        allowed_evidence_ids=EVIDENCE_IDS,
        journal=journal,
    )

    assert len(result.rounds) == 2
    assert result.rounds[0].candidate_sha256 == _digest(initial)
    assert result.rounds[1].candidate_sha256 == _digest(revised_1)
    assert result.final_candidate_sha256 == _digest(revised_2)
    assert result.final_candidate == revised_2
    assert result.blockers == ()
