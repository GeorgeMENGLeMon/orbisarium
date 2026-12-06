from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from getinfo.runtime.retention_approval import (
    ApprovalValidationError,
    create_approval_receipt,
    validate_approval_receipt,
)


def _write_json(path: Path, payload: dict[str, object]) -> Path:
    path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
    return path


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _payload_sha(payload: dict[str, object]) -> str:
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@pytest.fixture
def approval_inputs(tmp_path: Path) -> tuple[Path, Path]:
    plan_payload: dict[str, object] = {
        "schemaVersion": 1,
        "manifestSha256": "e" * 64,
        "items": [
            {"id": "delete-1", "action": "delete_after_approval"},
            {"id": "keep-1", "action": "keep_online"},
        ],
    }
    plan_payload["planSha256"] = _payload_sha(plan_payload)
    plan = _write_json(tmp_path / "plan.json", plan_payload)
    proof_payload = {
        "schemaVersion": 1,
        "status": "pass",
        "planSha256": plan_payload["planSha256"],
        "manifestSha256": "e" * 64,
        "restoreTest": {"status": "pass", "target": "verified-off-host"},
    }
    proof = _write_json(tmp_path / "proof.json", proof_payload)
    return plan, proof


@pytest.fixture
def valid_approval_receipt(tmp_path: Path) -> Path:
    return _write_json(
        tmp_path / "approval.json",
        {
            "schemaVersion": 1,
            "approved": True,
            "planSha256": "placeholder",
            "manifestSha256": "e" * 64,
            "recoveryProofSha256": "placeholder",
            "approvedActionIds": [],
            "approvedBy": "George",
            "approvedAt": "2026-07-10T00:00:00+00:00",
            "expiresAt": "2026-07-10T02:00:00+00:00",
        },
    )


def test_create_approval_binds_exact_plan_proof_and_actions(
    approval_inputs: tuple[Path, Path],
) -> None:
    plan, proof = approval_inputs
    plan_sha = json.loads(plan.read_text(encoding="utf-8"))["planSha256"]
    now = datetime(2026, 7, 10, tzinfo=UTC)

    receipt = create_approval_receipt(
        plan,
        proof,
        approved_action_ids=["delete-1"],
        approved_by="George",
        confirmed_plan_sha=plan_sha,
        now=now,
        expires_at=now + timedelta(hours=2),
    )

    assert receipt["approved"] is True
    assert receipt["planSha256"] == plan_sha
    assert receipt["manifestSha256"] == "e" * 64
    assert receipt["recoveryProofSha256"] == _sha(proof)
    assert receipt["approvedActionIds"] == ["delete-1"]


def test_create_approval_rejects_non_delete_action(
    approval_inputs: tuple[Path, Path],
) -> None:
    plan, proof = approval_inputs
    plan_sha = json.loads(plan.read_text(encoding="utf-8"))["planSha256"]
    with pytest.raises(ApprovalValidationError, match="not approvable"):
        create_approval_receipt(
            plan,
            proof,
            approved_action_ids=["keep-1"],
            approved_by="George",
            confirmed_plan_sha=plan_sha,
        )


def test_create_approval_rejects_blocked_recovery_proof(
    approval_inputs: tuple[Path, Path],
) -> None:
    plan, proof = approval_inputs
    plan_sha = json.loads(plan.read_text(encoding="utf-8"))["planSha256"]
    payload = json.loads(proof.read_text(encoding="utf-8"))
    payload["restoreTest"]["status"] = "blocked"
    proof.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ApprovalValidationError, match="restore test"):
        create_approval_receipt(
            plan,
            proof,
            approved_action_ids=["delete-1"],
            approved_by="George",
            confirmed_plan_sha=plan_sha,
        )


def test_validate_approval_rejects_expiry_and_hash_mismatch(
    approval_inputs: tuple[Path, Path],
) -> None:
    plan, proof = approval_inputs
    plan_payload = json.loads(plan.read_text(encoding="utf-8"))
    receipt = {
        "schemaVersion": 1,
        "approved": True,
        "planSha256": "0" * 64,
        "manifestSha256": "e" * 64,
        "recoveryProofSha256": _sha(proof),
        "approvedActionIds": ["delete-1"],
        "approvedBy": "George",
        "approvedAt": "2026-07-10T00:00:00+00:00",
        "expiresAt": "2026-07-10T00:30:00+00:00",
    }

    with pytest.raises(ApprovalValidationError, match="plan hash"):
        validate_approval_receipt(
            receipt,
            plan_payload,
            json.loads(proof.read_text(encoding="utf-8")),
            proof_sha256=_sha(proof),
            now=datetime(2026, 7, 10, tzinfo=UTC),
        )

    receipt["planSha256"] = plan_payload["planSha256"]
    with pytest.raises(ApprovalValidationError, match="expired"):
        validate_approval_receipt(
            receipt,
            plan_payload,
            json.loads(proof.read_text(encoding="utf-8")),
            proof_sha256=_sha(proof),
            now=datetime(2026, 7, 10, 1, tzinfo=UTC),
        )
