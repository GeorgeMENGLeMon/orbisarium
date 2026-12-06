from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.state import runtime_state_db_path
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now, write_json


TOPIC_ID = "topic_ai_provider_readiness"
TASK_TYPE = "ai_provider_readiness_repair"


def _stamp(value: str) -> str:
    return re.sub(r"[-:]", "", value).replace("+00:00", "Z").replace(".", "")


def _digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:size]


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if any(token in lowered for token in ("key", "token", "secret", "authorization", "password")):
                out[str(key)] = "<redacted>"
            else:
                out[str(key)] = _redact(item)
        return out
    if isinstance(value, list):
        return [_redact(item) for item in value]
    if isinstance(value, str):
        lowered = value.lower()
        if "bearer " in lowered or "api_key" in lowered or "apikey" in lowered or "sk-" in value:
            return "<redacted>"
    return value


def _provider_candidates(readiness: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = readiness.get("providerReadinessMatrix")
    if not isinstance(rows, list):
        return []
    candidates: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        provider = str(row.get("provider") or "")
        remediation = str(row.get("remediationId") or "")
        if not provider:
            continue
        key = (provider, remediation)
        if key in seen:
            continue
        seen.add(key)
        candidates.append(
            {
                "provider": provider,
                "model": row.get("model") or "",
                "reasoningTier": row.get("reasoningTier") or "",
                "missingReasons": row.get("missingReasons") if isinstance(row.get("missingReasons"), list) else [],
                "remediationId": remediation,
            }
        )
    return candidates


def _recommended_provider(handoff: Mapping[str, Any]) -> str:
    path = handoff.get("recommendedPath")
    if isinstance(path, dict):
        return str(path.get("provider") or "")
    return ""


def _recommended_reason(handoff: Mapping[str, Any]) -> str:
    path = handoff.get("recommendedPath")
    if isinstance(path, dict):
        return str(path.get("reason") or "")
    return ""


def _ensure_topic(conn: sqlite3.Connection, *, now: str) -> None:
    conn.execute(
        """
        INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES (?, 'AI Provider Readiness', 'active', 'p0', '{}', ?, ?)
        ON CONFLICT(id) DO UPDATE SET updated_at=excluded.updated_at
        """,
        (TOPIC_ID, now, now),
    )


def _task_payload(
    *,
    readiness: Mapping[str, Any],
    handoff: Mapping[str, Any] | None,
    watcher: Mapping[str, Any] | None,
    created_at: str,
) -> dict[str, Any]:
    handoff = handoff or {}
    watcher = watcher or {}
    blockers = handoff.get("blockers") if isinstance(handoff.get("blockers"), list) else []
    payload = {
        "schemaVersion": 1,
        "generated_by": "ai_provider_blocker_task",
        "manual_provider_task": True,
        "created_at": created_at,
        "readiness_status": readiness.get("status") or "",
        "watcher_status": watcher.get("status") or "",
        "watcher_action": watcher.get("action") or "",
        "handoff_status": handoff.get("status") or "",
        "recommended_provider": _recommended_provider(handoff),
        "recommended_reason": _recommended_reason(handoff),
        "blockers": [str(item) for item in blockers],
        "provider_candidates": _provider_candidates(readiness),
        "readiness_artifact": readiness.get("artifactPath") or watcher.get("readinessArtifactPath") or "",
        "handoff_artifact": handoff.get("jsonPath") or watcher.get("handoffJsonPath") or "",
        "handoff_markdown": handoff.get("markdownPath") or watcher.get("handoffMarkdownPath") or "",
        "verification_command": "python3 scripts/ai_provider_readiness.py --profile vps_public",
        "activation_command": "python3 scripts/activate_ai_provider_after_auth.py --profile vps_public --execute",
        "acceptable_provider_paths": [
            "CPA_API_KEY + optional CPA_BASE_URL",
            "GEMINI_API_KEY + optional GETINFO_GEMINI_API_MODEL",
            "Vertex ADC via gcloud auth application-default login --no-launch-browser",
            "Codex CLI authenticated on the VPS service account",
        ],
        "non_goals": [
            "Do not store API keys or OAuth tokens in task_json.",
            "Do not mark this task completed until readiness status is pass.",
            "Do not run downstream dynamic research contracts while this task is blocked.",
        ],
    }
    return _redact(payload)


def persist_ai_provider_blocker_task(
    *,
    repo_root: str | Path,
    profile_name: str | None = None,
    readiness: Mapping[str, Any],
    handoff: Mapping[str, Any] | None = None,
    watcher: Mapping[str, Any] | None = None,
    env: Mapping[str, str] | None = None,
    timestamp: str | None = None,
    write_artifact: bool = True,
) -> dict[str, Any]:
    """Persist AI provider readiness blockers into the durable runtime backlog.

    Notifications are useful, but they are not enough for a long-running
    research system. This bridge turns the blocker into a stable manual
    exploration/ops task so WebUI, backup/restore, goal-loop, and self-evolution
    views all see the same operational truth.
    """

    repo = Path(repo_root).expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo)
    created_at = timestamp or utc_now()
    deployment_dir = profile.paths["home"] / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True, exist_ok=True)
    artifact_path = deployment_dir / f"ai-provider-blocker-task-{_stamp(created_at)}.json"

    readiness_status = str(readiness.get("status") or "unknown")
    if readiness_status == "pass":
        result = {
            "schemaVersion": 1,
            "status": "skipped_ready",
            "createdAt": created_at,
            "profile": profile.name,
            "repo": str(repo),
            "taskInserted": False,
            "reason": "AI provider readiness already passes.",
            "artifactPath": str(artifact_path),
        }
        if write_artifact:
            write_json(artifact_path, result)
        return result

    db_path = runtime_state_db_path(profile)
    if db_path is None:
        result = {
            "schemaVersion": 1,
            "status": "skipped_no_runtime_state",
            "createdAt": created_at,
            "profile": profile.name,
            "repo": str(repo),
            "taskInserted": False,
            "reason": "Runtime state DB is disabled.",
            "artifactPath": str(artifact_path),
        }
        if write_artifact:
            write_json(artifact_path, result)
        return result

    db_path.parent.mkdir(parents=True, exist_ok=True)
    init_sqlite(db_path)
    recommended_provider = _recommended_provider(handoff or {}) or "dynamic_provider"
    query = f"Resolve AI provider readiness for dynamic research agents via {recommended_provider}"
    payload = _task_payload(readiness=readiness, handoff=handoff, watcher=watcher, created_at=created_at)
    task_id = f"ai_provider_readiness_task_{_digest(TOPIC_ID, query)}"
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        _ensure_topic(conn, now=created_at)
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
               query, rationale, task_json, created_at, updated_at)
            VALUES (?, ?, NULL, ?, 'blocked', 'p0', 'public', ?, ?, ?, ?, ?)
            ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
              status=CASE
                WHEN exploration_tasks.status IN ('completed', 'running') THEN exploration_tasks.status
                ELSE 'blocked'
              END,
              priority='p0',
              rationale=excluded.rationale,
              task_json=excluded.task_json,
              updated_at=excluded.updated_at
            """,
            (
                task_id,
                TOPIC_ID,
                TASK_TYPE,
                query,
                "Configure and verify one high-reasoning AI provider before dynamic research lanes can run.",
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
                created_at,
                created_at,
            ),
        )
        row = conn.execute(
            """
            SELECT id, task_type, status, priority, query, task_json
            FROM exploration_tasks
            WHERE topic_id = ? AND task_type = ? AND query = ?
            """,
            (TOPIC_ID, TASK_TYPE, query),
        ).fetchone()
        task = dict(row) if row else {}

    result = {
        "schemaVersion": 1,
        "status": "blocked_task_persisted",
        "createdAt": created_at,
        "profile": profile.name,
        "repo": str(repo),
        "runtimeStateDb": str(db_path),
        "taskInserted": True,
        "task": {
            "id": task.get("id"),
            "taskType": task.get("task_type"),
            "status": task.get("status"),
            "priority": task.get("priority"),
            "query": task.get("query"),
        },
        "recommendedProvider": recommended_provider,
        "artifactPath": str(artifact_path),
    }
    if write_artifact:
        write_json(artifact_path, _redact(result))
    return result
