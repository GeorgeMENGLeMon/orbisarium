from __future__ import annotations

import json
import subprocess
from pathlib import Path

from getinfo.runtime.ai_provider_readiness import run_ai_provider_readiness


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


def _write_research_agents(repo: Path) -> Path:
    path = repo / "config" / "research-agents.yaml"
    path.write_text(
        json.dumps(
            {
                "default": {
                    "provider_chain": ["cpa_chatgpt", "gemini_api_key"],
                    "models": {"cpa_chatgpt": "gpt-5.5-high", "gemini_api_key": "gemini-2.5-pro"},
                }
            }
        ),
        encoding="utf-8",
    )
    return path


def test_ai_provider_readiness_passes_with_runtime_gemini_env(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    config_path = _write_research_agents(repo)
    env_path = runtime / "secrets" / "env" / "getinformation.env"
    env_path.parent.mkdir(parents=True)
    env_path.write_text("GEMINI_API_KEY=runtime-secret\n", encoding="utf-8")

    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.delenv("CPA_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    result = run_ai_provider_readiness(repo_root=repo, profile_name="vps_public", write_artifact=True)

    assert result["status"] == "pass"
    assert result["envMarkers"]["GEMINI_API_KEY"] is True
    assert {item["selected_provider"] for item in result["agents"]} == {"gemini_api_key"}
    assert result["liveExpertLensReadiness"]["status"] == "pass"
    assert result["liveExpertLensReadiness"]["selectedHighReasoningCount"] == 3
    assert {
        (item["agentId"], item["provider"], item["available"], item["reasoningTier"])
        for item in result["providerReadinessMatrix"]
        if item["selected"]
    } == {
        ("neutral_frontier_researcher_baseline", "gemini_api_key", True, "high"),
        ("expert_lens_worker", "gemini_api_key", True, "high"),
        ("expert_lens_cross_debate_critic", "gemini_api_key", True, "high"),
    }
    artifact_text = Path(result["artifactPath"]).read_text(encoding="utf-8")
    assert "runtime-secret" not in artifact_text
    assert "GEMINI_API_KEY" not in __import__("os").environ


def test_ai_provider_readiness_honors_explicit_agent_config_environment(
    tmp_path: Path,
    monkeypatch,
) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    config_path = repo / "config" / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "default": {
                    "provider_chain": ["gemini_api_key"],
                    "models": {"gemini_api_key": "explicit-env-model"},
                }
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.delenv("GETINFO_RESEARCH_AGENTS_CONFIG", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    diagnostic_envs: list[dict[str, str] | None] = []
    monkeypatch.setattr(
        "getinfo.runtime.ai_provider_readiness.ai_agents._vertex_adc_available",
        lambda env=None: diagnostic_envs.append(env) or False,
    )
    result = run_ai_provider_readiness(
        repo_root=repo,
        profile_name="vps_public",
        env={
            "GETINFO_ENV": "test",
            "GETINFO_HOME": str(runtime),
            "GETINFO_RUNTIME_PROFILE": "vps_public",
            "GETINFO_RESEARCH_AGENTS_CONFIG": str(config_path),
            "GEMINI_API_KEY": "explicit-runtime-secret",
        },
        write_artifact=False,
    )

    assert result["status"] == "pass"
    assert {item["selected_provider"] for item in result["agents"]} == {
        "gemini_api_key"
    }
    assert {item["selected_model"] for item in result["agents"]} == {
        "explicit-env-model"
    }
    assert diagnostic_envs and diagnostic_envs[-1] is not None
    assert diagnostic_envs[-1]["GEMINI_API_KEY"] == "explicit-runtime-secret"


def test_ai_provider_readiness_uses_route_reasoning_effort_for_sol_models(
    tmp_path: Path,
    monkeypatch,
) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    config_path = repo / "config" / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "default": {
                    "provider_chain": ["cpa_chatgpt"],
                    "models": {"cpa_chatgpt": "gpt-5.6-sol"},
                    "reasoning_effort": "xhigh",
                }
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.setenv("CPA_API_KEY", "test-secret")

    result = run_ai_provider_readiness(
        repo_root=repo,
        profile_name="vps_public",
        write_artifact=False,
    )

    selected = [item for item in result["providerReadinessMatrix"] if item["selected"]]
    assert result["liveExpertLensReadiness"]["status"] == "pass"
    assert result["liveExpertLensReadiness"]["selectedHighReasoningCount"] == 3
    assert {item["reasoningTier"] for item in selected} == {"high"}
    assert {item["reasoningEffort"] for item in selected} == {"xhigh"}


def test_ai_provider_readiness_fails_with_actionable_remediation(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    config_path = _write_research_agents(repo)

    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.delenv("CPA_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    result = run_ai_provider_readiness(repo_root=repo, profile_name="vps_public", write_artifact=False)

    assert result["status"] == "fail"
    assert all(item["status"] == "fail" for item in result["agents"])
    assert {item["id"] for item in result["remediation"]} >= {
        "configure_cpa_chatgpt",
        "configure_gemini_api_key",
        "configure_codex_cli",
    }
    remediation = {item["id"]: item for item in result["remediation"]}
    assert "--env-file /path/to/provider.env" in remediation["configure_cpa_chatgpt"]["env_file_command"]
    assert "--json-file /path/to/cpa-provider.json" in remediation["configure_cpa_chatgpt"]["json_file_command"]
    assert "--env-file /path/to/provider.env" in remediation["configure_gemini_api_key"]["env_file_command"]
    assert all("activate_ai_provider_after_auth.py" in item["post_auth_activation"] for item in result["remediation"])


def test_ai_provider_readiness_does_not_count_gcloud_without_adc_token(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    config_path = repo / "config" / "research-agents.yaml"
    config_path.write_text(
        json.dumps(
            {
                "default": {
                    "provider_chain": ["vertex_gemini"],
                    "models": {"vertex_gemini": "gemini-3.5-flash"},
                }
            }
        ),
        encoding="utf-8",
    )
    env_path = runtime / "secrets" / "env" / "getinformation.env"
    env_path.parent.mkdir(parents=True)
    env_path.write_text("GCP_PROJECT_ID=project-test\nGCP_LOCATION=global\n", encoding="utf-8")

    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.setenv("GETINFO_ALLOW_EXTERNAL_PROVIDER_PROBES", "1")
    monkeypatch.setattr("getinfo.intelligence.ai_agents._find_gcloud", lambda: "/usr/bin/gcloud")
    monkeypatch.setattr(
        "getinfo.intelligence.ai_agents.subprocess.run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args[0], 1, stdout="", stderr="not logged in"),
    )

    result = run_ai_provider_readiness(repo_root=repo, profile_name="vps_public", write_artifact=False)

    assert result["status"] == "fail"
    assert result["envMarkers"]["GCP_PROJECT_ID"] is True
    assert result["providerDiagnostics"]["vertexGemini"]["projectConfigured"] is True
    assert result["providerDiagnostics"]["vertexGemini"]["gcloudAvailable"] is True
    assert result["providerDiagnostics"]["vertexGemini"]["adcTokenAvailable"] is False
    assert result["liveExpertLensReadiness"]["status"] == "fail"
    assert result["liveExpertLensReadiness"]["missingAgentIds"] == [
        "expert_lens_cross_debate_critic",
        "expert_lens_worker",
        "neutral_frontier_researcher_baseline",
    ]
    vertex_candidates = [
        item for item in result["providerReadinessMatrix"] if item["provider"] == "vertex_gemini"
    ]
    assert vertex_candidates
    assert all("missing_vertex_adc_token" in item["missingReasons"] for item in vertex_candidates)
    assert {item["remediationId"] for item in vertex_candidates} == {"vertex_adc_login_required"}
    remediation = {item["id"]: item for item in result["remediation"]}
    assert "vertex_adc_login_required" in remediation
    assert "gcloud auth application-default login --no-launch-browser" in remediation["vertex_adc_login_required"]["required_command"]
    assert "activate_ai_provider_after_auth.py" in remediation["vertex_adc_login_required"]["post_auth_activation"]
    assert "install_vertex_gcloud_cli" not in remediation
    assert result["agents"][0]["provider_chain"][0]["provider"] == "vertex_gemini"
    assert result["agents"][0]["provider_chain"][0]["available"] is False


def test_ai_provider_readiness_recommends_gcloud_install_when_vertex_tool_missing(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    config_path = repo / "config" / "research-agents.yaml"
    config_path.write_text(
        json.dumps({"default": {"provider_chain": ["vertex_gemini"], "models": {"vertex_gemini": "gemini-3.5-flash"}}}),
        encoding="utf-8",
    )
    env_path = runtime / "secrets" / "env" / "getinformation.env"
    env_path.parent.mkdir(parents=True)
    env_path.write_text("GCP_PROJECT_ID=project-test\nGCP_LOCATION=global\n", encoding="utf-8")

    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.setenv("GETINFO_ALLOW_EXTERNAL_PROVIDER_PROBES", "1")
    monkeypatch.setattr("getinfo.intelligence.ai_agents._find_gcloud", lambda: None)

    result = run_ai_provider_readiness(repo_root=repo, profile_name="vps_public", write_artifact=False)

    remediation = {item["id"]: item for item in result["remediation"]}
    assert result["providerDiagnostics"]["vertexGemini"]["gcloudAvailable"] is False
    assert "install_vertex_gcloud_cli" in remediation
    assert "scripts/install_ai_provider_tool.py" in remediation["install_vertex_gcloud_cli"]["command"]
    assert "vertex_adc_login_required" not in remediation


def test_ai_provider_readiness_does_not_count_codex_cli_without_exec_smoke(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    config_path = repo / "config" / "research-agents.yaml"
    config_path.write_text(
        json.dumps({"default": {"provider_chain": ["codex"], "models": {"codex": "gpt-5.5-high"}}}),
        encoding="utf-8",
    )

    def fake_run(*args, **kwargs):  # type: ignore[no-untyped-def]
        return subprocess.CompletedProcess(args[0], 1, stdout="", stderr="not logged in")

    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.setenv("GETINFO_CODEX_MODEL", "gpt-5.5-high")
    monkeypatch.setenv("GETINFO_ALLOW_EXTERNAL_PROVIDER_PROBES", "1")
    monkeypatch.setattr("getinfo.intelligence.ai_agents.shutil.which", lambda name: "/usr/local/bin/codex" if name == "codex" else None)
    monkeypatch.setattr("getinfo.intelligence.ai_agents.subprocess.run", fake_run)
    monkeypatch.setattr("getinfo.intelligence.ai_agents._CODEX_READINESS_CACHE", {})

    result = run_ai_provider_readiness(repo_root=repo, profile_name="vps_public", write_artifact=False)

    assert result["status"] == "fail"
    codex = result["providerDiagnostics"]["codexCli"]
    assert codex["installed"] is True
    assert codex["smokePassed"] is False
    assert codex["available"] is False
    assert codex["errorType"] == "codex_exec_smoke_failed"
    candidates = [item for item in result["providerReadinessMatrix"] if item["provider"] == "codex"]
    assert candidates
    assert all("codex_cli_not_authenticated_or_exec_failed" in item["missingReasons"] for item in candidates)


def test_ai_provider_readiness_counts_codex_only_after_exec_smoke_passes(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    config_path = repo / "config" / "research-agents.yaml"
    config_path.write_text(
        json.dumps({"default": {"provider_chain": ["codex"], "models": {"codex": "gpt-5.5-high"}}}),
        encoding="utf-8",
    )

    def fake_run(*args, **kwargs):  # type: ignore[no-untyped-def]
        return subprocess.CompletedProcess(args[0], 0, stdout='{"status":"ok"}', stderr="")

    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.setenv("GETINFO_CODEX_MODEL", "gpt-5.5-high")
    monkeypatch.setenv("GETINFO_ALLOW_EXTERNAL_PROVIDER_PROBES", "1")
    monkeypatch.setattr("getinfo.intelligence.ai_agents.shutil.which", lambda name: "/usr/local/bin/codex" if name == "codex" else None)
    monkeypatch.setattr("getinfo.intelligence.ai_agents.subprocess.run", fake_run)
    monkeypatch.setattr("getinfo.intelligence.ai_agents._CODEX_READINESS_CACHE", {})

    result = run_ai_provider_readiness(repo_root=repo, profile_name="vps_public", write_artifact=False)

    assert result["status"] == "pass"
    codex = result["providerDiagnostics"]["codexCli"]
    assert codex["installed"] is True
    assert codex["smokePassed"] is True
    assert codex["available"] is True
    assert result["liveExpertLensReadiness"]["status"] == "pass"
    assert {item["selected_provider"] for item in result["agents"]} == {"codex"}


def test_ai_provider_readiness_writes_fallback_artifact_when_profile_home_is_not_writable(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime-file"
    repo.mkdir()
    runtime.write_text("not a directory", encoding="utf-8")
    _write_profile_config(repo, runtime)
    config_path = _write_research_agents(repo)

    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.delenv("CPA_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    result = run_ai_provider_readiness(
        repo_root=repo,
        profile_name="vps_public",
        timestamp="2026-06-18T00:00:00+00:00",
        write_artifact=True,
    )

    path = Path(result["artifactPath"])
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert result["status"] == "fail"
    assert result["artifactWriteStatus"] == "fallback"
    assert result["preferredArtifactPath"].startswith(str(runtime))
    assert path == repo / "artifacts" / "deployment" / "ai-provider-readiness-20260618T000000+0000.json"
    assert payload["artifactWriteStatus"] == "fallback"
    assert payload["artifactAuthority"] == "local_fallback_not_authoritative_for_remote_profile"


def test_ai_provider_readiness_fallback_artifact_cannot_satisfy_remote_readiness(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime-file"
    repo.mkdir()
    runtime.write_text("not a directory", encoding="utf-8")
    _write_profile_config(repo, runtime)
    config_path = _write_research_agents(repo)

    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.setenv("GEMINI_API_KEY", "local-gemini-key")

    result = run_ai_provider_readiness(
        repo_root=repo,
        profile_name="vps_public",
        timestamp="2026-06-18T00:00:01+00:00",
        write_artifact=True,
    )

    payload = json.loads(Path(result["artifactPath"]).read_text(encoding="utf-8"))
    assert result["providerStatusBeforeArtifactWrite"] == "pass"
    assert result["status"] == "fail"
    assert payload["status"] == "fail"
    assert payload["providerStatusBeforeArtifactWrite"] == "pass"
