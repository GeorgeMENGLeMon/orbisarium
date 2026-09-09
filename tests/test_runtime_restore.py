from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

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
        include_postgres_dump=False,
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


def _write_postgres_bundle(tmp_path: Path, *, dump_name: str) -> Path:
    stage = tmp_path / f"stage-{dump_name}"
    dump_path = stage / "runtime" / "database" / dump_name
    dump_path.parent.mkdir(parents=True)
    dump_path.write_bytes(b"SELECT definitely_invalid_sql;\n")
    manifest = stage / "manifest.json"
    manifest.write_text('{"schema_version": 2, "profile": "vps_public"}\n', encoding="utf-8")
    files = {}
    for path in (manifest, dump_path):
        relative = path.relative_to(stage).as_posix()
        payload = path.read_bytes()
        files[relative] = {
            "sha256": hashlib.sha256(payload).hexdigest(),
            "sizeBytes": len(payload),
        }
    (stage / "checksums.json").write_text(
        json.dumps({"schemaVersion": 1, "algorithm": "sha256", "files": files}),
        encoding="utf-8",
    )
    bundle = tmp_path / f"{dump_name}.tar.gz"
    with tarfile.open(bundle, "w:gz") as archive:
        for path in sorted(stage.rglob("*")):
            archive.add(path, arcname=path.relative_to(stage), recursive=False)
    return bundle


def test_production_restore_fails_closed_without_database_url(tmp_path: Path) -> None:
    bundle = _write_postgres_bundle(tmp_path, dump_name="postgres.dump")

    with pytest.raises(RuntimeError, match="database URL"):
        run_runtime_restore(
            bundle_path=bundle,
            profile_name="vps_public",
            env={
                "GETINFO_HOME": str(tmp_path / "runtime"),
                "GETINFO_RUNTIME_PROFILE": "vps_public",
            },
            repo_root=tmp_path / "repo",
            restore_postgres=True,
        )


@pytest.mark.parametrize(
    ("dump_name", "required_tool"),
    (("postgres.sql", "psql"), ("postgres.dump", "pg_restore")),
)
def test_production_restore_fails_closed_without_required_postgres_tool(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    dump_name: str,
    required_tool: str,
) -> None:
    bundle = _write_postgres_bundle(tmp_path, dump_name=dump_name)
    monkeypatch.setattr("getinfo.runtime.bundle.shutil.which", lambda command: None)

    with pytest.raises(RuntimeError, match=required_tool):
        run_runtime_restore(
            bundle_path=bundle,
            profile_name="vps_public",
            env={
                "GETINFO_HOME": str(tmp_path / "runtime"),
                "GETINFO_RUNTIME_PROFILE": "vps_public",
                "GETINFO_DATABASE_URL": "postgresql://restore.invalid/getinformation",
            },
            repo_root=tmp_path / "repo",
            restore_postgres=True,
        )


@pytest.mark.parametrize(
    ("dump_name", "expected_tool", "required_option"),
    (("postgres.sql", "psql", "ON_ERROR_STOP=1"), ("postgres.dump", "pg_restore", "--exit-on-error")),
)
def test_postgres_restore_uses_fail_closed_client_options(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    dump_name: str,
    expected_tool: str,
    required_option: str,
) -> None:
    bundle = _write_postgres_bundle(tmp_path, dump_name=dump_name)
    calls: list[tuple[list[str], dict[str, object]]] = []

    monkeypatch.setattr(
        "getinfo.runtime.bundle.shutil.which",
        lambda command: f"/fake/{command}",
    )

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr("getinfo.runtime.bundle.subprocess.run", fake_run)

    restored = run_runtime_restore(
        bundle_path=bundle,
        profile_name="vps_public",
        env={
            "GETINFO_HOME": str(tmp_path / "runtime"),
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "GETINFO_DATABASE_URL": "postgresql://restore.invalid/getinformation",
        },
        repo_root=tmp_path / "repo",
        restore_postgres=True,
    )

    assert restored["status"] == "pass"
    assert restored["postgres_restored"] is True
    assert calls[0][0][0] == expected_tool
    assert required_option in calls[0][0]
    assert calls[0][1]["check"] is True


@pytest.mark.parametrize("dump_name", ("postgres.sql", "postgres.dump"))
def test_postgres_restore_command_or_sql_error_does_not_write_pass_artifact(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    dump_name: str,
) -> None:
    bundle = _write_postgres_bundle(tmp_path, dump_name=dump_name)
    runtime = tmp_path / "runtime"
    monkeypatch.setattr(
        "getinfo.runtime.bundle.shutil.which",
        lambda command: f"/fake/{command}",
    )

    def fail_run(command, **kwargs):
        raise subprocess.CalledProcessError(3, command)

    monkeypatch.setattr("getinfo.runtime.bundle.subprocess.run", fail_run)

    with pytest.raises(RuntimeError, match="restore failed"):
        run_runtime_restore(
            bundle_path=bundle,
            profile_name="vps_public",
            env={
                "GETINFO_HOME": str(runtime),
                "GETINFO_RUNTIME_PROFILE": "vps_public",
                "GETINFO_DATABASE_URL": "postgresql://restore.invalid/getinformation",
            },
            repo_root=tmp_path / "repo",
            restore_postgres=True,
            timestamp="2026-06-11T03:04:05Z",
        )

    assert not (
        runtime
        / "artifacts"
        / "deployment"
        / "restore-acceptance-20260611T030405Z.json"
    ).exists()


def test_restore_script_exits_nonzero_when_postgres_restore_has_no_url(
    tmp_path: Path,
) -> None:
    repo = Path(__file__).resolve().parents[1]
    bundle = _write_postgres_bundle(tmp_path, dump_name="postgres.dump")
    result = subprocess.run(
        [
            sys.executable,
            "scripts/restore_runtime.py",
            str(bundle),
            "--profile",
            "vps_public",
            "--repo-root",
            str(tmp_path / "repo"),
            "--restore-postgres",
        ],
        cwd=repo,
        env={
            "GETINFO_HOME": str(tmp_path / "runtime"),
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "HOME": str(tmp_path),
            "PATH": "/usr/bin:/bin",
        },
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode != 0
    assert "postgresql://" not in result.stderr


def test_restore_script_exits_nonzero_when_psql_reports_sql_error(
    tmp_path: Path,
) -> None:
    repo = Path(__file__).resolve().parents[1]
    bundle = _write_postgres_bundle(tmp_path, dump_name="postgres.sql")
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_psql = fake_bin / "psql"
    fake_psql.write_text("#!/bin/sh\nexit 3\n", encoding="utf-8")
    fake_psql.chmod(0o755)
    result = subprocess.run(
        [
            sys.executable,
            "scripts/restore_runtime.py",
            str(bundle),
            "--profile",
            "vps_public",
            "--repo-root",
            str(tmp_path / "repo"),
            "--restore-postgres",
        ],
        cwd=repo,
        env={
            "GETINFO_HOME": str(tmp_path / "runtime"),
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "GETINFO_DATABASE_URL": "postgresql://restore.invalid/getinformation",
            "HOME": str(tmp_path),
            "PATH": f"{fake_bin}:/usr/bin:/bin",
        },
        text=True,
        capture_output=True,
        check=False,
    )

    assert result.returncode != 0
    assert "status" not in result.stdout
    assert "postgresql://" not in result.stderr
