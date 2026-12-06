from __future__ import annotations

from pathlib import Path

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.systemd import render_systemd_units


def test_render_systemd_units_uses_runtime_profile_paths(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    source_dir = tmp_path / "systemd"
    output_dir = tmp_path / "rendered"
    source_dir.mkdir(parents=True)
    (repo / ".venv" / "bin").mkdir(parents=True)
    (source_dir / "getinfo-rapid.service").write_text(
        "\n".join(
            [
                "[Unit]",
                "Description=GetInformation rapid scan contract",
                "",
                "[Service]",
                "Type=oneshot",
                "WorkingDirectory=/opt/getinformation/repo",
                "EnvironmentFile=-/opt/getinformation/secrets/env/getinformation.env",
                "Environment=PYTHONPATH=/opt/getinformation/repo/src",
                "ExecStart=/opt/getinformation/repo/.venv/bin/python scripts/run_contract.py --contract contracts/rapid-scan.yaml",
                "",
            ]
        ),
        encoding="utf-8",
    )
    (source_dir / "getinfo-rapid.timer").write_text(
        "\n".join(["[Timer]", "OnUnitActiveSec=15m", ""]),
        encoding="utf-8",
    )
    profile = resolve_runtime_profile(
        "vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
    )

    result = render_systemd_units(profile, source_dir=source_dir, output_dir=output_dir)

    service_text = (output_dir / "getinfo-rapid.service").read_text(encoding="utf-8")
    timer_text = (output_dir / "getinfo-rapid.timer").read_text(encoding="utf-8")
    assert "WorkingDirectory=" + str(repo) in service_text
    assert "EnvironmentFile=-" + str(runtime / "secrets" / "env" / "getinformation.env") in service_text
    assert "Environment=PYTHONPATH=" + str(repo / "src") in service_text
    assert "ExecStart=" + str(repo / ".venv" / "bin" / "python") in service_text
    assert "User=azureuser" in service_text
    assert "Group=azureuser" in service_text
    assert "/opt/getinformation" not in service_text
    assert "OnUnitActiveSec=15m" in timer_text
    assert result["profile"] == "vps_public"
    assert "sudo systemctl daemon-reload" in result["commands"]


def test_render_systemd_units_requires_systemd_capability(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    source_dir = tmp_path / "systemd"
    output_dir = tmp_path / "rendered"
    source_dir.mkdir(parents=True)
    profile = resolve_runtime_profile("portable_pc", repo_root=repo)

    try:
        render_systemd_units(profile, source_dir=source_dir, output_dir=output_dir)
    except RuntimeError as exc:
        assert "systemd_timers" in str(exc)
    else:
        raise AssertionError("portable_pc should not render systemd units by default")


def test_render_systemd_units_ignores_macos_appledouble_files(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    source_dir = tmp_path / "systemd"
    output_dir = tmp_path / "rendered"
    source_dir.mkdir(parents=True)
    (repo / ".venv" / "bin").mkdir(parents=True)
    (source_dir / "getinfo-goal-autopilot.service").write_text(
        "\n".join(
            [
                "[Service]",
                "WorkingDirectory=/opt/getinformation/repo",
                "EnvironmentFile=-/opt/getinformation/secrets/env/getinformation.env",
                "Environment=PYTHONPATH=/opt/getinformation/repo/src",
                "ExecStart=/opt/getinformation/repo/.venv/bin/python scripts/goal_loop_autopilot.py --repo-root /opt/getinformation/repo --execute",
            ]
        ),
        encoding="utf-8",
    )
    (source_dir / "._getinfo-goal-autopilot.service").write_bytes(b"\x00\x05\x16\x07\x00\xa3AppleDouble")
    profile = resolve_runtime_profile(
        "vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
    )

    result = render_systemd_units(profile, source_dir=source_dir, output_dir=output_dir)

    rendered_names = {item["name"] for item in result["units"]}
    assert "getinfo-goal-autopilot.service" in rendered_names
    assert "._getinfo-goal-autopilot.service" not in rendered_names


def test_render_systemd_units_cover_vps_heavy_loops_and_runtime_state(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[1]
    runtime = tmp_path / "runtime"
    output_dir = tmp_path / "rendered"
    profile = resolve_runtime_profile(
        "vps_public",
        repo_root=repo,
        env={
            "GETINFO_HOME": str(runtime),
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "GETINFO_DATABASE_URL": "postgresql://user:db-password-marker@example.test/getinformation",
        },
    )

    result = render_systemd_units(profile, source_dir=repo / "systemd", output_dir=output_dir)

    rendered_names = {item["name"] for item in result["units"]}
    assert "getinfo-daily-heavy.service" in rendered_names
    assert "getinfo-daily-heavy.timer" in rendered_names
    assert "getinfo-exploration.service" in rendered_names
    assert "getinfo-exploration.timer" in rendered_names
    assert "getinfo-experiments.service" in rendered_names
    assert "getinfo-experiments.timer" in rendered_names
    assert "getinfo-backup.service" in rendered_names
    assert "getinfo-backup.timer" in rendered_names
    assert "getinfo-health.service" in rendered_names
    assert "getinfo-health.timer" in rendered_names
    assert "getinfo-report-push.service" in rendered_names
    assert "getinfo-report-push.timer" in rendered_names
    assert "getinfo-expert-lens-backlog-bridge.service" in rendered_names
    assert "getinfo-expert-lens-backlog-bridge.timer" in rendered_names
    assert "getinfo-expert-lens-backlog-executor.service" in rendered_names
    assert "getinfo-expert-lens-backlog-executor.timer" in rendered_names
    assert "getinfo-ai-provider-watcher.service" in rendered_names
    assert "getinfo-ai-provider-watcher.timer" in rendered_names
    assert "getinfo-provider-blocker-push.service" in rendered_names
    assert "getinfo-provider-blocker-push.timer" in rendered_names
    assert "getinfo-source-registry-curator.service" in rendered_names
    assert "getinfo-source-registry-curator.timer" in rendered_names

    heavy_text = (output_dir / "getinfo-daily-heavy.service").read_text(encoding="utf-8")
    assert "User=azureuser" in heavy_text
    assert "Group=azureuser" in heavy_text
    assert "contracts/daily-heavy-intelligence.yaml" in heavy_text
    assert f'Environment=GETINFO_RUNTIME_STATE_DB="{runtime / "data" / "runtime.sqlite"}"' in heavy_text
    assert heavy_text.count(
        "EnvironmentFile=-" + str(runtime / "secrets" / "env" / "getinformation.env")
    ) == 1
    assert "EnvironmentFile=" + str(repo / "config" / "storage-policy.env") in heavy_text
    assert "GETINFO_DATABASE_URL" not in heavy_text
    source_registry_text = (output_dir / "getinfo-source-registry-curator.service").read_text(encoding="utf-8")
    assert "contracts/source-registry-curator.yaml --dry-run" in source_registry_text
    assert "db-password-marker" not in heavy_text
    assert any("getinfo-daily-heavy.timer" in command for command in result["commands"])
    backup_text = (output_dir / "getinfo-backup.service").read_text(encoding="utf-8")
    assert "scripts/backup_runtime.py" in backup_text
    assert any("getinfo-backup.timer" in command for command in result["commands"])
    health_text = (output_dir / "getinfo-health.service").read_text(encoding="utf-8")
    assert "scripts/runtime_health_monitor.py" in health_text
    assert "--include-health" in health_text
    assert "contracts/failed-run-repair.yaml" not in health_text
    assert any("getinfo-health.timer" in command for command in result["commands"])
    report_push_text = (output_dir / "getinfo-report-push.service").read_text(encoding="utf-8")
    assert "scripts/notify_latest_report.py" in report_push_text
    assert any("getinfo-report-push.timer" in command for command in result["commands"])
    bridge_text = (output_dir / "getinfo-expert-lens-backlog-bridge.service").read_text(encoding="utf-8")
    assert "scripts/expert_lens_backlog_bridge.py" in bridge_text
    assert "--profile vps_public" in bridge_text
    assert any("getinfo-expert-lens-backlog-bridge.timer" in command for command in result["commands"])
    executor_text = (output_dir / "getinfo-expert-lens-backlog-executor.service").read_text(encoding="utf-8")
    assert "scripts/expert_lens_backlog_executor.py" in executor_text
    assert "--profile vps_public" in executor_text
    assert "--ai-mode off" in executor_text
    assert any("getinfo-expert-lens-backlog-executor.timer" in command for command in result["commands"])
    watcher_text = (output_dir / "getinfo-ai-provider-watcher.service").read_text(encoding="utf-8")
    assert "scripts/ai_provider_activation_watcher.py" in watcher_text
    assert "--profile vps_public" in watcher_text
    assert "--execute" in watcher_text
    assert any("getinfo-ai-provider-watcher.timer" in command for command in result["commands"])
    provider_blocker_text = (output_dir / "getinfo-provider-blocker-push.service").read_text(encoding="utf-8")
    assert "scripts/notify_provider_blocker.py" in provider_blocker_text
    assert "--profile vps_public" in provider_blocker_text
    assert "--allow-not-blocked" in provider_blocker_text
    assert any("getinfo-provider-blocker-push.timer" in command for command in result["commands"])
