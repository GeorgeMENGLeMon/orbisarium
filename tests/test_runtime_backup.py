from __future__ import annotations

import sqlite3
import subprocess
import sys
import tarfile
from collections import namedtuple
from pathlib import Path

import pytest

from getinfo.runtime.backup import BackupCapacityError, run_runtime_backup
from getinfo.storage.sqlite_capsule import init_sqlite


def test_run_runtime_backup_exports_portable_bundle_with_runtime_state(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    state_db = runtime / "data" / "runtime.sqlite"
    (repo / "config").mkdir(parents=True)
    (repo / "contracts").mkdir(parents=True)
    (repo / "systemd").mkdir(parents=True)
    (repo / "config" / "sources-registry.yaml").write_text('{"sources":[]}', encoding="utf-8")
    (repo / "contracts" / "daily-heavy-intelligence.yaml").write_text('{"id":"daily_heavy"}', encoding="utf-8")
    (runtime / "artifacts" / "reports").mkdir(parents=True)
    (runtime / "artifacts" / "reports" / "daily.md").write_text("# Daily\n", encoding="utf-8")
    receipt = runtime / "artifacts" / "runs" / "run-1" / "agent-primary-results" / "ctx-private" / "attempt-1.json"
    receipt.parent.mkdir(parents=True)
    receipt.write_text('{"privacy_scope":"private_personalized"}', encoding="utf-8")
    init_sqlite(state_db)
    with sqlite3.connect(state_db) as conn:
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, task_type, status, priority, privacy_scope, query, rationale, task_json, created_at, updated_at)
            VALUES
              ('task_backup', 'topic_backup', 'paper_lineage_search', 'candidate', 'p0', 'public',
               'backup query', 'must survive backups', '{}', '2026-06-11T00:00:00Z', '2026-06-11T00:00:00Z')
            """
        )
        conn.commit()

    result = run_runtime_backup(
        profile_name="vps_public",
        env={
            "GETINFO_HOME": str(runtime),
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "GETINFO_RUNTIME_STATE_DB": str(state_db),
        },
        repo_root=repo,
        include_postgres_dump=False,
        timestamp="20260611T010203Z",
    )

    bundle = Path(result["bundle_path"])
    assert bundle == runtime / "backups" / "runtime-bundles" / "getinformation-runtime-20260611T010203Z.tar.gz"
    assert bundle.exists()
    assert result["sqlite_runtime_state"] is True
    assert result["remote_copy"]["status"] == "skipped_no_remote"
    with tarfile.open(bundle, "r:gz") as archive:
        names = set(archive.getnames())
    assert "runtime/database/runtime.sqlite" in names
    assert "runtime/artifacts/reports/daily.md" in names
    assert all("secrets" not in name for name in names)
    assert all("agent-primary-results" not in name for name in names)


def test_runtime_backup_fails_before_writing_when_capacity_is_insufficient(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (repo / "config").mkdir(parents=True)
    (repo / "config/settings.yaml").write_text("mode: capacity-test\n", encoding="utf-8")
    (runtime / "artifacts/runs/run-1").mkdir(parents=True)
    (runtime / "artifacts/runs/run-1/large.bin").write_bytes(b"x" * 1024)
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(
        "getinfo.runtime.backup.shutil.disk_usage",
        lambda path: usage(total=2048, used=2048, free=0),
    )

    with pytest.raises(BackupCapacityError, match="insufficient free space"):
        run_runtime_backup(
            profile_name="portable_pc",
            env={
                "GETINFO_HOME": str(runtime),
                "GETINFO_RUNTIME_PROFILE": "portable_pc",
                "GETINFO_BACKUP_MIN_FREE_BYTES": "1",
            },
            repo_root=repo,
            include_postgres_dump=False,
        )

    assert not list((runtime / "backups/runtime-bundles").glob("*.tar.gz"))


def test_production_backup_fails_closed_without_database_url(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (repo / "config").mkdir(parents=True)
    (repo / "config/settings.yaml").write_text("mode: production\n", encoding="utf-8")

    with pytest.raises(RuntimeError, match="database URL"):
        run_runtime_backup(
            profile_name="vps_public",
            env={
                "GETINFO_HOME": str(runtime),
                "GETINFO_RUNTIME_PROFILE": "vps_public",
                "GETINFO_BACKUP_MIN_FREE_BYTES": "1",
            },
            repo_root=repo,
        )

    assert not list((runtime / "backups/runtime-bundles").glob("*.tar.gz"))


def test_production_backup_fails_closed_without_pg_dump(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (repo / "config").mkdir(parents=True)
    (repo / "config/settings.yaml").write_text("mode: production\n", encoding="utf-8")
    monkeypatch.setattr("getinfo.runtime.bundle.shutil.which", lambda command: None)

    with pytest.raises(RuntimeError, match="pg_dump"):
        run_runtime_backup(
            profile_name="vps_public",
            env={
                "GETINFO_HOME": str(runtime),
                "GETINFO_RUNTIME_PROFILE": "vps_public",
                "GETINFO_DATABASE_URL": "postgresql://backup.invalid/getinformation",
                "GETINFO_BACKUP_MIN_FREE_BYTES": "1",
            },
            repo_root=repo,
        )

    assert not list((runtime / "backups/runtime-bundles").glob("*.tar.gz"))


def test_production_backup_writes_custom_postgres_dump(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (repo / "config").mkdir(parents=True)
    (repo / "config/settings.yaml").write_text("mode: production\n", encoding="utf-8")
    commands: list[list[str]] = []
    monkeypatch.setattr(
        "getinfo.runtime.bundle.shutil.which",
        lambda command: f"/fake/{command}",
    )

    def fake_run(command, **kwargs):
        commands.append(command)
        output = Path(command[command.index("--file") + 1])
        output.write_bytes(b"PGDMP fixture")
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr("getinfo.runtime.bundle.subprocess.run", fake_run)

    result = run_runtime_backup(
        profile_name="vps_public",
        env={
            "GETINFO_HOME": str(runtime),
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "GETINFO_DATABASE_URL": "postgresql://backup.invalid/getinformation",
            "GETINFO_BACKUP_MIN_FREE_BYTES": "1",
        },
        repo_root=repo,
    )

    assert result["postgres_dump"] is True
    assert commands[0][0] == "pg_dump"
    assert "--format=custom" in commands[0]
    assert commands[0][-1] == "postgresql://backup.invalid/getinformation"
    with tarfile.open(result["bundle_path"], "r:gz") as archive:
        assert "runtime/database/postgres.dump" in archive.getnames()


def test_production_backup_propagates_pg_dump_command_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (repo / "config").mkdir(parents=True)
    (repo / "config/settings.yaml").write_text("mode: production\n", encoding="utf-8")
    monkeypatch.setattr(
        "getinfo.runtime.bundle.shutil.which",
        lambda command: f"/fake/{command}",
    )

    def fail_run(command, **kwargs):
        raise subprocess.CalledProcessError(2, command)

    monkeypatch.setattr("getinfo.runtime.bundle.subprocess.run", fail_run)

    with pytest.raises(RuntimeError, match="pg_dump failed"):
        run_runtime_backup(
            profile_name="vps_public",
            env={
                "GETINFO_HOME": str(runtime),
                "GETINFO_RUNTIME_PROFILE": "vps_public",
                "GETINFO_DATABASE_URL": "postgresql://backup.invalid/getinformation",
                "GETINFO_BACKUP_MIN_FREE_BYTES": "1",
            },
            repo_root=repo,
        )

    assert not list((runtime / "backups/runtime-bundles").glob("*.tar.gz"))


def test_backup_script_exits_nonzero_when_production_dump_has_no_url(
    tmp_path: Path,
) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    result = subprocess.run(
        [
            sys.executable,
            "scripts/backup_runtime.py",
            "--profile",
            "vps_public",
            "--repo-root",
            str(repo),
            "--output-dir",
            str(tmp_path / "backups"),
        ],
        cwd=repo,
        env={
            "GETINFO_HOME": str(runtime),
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "GETINFO_BACKUP_MIN_FREE_BYTES": "1",
            "HOME": str(tmp_path),
            "PATH": "/usr/bin:/bin",
        },
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode != 0
    assert "postgresql://" not in result.stderr


def test_backup_systemd_unit_requires_runtime_mount_and_uses_idle_io() -> None:
    unit = (Path(__file__).parents[1] / "systemd/getinfo-backup.service").read_text(
        encoding="utf-8"
    )

    assert "RequiresMountsFor=/opt/getinformation" in unit
    assert "IOSchedulingClass=idle" in unit
    assert "TimeoutStartSec=12h" in unit
