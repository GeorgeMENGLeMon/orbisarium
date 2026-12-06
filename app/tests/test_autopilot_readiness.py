from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Sequence

from getinfo.runtime.autopilot import run_autopilot_readiness


def _write_schedule(repo: Path, schedules: list[dict[str, str]]) -> None:
    (repo / "config").mkdir(parents=True, exist_ok=True)
    (repo / "config" / "schedules.yaml").write_text(
        json.dumps({"schedules": schedules}, ensure_ascii=False),
        encoding="utf-8",
    )


def _write_unit_pair(repo: Path, *, name: str, target: str) -> None:
    systemd = repo / "systemd"
    systemd.mkdir(parents=True, exist_ok=True)
    (systemd / f"{name}.timer").write_text("[Timer]\nOnUnitActiveSec=15m\n", encoding="utf-8")
    (systemd / f"{name}.service").write_text(
        "\n".join(
            [
                "[Service]",
                "Type=oneshot",
                "WorkingDirectory=/opt/getinformation/repo",
                "EnvironmentFile=-/opt/getinformation/secrets/env/getinformation.env",
                "Environment=PYTHONPATH=/opt/getinformation/repo/src",
                f"ExecStart=/opt/getinformation/repo/.venv/bin/python scripts/run_contract.py --contract {target}",
                "",
            ]
        ),
        encoding="utf-8",
    )


def _minimal_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "contracts").mkdir(parents=True)
    (repo / "scripts").mkdir()
    (repo / "contracts" / "daily-heavy-intelligence.yaml").write_text("{}", encoding="utf-8")
    _write_unit_pair(repo, name="getinfo-daily-heavy", target="contracts/daily-heavy-intelligence.yaml")
    _write_schedule(
        repo,
        [
            {
                "id": "daily_heavy_intelligence",
                "contract": "contracts/daily-heavy-intelligence.yaml",
                "systemd_timer": "getinfo-daily-heavy.timer",
                "cadence": "daily",
            }
        ],
    )
    return repo


def test_autopilot_readiness_passes_for_wired_schedule(tmp_path: Path) -> None:
    repo = _minimal_repo(tmp_path)
    runtime = tmp_path / "runtime"

    result = run_autopilot_readiness(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(runtime), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        timestamp="2026-06-16T01:02:03Z",
    )

    assert result["status"] == "pass"
    assert result["summary"]["scheduleCount"] == 1
    assert result["summary"]["automatedCount"] == 1
    assert result["summary"]["manualCount"] == 0
    assert Path(result["artifactPath"]) == runtime / "artifacts" / "health" / "autopilot-readiness-20260616T010203Z.json"
    assert Path(result["artifactPath"]).exists()
    check_ids = {check["id"] for check in result["checks"]}
    assert "schedule.rendered_timer_exists" in check_ids
    assert "schedule.rendered_service_exists" in check_ids


def test_autopilot_readiness_fails_when_service_does_not_reference_configured_target(tmp_path: Path) -> None:
    repo = _minimal_repo(tmp_path)
    service = repo / "systemd" / "getinfo-daily-heavy.service"
    service.write_text(service.read_text(encoding="utf-8").replace("daily-heavy-intelligence.yaml", "other.yaml"), encoding="utf-8")

    result = run_autopilot_readiness(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(tmp_path / "runtime"), "GETINFO_RUNTIME_PROFILE": "vps_public"},
    )

    assert result["status"] == "fail"
    failed = [check for check in result["checks"] if check["status"] == "fail"]
    assert any(check["id"] == "schedule.service_references_target" for check in failed)


def test_autopilot_readiness_fails_when_automated_timer_or_target_missing(tmp_path: Path) -> None:
    repo = _minimal_repo(tmp_path)
    (repo / "contracts" / "daily-heavy-intelligence.yaml").unlink()
    (repo / "systemd" / "getinfo-daily-heavy.timer").unlink()

    result = run_autopilot_readiness(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(tmp_path / "runtime"), "GETINFO_RUNTIME_PROFILE": "vps_public"},
    )

    failed_ids = {check["id"] for check in result["checks"] if check["status"] == "fail"}
    assert result["status"] == "fail"
    assert "schedule.target_exists" in failed_ids
    assert "schedule.timer_unit_exists" in failed_ids


def test_manual_schedule_warns_but_does_not_fail_autopilot(tmp_path: Path) -> None:
    repo = _minimal_repo(tmp_path)
    _write_schedule(
        repo,
        [
            {
                "id": "learning_path",
                "contract": "contracts/missing-manual.yaml",
                "systemd_timer": "manual_or_weekly",
                "cadence": "weekly_or_topic_triggered",
            }
        ],
    )

    result = run_autopilot_readiness(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(tmp_path / "runtime"), "GETINFO_RUNTIME_PROFILE": "vps_public"},
    )

    assert result["status"] == "pass"
    assert result["summary"]["manualCount"] == 1
    warnings = [check for check in result["checks"] if check["status"] == "warn"]
    assert any(check["id"] == "schedule.timer_manual" for check in warnings)
    assert any(check["id"] == "schedule.target_exists" for check in warnings)


def test_live_systemd_runtime_checks_are_optional_and_injected(tmp_path: Path) -> None:
    repo = _minimal_repo(tmp_path)
    calls: list[list[str]] = []

    def runner(command: Sequence[str]) -> dict[str, Any]:
        calls.append(list(command))
        return {"returncode": 0, "stdout": "enabled", "stderr": ""}

    result = run_autopilot_readiness(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(tmp_path / "runtime"), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        check_systemd_runtime=True,
        command_runner=runner,
    )

    assert result["status"] == "pass"
    assert ["systemctl", "is-enabled", "getinfo-daily-heavy.timer"] in calls
    assert ["systemctl", "is-active", "getinfo-daily-heavy.timer"] in calls
    check_ids = {check["id"] for check in result["checks"]}
    assert "schedule.timer_enabled" in check_ids
    assert "schedule.timer_active" in check_ids


def test_schedule_id_scope_checks_only_requested_timer(tmp_path: Path) -> None:
    repo = _minimal_repo(tmp_path)
    _write_unit_pair(repo, name="getinfo-ai-provider-watcher", target="scripts/ai_provider_activation_watcher.py")
    (repo / "scripts" / "ai_provider_activation_watcher.py").write_text("#!/usr/bin/env python3\n", encoding="utf-8")
    _write_schedule(
        repo,
        [
            {
                "id": "daily_heavy_intelligence",
                "contract": "contracts/daily-heavy-intelligence.yaml",
                "systemd_timer": "getinfo-daily-heavy.timer",
                "cadence": "daily",
            },
            {
                "id": "ai_provider_activation_watcher",
                "contract": "scripts/ai_provider_activation_watcher.py",
                "systemd_timer": "getinfo-ai-provider-watcher.timer",
                "cadence": "every_30_minutes",
            },
        ],
    )
    calls: list[list[str]] = []

    def runner(command: Sequence[str]) -> dict[str, Any]:
        calls.append(list(command))
        return {"returncode": 0, "stdout": "enabled", "stderr": ""}

    result = run_autopilot_readiness(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(tmp_path / "runtime"), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        schedule_ids=["ai_provider_activation_watcher"],
        check_systemd_runtime=True,
        command_runner=runner,
    )

    assert result["status"] == "pass"
    assert result["scope"]["scopeId"] == "ai_provider_activation_watcher"
    assert result["scope"]["scheduleIds"] == ["ai_provider_activation_watcher"]
    assert result["summary"]["scheduleCount"] == 1
    assert result["summary"]["automatedCount"] == 1
    assert result["schedules"][0]["id"] == "ai_provider_activation_watcher"
    assert ["systemctl", "is-enabled", "getinfo-ai-provider-watcher.timer"] in calls
    assert ["systemctl", "is-active", "getinfo-ai-provider-watcher.timer"] in calls
    assert ["systemctl", "is-enabled", "getinfo-daily-heavy.timer"] not in calls
    assert ["systemctl", "is-active", "getinfo-daily-heavy.timer"] not in calls


def test_schedule_id_scope_fails_when_requested_schedule_missing(tmp_path: Path) -> None:
    repo = _minimal_repo(tmp_path)

    result = run_autopilot_readiness(
        profile_name="vps_public",
        repo_root=repo,
        env={"GETINFO_HOME": str(tmp_path / "runtime"), "GETINFO_RUNTIME_PROFILE": "vps_public"},
        schedule_ids=["ai_provider_activation_watcher"],
    )

    assert result["status"] == "fail"
    assert result["summary"]["scheduleCount"] == 0
    failed = [check for check in result["checks"] if check["status"] == "fail"]
    assert any(
        check["id"] == "autopilot.requested_schedule_exists"
        and check["scheduleId"] == "ai_provider_activation_watcher"
        for check in failed
    )
