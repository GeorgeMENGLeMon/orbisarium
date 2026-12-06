from __future__ import annotations

import sqlite3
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


def test_backup_systemd_unit_requires_runtime_mount_and_uses_idle_io() -> None:
    unit = (Path(__file__).parents[1] / "systemd/getinfo-backup.service").read_text(
        encoding="utf-8"
    )

    assert "RequiresMountsFor=/opt/getinformation" in unit
    assert "IOSchedulingClass=idle" in unit
    assert "TimeoutStartSec=12h" in unit
