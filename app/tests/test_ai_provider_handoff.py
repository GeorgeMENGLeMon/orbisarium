from __future__ import annotations

import json
import subprocess
from pathlib import Path

from getinfo.runtime.ai_provider_handoff import create_ai_provider_handoff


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


def _write_research_agents(repo: Path, providers: list[str]) -> Path:
    path = repo / "config" / "research-agents.yaml"
    path.write_text(
        json.dumps(
            {
                "default": {
                    "provider_chain": providers,
                    "models": {
                        "vertex_gemini": "gemini-3.5-flash",
                        "gemini_api_key": "gemini-2.5-pro",
                        "cpa_chatgpt": "gpt-5.5-high",
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    return path


def test_ai_provider_handoff_recommends_vertex_adc_when_closest(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    deployment = runtime / "artifacts" / "deployment"
    deployment.mkdir(parents=True)
    (deployment / "expert-lens-backlog-bridge-20260617T010000Z.json").write_text(
        json.dumps(
            {
                "status": "pass",
                "insertedTaskCount": 16,
                "candidateTaskCount": 15,
                "manualBlockedTaskCount": 1,
            }
        ),
        encoding="utf-8",
    )
    (deployment / "expert-lens-backlog-executor-20260617T010100Z.json").write_text(
        json.dumps(
            {
                "status": "pass",
                "after": {
                    "statusCounts": {"completed": 16, "blocked": 1},
                    "taskCounts": {"completed:expert_corpus_backfill": 9},
                    "expertCorpusDocumentCount": 65,
                    "expertIdeaSignatureCount": 40,
                    "sourceDocumentCount": 7838,
                    "documentChunkCount": 7952,
                },
            }
        ),
        encoding="utf-8",
    )
    config_path = _write_research_agents(repo, ["vertex_gemini", "cpa_chatgpt"])
    env_path = runtime / "secrets" / "env" / "getinformation.env"
    env_path.parent.mkdir(parents=True)
    env_path.write_text("GCP_PROJECT_ID=project-test\nGCP_LOCATION=global\n", encoding="utf-8")

    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.setattr("getinfo.intelligence.ai_agents.shutil.which", lambda name: None)
    monkeypatch.setattr("getinfo.intelligence.ai_agents._find_gcloud", lambda: "/usr/bin/gcloud")
    monkeypatch.setattr(
        "getinfo.intelligence.ai_agents.subprocess.run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args[0], 1, stdout="", stderr="not logged in"),
    )

    result = create_ai_provider_handoff(
        profile_name="vps_public",
        repo_root=repo,
        timestamp="2026-06-17T12:00:00+00:00",
    )

    assert result["status"] == "blocked"
    assert result["recommendedPath"]["provider"] == "vertex_gemini"
    assert result["providerWaitingProgress"]["insertedTaskCount"] == 16
    assert result["providerWaitingProgress"]["completedTaskCount"] == 16
    assert result["providerWaitingProgress"]["expertCorpusDocumentCount"] == 65
    assert result["providerWaitingProgress"]["documentChunkCount"] == 7952
    assert "application-default credentials" in " ".join(result["blockers"])
    assert Path(result["jsonPath"]).exists()
    artifact = json.loads(Path(result["jsonPath"]).read_text(encoding="utf-8"))
    assert artifact["jsonPath"] == result["jsonPath"]
    assert artifact["markdownPath"] == result["markdownPath"]
    markdown = Path(result["markdownPath"]).read_text(encoding="utf-8")
    assert "gcloud auth application-default login --no-launch-browser" in markdown
    assert "Provider-Waiting Progress" in markdown
    assert "expert corpus documents: `65`" in markdown
    assert "document chunks: `7952`" in markdown
    assert result["postAuthRecovery"]["chain"] == [
        "ai_provider_readiness",
        "daily_heavy_dynamic_contract",
        "expert_lens_acceptance",
        "goal_loop_status",
    ]
    assert "ai_provider_activation_watcher.py" in result["postAuthRecovery"]["watcherCommand"]
    assert "After Auth: Resume The Research Loop" in markdown
    assert "expert-lens acceptance status is pass" in markdown
    assert "activate_ai_provider_after_auth.py" in markdown
    assert "--env-file /path/to/provider.env" in markdown
    assert "runtime-secret" not in markdown
    assert "<paste key in local trusted shell>" in markdown


def test_ai_provider_handoff_ready_with_gemini_key_and_redacts_secret(tmp_path: Path, monkeypatch) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    config_path = _write_research_agents(repo, ["gemini_api_key"])
    secret = "super-secret-gemini-key"
    env_path = runtime / "secrets" / "env" / "getinformation.env"
    env_path.parent.mkdir(parents=True)
    env_path.write_text(f"GEMINI_API_KEY={secret}\n", encoding="utf-8")

    monkeypatch.setenv("GETINFO_RESEARCH_AGENTS_CONFIG", str(config_path))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    result = create_ai_provider_handoff(
        profile_name="vps_public",
        repo_root=repo,
        timestamp="2026-06-17T12:01:00+00:00",
    )

    assert result["status"] == "ready"
    assert result["readinessStatus"] == "pass"
    assert result["recommendedPath"]["provider"] == "gemini_api_key"
    artifact_text = Path(result["jsonPath"]).read_text(encoding="utf-8") + Path(result["markdownPath"]).read_text(encoding="utf-8")
    assert secret not in artifact_text
    assert "GEMINI_API_KEY" not in __import__("os").environ
