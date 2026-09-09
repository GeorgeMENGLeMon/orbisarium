from __future__ import annotations

import json
from pathlib import Path

from getinfo.harness.invocation_journal import (
    GovernedInvocationJournal,
    GovernedInvocationReceipt,
    InvocationExpectation,
)


KEY = b"task-12-governed-invocation-test-key"
SNAPSHOT_SHA = "a" * 64
CONTEXT_SHA = "b" * 64


def _receipt(**overrides: object) -> GovernedInvocationReceipt:
    values: dict[str, object] = {
        "receipt_id": "invocation_critic_1",
        "stage": "critic",
        "dossier_id": "dossier_1",
        "snapshot_id": "snapshot_1",
        "snapshot_sha256": SNAPSHOT_SHA,
        "context_id": "context_1",
        "context_receipt_sha256": CONTEXT_SHA,
        "evidence_ids": ("evidence_1", "evidence_2"),
        "provider": "cpa_chatgpt",
        "model": "gpt-high",
        "model_call_id": "call_1",
        "permit_id": "permit_1",
        "status": "completed",
        "fallback_used": False,
        "critic_status": "pass",
        "candidate_sha256": "",
        "created_at": "2026-07-15T00:00:00Z",
    }
    values.update(overrides)
    return GovernedInvocationReceipt(**values)


def _expectation(**overrides: object) -> InvocationExpectation:
    values: dict[str, object] = {
        "stage": "critic",
        "dossier_id": "dossier_1",
        "snapshot_id": "snapshot_1",
        "snapshot_sha256": SNAPSHOT_SHA,
        "context_receipt_sha256": CONTEXT_SHA,
        "required_evidence_ids": ("evidence_1", "evidence_2"),
        "allowed_evidence_ids": ("evidence_1", "evidence_2", "evidence_3"),
        "candidate_sha256": "",
        "require_critic_pass": True,
    }
    values.update(overrides)
    return InvocationExpectation(**values)


def test_journal_resolves_only_a_matching_successful_nonfallback_invocation(
    tmp_path: Path,
) -> None:
    journal = GovernedInvocationJournal(tmp_path / "invocations.jsonl", KEY)
    journal.append(_receipt())

    result = journal.resolve("invocation_critic_1", _expectation())

    assert result.status == "completed_validated"
    assert result.blockers == ()
    assert result.receipt == _receipt()


def test_journal_rejects_a_tampered_receipt_chain(tmp_path: Path) -> None:
    path = tmp_path / "invocations.jsonl"
    journal = GovernedInvocationJournal(path, KEY)
    journal.append(_receipt())
    row = json.loads(path.read_text(encoding="utf-8"))
    row["receipt"]["provider"] = "forged-provider"
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")

    result = journal.resolve("invocation_critic_1", _expectation())

    assert result.status == "blocked_unverified_invocation"
    assert result.blockers == ("invocation_journal_integrity_failed",)


def test_journal_defers_a_valid_receipt_bound_to_the_wrong_snapshot(
    tmp_path: Path,
) -> None:
    journal = GovernedInvocationJournal(tmp_path / "invocations.jsonl", KEY)
    journal.append(
        _receipt(snapshot_id="snapshot_old", snapshot_sha256="c" * 64)
    )

    result = journal.resolve("invocation_critic_1", _expectation())

    assert result.status == "deferred_stale_snapshot"
    assert result.blockers == ("invocation_snapshot_mismatch",)
