from __future__ import annotations

import json
import hashlib
import sqlite3
import tarfile
from pathlib import Path

import pytest

from getinfo.runtime.bundle import (
    export_runtime_bundle,
    import_runtime_bundle,
    verify_runtime_bundle_integrity,
)
from getinfo.storage.sqlite_capsule import init_sqlite


def test_export_runtime_bundle_includes_portable_state_and_excludes_secrets(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (repo / "config").mkdir(parents=True)
    (repo / "contracts").mkdir()
    (repo / "config" / "sources-registry.yaml").write_text('{"sources":[]}', encoding="utf-8")
    (repo / "contracts" / "daily.yaml").write_text('{"id":"daily"}', encoding="utf-8")
    (runtime / "artifacts" / "runs" / "2026-06-11" / "run_1").mkdir(parents=True)
    (runtime / "artifacts" / "runs" / "2026-06-11" / "run_1" / "trace.jsonl").write_text(
        '{"event":"run.finished"}\n',
        encoding="utf-8",
    )
    (runtime / "artifacts" / "reports" / "2026-06-11").mkdir(parents=True)
    (runtime / "artifacts" / "reports" / "2026-06-11" / "daily.md").write_text("# Daily\n", encoding="utf-8")
    state = runtime / "data" / "runtime.sqlite"
    init_sqlite(state)
    with sqlite3.connect(state) as conn:
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, task_type, status, priority, privacy_scope, query, rationale, task_json, created_at, updated_at)
            VALUES
              ('task_default_state', 'topic_default_state', 'paper_lineage_search', 'candidate', 'p0', 'public',
               'default portable state query', 'must be included without explicit env override', '{}',
               '2026-06-11T00:00:00Z', '2026-06-11T00:00:00Z')
            """
        )
        conn.commit()
    (runtime / "secrets" / "env").mkdir(parents=True)
    (runtime / "secrets" / "env" / "getinformation.env").write_text("CPA_API_KEY=secret\n", encoding="utf-8")
    (runtime / "secrets" / "browser-profiles" / "zhihu").mkdir(parents=True)
    (runtime / "secrets" / "browser-profiles" / "zhihu" / "Cookies").write_text("cookie", encoding="utf-8")
    env = {
        "GETINFO_HOME": str(runtime),
        "GETINFO_RUNTIME_PROFILE": "portable_pc",
        "GETINFO_ARTIFACT_ROOT": str(runtime / "artifacts" / "runs"),
        "GETINFO_REPORT_ROOT": str(runtime / "artifacts" / "reports"),
    }

    result = export_runtime_bundle(
        env=env,
        repo_root=repo,
        output_path=tmp_path / "bundle.tar.gz",
        include_cache=False,
    )

    bundle = Path(result["bundle_path"])
    assert bundle.exists()
    with tarfile.open(bundle, "r:gz") as archive:
        names = set(archive.getnames())
        assert "manifest.json" in names
        assert "checksums.json" in names
        assert "repo/config/sources-registry.yaml" in names
        assert "repo/contracts/daily.yaml" in names
        assert "runtime/artifacts/runs/2026-06-11/run_1/trace.jsonl" in names
        assert "runtime/artifacts/reports/2026-06-11/daily.md" in names
        assert "runtime/database/runtime.sqlite" in names
        assert all("secrets" not in name for name in names)
        manifest = json.load(archive.extractfile("manifest.json"))  # type: ignore[arg-type]
    assert manifest["profile"] == "portable_pc"
    assert manifest["sqlite_runtime_state"] is True
    assert "secrets" in manifest["excluded"]
    assert "browser_profiles" in manifest["excluded"]
    verification = verify_runtime_bundle_integrity(bundle)
    assert verification["status"] == "pass"
    assert verification["verified_file_count"] >= 6
    assert verification["bundle_sha256"] == hashlib.sha256(bundle.read_bytes()).hexdigest()


def test_export_runtime_bundle_excludes_private_source_artifacts(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (repo / "config").mkdir(parents=True)
    (repo / "config/settings.yaml").write_text("safe: true\n", encoding="utf-8")
    run_dir = runtime / "artifacts" / "runs" / "run_private_boundary"
    (run_dir / "private-sources" / "manual-clips").mkdir(parents=True)
    (run_dir / "trace.jsonl").write_text('{"event":"public.trace"}\n', encoding="utf-8")
    (run_dir / "private-sources" / "manual-clips" / "full-answer.md").write_text(
        "# Private full answer\n\nprivate source text\n",
        encoding="utf-8",
    )

    result = export_runtime_bundle(
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "portable_pc"},
        repo_root=repo,
        output_path=tmp_path / "bundle.tar.gz",
        include_postgres_dump=False,
    )

    with tarfile.open(result["bundle_path"], "r:gz") as archive:
        names = set(archive.getnames())
        manifest = json.load(archive.extractfile("manifest.json"))  # type: ignore[arg-type]
    assert "runtime/artifacts/runs/run_private_boundary/trace.jsonl" in names
    assert all("private-sources" not in name for name in names)
    assert all("full-answer.md" not in name for name in names)
    assert "private_source_artifacts" in manifest["excluded"]


def test_runtime_bundle_import_rejects_member_modified_after_checksum(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (repo / "config").mkdir(parents=True)
    (repo / "config/settings.yaml").write_text("safe: true\n", encoding="utf-8")
    (runtime / "artifacts/reports").mkdir(parents=True)
    (runtime / "artifacts/reports/daily.md").write_text("# Original\n", encoding="utf-8")
    bundle = Path(
        export_runtime_bundle(
            env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "portable_pc"},
            repo_root=repo,
            output_path=tmp_path / "bundle.tar.gz",
            include_postgres_dump=False,
        )["bundle_path"]
    )
    stage = tmp_path / "stage"
    stage.mkdir()
    with tarfile.open(bundle, "r:gz") as archive:
        archive.extractall(stage, filter="data")
    (stage / "runtime/artifacts/reports/daily.md").write_text("# Tampered\n", encoding="utf-8")
    tampered = tmp_path / "tampered.tar.gz"
    with tarfile.open(tampered, "w:gz") as archive:
        for path in sorted(stage.rglob("*")):
            archive.add(path, arcname=path.relative_to(stage), recursive=False)

    with pytest.raises(ValueError, match="checksum mismatch"):
        import_runtime_bundle(
            tampered,
            profile_name="portable_pc",
            env={"GETINFO_HOME": str(tmp_path / "target")},
            repo_root=tmp_path / "target-repo",
        )


def test_runtime_bundle_export_streams_without_copying_runtime_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (repo / "config").mkdir(parents=True)
    (repo / "config/settings.yaml").write_text("mode: stream\n", encoding="utf-8")
    (runtime / "artifacts/reports").mkdir(parents=True)
    (runtime / "artifacts/reports/daily.md").write_text("# Streamed\n", encoding="utf-8")

    def fail_copy(*args, **kwargs):
        raise AssertionError("export must not duplicate the runtime tree in a staging directory")

    monkeypatch.setattr("getinfo.runtime.bundle._copy_tree", fail_copy)

    result = export_runtime_bundle(
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "portable_pc"},
        repo_root=repo,
        output_path=tmp_path / "streamed.tar.gz",
        include_postgres_dump=False,
    )

    assert Path(result["bundle_path"]).is_file()
    assert verify_runtime_bundle_integrity(result["bundle_path"])["status"] == "pass"


def test_runtime_bundle_export_never_overwrites_existing_recovery_point(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    (repo / "config").mkdir(parents=True)
    (repo / "config/settings.yaml").write_text("mode: preserve\n", encoding="utf-8")
    output = tmp_path / "existing.tar.gz"
    output.write_bytes(b"existing recovery point")

    with pytest.raises(FileExistsError):
        export_runtime_bundle(
            env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "portable_pc"},
            repo_root=repo,
            output_path=output,
            include_postgres_dump=False,
        )

    assert output.read_bytes() == b"existing recovery point"


def test_import_runtime_bundle_restores_files_and_writes_safe_env(tmp_path: Path) -> None:
    source_repo = tmp_path / "source_repo"
    source_runtime = tmp_path / "source_runtime"
    target_repo = tmp_path / "target_repo"
    target_runtime = tmp_path / "target_runtime"
    (source_repo / "config").mkdir(parents=True)
    (source_repo / "config" / "sources-registry.yaml").write_text('{"sources":[]}', encoding="utf-8")
    (source_runtime / "artifacts" / "reports").mkdir(parents=True)
    (source_runtime / "artifacts" / "reports" / "daily.md").write_text("# Daily\n", encoding="utf-8")
    source_env = {
        "GETINFO_HOME": str(source_runtime),
        "GETINFO_RUNTIME_PROFILE": "portable_pc",
        "GETINFO_REPORT_ROOT": str(source_runtime / "artifacts" / "reports"),
    }
    export_result = export_runtime_bundle(
        env=source_env,
        repo_root=source_repo,
        output_path=tmp_path / "bundle.tar.gz",
    )

    import_result = import_runtime_bundle(
        export_result["bundle_path"],
        profile_name="portable_pc",
        env={"GETINFO_HOME": str(target_runtime), "GETINFO_RUNTIME_PROFILE": "portable_pc"},
        repo_root=target_repo,
    )

    assert Path(import_result["manifest_path"]).exists()
    assert (target_repo / "config" / "sources-registry.yaml").exists()
    assert (target_runtime / "artifacts" / "reports" / "daily.md").exists()
    env_text = (target_runtime / "secrets" / "env" / "getinformation.env").read_text(encoding="utf-8")
    assert 'GETINFO_HOME="' in env_text
    assert "CPA_API_KEY" not in env_text


def test_runtime_bundle_preserves_health_and_notification_state(tmp_path: Path) -> None:
    source_repo = tmp_path / "source_repo"
    source_runtime = tmp_path / "source_runtime"
    target_repo = tmp_path / "target_repo"
    target_runtime = tmp_path / "target_runtime"
    (source_repo / "config").mkdir(parents=True)
    (source_repo / "config" / "sources-registry.yaml").write_text('{"sources":[]}', encoding="utf-8")
    (source_runtime / "artifacts" / "health").mkdir(parents=True)
    (source_runtime / "artifacts" / "health" / "health-monitor-state.json").write_text(
        '{"last_status":"fail"}\n',
        encoding="utf-8",
    )
    (source_runtime / "artifacts" / "notifications").mkdir(parents=True)
    (source_runtime / "artifacts" / "notifications" / "report-notifier-state.json").write_text(
        '{"last_report_path":"daily.md"}\n',
        encoding="utf-8",
    )
    (source_runtime / "artifacts" / "deployment").mkdir(parents=True)
    (source_runtime / "artifacts" / "deployment" / "post-deploy-20260612T010203Z.json").write_text(
        '{"status":"pass"}\n',
        encoding="utf-8",
    )
    (source_runtime / "artifacts" / "readiness").mkdir(parents=True)
    (source_runtime / "artifacts" / "readiness" / "runtime-readiness-20260612T010203Z.json").write_text(
        '{"status":"pass"}\n',
        encoding="utf-8",
    )
    (source_runtime / "artifacts" / "security").mkdir(parents=True)
    (source_runtime / "artifacts" / "security" / "secrets-inventory-20260612T010203Z.json").write_text(
        '{"status":"pass","items":[{"key":"CPA_API_KEY","present":true}]}\n',
        encoding="utf-8",
    )
    source_env = {
        "GETINFO_HOME": str(source_runtime),
        "GETINFO_RUNTIME_PROFILE": "portable_pc",
    }

    export_result = export_runtime_bundle(
        env=source_env,
        repo_root=source_repo,
        output_path=tmp_path / "bundle-with-notifier-state.tar.gz",
    )
    with tarfile.open(export_result["bundle_path"], "r:gz") as archive:
        names = set(archive.getnames())
        assert "runtime/artifacts/health/health-monitor-state.json" in names
        assert "runtime/artifacts/notifications/report-notifier-state.json" in names
        assert "runtime/artifacts/deployment/post-deploy-20260612T010203Z.json" in names
        assert "runtime/artifacts/readiness/runtime-readiness-20260612T010203Z.json" in names
        assert "runtime/artifacts/security/secrets-inventory-20260612T010203Z.json" in names

    import_runtime_bundle(
        export_result["bundle_path"],
        profile_name="portable_pc",
        env={"GETINFO_HOME": str(target_runtime), "GETINFO_RUNTIME_PROFILE": "portable_pc"},
        repo_root=target_repo,
    )

    assert (target_runtime / "artifacts" / "health" / "health-monitor-state.json").exists()
    assert (target_runtime / "artifacts" / "notifications" / "report-notifier-state.json").exists()
    assert (target_runtime / "artifacts" / "deployment" / "post-deploy-20260612T010203Z.json").exists()
    assert (target_runtime / "artifacts" / "readiness" / "runtime-readiness-20260612T010203Z.json").exists()
    assert (target_runtime / "artifacts" / "security" / "secrets-inventory-20260612T010203Z.json").exists()


def test_runtime_bundle_exports_and_imports_sqlite_runtime_state(tmp_path: Path) -> None:
    source_repo = tmp_path / "source_repo"
    source_runtime = tmp_path / "source_runtime"
    target_repo = tmp_path / "target_repo"
    target_runtime = tmp_path / "target_runtime"
    source_state = source_runtime / "data" / "runtime.sqlite"
    target_state = target_runtime / "data" / "runtime.sqlite"
    (source_repo / "config").mkdir(parents=True)
    (source_repo / "config" / "sources-registry.yaml").write_text('{"sources":[]}', encoding="utf-8")
    init_sqlite(source_state)
    with sqlite3.connect(source_state) as conn:
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, task_type, status, priority, privacy_scope, query, rationale, task_json, created_at, updated_at)
            VALUES
              ('task_migrate', 'topic_migrate', 'paper_lineage_search', 'candidate', 'p0', 'public',
               'migration query', 'must survive machine migration', '{}', '2026-06-11T00:00:00Z', '2026-06-11T00:00:00Z')
            """
        )
        conn.commit()
    source_env = {
        "GETINFO_HOME": str(source_runtime),
        "GETINFO_RUNTIME_PROFILE": "vps_public",
        "GETINFO_RUNTIME_STATE_DB": str(source_state),
    }

    export_result = export_runtime_bundle(
        env=source_env,
        repo_root=source_repo,
        output_path=tmp_path / "bundle-with-state.tar.gz",
    )
    import_result = import_runtime_bundle(
        export_result["bundle_path"],
        profile_name="vps_public",
        env={
            "GETINFO_HOME": str(target_runtime),
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "GETINFO_RUNTIME_STATE_DB": str(target_state),
        },
        repo_root=target_repo,
    )

    assert "sqlite_runtime_state" in import_result["restored"]
    with sqlite3.connect(target_state) as conn:
        status = conn.execute("SELECT status FROM exploration_tasks WHERE id='task_migrate'").fetchone()[0]
    assert status == "candidate"
