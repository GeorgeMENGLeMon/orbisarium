from __future__ import annotations

import json
import sqlite3
import tarfile
from pathlib import Path

from getinfo.runtime.bundle import export_runtime_bundle
from getinfo.runtime.recovery_verifier import verify_recovery_bundle
from getinfo.runtime.retention import (
    RetentionPolicy,
    build_retention_plan,
    write_retention_plan,
)


def _plan(tmp_path: Path) -> Path:
    runtime = tmp_path / "source-runtime"
    manifest = {
        "status": "pass",
        "summary": {"error_count": 0},
        "items": [],
    }
    return write_retention_plan(
        build_retention_plan(runtime, RetentionPolicy(), manifest=manifest),
        tmp_path / "retention-plan.json",
    )


def _bundle(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    runtime = tmp_path / "source-runtime"
    (repo / "config").mkdir(parents=True)
    (repo / "config/settings.yaml").write_text("mode: test\n", encoding="utf-8")
    state = runtime / "data/runtime.sqlite"
    state.parent.mkdir(parents=True)
    with sqlite3.connect(state) as connection:
        connection.execute("CREATE TABLE evidence(id TEXT PRIMARY KEY, body TEXT NOT NULL)")
        connection.execute("INSERT INTO evidence VALUES ('ev-1', 'grounded')")
        connection.commit()
    return Path(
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


def test_recovery_verifier_performs_full_checksum_and_sqlite_restore(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    bundle = _bundle(tmp_path)

    result = verify_recovery_bundle(
        bundle,
        plan,
        restore_target=tmp_path / "restore-target",
        require_postgres=False,
    )

    assert result["status"] == "pass"
    assert result["integrity"]["status"] == "pass"
    assert result["restoreTest"]["status"] == "pass"
    assert result["restoreTest"]["sqliteIntegrity"] == "pass"
    restored_sqlite = Path(result["restoreTest"]["target"]) / "runtime/database/runtime.sqlite"
    with sqlite3.connect(restored_sqlite) as connection:
        assert connection.execute("SELECT body FROM evidence WHERE id='ev-1'").fetchone()[0] == "grounded"
    plan_payload = json.loads(plan.read_text(encoding="utf-8"))
    assert result["planSha256"] == plan_payload["planSha256"]
    assert result["manifestSha256"] == plan_payload["manifestSha256"]


def test_recovery_verifier_extracts_directly_to_declared_restore_target(
    tmp_path: Path, monkeypatch
) -> None:
    bundle = _bundle(tmp_path)
    plan = _plan(tmp_path)
    monkeypatch.setattr(
        "getinfo.runtime.bundle.tempfile.TemporaryDirectory",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("recovery proof must not expand the bundle into system temp first")
        ),
    )

    result = verify_recovery_bundle(
        bundle,
        plan,
        restore_target=tmp_path / "restore-target",
        require_postgres=False,
    )

    assert result["status"] == "pass"


def test_recovery_verifier_blocks_legacy_bundle_without_checksums(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    legacy = tmp_path / "legacy.tar.gz"
    legacy_stage = tmp_path / "legacy-stage"
    legacy_stage.mkdir()
    (legacy_stage / "manifest.json").write_text(
        json.dumps({"schema_version": 1, "postgres_dump": False}),
        encoding="utf-8",
    )
    with tarfile.open(legacy, "w:gz") as archive:
        archive.add(legacy_stage / "manifest.json", arcname="manifest.json")

    result = verify_recovery_bundle(
        legacy,
        plan,
        restore_target=tmp_path / "restore-target",
        require_postgres=False,
    )

    assert result["status"] == "blocked"
    assert result["restoreTest"]["status"] == "blocked"
    assert "checksums.json" in result["blockedReason"]


def test_recovery_verifier_requires_real_postgres_restore_when_requested(tmp_path: Path) -> None:
    result = verify_recovery_bundle(
        _bundle(tmp_path),
        _plan(tmp_path),
        restore_target=tmp_path / "restore-target",
        require_postgres=True,
    )

    assert result["status"] == "blocked"
    assert result["restoreTest"]["postgresRestore"] == "blocked_missing_dump"
