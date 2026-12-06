from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.runtime.backup import run_runtime_backup
from getinfo.runtime.restore import run_runtime_restore
from getinfo.storage.sqlite_capsule import init_sqlite


def test_run_runtime_restore_imports_backup_bundle_without_secrets(tmp_path: Path) -> None:
    source_repo = tmp_path / "source_repo"
    source_runtime = tmp_path / "source_runtime"
    source_state = source_runtime / "data" / "runtime.sqlite"
    target_repo = tmp_path / "target_repo"
    target_runtime = tmp_path / "target_runtime"
    target_state = target_runtime / "data" / "runtime.sqlite"
    (source_repo / "config").mkdir(parents=True)
    (source_repo / "contracts").mkdir(parents=True)
    (source_repo / "systemd").mkdir(parents=True)
    (source_repo / "config" / "sources-registry.yaml").write_text('{"sources":[]}', encoding="utf-8")
    (source_repo / "contracts" / "daily-heavy-intelligence.yaml").write_text('{"id":"daily_heavy"}', encoding="utf-8")
    (source_runtime / "artifacts" / "reports").mkdir(parents=True)
    (source_runtime / "artifacts" / "reports" / "daily.md").write_text("# Daily\n", encoding="utf-8")
    (source_runtime / "secrets" / "env").mkdir(parents=True)
    (source_runtime / "secrets" / "env" / "getinformation.env").write_text("CPA_API_KEY=do-not-copy\n", encoding="utf-8")
    init_sqlite(source_state)
    with sqlite3.connect(source_state) as conn:
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, task_type, status, priority, privacy_scope, query, rationale, task_json, created_at, updated_at)
            VALUES
              ('task_restore', 'topic_restore', 'paper_lineage_search', 'candidate', 'p0', 'public',
               'restore query', 'must survive restore', '{}', '2026-06-11T00:00:00Z', '2026-06-11T00:00:00Z')
            """
        )
        conn.commit()
    backup = run_runtime_backup(
        profile_name="vps_public",
        env={
            "GETINFO_HOME": str(source_runtime),
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "GETINFO_RUNTIME_STATE_DB": str(source_state),
        },
        repo_root=source_repo,
        timestamp="20260611T020304Z",
    )

    restored = run_runtime_restore(
        bundle_path=backup["bundle_path"],
        profile_name="vps_public",
        env={
            "GETINFO_HOME": str(target_runtime),
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "GETINFO_RUNTIME_STATE_DB": str(target_state),
        },
        repo_root=target_repo,
        timestamp="2026-06-11T03:04:05Z",
    )

    assert "runtime" in restored["restored"]
    assert "sqlite_runtime_state" in restored["restored"]
    assert (target_repo / "config" / "sources-registry.yaml").exists()
    assert (target_runtime / "artifacts" / "reports" / "daily.md").exists()
    env_text = (target_runtime / "secrets" / "env" / "getinformation.env").read_text(encoding="utf-8")
    assert "CPA_API_KEY" not in env_text
    assert "do-not-copy" not in env_text
    with sqlite3.connect(target_state) as conn:
        row = conn.execute("SELECT status FROM exploration_tasks WHERE id='task_restore'").fetchone()
    assert row is not None
    assert row[0] == "candidate"
    artifact = target_runtime / "artifacts" / "deployment" / "restore-acceptance-20260611T030405Z.json"
    assert artifact.exists()
    payload = json.loads(artifact.read_text(encoding="utf-8"))
    assert payload["status"] == "pass"
    assert payload["profile"] == "vps_public"
    assert payload["restoreMode"] == "portable_runtime_bundle"
    assert payload["sqliteRuntimeStateRestored"] is True
