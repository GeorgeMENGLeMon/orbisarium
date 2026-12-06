from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now
from scripts.normalize_exploration_task_queries import normalize_exploration_task_queries


def test_normalize_exploration_task_queries_repairs_mutable_rows_only(tmp_path: Path) -> None:
    db_path = tmp_path / "runtime.sqlite"
    init_sqlite(db_path)
    now = utc_now()
    bloated = (
        "AI Infrastructure follow-up evidence code papers contradictions "
        "follow-up evidence code papers contradictions"
    )
    completed_bloated = f"{bloated} completed"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO research_topics (id,title,status,priority,raw_json,created_at,updated_at) VALUES ('topic_norm','Normalize','active','p0','{}',?,?)",
            (now, now),
        )
        conn.executemany(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
               query, rationale, task_json, created_at, updated_at)
            VALUES (?, 'topic_norm', NULL, 'opportunity_search', ?, 'p0', 'public', ?, 'test', '{}', ?, ?)
            """,
            [
                ("task_queued", "queued", bloated, now, now),
                ("task_completed", "completed", completed_bloated, now, now),
                ("task_clean", "candidate", "AI Infrastructure follow-up evidence code papers contradictions", now, now),
            ],
        )
        conn.commit()

    dry = normalize_exploration_task_queries(db_path, execute=False)
    assert dry["changed_count"] == 1

    result = normalize_exploration_task_queries(db_path, execute=True)
    assert result["changed_count"] == 1

    with sqlite3.connect(db_path) as conn:
        rows = {
            row[0]: {"status": row[1], "query": row[2], "task_json": json.loads(row[3])}
            for row in conn.execute("SELECT id, status, query, task_json FROM exploration_tasks ORDER BY id")
        }

    assert rows["task_queued"]["status"] == "paused"
    assert rows["task_queued"]["query"] == bloated
    assert rows["task_queued"]["task_json"]["query_normalized"] is True
    assert rows["task_queued"]["task_json"]["original_query"] == bloated
    assert rows["task_queued"]["task_json"]["query_normalization_conflict"] is True
    assert rows["task_queued"]["task_json"]["normalized_query"].count("follow-up evidence code papers contradictions") == 1
    assert rows["task_completed"]["query"] == completed_bloated
    assert rows["task_clean"]["query"] == "AI Infrastructure follow-up evidence code papers contradictions"
