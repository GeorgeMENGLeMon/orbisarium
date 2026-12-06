from __future__ import annotations

import json
import subprocess
from pathlib import Path

from getinfo.runtime.ai_provider_bootstrap import bootstrap_ai_provider_env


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


def test_ai_provider_bootstrap_writes_non_secret_vertex_env(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)

    result = bootstrap_ai_provider_env(
        profile_name="vps_public",
        repo_root=repo,
        providers=["vertex"],
        source_env={
            "GCP_PROJECT_ID": "project-test",
            "GCP_LOCATION": "us-central1",
            "CPA_API_KEY": "secret-should-not-copy",
        },
        timestamp="2026-06-17T00:00:00+00:00",
    )

    env_path = runtime / "secrets" / "env" / "getinformation.env"
    env_text = env_path.read_text(encoding="utf-8")
    artifact_text = Path(result["artifactPath"]).read_text(encoding="utf-8")
    assert result["status"] == "pass"
    assert "GCP_PROJECT_ID=project-test" in env_text
    assert "GCP_LOCATION=us-central1" in env_text
    assert "secret-should-not-copy" not in env_text
    assert "secret-should-not-copy" not in artifact_text
    assert result["updates"] == {"GCP_LOCATION": "us-central1", "GCP_PROJECT_ID": "project-test"}


def test_ai_provider_bootstrap_requires_explicit_secret_copy(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)

    result = bootstrap_ai_provider_env(
        profile_name="vps_public",
        repo_root=repo,
        providers=["gemini"],
        source_env={"GEMINI_API_KEY": "secret-gemini", "GETINFO_GEMINI_API_MODEL": "gemini-2.5-pro"},
        timestamp="2026-06-17T00:00:00+00:00",
    )

    env_path = runtime / "secrets" / "env" / "getinformation.env"
    env_text = env_path.read_text(encoding="utf-8")
    artifact_text = Path(result["artifactPath"]).read_text(encoding="utf-8")
    assert "GETINFO_GEMINI_API_MODEL=gemini-2.5-pro" in env_text
    assert "GEMINI_API_KEY=secret-gemini" not in env_text
    assert result["summary"]["skipped_secret_keys"] == ["GEMINI_API_KEY"]
    assert "secret-gemini" not in artifact_text


def test_ai_provider_bootstrap_can_copy_secret_when_explicit(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)

    result = bootstrap_ai_provider_env(
        profile_name="vps_public",
        repo_root=repo,
        providers=["gemini"],
        include_secrets=True,
        source_env={"GEMINI_API_KEY": "secret-gemini"},
        timestamp="2026-06-17T00:00:00+00:00",
    )

    env_text = (runtime / "secrets" / "env" / "getinformation.env").read_text(encoding="utf-8")
    artifact_text = Path(result["artifactPath"]).read_text(encoding="utf-8")
    assert "GEMINI_API_KEY=secret-gemini" in env_text
    assert result["updates"]["GEMINI_API_KEY"] == "<redacted>"
    assert "secret-gemini" not in artifact_text


def test_ai_provider_bootstrap_can_read_dotenv_source_file_without_leaking_secret(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    env_file = tmp_path / "provider.env"
    env_file.write_text(
        "\n".join(
            [
                "# local provider handoff file",
                "export GEMINI_API_KEY='secret-from-dotenv'",
                "GETINFO_GEMINI_API_MODEL=gemini-2.5-pro",
                "",
            ]
        ),
        encoding="utf-8",
    )

    result = bootstrap_ai_provider_env(
        profile_name="vps_public",
        repo_root=repo,
        providers=["gemini"],
        include_secrets=True,
        source_env={},
        source_env_file=env_file,
        timestamp="2026-06-17T00:00:00+00:00",
    )

    env_text = (runtime / "secrets" / "env" / "getinformation.env").read_text(encoding="utf-8")
    artifact_text = Path(result["artifactPath"]).read_text(encoding="utf-8")
    assert result["status"] == "pass"
    assert result["sourceEnvFile"] == str(env_file)
    assert result["sourceEnvFileKeyCount"] == 2
    assert "GEMINI_API_KEY=secret-from-dotenv" in env_text
    assert "GETINFO_GEMINI_API_MODEL=gemini-2.5-pro" in env_text
    assert result["updates"]["GEMINI_API_KEY"] == "<redacted>"
    assert "secret-from-dotenv" not in artifact_text


def test_ai_provider_bootstrap_environment_overrides_dotenv(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    env_file = tmp_path / "provider.env"
    env_file.write_text("GETINFO_GEMINI_API_MODEL=gemini-from-file\n", encoding="utf-8")

    result = bootstrap_ai_provider_env(
        profile_name="vps_public",
        repo_root=repo,
        providers=["gemini"],
        source_env={"GETINFO_GEMINI_API_MODEL": "gemini-from-env"},
        source_env_file=env_file,
        timestamp="2026-06-17T00:00:00+00:00",
    )

    env_text = (runtime / "secrets" / "env" / "getinformation.env").read_text(encoding="utf-8")
    assert result["status"] == "pass"
    assert "GETINFO_GEMINI_API_MODEL=gemini-from-env" in env_text
    assert "gemini-from-file" not in env_text


def test_ai_provider_bootstrap_can_read_cpa_json_source_file_without_leaking_secret(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    json_file = tmp_path / "cpa-provider.json"
    json_file.write_text(
        json.dumps(
            {
                "api_key": "secret-from-json",
                "base_url": "https://cpa.example/v1",
                "model": "gpt-5.5-high",
                "api_style": "auto",
            }
        ),
        encoding="utf-8",
    )

    result = bootstrap_ai_provider_env(
        profile_name="vps_public",
        repo_root=repo,
        providers=["cpa"],
        include_secrets=True,
        source_env={},
        source_json_file=json_file,
        timestamp="2026-06-17T00:00:00+00:00",
    )

    env_text = (runtime / "secrets" / "env" / "getinformation.env").read_text(encoding="utf-8")
    artifact_text = Path(result["artifactPath"]).read_text(encoding="utf-8")
    assert result["status"] == "pass"
    assert result["sourceJsonFile"] == str(json_file)
    assert result["sourceJsonFileKeyCount"] == 4
    assert "CPA_API_KEY=secret-from-json" in env_text
    assert "CPA_BASE_URL=https://cpa.example/v1" in env_text
    assert "GETINFO_CPA_MODEL=gpt-5.5-high" in env_text
    assert "GETINFO_CPA_API_STYLE=auto" in env_text
    assert result["updates"]["CPA_API_KEY"] == "<redacted>"
    assert "secret-from-json" not in artifact_text


def test_ai_provider_bootstrap_can_read_nested_provider_json_and_env_overrides(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    json_file = tmp_path / "providers.json"
    json_file.write_text(
        json.dumps(
            {
                "providers": {
                    "cpa": {
                        "api_key": "secret-nested-json",
                        "base_url": "https://nested.example/v1",
                        "model": "gpt-5.4-high",
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    result = bootstrap_ai_provider_env(
        profile_name="vps_public",
        repo_root=repo,
        providers=["cpa"],
        include_secrets=True,
        source_env={"GETINFO_CPA_MODEL": "gpt-5.5-xhigh"},
        source_json_file=json_file,
        timestamp="2026-06-17T00:00:00+00:00",
    )

    env_text = (runtime / "secrets" / "env" / "getinformation.env").read_text(encoding="utf-8")
    artifact_text = Path(result["artifactPath"]).read_text(encoding="utf-8")
    assert result["status"] == "pass"
    assert "CPA_API_KEY=secret-nested-json" in env_text
    assert "CPA_BASE_URL=https://nested.example/v1" in env_text
    assert "GETINFO_CPA_MODEL=gpt-5.5-xhigh" in env_text
    assert "gpt-5.4-high" not in env_text
    assert "secret-nested-json" not in artifact_text


def test_ai_provider_bootstrap_remote_install_uses_stdin_not_command_line(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    calls: list[dict] = []

    def fake_runner(command, **kwargs):  # type: ignore[no-untyped-def]
        calls.append({"command": command, "input": kwargs.get("input", "")})
        return subprocess.CompletedProcess(command, 0, stdout='{"status":"pass"}', stderr="")

    result = bootstrap_ai_provider_env(
        profile_name="vps_public",
        repo_root=repo,
        host="info",
        providers=["gemini"],
        include_secrets=True,
        source_env={"GEMINI_API_KEY": "secret-gemini"},
        command_runner=fake_runner,
        timestamp="2026-06-17T00:00:00+00:00",
    )

    assert result["status"] == "pass"
    assert calls
    assert str(result["artifactPath"]).startswith(str(repo / "artifacts" / "deployment"))
    assert result["targetArtifactRoot"] == str(runtime / "artifacts" / "deployment")
    assert "secret-gemini" not in " ".join(calls[0]["command"])
    assert "secret-gemini" in calls[0]["input"]
    assert "secret-gemini" not in Path(result["artifactPath"]).read_text(encoding="utf-8")
