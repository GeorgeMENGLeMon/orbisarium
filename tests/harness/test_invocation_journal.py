from __future__ import annotations

import datetime as dt
import json
import os
import stat
from pathlib import Path

import pytest

from getinfo.harness.invocation_journal import (
    GovernedInvocationJournal,
    GovernedInvocationReceipt,
    InvocationPermit,
    InvocationExpectation,
)


KEY = b"task-12-governed-invocation-test-key"
SNAPSHOT_SHA = "a" * 64
CONTEXT_SHA = "b" * 64
CAPABILITY_SHA = "c" * 64
CONFIG_REVISION = "d" * 64
NOW = dt.datetime(2026, 7, 15, tzinfo=dt.UTC)


def _permit(
    journal: GovernedInvocationJournal,
    **overrides: object,
) -> InvocationPermit:
    values: dict[str, object] = {
        "permit_id": "permit_1",
        "stage": "critic",
        "dossier_id": "dossier_1",
        "snapshot_id": "snapshot_1",
        "snapshot_sha256": SNAPSHOT_SHA,
        "context_id": "context_1",
        "context_receipt_sha256": CONTEXT_SHA,
        "evidence_ids": ("evidence_1", "evidence_2"),
        "provider": "cpa_chatgpt",
        "model": "gpt-high",
        "capability_contract_sha256": CAPABILITY_SHA,
        "config_revision": CONFIG_REVISION,
        "candidate_sha256": "",
        "context_created_at": NOW.isoformat(),
        "issued_at": NOW.isoformat(),
        "expires_at": (NOW + dt.timedelta(minutes=5)).isoformat(),
        "gateway_id": "foresight_gateway",
    }
    values.update(overrides)
    return journal.issue_permit(**values)


def _receipt(
    journal: GovernedInvocationJournal,
    *,
    permit: InvocationPermit | None = None,
    **overrides: object,
) -> GovernedInvocationReceipt:
    active_permit = permit or _permit(journal)
    values: dict[str, object] = {
        "receipt_id": "invocation_critic_1",
        "model_call_id": "call_1",
        "status": "completed",
        "fallback_used": False,
        "critic_status": "pass",
        "candidate_sha256": active_permit.candidate_sha256,
        "created_at": NOW.isoformat(),
    }
    values.update(overrides)
    return journal.record_gateway_receipt(active_permit, **values)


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
        "provider": "cpa_chatgpt",
        "model": "gpt-high",
        "capability_contract_sha256": CAPABILITY_SHA,
        "config_revision": CONFIG_REVISION,
        "permit_id": "permit_1",
        "context_created_at": NOW.isoformat(),
        "permit_issued_at": NOW.isoformat(),
        "permit_expires_at": (NOW + dt.timedelta(minutes=5)).isoformat(),
        "validated_at": (NOW + dt.timedelta(minutes=1)).isoformat(),
        "gateway_id": "foresight_gateway",
    }
    values.update(overrides)
    return InvocationExpectation(**values)


def test_journal_resolves_only_a_matching_successful_nonfallback_invocation(
    tmp_path: Path,
) -> None:
    journal = GovernedInvocationJournal(tmp_path / "invocations.jsonl", KEY)
    receipt = _receipt(journal)

    result = journal.resolve("invocation_critic_1", _expectation())

    assert result.status == "completed_validated"
    assert result.blockers == ()
    assert result.receipt == receipt


def test_journal_rejects_a_tampered_receipt_chain(tmp_path: Path) -> None:
    path = tmp_path / "invocations.jsonl"
    journal = GovernedInvocationJournal(path, KEY)
    _receipt(journal)
    rows = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    row = rows[-1]
    row["receipt"]["provider"] = "forged-provider"
    rows[-1] = row
    path.write_text(
        "\n".join(json.dumps(item) for item in rows) + "\n",
        encoding="utf-8",
    )

    result = journal.resolve("invocation_critic_1", _expectation())

    assert result.status == "blocked_unverified_invocation"
    assert result.blockers == ("invocation_journal_integrity_failed",)


def test_signed_anchor_detects_valid_tail_truncation(tmp_path: Path) -> None:
    path = tmp_path / "invocations.jsonl"
    journal = GovernedInvocationJournal(path, KEY)
    first_permit = _permit(journal)
    _receipt(journal, permit=first_permit)
    second_permit = _permit(
        journal,
        permit_id="permit_2",
        evidence_ids=("evidence_3",),
    )
    _receipt(
        journal,
        permit=second_permit,
        receipt_id="invocation_critic_2",
        model_call_id="call_2",
    )
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")

    result = journal.resolve("invocation_critic_1", _expectation())

    assert result.status == "blocked_unverified_invocation"
    assert result.blockers == ("invocation_journal_integrity_failed",)


def test_nonempty_journal_cannot_recreate_a_deleted_anchor(
    tmp_path: Path,
) -> None:
    path = tmp_path / "invocations.jsonl"
    journal = GovernedInvocationJournal(path, KEY)
    first_permit = _permit(journal)
    _receipt(journal, permit=first_permit)
    second_permit = _permit(
        journal,
        permit_id="permit_2",
        evidence_ids=("evidence_3",),
    )
    _receipt(
        journal,
        permit=second_permit,
        receipt_id="invocation_critic_2",
        model_call_id="call_2",
    )
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join(lines[:-2]) + "\n", encoding="utf-8")
    Path(str(path) + ".anchor.json").unlink()
    Path(str(path) + ".index.json").unlink()

    restarted = GovernedInvocationJournal(path, KEY)
    result = restarted.resolve("invocation_critic_1", _expectation())

    assert result.status == "blocked_unverified_invocation"
    assert result.blockers == ("invocation_journal_integrity_failed",)
    assert not Path(str(path) + ".anchor.json").exists()


def test_journal_writes_a_signed_receipt_index(tmp_path: Path) -> None:
    path = tmp_path / "invocations.jsonl"
    journal = GovernedInvocationJournal(path, KEY)
    _receipt(journal)

    index = json.loads(
        Path(str(path) + ".index.json").read_text(encoding="utf-8")
    )

    assert index["row_count"] == 2
    assert "permit:permit_1" in index["entries"]
    assert "receipt:invocation_critic_1" in index["entries"]
    assert len(index["index_hmac_sha256"]) == 64


def test_journal_rejects_a_tampered_signed_index(tmp_path: Path) -> None:
    path = tmp_path / "invocations.jsonl"
    journal = GovernedInvocationJournal(path, KEY)
    _receipt(journal)
    index_path = Path(str(path) + ".index.json")
    index = json.loads(index_path.read_text(encoding="utf-8"))
    index["entries"]["receipt:invocation_critic_1"]["offset"] = 0
    index_path.write_text(json.dumps(index) + "\n", encoding="utf-8")

    restarted = GovernedInvocationJournal(path, KEY)
    result = restarted.resolve("invocation_critic_1", _expectation())

    assert result.status == "blocked_unverified_invocation"
    assert result.blockers == ("invocation_journal_integrity_failed",)


def test_atomic_metadata_writes_fsync_file_and_parent_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fsync_modes: list[int] = []
    real_fsync = os.fsync

    def capture_fsync(file_descriptor: int) -> None:
        fsync_modes.append(os.fstat(file_descriptor).st_mode)
        real_fsync(file_descriptor)

    monkeypatch.setattr(os, "fsync", capture_fsync)
    journal = GovernedInvocationJournal(tmp_path / "invocations.jsonl", KEY)

    _receipt(journal)

    assert any(stat.S_ISREG(mode) for mode in fsync_modes)
    assert any(stat.S_ISDIR(mode) for mode in fsync_modes)


def test_journal_defers_a_valid_receipt_bound_to_the_wrong_snapshot(
    tmp_path: Path,
) -> None:
    journal = GovernedInvocationJournal(tmp_path / "invocations.jsonl", KEY)
    permit = _permit(
        journal,
        snapshot_id="snapshot_old",
        snapshot_sha256="e" * 64,
    )
    _receipt(journal, permit=permit)

    result = journal.resolve("invocation_critic_1", _expectation())

    assert result.status == "deferred_stale_snapshot"
    assert result.blockers == ("invocation_snapshot_mismatch",)


def test_arbitrary_receipt_cannot_reuse_permit_for_unapproved_model(
    tmp_path: Path,
) -> None:
    journal = GovernedInvocationJournal(tmp_path / "invocations.jsonl", KEY)
    permit = _permit(journal)
    forged = GovernedInvocationReceipt(
        receipt_id="forged_receipt",
        stage=permit.stage,
        dossier_id=permit.dossier_id,
        snapshot_id=permit.snapshot_id,
        snapshot_sha256=permit.snapshot_sha256,
        context_id=permit.context_id,
        context_receipt_sha256=permit.context_receipt_sha256,
        evidence_ids=permit.evidence_ids,
        provider="unapproved_provider",
        model="tiny-low",
        model_call_id="forged_call",
        permit_id=permit.permit_id,
        capability_contract_sha256=permit.capability_contract_sha256,
        config_revision=permit.config_revision,
        gateway_id=permit.gateway_id,
        permit_signature=permit.signature,
        status="completed",
        fallback_used=False,
        critic_status="pass",
        candidate_sha256=permit.candidate_sha256,
        created_at=NOW.isoformat(),
    )

    with pytest.raises(ValueError, match="permit"):
        journal.append(forged)


def test_expired_permit_and_stale_receipt_fail_closed(tmp_path: Path) -> None:
    journal = GovernedInvocationJournal(tmp_path / "invocations.jsonl", KEY)
    old = dt.datetime(1900, 1, 1, tzinfo=dt.UTC)
    permit = _permit(
        journal,
        context_created_at=old.isoformat(),
        issued_at=old.isoformat(),
        expires_at=(old + dt.timedelta(minutes=5)).isoformat(),
    )
    _receipt(journal, permit=permit, created_at=old.isoformat())

    result = journal.resolve(
        "invocation_critic_1",
        _expectation(
            context_created_at=old.isoformat(),
            permit_issued_at=old.isoformat(),
            permit_expires_at=(old + dt.timedelta(minutes=5)).isoformat(),
            validated_at=NOW.isoformat(),
        ),
    )

    assert result.status == "blocked_unverified_invocation"
    assert result.blockers == ("invocation_permit_expired",)
