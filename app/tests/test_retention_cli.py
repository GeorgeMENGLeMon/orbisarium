from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

from getinfo.runtime.bundle import export_runtime_bundle


ROOT = Path(__file__).parents[1]


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )


def test_retention_cli_requires_recovery_proof_and_explicit_execute(tmp_path: Path) -> None:
    runtime = tmp_path / "runtime"
    disposable = runtime / "artifacts/runs/test_cli/run.sqlite"
    disposable.parent.mkdir(parents=True)
    disposable.write_bytes(b"ephemeral run")
    manifest = {
        "status": "pass",
        "summary": {"error_count": 0},
        "items": [
            {
                "path": disposable.relative_to(runtime).as_posix(),
                "retention_class": "ephemeral",
                "size_bytes": disposable.stat().st_size,
                "mtime_ns": disposable.stat().st_mtime_ns,
                "sha256": hashlib.sha256(disposable.read_bytes()).hexdigest(),
                "kind": "file",
            }
        ],
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    plan_path = tmp_path / "retention-plan.json"
    planned = _run(
        "scripts/retention_plan.py",
        "--runtime-root",
        str(runtime),
        "--manifest",
        str(manifest_path),
        "--output",
        str(plan_path),
    )
    assert planned.returncode == 0, planned.stderr
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    action_id = plan["items"][0]["id"]
    assert plan["items"][0]["action"] == "delete_after_approval"
    assert disposable.exists()

    repo = tmp_path / "repo"
    (repo / "config").mkdir(parents=True)
    (repo / "config/settings.yaml").write_text("mode: test\n", encoding="utf-8")
    state = runtime / "data/runtime.sqlite"
    state.parent.mkdir(parents=True)
    with sqlite3.connect(state) as connection:
        connection.execute("CREATE TABLE state(id INTEGER PRIMARY KEY)")
    bundle = Path(
        export_runtime_bundle(
            env={
                "GETINFO_HOME": str(runtime),
                "GETINFO_RUNTIME_PROFILE": "portable_pc",
                "GETINFO_RUNTIME_STATE_DB": str(state),
            },
            repo_root=repo,
            output_path=tmp_path / "runtime.tar.gz",
            include_postgres_dump=False,
        )["bundle_path"]
    )
    proof_path = tmp_path / "recovery-proof.json"
    verified = _run(
        "scripts/verify_recovery_bundle.py",
        "--bundle",
        str(bundle),
        "--plan",
        str(plan_path),
        "--restore-target",
        str(tmp_path / "restore-target"),
        "--no-require-postgres",
        "--output",
        str(proof_path),
    )
    assert verified.returncode == 0, verified.stderr
    assert json.loads(proof_path.read_text(encoding="utf-8"))["status"] == "pass"

    approval_path = tmp_path / "approval.json"
    approved = _run(
        "scripts/create_retention_approval.py",
        "--plan",
        str(plan_path),
        "--recovery-proof",
        str(proof_path),
        "--action-id",
        action_id,
        "--confirmed-plan-sha",
        plan["planSha256"],
        "--approved-by",
        "test-operator",
        "--output",
        str(approval_path),
    )
    assert approved.returncode == 0, approved.stderr

    dry_run = _run(
        "scripts/retention_execute.py",
        "--plan",
        str(plan_path),
        "--approval-receipt",
        str(approval_path),
    )
    assert dry_run.returncode == 0, dry_run.stderr
    assert json.loads(dry_run.stdout)["mode"] == "approval_validated_dry_run"
    assert disposable.exists()

    executed = _run(
        "scripts/retention_execute.py",
        "--plan",
        str(plan_path),
        "--approval-receipt",
        str(approval_path),
        "--execute",
    )
    assert executed.returncode == 0, executed.stderr
    assert json.loads(executed.stdout)["status"] == "pass"
    assert not disposable.exists()
