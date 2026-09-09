from __future__ import annotations

import shutil
from pathlib import Path

from getinfo.runtime.doctor import run_runtime_doctor


def test_runtime_doctor_passes_for_current_vps_runtime(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    (runtime / "secrets" / "env").mkdir(parents=True)
    (runtime / "secrets" / "env" / "getinformation.env").write_text(
        'GETINFO_RUNTIME_PROFILE="vps_public"\n'
        f'GETINFO_RUNTIME_STATE_DB="{runtime / "data" / "runtime.sqlite"}"\n',
        encoding="utf-8",
    )

    result = run_runtime_doctor(
        profile_name="vps_public",
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        repo_root=repo,
    )

    assert result["status"] == "pass"
    check_ids = {check["id"] for check in result["checks"]}
    assert "contracts.daily_heavy" in check_ids
    assert "contracts.opportunity_watch" in check_ids
    assert "systemd.backup_timer" in check_ids
    assert "systemd.opportunity_watch_service" in check_ids
    assert "systemd.opportunity_watch_timer" in check_ids
    assert "scripts.runtime_readiness" in check_ids
    assert "scripts.bootstrap_local_postgres" in check_ids
    assert "scripts.azure_student_cost_guard" in check_ids
    assert "scripts.generate_atlas_handoff" in check_ids
    assert "scripts.runtime_secrets_inventory" in check_ids
    assert "scripts.post_deploy_smoke" in check_ids
    assert "scripts.deployment_acceptance" in check_ids
    assert "scripts.remote_vps_bootstrap" in check_ids
    assert "scripts.remote_vps_acceptance" in check_ids
    assert "scripts.remote_vps_deploy" in check_ids
    assert "runtime_state.configured" in check_ids
    assert "systemd.rendered_env_safe" in check_ids


def test_runtime_doctor_skips_systemd_render_for_portable_profile(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]

    result = run_runtime_doctor(
        profile_name="portable_pc",
        env={"GETINFO_HOME": str(repo), "GETINFO_RUNTIME_PROFILE": "portable_pc"},
        repo_root=repo,
    )

    assert result["status"] == "pass"
    checks = {check["id"]: check for check in result["checks"]}
    assert checks["systemd.render"]["status"] == "skipped"
    assert checks["systemd.render"]["reason"] == "runtime profile does not enable systemd_timers"


def test_runtime_doctor_fails_when_required_systemd_unit_is_missing(tmp_path: Path) -> None:
    source_repo = Path(__file__).resolve().parents[1]
    repo = tmp_path / "repo"
    shutil.copytree(source_repo / "contracts", repo / "contracts")
    shutil.copytree(source_repo / "scripts", repo / "scripts")
    shutil.copytree(source_repo / "systemd", repo / "systemd")
    (repo / "src").mkdir()
    (repo / "systemd" / "getinfo-backup.timer").unlink()
    runtime = tmp_path / "runtime"

    result = run_runtime_doctor(
        profile_name="vps_public",
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        repo_root=repo,
    )

    assert result["status"] == "fail"
    failed = {check["id"]: check for check in result["checks"] if check["status"] == "fail"}
    assert failed["systemd.backup_timer"]["path"].endswith("systemd/getinfo-backup.timer")


def test_runtime_doctor_health_mode_fails_without_runtime_outputs(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"

    result = run_runtime_doctor(
        profile_name="vps_public",
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        repo_root=repo,
        include_health=True,
    )

    assert result["status"] == "fail"
    failed = {check["id"] for check in result["checks"] if check["status"] == "fail"}
    assert "health.runtime_state_exists" in failed
    assert "health.latest_run_trace" in failed
    assert "health.latest_run_capsule" in failed
    assert "health.latest_report" in failed
    assert "health.latest_backup_bundle" in failed


def test_runtime_doctor_health_mode_passes_with_runtime_outputs(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    run_dir = runtime / "artifacts" / "runs" / "2026-06-11" / "run_health"
    report_dir = runtime / "artifacts" / "reports" / "2026-06-11"
    deployment_dir = runtime / "artifacts" / "deployment"
    backup_dir = runtime / "backups" / "runtime-bundles"
    (runtime / "data").mkdir(parents=True)
    (runtime / "data" / "runtime.sqlite").write_bytes(b"sqlite-placeholder")
    run_dir.mkdir(parents=True)
    (run_dir / "trace.jsonl").write_text('{"event":"run.finished"}\n', encoding="utf-8")
    (run_dir / "run.sqlite").write_bytes(b"sqlite-placeholder")
    report_dir.mkdir(parents=True)
    (report_dir / "daily.md").write_text("# Daily\n", encoding="utf-8")
    deployment_dir.mkdir(parents=True)
    (deployment_dir / "remote-vps-probe-20260611T010203Z.json").write_text(
        '{"status":"pass","host":"info","returncode":0}\n',
        encoding="utf-8",
    )
    backup_dir.mkdir(parents=True)
    (backup_dir / "getinformation-runtime-20260611T010203Z.tar.gz").write_bytes(b"bundle")

    result = run_runtime_doctor(
        profile_name="vps_public",
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        repo_root=repo,
        include_health=True,
    )

    assert result["status"] == "pass"
    checks = {check["id"]: check for check in result["checks"]}
    assert checks["health.latest_run_trace"]["path"].endswith("trace.jsonl")
    assert checks["health.latest_report"]["path"].endswith("daily.md")
    assert checks["health.latest_backup_bundle"]["path"].endswith(".tar.gz")
    assert checks["health.remote_vps_probe"]["status"] == "pass"
    assert checks["health.remote_vps_probe"]["reason"] == "not required unless GETINFO_REQUIRE_REMOTE_VPS_PROBE=1"
