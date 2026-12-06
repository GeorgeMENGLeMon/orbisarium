from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any

from getinfo.runtime.ai_provider_activation_watcher import run_ai_provider_activation_watcher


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
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def _repo(tmp_path: Path) -> tuple[Path, Path]:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    return repo, runtime


def test_ai_provider_watcher_blocks_and_writes_handoff_when_readiness_fails(tmp_path: Path) -> None:
    repo, runtime = _repo(tmp_path)
    calls: list[str] = []

    def readiness(**_kwargs: Any) -> dict[str, Any]:
        calls.append("readiness")
        return {
            "status": "fail",
            "artifactPath": str(runtime / "artifacts/deployment/readiness.json"),
            "providerReadinessMatrix": [
                {
                    "agentId": "expert_lens_worker",
                    "provider": "cpa_chatgpt",
                    "model": "gpt-5.5-high",
                    "reasoningTier": "high",
                    "available": False,
                    "missingReasons": ["missing_cpa_api_key"],
                    "remediationId": "configure_cpa_chatgpt",
                }
            ],
        }

    def activation(**_kwargs: Any) -> dict[str, Any]:
        calls.append("activation")
        return {"status": "pass"}

    def handoff(**_kwargs: Any) -> dict[str, Any]:
        calls.append("handoff")
        return {
            "status": "blocked",
            "jsonPath": str(runtime / "artifacts/deployment/handoff.json"),
            "markdownPath": str(runtime / "artifacts/deployment/handoff.md"),
            "recommendedPath": {"provider": "cpa_chatgpt", "reason": "most direct high-reasoning path"},
            "blockers": ["No high-reasoning provider is currently selectable."],
        }

    result = run_ai_provider_activation_watcher(
        repo_root=repo,
        profile_name="vps_public",
        timestamp="2026-06-17T16:20:00+00:00",
        readiness_runner=readiness,
        activation_runner=activation,
        handoff_runner=handoff,
    )

    assert result["status"] == "blocked"
    assert result["action"] == "handoff_blocked"
    assert result["readinessStatus"] == "fail"
    assert result["handoffStatus"] == "blocked"
    assert result["blockerTaskStatus"] == "blocked_task_persisted"
    assert result["blockerTaskId"].startswith("ai_provider_readiness_task_")
    assert Path(result["blockerTaskArtifactPath"]).exists()
    assert calls == ["readiness", "handoff"]
    assert Path(result["artifactPath"]).exists()
    with sqlite3.connect(runtime / "data" / "runtime.sqlite") as conn:
        row = conn.execute(
            """
            SELECT task_type, status, task_json
            FROM exploration_tasks
            WHERE task_type='ai_provider_readiness_repair'
            """
        ).fetchone()
    assert row is not None
    assert row[0] == "ai_provider_readiness_repair"
    assert row[1] == "blocked"
    assert json.loads(row[2])["recommended_provider"] == "cpa_chatgpt"


def test_ai_provider_watcher_executes_activation_when_readiness_passes(tmp_path: Path) -> None:
    repo, runtime = _repo(tmp_path)
    calls: list[str] = []

    def readiness(**_kwargs: Any) -> dict[str, Any]:
        calls.append("readiness")
        return {"status": "pass", "artifactPath": str(runtime / "artifacts/deployment/readiness.json")}

    def activation(**kwargs: Any) -> dict[str, Any]:
        calls.append("activation")
        assert kwargs["execute"] is True
        assert kwargs["profile_name"] == "vps_public"
        return {
            "status": "pass",
            "artifactPath": str(runtime / "artifacts/deployment/activation.json"),
        }

    result = run_ai_provider_activation_watcher(
        repo_root=repo,
        profile_name="vps_public",
        timestamp="2026-06-17T16:21:00+00:00",
        readiness_runner=readiness,
        activation_runner=activation,
    )

    assert result["status"] == "pass"
    assert result["action"] == "activation_executed"
    assert result["activationStatus"] == "pass"
    assert calls == ["readiness", "activation"]


def test_ai_provider_watcher_idles_after_successful_activation(tmp_path: Path) -> None:
    repo, runtime = _repo(tmp_path)
    deployment = runtime / "artifacts" / "deployment"
    deployment.mkdir(parents=True)
    (deployment / "ai-provider-activation-20260617T160000Z.json").write_text(
        json.dumps(
            {
                "status": "pass",
                "profile": "vps_public",
                "createdAt": "2026-06-17T16:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )
    (deployment / "ai-provider-activation-watcher-20260617T161000Z.json").write_text(
        json.dumps(
            {
                "status": "blocked",
                "profile": "vps_public",
                "createdAt": "2026-06-17T16:10:00+00:00",
            }
        ),
        encoding="utf-8",
    )
    calls: list[str] = []

    def readiness(**_kwargs: Any) -> dict[str, Any]:
        calls.append("readiness")
        return {"status": "pass", "artifactPath": str(deployment / "readiness.json")}

    def activation(**_kwargs: Any) -> dict[str, Any]:
        calls.append("activation")
        return {"status": "pass"}

    result = run_ai_provider_activation_watcher(
        repo_root=repo,
        profile_name="vps_public",
        timestamp="2026-06-17T16:22:00+00:00",
        readiness_runner=readiness,
        activation_runner=activation,
    )

    assert result["status"] == "pass"
    assert result["action"] == "idle_already_activated"
    assert result["alreadyActivated"] is True
    assert result["activationFresh"] is True
    assert result["latestActivationPath"].endswith("ai-provider-activation-20260617T160000Z.json")
    assert calls == ["readiness"]


def test_ai_provider_watcher_reruns_when_activation_inputs_changed(tmp_path: Path) -> None:
    repo, runtime = _repo(tmp_path)
    deployment = runtime / "artifacts" / "deployment"
    deployment.mkdir(parents=True)
    activation_path = deployment / "ai-provider-activation-20260617T160000Z.json"
    activation_path.write_text(
        json.dumps(
            {
                "status": "pass",
                "profile": "vps_public",
                "createdAt": "2026-06-17T16:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )
    watched = repo / "contracts" / "daily-heavy-intelligence.yaml"
    watched.parent.mkdir(parents=True)
    watched.write_text('{"id":"daily-heavy"}', encoding="utf-8")
    old = time.time() - 100
    new = time.time() + 10
    os.utime(activation_path, (old, old))
    os.utime(watched, (new, new))
    calls: list[str] = []

    def readiness(**_kwargs: Any) -> dict[str, Any]:
        calls.append("readiness")
        return {"status": "pass", "artifactPath": str(deployment / "readiness.json")}

    def activation(**_kwargs: Any) -> dict[str, Any]:
        calls.append("activation")
        return {"status": "pass", "artifactPath": str(deployment / "activation-rerun.json")}

    result = run_ai_provider_activation_watcher(
        repo_root=repo,
        profile_name="vps_public",
        timestamp="2026-06-17T16:22:30+00:00",
        readiness_runner=readiness,
        activation_runner=activation,
    )

    assert result["status"] == "pass"
    assert result["alreadyActivated"] is True
    assert result["activationFresh"] is False
    assert result["activationStaleness"]["stale"] is True
    assert result["activationStaleness"]["newerInputs"][0]["path"] == "contracts/daily-heavy-intelligence.yaml"
    assert result["action"] == "activation_executed"
    assert calls == ["readiness", "activation"]


def test_ai_provider_watcher_force_reruns_after_successful_activation(tmp_path: Path) -> None:
    repo, runtime = _repo(tmp_path)
    deployment = runtime / "artifacts" / "deployment"
    deployment.mkdir(parents=True)
    (deployment / "ai-provider-activation-20260617T160000Z.json").write_text(
        json.dumps({"status": "pass", "profile": "vps_public"}),
        encoding="utf-8",
    )
    calls: list[str] = []

    def readiness(**_kwargs: Any) -> dict[str, Any]:
        calls.append("readiness")
        return {"status": "pass", "artifactPath": str(deployment / "readiness.json")}

    def activation(**_kwargs: Any) -> dict[str, Any]:
        calls.append("activation")
        return {"status": "pass", "artifactPath": str(deployment / "activation-rerun.json")}

    result = run_ai_provider_activation_watcher(
        repo_root=repo,
        profile_name="vps_public",
        timestamp="2026-06-17T16:23:00+00:00",
        force=True,
        readiness_runner=readiness,
        activation_runner=activation,
    )

    assert result["status"] == "pass"
    assert result["action"] == "activation_executed"
    assert calls == ["readiness", "activation"]
