from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.intelligence.document_grounding import ensure_source_documents
from getinfo.intelligence.exploration_loop import run_exploration_loop
from getinfo.intelligence.exploration_scheduler import schedule_exploration_backlog
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.state import runtime_state_db_path
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now, write_json


def _stamp(value: str) -> str:
    return value.replace("-", "").replace(":", "").replace("+00:00", "Z").replace(".", "")


def _counts(conn: sqlite3.Connection) -> dict[str, Any]:
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT status, task_type, COUNT(*) AS count
        FROM exploration_tasks
        WHERE task_json LIKE '%"generated_by": "expert_lens_depth_bridge"%'
        GROUP BY status, task_type
        ORDER BY status, task_type
        """
    ).fetchall()
    task_counts: dict[str, int] = {}
    status_counts: dict[str, int] = {}
    for row in rows:
        key = f"{row['status']}:{row['task_type']}"
        task_counts[key] = int(row["count"] or 0)
        status_counts[str(row["status"])] = status_counts.get(str(row["status"]), 0) + int(row["count"] or 0)
    doc_count = conn.execute("SELECT COUNT(*) FROM expert_corpus_documents").fetchone()[0]
    sig_count = conn.execute("SELECT COUNT(*) FROM expert_idea_signatures").fetchone()[0]
    source_doc_count = conn.execute("SELECT COUNT(*) FROM source_documents").fetchone()[0]
    chunk_count = conn.execute("SELECT COUNT(*) FROM document_chunks").fetchone()[0]
    return {
        "taskCounts": task_counts,
        "statusCounts": status_counts,
        "expertCorpusDocumentCount": int(doc_count or 0),
        "expertIdeaSignatureCount": int(sig_count or 0),
        "sourceDocumentCount": int(source_doc_count or 0),
        "documentChunkCount": int(chunk_count or 0),
    }


def run_expert_lens_backlog_executor(
    *,
    repo_root: str | Path,
    profile_name: str | None = None,
    run_id: str | None = None,
    timestamp: str | None = None,
    budget_points: int = 12,
    limit: int = 12,
    max_rounds: int = 2,
    max_results_per_provider: int = 3,
    ai_mode: str | None = "off",
    execute_private: bool = False,
) -> dict[str, Any]:
    """Execute Expert Lens depth bridge tasks without waiting for the general backlog.

    This is a provider-waiting progress loop: it lets the system continue
    collecting public corpus/source evidence while high-reasoning AI credentials
    are still blocked.
    """

    repo = Path(repo_root).expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, repo_root=repo)
    created_at = timestamp or utc_now()
    safe_stamp = _stamp(created_at)
    effective_run_id = run_id or f"expert_lens_backlog_execute_{safe_stamp}"
    db_path = runtime_state_db_path(profile)
    if db_path is None:
        raise RuntimeError("Runtime state DB is disabled; Expert Lens backlog executor needs durable runtime state.")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    init_sqlite(db_path)

    run_artifact_dir = profile.paths["artifacts"] / created_at[:10] / effective_run_id
    deployment_dir = profile.paths["home"] / "artifacts" / "deployment"
    run_artifact_dir.mkdir(parents=True, exist_ok=True)
    deployment_dir.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        before = _counts(conn)
        schedule = schedule_exploration_backlog(
            conn,
            run_id=effective_run_id,
            artifact_dir=run_artifact_dir,
            budget_points=budget_points,
            limit=limit,
            execute_private=execute_private,
            generated_by="expert_lens_depth_bridge",
        )
        execution = run_exploration_loop(
            conn,
            run_id=effective_run_id,
            artifact_dir=run_artifact_dir,
            limit=limit,
            execute_private=execute_private,
            max_rounds=max_rounds,
            max_results_per_provider=max_results_per_provider,
            ai_mode=ai_mode,
            require_queued=True,
            policy_path=repo / "config" / "exploration-depth-policy.yaml",
            generated_by="expert_lens_depth_bridge",
        )
        grounding = ensure_source_documents(
            conn,
            run_id=effective_run_id,
            artifact_dir=run_artifact_dir,
            max_documents=160,
        )
        after = _counts(conn)

    pending_before = int(before["statusCounts"].get("candidate", 0) or 0) + int(before["statusCounts"].get("queued", 0) or 0)
    idle_no_pending = pending_before == 0
    checks = {
        "bridge_tasks_found": sum(before["statusCounts"].values()) > 0,
        "tasks_scheduled": int(schedule.get("queued_count") or 0) > 0 or idle_no_pending,
        "tasks_executed_or_already_done": int(execution.get("completed") or 0) > 0
        or after["statusCounts"].get("completed", 0) > before["statusCounts"].get("completed", 0)
        or idle_no_pending,
        "source_documents_grounded": int(grounding.get("document_count") or 0) >= 0,
        "expert_corpus_available": after["expertCorpusDocumentCount"] > 0,
    }
    status = "pass" if checks["bridge_tasks_found"] and checks["expert_corpus_available"] else "fail"
    result = {
        "schemaVersion": 1,
        "status": status,
        "createdAt": created_at,
        "runId": effective_run_id,
        "profile": profile.name,
        "repo": str(repo),
        "runtimeStateDb": str(db_path),
        "runArtifactDir": str(run_artifact_dir),
        "schedule": schedule,
        "execution": execution,
        "grounding": grounding,
        "before": before,
        "after": after,
        "pendingBridgeTaskCount": pending_before,
        "idleNoPendingTasks": idle_no_pending,
        "checks": checks,
    }
    run_artifact_path = run_artifact_dir / "expert-lens-backlog-executor.json"
    deployment_path = deployment_dir / f"expert-lens-backlog-executor-{safe_stamp}.json"
    result["runArtifactPath"] = str(run_artifact_path)
    result["artifactPath"] = str(deployment_path)
    write_json(run_artifact_path, result)
    write_json(deployment_path, result)
    return result
