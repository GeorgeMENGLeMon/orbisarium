from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

from getinfo.runtime.backup import run_runtime_backup
from getinfo.runtime.restore_acceptance import run_restore_acceptance
from getinfo.storage.sqlite_capsule import init_sqlite


def _write_source_runtime(tmp_path: Path) -> tuple[Path, Path, Path]:
    source_repo = tmp_path / "source_repo"
    source_runtime = tmp_path / "source_runtime"
    source_state = source_runtime / "data" / "runtime.sqlite"
    (source_repo / "config").mkdir(parents=True)
    (source_repo / "contracts").mkdir(parents=True)
    (source_repo / "config" / "sources-registry.yaml").write_text('{"sources":[]}', encoding="utf-8")
    (source_repo / "contracts" / "daily-heavy-intelligence.yaml").write_text('{"id":"daily_heavy"}', encoding="utf-8")
    (source_runtime / "artifacts" / "reports").mkdir(parents=True)
    (source_runtime / "artifacts" / "reports" / "daily.md").write_text("# Daily\n", encoding="utf-8")
    init_sqlite(source_state)
    with sqlite3.connect(source_state) as conn:
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, task_type, status, priority, privacy_scope, query, rationale, task_json, created_at, updated_at)
            VALUES
              ('task_restore_acceptance', 'topic_restore', 'paper_lineage_search', 'candidate', 'p0', 'public',
               'restore acceptance query', 'must survive verifier restore', '{}',
               '2026-06-11T00:00:00Z', '2026-06-11T00:00:00Z')
            """
        )
        conn.commit()
    return source_repo, source_runtime, source_state


def test_restore_acceptance_restores_bundle_in_temp_runtime_and_writes_current_artifact(tmp_path: Path) -> None:
    source_repo, source_runtime, source_state = _write_source_runtime(tmp_path)
    current_runtime = tmp_path / "current_runtime"
    current_repo = tmp_path / "current_repo"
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

    result = run_restore_acceptance(
        bundle_path=backup["bundle_path"],
        profile_name="vps_public",
        env={"GETINFO_HOME": str(current_runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        repo_root=current_repo,
        timestamp="2026-06-11T03:04:05Z",
    )

    artifact = current_runtime / "artifacts" / "deployment" / "restore-acceptance-20260611T030405Z.json"
    assert result["status"] == "pass"
    assert result["restoreMode"] == "portable_runtime_bundle"
    assert result["ephemeralRestore"] is True
    assert result["sqliteRuntimeStateRestored"] is True
    assert result["restoredReportCount"] == 1
    assert result["restoredExplorationTaskCount"] == 1
    assert artifact.exists()
    saved = json.loads(artifact.read_text(encoding="utf-8"))
    assert saved["artifactPath"] == str(artifact)


def test_restore_acceptance_script_help_bootstraps_repo_src_without_pythonpath() -> None:
    repo = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "scripts/restore_acceptance.py", "--help"],
        cwd=repo,
        env={"PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode == 0
    assert "Verify a runtime bundle restore" in result.stdout
    assert "--bundle" in result.stdout
