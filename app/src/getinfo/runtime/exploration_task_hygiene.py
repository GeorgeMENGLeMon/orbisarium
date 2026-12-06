from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.intelligence.exploration_loop import _normalize_generated_query
from getinfo.utils import append_jsonl, utc_now, write_json


MUTABLE_STATUSES = ("candidate", "queued", "blocked", "rejected", "paused")


def _loads(raw: str | None) -> dict[str, object]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def normalize_exploration_task_queries_conn(
    conn: sqlite3.Connection,
    *,
    run_id: str | None = None,
    artifact_dir: Path | None = None,
    execute: bool = False,
    limit: int = 1000,
) -> dict[str, Any]:
    """Normalize generated exploration task queries and pause duplicate intents.

    The deep-research loop can generate continuation tasks. This hygiene pass
    keeps those tasks from accumulating repeated boilerplate and prevents the
    scheduler from spending budget on duplicate noisy queries.
    """

    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT id, topic_id, task_type, status, query, task_json
        FROM exploration_tasks
        WHERE status IN ('candidate', 'queued', 'blocked', 'rejected', 'paused')
        ORDER BY updated_at DESC, id ASC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    now = utc_now()
    inspected = 0
    changed: list[dict[str, object]] = []
    action_counts: dict[str, int] = {}
    for row in rows:
        inspected += 1
        original_query = str(row["query"] or "")
        normalized_query = _normalize_generated_query(original_query, max_length=400)
        if not normalized_query or normalized_query == original_query:
            continue
        payload = _loads(row["task_json"])
        payload.setdefault("original_query", original_query)
        payload["query_normalized"] = True
        payload["query_normalized_at"] = now
        payload["query_normalized_by"] = "normalize_exploration_task_queries"
        item: dict[str, object] = {
            "id": row["id"],
            "status": row["status"],
            "old_query": original_query,
            "new_query": normalized_query,
            "action": "dry_run",
        }
        if execute:
            conflict = conn.execute(
                """
                SELECT id
                FROM exploration_tasks
                WHERE topic_id = ?
                  AND task_type = ?
                  AND query = ?
                  AND id != ?
                LIMIT 1
                """,
                (row["topic_id"], row["task_type"], normalized_query, row["id"]),
            ).fetchone()
            if conflict:
                payload["query_normalization_conflict"] = True
                payload["normalized_query"] = normalized_query
                payload["conflict_task_id"] = str(conflict["id"])
                item["action"] = "paused_duplicate"
                item["conflict_task_id"] = str(conflict["id"])
                conn.execute(
                    """
                    UPDATE exploration_tasks
                    SET status = 'paused', task_json = ?, updated_at = ?
                    WHERE id = ? AND status IN ('candidate', 'queued', 'blocked', 'rejected', 'paused')
                    """,
                    (json.dumps(payload, ensure_ascii=False, sort_keys=True), now, row["id"]),
                )
            else:
                item["action"] = "normalized"
                conn.execute(
                    """
                    UPDATE exploration_tasks
                    SET query = ?, task_json = ?, updated_at = ?
                    WHERE id = ? AND status IN ('candidate', 'queued', 'blocked', 'rejected', 'paused')
                    """,
                    (
                        normalized_query,
                        json.dumps(payload, ensure_ascii=False, sort_keys=True),
                        now,
                        row["id"],
                    ),
                )
        action = str(item["action"])
        action_counts[action] = action_counts.get(action, 0) + 1
        changed.append(item)
    if execute:
        conn.commit()
    result: dict[str, Any] = {
        "status": "pass",
        "run_id": run_id,
        "execute": execute,
        "inspected": inspected,
        "changed_count": len(changed),
        "action_counts": action_counts,
        "changed": changed[:50],
        "created_at": now,
    }
    if artifact_dir is not None:
        artifact_dir.mkdir(parents=True, exist_ok=True)
        write_json(artifact_dir / "exploration-task-hygiene.json", result)
        append_jsonl(
            artifact_dir / "exploration-task-hygiene.jsonl",
            {
                "event": "exploration_task_hygiene.completed",
                **{key: result[key] for key in ("run_id", "execute", "inspected", "changed_count", "action_counts")},
                "at": now,
            },
        )
    return result


def normalize_exploration_task_queries(
    db_path: Path,
    *,
    execute: bool = False,
    limit: int = 1000,
) -> dict[str, Any]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        result = normalize_exploration_task_queries_conn(conn, execute=execute, limit=limit)
        result["db_path"] = str(db_path)
        return result
    finally:
        conn.close()
