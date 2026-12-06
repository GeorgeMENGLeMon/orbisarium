from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

from getinfo.runtime.retention import canonical_payload_sha256


class ApprovalValidationError(RuntimeError):
    pass


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ApprovalValidationError("Approval timestamps must include a timezone")
    return parsed.astimezone(UTC)


def _load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ApprovalValidationError(f"Expected an object in {path}")
    return payload


def _validate_recovery_proof(
    proof: dict[str, Any],
    *,
    plan_sha: str,
    manifest_sha: str,
) -> None:
    if proof.get("status") != "pass":
        raise ApprovalValidationError("Recovery proof is not complete")
    if proof.get("planSha256") != plan_sha or proof.get("manifestSha256") != manifest_sha:
        raise ApprovalValidationError("Recovery proof does not match plan and manifest")
    restore = proof.get("restoreTest")
    if not isinstance(restore, dict) or restore.get("status") != "pass":
        raise ApprovalValidationError("Recovery proof restore test did not pass")
    if not restore.get("target"):
        raise ApprovalValidationError("Recovery proof has no verified restore target")


def create_approval_receipt(
    plan_path: Path,
    recovery_proof_path: Path,
    *,
    approved_action_ids: Iterable[str],
    approved_by: str,
    confirmed_plan_sha: str,
    now: datetime | None = None,
    expires_at: datetime | None = None,
) -> dict[str, Any]:
    plan_file = Path(plan_path).expanduser().resolve()
    proof_file = Path(recovery_proof_path).expanduser().resolve()
    plan = _load_json(plan_file)
    proof = _load_json(proof_file)
    calculated_plan_sha = canonical_payload_sha256(plan, omit="planSha256")
    if plan.get("planSha256") != calculated_plan_sha:
        raise ApprovalValidationError("Stored plan hash does not match plan content")
    if confirmed_plan_sha != calculated_plan_sha:
        raise ApprovalValidationError("Confirmed plan hash does not match plan content")
    manifest_sha = str(plan.get("manifestSha256", ""))
    _validate_recovery_proof(proof, plan_sha=calculated_plan_sha, manifest_sha=manifest_sha)
    action_map = {str(item["id"]): item for item in plan.get("items", [])}
    actions = sorted(set(approved_action_ids))
    if not actions:
        raise ApprovalValidationError("At least one exact action must be approved")
    unknown = [action_id for action_id in actions if action_id not in action_map]
    if unknown:
        raise ApprovalValidationError(f"Unknown retention action: {unknown[0]}")
    invalid = [
        action_id
        for action_id in actions
        if action_map[action_id].get("action") != "delete_after_approval"
    ]
    if invalid:
        raise ApprovalValidationError(f"Retention action is not approvable: {invalid[0]}")
    approved_at = (now or datetime.now(UTC)).astimezone(UTC)
    expiry = (expires_at or approved_at + timedelta(hours=2)).astimezone(UTC)
    if expiry <= approved_at or expiry - approved_at > timedelta(hours=2):
        raise ApprovalValidationError("Approval expiry must be within two hours")
    if not approved_by.strip():
        raise ApprovalValidationError("approved_by is required")
    proof_sha = hashlib.sha256(proof_file.read_bytes()).hexdigest()
    return {
        "schemaVersion": 1,
        "approved": True,
        "planSha256": calculated_plan_sha,
        "manifestSha256": manifest_sha,
        "recoveryProofSha256": proof_sha,
        "recoveryProofPath": str(proof_file),
        "approvedActionIds": actions,
        "approvedBy": approved_by.strip(),
        "approvedAt": approved_at.isoformat(),
        "expiresAt": expiry.isoformat(),
    }


def validate_approval_receipt(
    receipt: dict[str, Any],
    plan: dict[str, Any],
    recovery_proof: dict[str, Any],
    *,
    proof_sha256: str,
    now: datetime | None = None,
) -> None:
    if receipt.get("approved") is not True:
        raise ApprovalValidationError("Retention receipt is not approved")
    calculated_plan_sha = canonical_payload_sha256(plan, omit="planSha256")
    if plan.get("planSha256") != calculated_plan_sha or receipt.get("planSha256") != calculated_plan_sha:
        raise ApprovalValidationError("Approval plan hash mismatch")
    manifest_sha = str(plan.get("manifestSha256", ""))
    if receipt.get("manifestSha256") != manifest_sha:
        raise ApprovalValidationError("Approval manifest hash mismatch")
    if receipt.get("recoveryProofSha256") != proof_sha256:
        raise ApprovalValidationError("Approval recovery proof hash mismatch")
    _validate_recovery_proof(
        recovery_proof,
        plan_sha=calculated_plan_sha,
        manifest_sha=manifest_sha,
    )
    approved_at = _parse_time(str(receipt.get("approvedAt", "")))
    expires_at = _parse_time(str(receipt.get("expiresAt", "")))
    current = (now or datetime.now(UTC)).astimezone(UTC)
    if expires_at <= current:
        raise ApprovalValidationError("Approval receipt expired")
    if expires_at <= approved_at or expires_at - approved_at > timedelta(hours=2):
        raise ApprovalValidationError("Approval expiry exceeds two-hour policy")
    action_map = {str(item["id"]): item for item in plan.get("items", [])}
    actions = receipt.get("approvedActionIds")
    if not isinstance(actions, list) or not actions:
        raise ApprovalValidationError("Approval contains no actions")
    for action_id in actions:
        item = action_map.get(str(action_id))
        if item is None or item.get("action") != "delete_after_approval":
            raise ApprovalValidationError(f"Approval contains unauthorized action: {action_id}")
