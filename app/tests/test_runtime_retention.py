from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from getinfo.runtime.retention import (
    MissingApprovalReceipt,
    RetentionPolicy,
    build_retention_plan,
    execute_retention_plan,
    write_retention_plan,
)


@pytest.fixture
def valid_approval_receipt(tmp_path: Path) -> Path:
    path = tmp_path / "approval.json"
    path.write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "approved": True,
                "planSha256": "placeholder",
                "manifestSha256": "e" * 64,
                "recoveryProofSha256": "a" * 64,
                "approvedActionIds": [],
                "approvedBy": "George",
                "approvedAt": "2026-07-10T00:00:00+00:00",
                "expiresAt": "2026-07-10T02:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )
    return path


def _manifest(root: Path) -> dict[str, object]:
    return {
        "schema_version": 1,
        "status": "pass",
        "created_at": "2026-07-10T00:00:00+00:00",
        "roots": {"repo": str(root)},
        "summary": {"item_count": 5, "error_count": 0},
        "items": [
            {
                "path": "artifacts/private-social-full-crawl/raw.json",
                "retention_class": "immutable_evidence",
                "size_bytes": 100,
                "mtime_ns": 1,
                "sha256": "a" * 64,
                "kind": "file",
            },
            {
                "path": "artifacts/runs/2026-06-01/run-a/run.sqlite",
                "retention_class": "reproducible_run",
                "size_bytes": 1000,
                "mtime_ns": 1,
                "sha256": "b" * 64,
                "kind": "file",
            },
            {
                "path": "artifacts/runs/2026-06-02/run-b/run.sqlite",
                "retention_class": "reproducible_run",
                "size_bytes": 1000,
                "mtime_ns": 2,
                "sha256": "b" * 64,
                "kind": "file",
            },
            {
                "path": "artifacts/runs/2026-07-10/test_run/run.sqlite",
                "retention_class": "ephemeral",
                "size_bytes": 2000,
                "mtime_ns": 3,
                "sha256": "c" * 64,
                "kind": "file",
            },
            {
                "path": "data/runtime.sqlite",
                "retention_class": "runtime_state",
                "size_bytes": 5000,
                "mtime_ns": 4,
                "sha256": "d" * 64,
                "kind": "file",
            },
        ],
    }


def test_retention_never_deletes_immutable_or_runtime_state(tmp_path: Path) -> None:
    plan = build_retention_plan(
        tmp_path,
        RetentionPolicy(keep_daily_runs_days=7, keep_runtime_bundles=2),
        manifest=_manifest(tmp_path),
        now=datetime(2026, 7, 10, tzinfo=UTC),
    )

    protected = {
        item.path: item.action
        for item in plan.items
        if item.retention_class in {"immutable_evidence", "runtime_state"}
    }
    assert protected == {
        "artifacts/private-social-full-crawl/raw.json": "keep_online",
        "data/runtime.sqlite": "keep_online",
    }


def test_retention_marks_only_verified_duplicate_and_ephemeral_files_for_deletion(
    tmp_path: Path,
) -> None:
    plan = build_retention_plan(
        tmp_path,
        RetentionPolicy(keep_daily_runs_days=7),
        manifest=_manifest(tmp_path),
        now=datetime(2026, 7, 10, tzinfo=UTC),
    )

    delete_items = [item for item in plan.items if item.action == "delete_after_approval"]
    assert {item.path for item in delete_items} == {
        "artifacts/runs/2026-06-01/run-a/run.sqlite",
        "artifacts/runs/2026-07-10/test_run/run.sqlite",
    }
    assert all(item.sha256 and len(item.sha256) == 64 for item in delete_items)
    assert plan.reclaimable_bytes == 3000


def test_retention_rejects_incomplete_manifest(tmp_path: Path) -> None:
    manifest = _manifest(tmp_path)
    manifest["status"] = "completed_with_gaps"

    with pytest.raises(ValueError, match="complete recovery manifest"):
        build_retention_plan(tmp_path, RetentionPolicy(), manifest=manifest)


def test_execute_retention_plan_requires_approval(tmp_path: Path) -> None:
    plan = build_retention_plan(tmp_path, RetentionPolicy(), manifest=_manifest(tmp_path))
    plan_path = write_retention_plan(plan, tmp_path / "plan.json")

    with pytest.raises(MissingApprovalReceipt):
        execute_retention_plan(plan_path, tmp_path / "missing-approval.json")


def test_execute_retention_plan_invokes_only_approved_actions(
    tmp_path: Path,
    valid_approval_receipt: Path,
) -> None:
    plan = build_retention_plan(tmp_path, RetentionPolicy(), manifest=_manifest(tmp_path))
    plan_path = write_retention_plan(plan, tmp_path / "plan.json")
    approval = json.loads(valid_approval_receipt.read_text(encoding="utf-8"))
    approval["planSha256"] = plan.plan_sha256
    approval["manifestSha256"] = plan.manifest_sha256
    approved_id = next(item.id for item in plan.items if item.action == "delete_after_approval")
    approval["approvedActionIds"] = [approved_id]
    proof_path = tmp_path / "proof.json"
    proof_path.write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "pass",
                "planSha256": plan.plan_sha256,
                "manifestSha256": plan.manifest_sha256,
                "restoreTest": {"status": "pass", "target": "verified-off-host"},
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    approval["recoveryProofPath"] = str(proof_path)
    approval["recoveryProofSha256"] = hashlib.sha256(proof_path.read_bytes()).hexdigest()
    valid_approval_receipt.write_text(json.dumps(approval), encoding="utf-8")
    executed: list[str] = []

    result = execute_retention_plan(
        plan_path,
        valid_approval_receipt,
        executor=lambda item, root: executed.append(item.id),
        now=datetime(2026, 7, 10, 1, tzinfo=UTC),
    )

    assert result["status"] == "pass"
    assert executed == [approved_id]


def test_local_execution_preflights_every_action_before_deleting(tmp_path: Path) -> None:
    manifest = _manifest(tmp_path)
    first = tmp_path / "artifacts/runs/2026-07-10/test_alpha/run.sqlite"
    second = tmp_path / "artifacts/runs/2026-07-10/test_beta/run.sqlite"
    first.parent.mkdir(parents=True)
    second.parent.mkdir(parents=True)
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    manifest["items"] = [
        {
            "path": path.relative_to(tmp_path).as_posix(),
            "retention_class": "ephemeral",
            "size_bytes": path.stat().st_size,
            "mtime_ns": path.stat().st_mtime_ns,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "kind": "file",
        }
        for path in (first, second)
    ]
    manifest["summary"] = {"item_count": 2, "error_count": 0}
    plan = build_retention_plan(tmp_path, RetentionPolicy(), manifest=manifest)
    plan_path = write_retention_plan(plan, tmp_path / "plan.json")
    delete_ids = [item.id for item in plan.items if item.action == "delete_after_approval"]
    proof_path = tmp_path / "proof.json"
    proof_path.write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "status": "pass",
                "planSha256": plan.plan_sha256,
                "manifestSha256": plan.manifest_sha256,
                "restoreTest": {"status": "pass", "target": "verified-off-host"},
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    approval_path = tmp_path / "approval.json"
    approval_path.write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "approved": True,
                "planSha256": plan.plan_sha256,
                "manifestSha256": plan.manifest_sha256,
                "recoveryProofSha256": hashlib.sha256(proof_path.read_bytes()).hexdigest(),
                "recoveryProofPath": str(proof_path),
                "approvedActionIds": delete_ids,
                "approvedBy": "George",
                "approvedAt": "2026-07-10T00:00:00+00:00",
                "expiresAt": "2026-07-10T02:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )
    second.write_bytes(b"changed after approval")

    with pytest.raises(Exception, match="size changed"):
        execute_retention_plan(
            plan_path,
            approval_path,
            now=datetime(2026, 7, 10, 1, tzinfo=UTC),
        )

    assert first.exists(), "no action may execute until every approved target passes preflight"
