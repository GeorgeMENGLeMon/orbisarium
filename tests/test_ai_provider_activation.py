from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from getinfo.runtime.ai_provider_activation import activate_ai_provider_after_auth


def _write_profile_config(repo: Path, runtime: Path) -> None:
    config_dir = repo / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "runtime-profiles.yaml").write_text(
        json.dumps(
            {
                "default_profile": "vps_public",
                "profiles": {
                    "vps_public": {
                        "home": str(runtime),
                        "runtime_state_db": "{home}/data/runtime.sqlite",
                        "capabilities": {"systemd_timers": True, "private_browser_sources": False},
                    }
                },
                "paths": {
                    "repo": "{repo}",
                    "artifacts": "{home}/artifacts/runs",
                    "reports": "{home}/artifacts/reports",
                    "cache": "{home}/data/cache",
                    "data": "{home}/data",
                    "secrets": "{home}/secrets",
                    "browser_profiles": "{home}/secrets/browser-profiles",
                    "backups": "{home}/backups",
                    "logs": "{home}/logs",
                },
            }
        ),
        encoding="utf-8",
    )


def _repo(tmp_path: Path) -> tuple[Path, Path]:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    return repo, runtime


def test_activation_plan_writes_non_executing_steps(tmp_path: Path) -> None:
    repo, _runtime = _repo(tmp_path)

    result = activate_ai_provider_after_auth(
        profile_name="vps_public",
        repo_root=repo,
        execute=False,
        python_executable="python-test",
        timestamp="2026-06-17T00:00:00+00:00",
        refresh_handoff=False,
    )

    assert result["status"] == "planned"
    assert [step["id"] for step in result["steps"]] == [
        "ai_provider_readiness",
        "daily_heavy_dynamic_contract",
        "expert_lens_acceptance",
        "goal_loop_status",
    ]
    assert {step["status"] for step in result["steps"]} == {"planned"}
    assert Path(result["artifactPath"]).exists()


def test_activation_execute_skips_downstream_when_readiness_fails(tmp_path: Path) -> None:
    repo, _runtime = _repo(tmp_path)
    calls: list[list[str]] = []

    def fake_runner(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        if any(item.endswith("ai_provider_readiness.py") for item in command):
            return subprocess.CompletedProcess(command, 1, stdout='{"status":"fail"}', stderr="missing auth")
        return subprocess.CompletedProcess(command, 0, stdout='{"status":"pass"}', stderr="")

    result = activate_ai_provider_after_auth(
        profile_name="vps_public",
        repo_root=repo,
        execute=True,
        python_executable="python-test",
        command_runner=fake_runner,
        timestamp="2026-06-17T00:00:01+00:00",
        refresh_handoff=False,
    )

    assert result["status"] == "fail"
    statuses = {step["id"]: step["status"] for step in result["steps"]}
    assert statuses["ai_provider_readiness"] == "fail"
    assert statuses["daily_heavy_dynamic_contract"] == "skipped"
    assert statuses["expert_lens_acceptance"] == "skipped"
    assert statuses["goal_loop_status"] == "pass"
    assert len(calls) == 2
    assert any(any(item.endswith("goal_loop_status.py") for item in command) for command in calls)


def test_activation_execute_runs_full_chain_when_readiness_passes(tmp_path: Path) -> None:
    repo, _runtime = _repo(tmp_path)
    calls: list[list[str]] = []

    def fake_runner(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, stdout='{"status":"pass"}', stderr="")

    result = activate_ai_provider_after_auth(
        profile_name="vps_public",
        repo_root=repo,
        execute=True,
        python_executable="python-test",
        command_runner=fake_runner,
        timestamp="2026-06-17T00:00:02+00:00",
        refresh_handoff=False,
    )

    assert result["status"] == "pass"
    assert [step["status"] for step in result["steps"]] == ["pass", "pass", "pass", "pass"]
    assert [command[1] for command in calls] == [
        "scripts/ai_provider_readiness.py",
        "scripts/run_contract.py",
        "scripts/expert_lens_acceptance.py",
        "scripts/goal_loop_status.py",
    ]


def test_activation_required_step_failure_fails_and_skips_later_required_step(tmp_path: Path) -> None:
    repo, _runtime = _repo(tmp_path)

    def fake_runner(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        if any(item.endswith("run_contract.py") for item in command):
            return subprocess.CompletedProcess(command, 1, stdout='{"status":"failed"}', stderr="contract failed")
        return subprocess.CompletedProcess(command, 0, stdout='{"status":"pass"}', stderr="")

    result = activate_ai_provider_after_auth(
        profile_name="vps_public",
        repo_root=repo,
        execute=True,
        python_executable="python-test",
        command_runner=fake_runner,
        timestamp="2026-06-17T00:00:03+00:00",
        refresh_handoff=False,
    )

    assert result["status"] == "fail"
    statuses = {step["id"]: step["status"] for step in result["steps"]}
    assert statuses["ai_provider_readiness"] == "pass"
    assert statuses["daily_heavy_dynamic_contract"] == "fail"
    assert statuses["expert_lens_acceptance"] == "skipped"
    assert statuses["goal_loop_status"] == "pass"


def test_activation_artifact_redacts_known_secret_values(tmp_path: Path) -> None:
    repo, runtime = _repo(tmp_path)
    secret = "fake-secret-value"
    env_path = runtime / "secrets" / "env" / "getinformation.env"
    env_path.parent.mkdir(parents=True)
    env_path.write_text(f"CPA_API_KEY={secret}\n", encoding="utf-8")

    def fake_runner(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(command, 0, stdout=f"ready with {secret}", stderr=f"stderr {secret}")

    result = activate_ai_provider_after_auth(
        profile_name="vps_public",
        repo_root=repo,
        execute=True,
        python_executable="python-test",
        command_runner=fake_runner,
        timestamp="2026-06-17T00:00:04+00:00",
        source_env={"CPA_API_KEY": secret},
        refresh_handoff=False,
    )

    artifact_text = Path(result["artifactPath"]).read_text(encoding="utf-8")
    assert secret not in artifact_text
    assert "<redacted>" in artifact_text


def test_activation_refreshes_ai_provider_handoff_after_attempt(tmp_path: Path, monkeypatch) -> None:
    repo, _runtime = _repo(tmp_path)

    def fake_runner(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(command, 0, stdout='{"status":"pass"}', stderr="")

    def fake_handoff(**kwargs: Any) -> dict[str, Any]:
        assert kwargs["profile_name"] == "vps_public"
        assert kwargs["repo_root"] == repo
        assert kwargs["timestamp"] == "2026-06-17T00:00:05+00:00"
        return {
            "status": "ready",
            "recommendedPath": {
                "provider": "vertex_gemini",
                "reason": "ADC is ready after manual login.",
            },
            "blockers": [],
            "jsonPath": "/runtime/artifacts/deployment/ai-provider-handoff.json",
            "markdownPath": "/runtime/artifacts/deployment/ai-provider-handoff.md",
        }

    monkeypatch.setattr("getinfo.runtime.ai_provider_activation.create_ai_provider_handoff", fake_handoff)

    result = activate_ai_provider_after_auth(
        profile_name="vps_public",
        repo_root=repo,
        execute=True,
        python_executable="python-test",
        command_runner=fake_runner,
        timestamp="2026-06-17T00:00:05+00:00",
    )

    assert result["status"] == "pass"
    assert result["handoffRefresh"] == {
        "status": "pass",
        "handoffStatus": "ready",
        "recommendedProvider": "vertex_gemini",
        "recommendedReason": "ADC is ready after manual login.",
        "jsonPath": "/runtime/artifacts/deployment/ai-provider-handoff.json",
        "markdownPath": "/runtime/artifacts/deployment/ai-provider-handoff.md",
        "blockerCount": 0,
    }
    assert result["nextManualAction"] == ""


def test_activation_skip_daily_generates_live_expert_lens_before_acceptance(tmp_path: Path) -> None:
    repo, runtime = _repo(tmp_path)
    calls: list[list[str]] = []

    def fake_runner(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, stdout='{"status":"pass"}', stderr="")

    result = activate_ai_provider_after_auth(
        profile_name="vps_public",
        repo_root=repo,
        execute=True,
        skip_daily_heavy=True,
        python_executable="python-test",
        command_runner=fake_runner,
        timestamp="2026-06-17T00:00:06+00:00",
        refresh_handoff=False,
    )

    assert result["status"] == "pass"
    ids = [step["id"] for step in result["steps"]]
    assert ids == [
        "ai_provider_readiness",
        "expert_lens_live_iteration",
        "expert_lens_acceptance",
        "goal_loop_status",
    ]
    live_command = calls[1]
    assert live_command[1] == "scripts/run_expert_lens_depth_iteration.py"
    assert "--artifact-dir" in live_command
    artifact_dir = Path(live_command[live_command.index("--artifact-dir") + 1])
    assert runtime / "artifacts" / "runs" in artifact_dir.parents
    assert live_command[live_command.index("--mode") + 1] == "dynamic"
    assert live_command[live_command.index("--loop-iterations") + 1] == "4"
    assert "--collect-expert-corpus" in live_command
    assert live_command[live_command.index("--max-corpus-sources") + 1] == "32"
    assert "--expand-openalex-papers" in live_command
    assert live_command[live_command.index("--max-papers-per-lens") + 1] == "5"


def test_activation_step_timeout_is_recorded_as_failure(tmp_path: Path) -> None:
    repo, _runtime = _repo(tmp_path)

    def fake_runner(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        if any(item.endswith("run_expert_lens_depth_iteration.py") for item in command):
            raise subprocess.TimeoutExpired(command, timeout=1, output="partial stdout", stderr="partial stderr")
        return subprocess.CompletedProcess(command, 0, stdout='{"status":"pass"}', stderr="")

    result = activate_ai_provider_after_auth(
        profile_name="vps_public",
        repo_root=repo,
        execute=True,
        skip_daily_heavy=True,
        python_executable="python-test",
        command_runner=fake_runner,
        timestamp="2026-06-17T00:00:07+00:00",
        refresh_handoff=False,
        timeout_seconds=1,
    )

    assert result["status"] == "fail"
    steps = {step["id"]: step for step in result["steps"]}
    assert steps["expert_lens_live_iteration"]["status"] == "fail"
    assert steps["expert_lens_live_iteration"]["errorType"] == "TimeoutExpired"
    assert steps["expert_lens_acceptance"]["status"] == "skipped"
