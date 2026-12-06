from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.runtime.ai_provider_blocker_task import persist_ai_provider_blocker_task


def _write_profile_config(repo: Path, runtime: Path) -> None:
    config_dir = repo / "config"
    config_dir.mkdir(parents=True)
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


def _blocked_readiness(secret: str = "sk-test-secret") -> dict:
    return {
        "status": "fail",
        "artifactPath": "/runtime/artifacts/deployment/ai-provider-readiness.json",
        "providerReadinessMatrix": [
            {
                "agentId": "expert_lens_worker",
                "provider": "cpa_chatgpt",
                "model": "gpt-5.5-high",
                "reasoningTier": "high",
                "available": False,
                "missingReasons": ["missing_cpa_api_key", f"api_key={secret}"],
                "remediationId": "configure_cpa_chatgpt",
            }
        ],
    }


def _blocked_handoff(secret: str = "sk-test-secret") -> dict:
    return {
        "status": "blocked",
        "jsonPath": "/runtime/artifacts/deployment/ai-provider-handoff.json",
        "markdownPath": "/runtime/artifacts/deployment/ai-provider-handoff.md",
        "recommendedPath": {
            "provider": "cpa_chatgpt",
            "reason": "CPA is the most direct high-reasoning route.",
        },
        "blockers": ["No high-reasoning provider is currently selectable.", f"Bearer {secret}"],
    }


def test_provider_blocker_task_persists_blocked_manual_task_idempotently(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)

    first = persist_ai_provider_blocker_task(
        repo_root=repo,
        profile_name="vps_public",
        readiness=_blocked_readiness(),
        handoff=_blocked_handoff(),
        timestamp="2026-06-18T12:00:00+00:00",
    )
    second = persist_ai_provider_blocker_task(
        repo_root=repo,
        profile_name="vps_public",
        readiness=_blocked_readiness(),
        handoff=_blocked_handoff(),
        timestamp="2026-06-18T13:00:00+00:00",
    )

    assert first["status"] == "blocked_task_persisted"
    assert second["status"] == "blocked_task_persisted"
    db_path = runtime / "data" / "runtime.sqlite"
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT task_type, status, priority, query, task_json
            FROM exploration_tasks
            WHERE task_type='ai_provider_readiness_repair'
            """
        ).fetchall()
    assert len(rows) == 1
    row = rows[0]
    assert row["status"] == "blocked"
    assert row["priority"] == "p0"
    assert "cpa_chatgpt" in row["query"]
    task_json = json.loads(row["task_json"])
    assert task_json["manual_provider_task"] is True
    assert task_json["recommended_provider"] == "cpa_chatgpt"
    assert task_json["activation_command"].endswith("activate_ai_provider_after_auth.py --profile vps_public --execute")


def test_provider_blocker_task_redacts_secret_like_values_from_task_and_artifact(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)
    secret = "sk-test-secret"

    result = persist_ai_provider_blocker_task(
        repo_root=repo,
        profile_name="vps_public",
        readiness=_blocked_readiness(secret),
        handoff=_blocked_handoff(secret),
        timestamp="2026-06-18T12:00:00+00:00",
    )

    artifact_text = Path(result["artifactPath"]).read_text(encoding="utf-8")
    db_path = runtime / "data" / "runtime.sqlite"
    with sqlite3.connect(db_path) as conn:
        task_json = conn.execute(
            "SELECT task_json FROM exploration_tasks WHERE task_type='ai_provider_readiness_repair'"
        ).fetchone()[0]
    assert secret not in artifact_text
    assert secret not in task_json
    assert "<redacted>" in task_json


def test_provider_blocker_task_skips_when_readiness_passes(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    runtime = tmp_path / "runtime"
    repo.mkdir()
    _write_profile_config(repo, runtime)

    result = persist_ai_provider_blocker_task(
        repo_root=repo,
        profile_name="vps_public",
        readiness={"status": "pass"},
        handoff={"status": "ready"},
        timestamp="2026-06-18T12:00:00+00:00",
    )

    assert result["status"] == "skipped_ready"
    assert result["taskInserted"] is False
