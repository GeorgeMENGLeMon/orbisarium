from __future__ import annotations

import json
import subprocess
from pathlib import Path

import getinfo.runtime.ai_provider_tools as provider_tools
from getinfo.runtime.ai_provider_tools import install_ai_provider_tool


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


def test_ai_provider_tool_plan_writes_gcloud_install_commands(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    monkeypatch.setattr(provider_tools, "_is_installed", lambda tool: False)

    result = install_ai_provider_tool(
        tool="gcloud",
        profile_name="vps_public",
        repo_root=repo,
        execute=False,
        timestamp="2026-06-17T00:00:00+00:00",
    )

    assert result["status"] == "planned"
    assert result["execute"] is False
    assert result["commands"][0]["id"] == "apt_update_before_gcloud"
    assert any("google-cloud-cli" in step["command"] for step in result["commands"])
    assert result["results"][0]["id"] == "dry_plan"
    assert Path(result["artifactPath"]).exists()


def test_ai_provider_tool_execute_runs_steps_and_writes_artifact(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    installed = {"value": False}
    calls: list[str] = []

    def fake_is_installed(tool: str) -> bool:
        return installed["value"]

    def fake_runner(command: str, **kwargs):  # type: ignore[no-untyped-def]
        calls.append(command)
        if "gcloud --version" in command:
            installed["value"] = True
        return subprocess.CompletedProcess(command, 0, stdout=f"ran {command}", stderr="")

    monkeypatch.setattr(provider_tools, "_is_installed", fake_is_installed)

    result = install_ai_provider_tool(
        tool="gcloud",
        profile_name="vps_public",
        repo_root=repo,
        execute=True,
        command_runner=fake_runner,
        timestamp="2026-06-17T00:00:00+00:00",
    )

    assert result["status"] == "pass"
    assert len(calls) == len(result["commands"])
    assert calls[-1] == "gcloud --version"
    saved = json.loads(Path(result["artifactPath"]).read_text(encoding="utf-8"))
    assert saved["status"] == "pass"
    assert saved["results"][-1]["id"] == "verify_gcloud_version"


def test_ai_provider_tool_execute_stops_on_failure(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    calls: list[str] = []

    def fake_runner(command: str, **kwargs):  # type: ignore[no-untyped-def]
        calls.append(command)
        code = 7 if "apt-get update" in command else 0
        return subprocess.CompletedProcess(command, code, stdout="", stderr="network failed" if code else "")

    monkeypatch.setattr(provider_tools, "_is_installed", lambda tool: False)

    result = install_ai_provider_tool(
        tool="gcloud",
        profile_name="vps_public",
        repo_root=repo,
        execute=True,
        command_runner=fake_runner,
        timestamp="2026-06-17T00:00:00+00:00",
    )

    assert result["status"] == "fail"
    assert len(calls) == 1
    assert result["results"][0]["returncode"] == 7
    assert "network failed" in result["results"][0]["stderr"]


def test_ai_provider_tool_skips_when_already_installed(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    calls: list[str] = []

    monkeypatch.setattr(provider_tools, "_is_installed", lambda tool: True)

    result = install_ai_provider_tool(
        tool="vertex",
        profile_name="vps_public",
        repo_root=repo,
        execute=True,
        command_runner=lambda command, **kwargs: calls.append(command) or subprocess.CompletedProcess(command, 0, stdout="", stderr=""),
        timestamp="2026-06-17T00:00:00+00:00",
    )

    assert result["status"] == "already_installed"
    assert calls == []
    assert result["alreadyInstalled"] is True
