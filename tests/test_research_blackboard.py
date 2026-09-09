from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.intelligence.research_blackboard import compile_research_blackboard, schedule_blackboard_exploration_tasks
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now


def _conn(tmp_path: Path) -> sqlite3.Connection:
    db = tmp_path / "blackboard.sqlite"
    init_sqlite(db)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    return conn


def test_research_blackboard_compiles_topic_memory_and_next_actions(tmp_path: Path) -> None:
    now = utc_now()
    with _conn(tmp_path) as conn:
        conn.execute(
            """
            INSERT INTO sources (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
            VALUES ('src_single_blog', 'Single Blog', 'personal_blog', 'web', 'candidate', 2, NULL, 'fixture', '{}')
            """
        )
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_autoresearch', 'Autoresearch methodology', 'active', 'p0', '{}', ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO information_neurons
              (id, neuron_type, ref_id, title, activation_score, state, input_count,
               output_count, catalyst_count, refractory_score, neuron_json, updated_at)
            VALUES ('neuron_autoresearch', 'topic', 'topic_autoresearch',
                    'Autoresearch methodology', 92, 'firing', 3, 1, 2, 0.02, '{}', ?)
            """,
            (now,),
        )
        for idx in range(2):
            norm_id = f"ne_auto_{idx}"
            conn.execute(
                "INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json) VALUES (?, ?, ?, ?, ?)",
                (
                    norm_id,
                    f"raw_auto_{idx}",
                    f"https://example.com/autoresearch/{idx}",
                    f"fp_auto_{idx}",
                    json.dumps({"title": f"Autoresearch signal {idx}"}, ensure_ascii=False),
                ),
            )
            conn.execute(
                """
                INSERT INTO topic_evidence
                  (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
                   layer, privacy_level, observed_at, raw_json)
                VALUES (?, 'topic_autoresearch', 'normalized_event', ?, 'src_single_blog', ?,
                        90, 'commentary', 'public', ?, '{}')
                """,
                (f"te_auto_{idx}", norm_id, f"https://example.com/autoresearch/{idx}", now),
            )
        conn.execute(
            """
            INSERT INTO research_hypotheses
              (id, topic_id, title, layer, status, confidence, evidence_ids_json,
               hypothesis_json, created_at, updated_at)
            VALUES ('hyp_auto', 'topic_autoresearch',
                    'Autoresearch loops improve collector quality when judged by source diversity',
                    'inference', 'candidate', 0.72, ?, ?, ?, ?)
            """,
            (
                json.dumps(["ne_auto_0"], ensure_ascii=False),
                json.dumps(
                    {
                        "predicted_observation": "A mutation with better fallback search increases distinct source count.",
                        "disconfirming_evidence": "Coverage does not improve under the same query budget.",
                    },
                    ensure_ascii=False,
                ),
                now,
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
               query, rationale, task_json, created_at, updated_at)
            VALUES ('task_auto_gap', 'topic_autoresearch', 'hyp_auto', 'source_universe_gap_expansion',
                    'queued', 'p0', 'public', 'autoresearch official papers code benchmark',
                    'Close source diversity gaps.', '{}', ?, ?)
            """,
            (now, now),
        )

        result = compile_research_blackboard(
            conn,
            run_id="blackboard_test",
            artifact_dir=tmp_path,
            topic_limit=5,
        )
        artifact_row = conn.execute(
            "SELECT artifact_type, uri FROM artifacts WHERE artifact_type='research_blackboard_json'"
        ).fetchone()

    assert result["status"] == "pass"
    assert result["topic_count"] == 1
    assert result["unresolved_question_count"] >= 1
    assert result["next_action_count"] >= 1
    payload = json.loads(Path(result["artifact_path"]).read_text(encoding="utf-8"))
    topic = payload["topics"][0]
    assert topic["topic_id"] == "topic_autoresearch"
    assert topic["memory_state"] == "needs_more_context"
    assert "missing_source_document_chunks" in topic["unresolved_questions"]
    assert "too_few_distinct_sources" in topic["unresolved_questions"]
    assert topic["next_actions"][0]["kind"] == "exploration_task"
    assert Path(result["markdown_path"]).exists()
    assert artifact_row is not None
    assert artifact_row["uri"] == result["artifact_path"]


def test_blackboard_schedule_materializes_unresolved_gaps_as_exploration_tasks(tmp_path: Path) -> None:
    now = utc_now()
    with _conn(tmp_path) as conn:
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_no_tasks', 'Autoresearch opportunity radar', 'active', 'p0', '{}', ?, ?)
            """,
            (now, now),
        )
        result = schedule_blackboard_exploration_tasks(
            conn,
            run_id="blackboard_schedule_test",
            artifact_dir=tmp_path,
            topic_limit=5,
            limit=10,
        )
        rows = conn.execute(
            """
            SELECT task_type, status, priority, privacy_scope, query, task_json
            FROM exploration_tasks
            WHERE topic_id='topic_no_tasks'
            ORDER BY task_type, query
            """
        ).fetchall()

    assert result["status"] == "pass"
    assert result["materialized_count"] >= 3
    assert result["inserted_or_updated_count"] >= 3
    assert {row["status"] for row in rows} == {"candidate"}
    assert {row["privacy_scope"] for row in rows} == {"public"}
    task_types = {row["task_type"] for row in rows}
    assert "source_universe_gap_expansion" in task_types
    assert "research_hypothesis_discovery" in task_types
    assert "experiment_blueprint_research" in task_types
    payloads = [json.loads(row["task_json"]) for row in rows]
    assert {payload["generated_by"] for payload in payloads} == {"research_blackboard.schedule"}
    assert (tmp_path / "research-blackboard-schedule.json").exists()
    assert (tmp_path / "research-blackboard-scheduler.jsonl").exists()


def test_blackboard_schedule_does_not_duplicate_existing_open_source_tasks(tmp_path: Path) -> None:
    now = utc_now()
    with _conn(tmp_path) as conn:
        conn.execute(
            """
            INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
            VALUES ('topic_existing_task', 'Expert lens corpus depth', 'active', 'p1', '{}', ?, ?)
            """,
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
               query, rationale, task_json, created_at, updated_at)
            VALUES ('task_existing_gap', 'topic_existing_task', NULL, 'source_universe_gap_expansion',
                    'queued', 'p1', 'public', 'existing source gap task',
                    'Already open.', '{}', ?, ?)
            """,
            (now, now),
        )
        result = schedule_blackboard_exploration_tasks(
            conn,
            run_id="blackboard_schedule_existing_test",
            artifact_dir=tmp_path,
            topic_limit=5,
            limit=10,
        )
        rows = conn.execute(
            "SELECT task_type, query FROM exploration_tasks WHERE topic_id='topic_existing_task' ORDER BY task_type"
        ).fetchall()

    assert result["skipped_existing_open_count"] >= 1
    assert any(row["query"] == "existing source gap task" for row in rows)
    assert not any(row["query"].endswith("official papers code labs talks benchmarks community primary sources") for row in rows)
