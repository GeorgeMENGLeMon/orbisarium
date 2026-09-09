from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Literal


RetentionAction = Literal[
    "keep_online",
    "compact",
    "archive",
    "delete_after_approval",
    "quarantine",
]


class MissingApprovalReceipt(RuntimeError):
    pass


class RetentionExecutionError(RuntimeError):
    pass


@dataclass(frozen=True)
class RetentionPolicy:
    keep_daily_runs_days: int = 7
    keep_weekly_capsules: int = 8
    keep_runtime_bundles: int = 2
    keep_monthly_bundles: int = 6
    disk_warning_percent: int = 70
    disk_critical_percent: int = 85


@dataclass(frozen=True)
class RetentionItem:
    id: str
    path: str
    retention_class: str
    action: RetentionAction
    size_bytes: int
    mtime_ns: int | None
    sha256: str | None
    reason: str


@dataclass(frozen=True)
class RetentionPlan:
    runtime_root: str
    manifest_sha256: str
    created_at: str
    policy: RetentionPolicy
    items: tuple[RetentionItem, ...]
    plan_sha256: str

    @property
    def reclaimable_bytes(self) -> int:
        return sum(item.size_bytes for item in self.items if item.action == "delete_after_approval")

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": 1,
            "runtimeRoot": self.runtime_root,
            "manifestSha256": self.manifest_sha256,
            "createdAt": self.created_at,
            "policy": asdict(self.policy),
            "items": [
                {
                    "id": item.id,
                    "path": item.path,
                    "retentionClass": item.retention_class,
                    "action": item.action,
                    "sizeBytes": item.size_bytes,
                    "mtimeNs": item.mtime_ns,
                    "sha256": item.sha256,
                    "reason": item.reason,
                }
                for item in self.items
            ],
            "reclaimableBytes": self.reclaimable_bytes,
            "planSha256": self.plan_sha256,
        }


def canonical_payload_sha256(payload: dict[str, Any], *, omit: str | None = None) -> str:
    normalized = {key: value for key, value in payload.items() if key != omit}
    encoded = json.dumps(
        normalized,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _action_id(path: str, action: str, sha256: str | None) -> str:
    value = f"{action}\0{path}\0{sha256 or ''}".encode("utf-8")
    return hashlib.sha256(value).hexdigest()[:24]


def _decision(
    item: dict[str, Any],
    *,
    duplicate_keep_paths: set[str],
    duplicate_delete_paths: set[str],
    retained_bundle_paths: set[str],
) -> tuple[RetentionAction, str]:
    path = str(item.get("path", ""))
    retention_class = str(item.get("retention_class", "artifact_unreviewed"))
    digest = item.get("sha256")
    if retention_class in {
        "secret_excluded",
        "immutable_evidence",
        "active_research",
        "runtime_state",
    }:
        return "keep_online", f"protected:{retention_class}"
    if path in retained_bundle_paths:
        return "keep_online", "retained_recent_bundle"
    if path in duplicate_delete_paths and isinstance(digest, str) and len(digest) == 64:
        return "delete_after_approval", "verified_duplicate"
    if path in duplicate_keep_paths:
        return "keep_online", "duplicate_representative"
    if retention_class == "ephemeral" and isinstance(digest, str) and len(digest) == 64:
        return "delete_after_approval", "rebuildable_ephemeral"
    if retention_class in {"reproducible_run", "retained_backup"}:
        return "archive", f"historical:{retention_class}"
    return "quarantine", f"manual_review:{retention_class}"


def build_retention_plan(
    runtime_root: Path,
    policy: RetentionPolicy,
    *,
    manifest: dict[str, Any],
    now: datetime | None = None,
) -> RetentionPlan:
    if manifest.get("status") != "pass" or int(manifest.get("summary", {}).get("error_count", 0)):
        raise ValueError("A complete recovery manifest is required before retention planning")
    root = Path(runtime_root).expanduser().resolve()
    current = (now or datetime.now(UTC)).astimezone(UTC)
    entries = [item for item in manifest.get("items", []) if item.get("kind", "file") == "file"]

    by_digest: dict[str, list[dict[str, Any]]] = {}
    for item in entries:
        digest = item.get("sha256")
        if isinstance(digest, str) and len(digest) == 64:
            by_digest.setdefault(digest, []).append(item)
    duplicate_keep_paths: set[str] = set()
    duplicate_delete_paths: set[str] = set()
    for group in by_digest.values():
        if len(group) < 2:
            continue
        ordered = sorted(
            group,
            key=lambda item: (int(item.get("mtime_ns") or 0), str(item.get("path", ""))),
            reverse=True,
        )
        duplicate_keep_paths.add(str(ordered[0]["path"]))
        duplicate_delete_paths.update(str(item["path"]) for item in ordered[1:])

    bundle_entries = sorted(
        [item for item in entries if item.get("retention_class") == "retained_backup"],
        key=lambda item: (int(item.get("mtime_ns") or 0), str(item.get("path", ""))),
        reverse=True,
    )
    retained_bundle_paths = {
        str(item["path"]) for item in bundle_entries[: max(policy.keep_runtime_bundles, 0)]
    }

    retention_items: list[RetentionItem] = []
    for raw in entries:
        path = str(raw.get("path", ""))
        candidate = Path(path)
        if candidate.is_absolute() or ".." in candidate.parts:
            action: RetentionAction = "quarantine"
            reason = "unsafe_path"
        else:
            action, reason = _decision(
                raw,
                duplicate_keep_paths=duplicate_keep_paths,
                duplicate_delete_paths=duplicate_delete_paths,
                retained_bundle_paths=retained_bundle_paths,
            )
        digest = raw.get("sha256") if isinstance(raw.get("sha256"), str) else None
        retention_items.append(
            RetentionItem(
                id=_action_id(path, action, digest),
                path=path,
                retention_class=str(raw.get("retention_class", "artifact_unreviewed")),
                action=action,
                size_bytes=int(raw.get("size_bytes") or 0),
                mtime_ns=int(raw["mtime_ns"]) if raw.get("mtime_ns") is not None else None,
                sha256=digest,
                reason=reason,
            )
        )
    retention_items.sort(key=lambda item: item.path)
    manifest_sha = canonical_payload_sha256(manifest, omit="manifestSha256")
    unsigned = {
        "schemaVersion": 1,
        "runtimeRoot": str(root),
        "manifestSha256": manifest_sha,
        "createdAt": current.isoformat(),
        "policy": asdict(policy),
        "items": [
            {
                "id": item.id,
                "path": item.path,
                "retentionClass": item.retention_class,
                "action": item.action,
                "sizeBytes": item.size_bytes,
                "mtimeNs": item.mtime_ns,
                "sha256": item.sha256,
                "reason": item.reason,
            }
            for item in retention_items
        ],
        "reclaimableBytes": sum(
            item.size_bytes for item in retention_items if item.action == "delete_after_approval"
        ),
    }
    plan_sha = canonical_payload_sha256(unsigned)
    return RetentionPlan(
        runtime_root=str(root),
        manifest_sha256=manifest_sha,
        created_at=current.isoformat(),
        policy=policy,
        items=tuple(retention_items),
        plan_sha256=plan_sha,
    )


def write_retention_plan(plan: RetentionPlan, output_path: Path) -> Path:
    output = Path(output_path).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(plan.to_dict(), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return output


def _load_plan(path: Path) -> RetentionPlan:
    payload = json.loads(path.read_text(encoding="utf-8"))
    expected = canonical_payload_sha256(payload, omit="planSha256")
    if payload.get("planSha256") != expected:
        raise RetentionExecutionError("Retention plan hash mismatch")
    policy = RetentionPolicy(**payload["policy"])
    items = tuple(
        RetentionItem(
            id=item["id"],
            path=item["path"],
            retention_class=item["retentionClass"],
            action=item["action"],
            size_bytes=int(item["sizeBytes"]),
            mtime_ns=item.get("mtimeNs"),
            sha256=item.get("sha256"),
            reason=item["reason"],
        )
        for item in payload["items"]
    )
    return RetentionPlan(
        runtime_root=payload["runtimeRoot"],
        manifest_sha256=payload["manifestSha256"],
        created_at=payload["createdAt"],
        policy=policy,
        items=items,
        plan_sha256=payload["planSha256"],
    )


def _validate_local_delete(item: RetentionItem, root: Path) -> Path:
    candidate = Path(item.path)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise RetentionExecutionError(f"Unsafe retention path: {item.path}")
    target = (root / candidate).resolve()
    if not target.is_relative_to(root.resolve()) or target.is_symlink() or not target.is_file():
        raise RetentionExecutionError(f"Retention target is not a safe regular file: {item.path}")
    if target.stat().st_size != item.size_bytes:
        raise RetentionExecutionError(f"Retention target size changed: {item.path}")
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    if not item.sha256 or digest != item.sha256:
        raise RetentionExecutionError(f"Retention target hash changed: {item.path}")
    return target


def _local_delete(item: RetentionItem, root: Path) -> None:
    target = _validate_local_delete(item, root)
    target.unlink()


def execute_retention_plan(
    plan_path: Path,
    approval_receipt_path: Path,
    *,
    executor: Callable[[RetentionItem, Path], None] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    plan, approved_items = load_approved_retention_actions(
        plan_path,
        approval_receipt_path,
        now=now,
    )
    by_id = {item.id: item for item in plan.items}
    executed: list[str] = []
    root = Path(plan.runtime_root)
    if executor is None:
        validated_targets = [
            (item, _validate_local_delete(item, root)) for item in approved_items
        ]
        for item, target in validated_targets:
            target.unlink()
            executed.append(item.id)
    else:
        for item in approved_items:
            executor(item, root)
            executed.append(item.id)
    return {
        "status": "pass",
        "planSha256": plan.plan_sha256,
        "executedActionIds": executed,
        "reclaimedBytes": sum(by_id[action_id].size_bytes for action_id in executed),
    }


def load_approved_retention_actions(
    plan_path: Path,
    approval_receipt_path: Path,
    *,
    now: datetime | None = None,
) -> tuple[RetentionPlan, tuple[RetentionItem, ...]]:
    """Validate immutable approval inputs and return the exact approved actions."""

    approval_path = Path(approval_receipt_path)
    if not approval_path.exists():
        raise MissingApprovalReceipt(approval_path)
    plan = _load_plan(Path(plan_path))
    receipt = json.loads(approval_path.read_text(encoding="utf-8"))
    proof_path = Path(str(receipt.get("recoveryProofPath", "")))
    if not proof_path.is_file():
        raise RetentionExecutionError("Approved recovery proof file is missing")
    proof = json.loads(proof_path.read_text(encoding="utf-8"))
    proof_sha = hashlib.sha256(proof_path.read_bytes()).hexdigest()
    from getinfo.runtime.retention_approval import validate_approval_receipt

    validate_approval_receipt(
        receipt,
        plan.to_dict(),
        proof,
        proof_sha256=proof_sha,
        now=now,
    )
    by_id = {item.id: item for item in plan.items}
    return plan, tuple(by_id[action_id] for action_id in receipt["approvedActionIds"])
