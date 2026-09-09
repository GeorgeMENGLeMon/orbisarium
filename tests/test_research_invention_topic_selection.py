from __future__ import annotations

import json
import sqlite3

from getinfo.intelligence.research_invention import _select_topics


def _selection_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE research_topics (
          id TEXT PRIMARY KEY,
          title TEXT NOT NULL,
          status TEXT NOT NULL
        );
        CREATE TABLE topic_evidence (
          id TEXT PRIMARY KEY,
          topic_id TEXT NOT NULL,
          evidence_type TEXT NOT NULL,
          layer TEXT NOT NULL,
          strength REAL NOT NULL
        );
        CREATE TABLE analysis_runs (
          id TEXT PRIMARY KEY,
          run_id TEXT NOT NULL,
          contract_id TEXT NOT NULL,
          status TEXT NOT NULL,
          selected_topics_json TEXT NOT NULL,
          started_at TEXT NOT NULL,
          finished_at TEXT,
          raw_json TEXT NOT NULL
        );
        """
    )
    topics = [
        ("topic_strength_a", "Strength A", "active"),
        ("topic_strength_b", "Strength B", "active"),
        ("topic_diagnosed_a", "Diagnosed A", "active"),
        ("topic_diagnosed_b", "Diagnosed B", "active"),
        ("topic_candidate_only", "Candidate only", "active"),
    ]
    conn.executemany(
        "INSERT INTO research_topics (id, title, status) VALUES (?, ?, ?)",
        topics,
    )
    evidence = [
        ("e1", "topic_strength_a", "normalized_event", "fact", 0.99),
        ("e2", "topic_strength_b", "normalized_event", "fact", 0.98),
        ("e3", "topic_diagnosed_a", "normalized_event", "fact", 0.61),
        ("e4", "topic_diagnosed_b", "normalized_event", "fact", 0.60),
        ("e5", "topic_candidate_only", "source_candidate", "commentary", 1.0),
    ]
    conn.executemany(
        """
        INSERT INTO topic_evidence
          (id, topic_id, evidence_type, layer, strength)
        VALUES (?, ?, ?, ?, ?)
        """,
        evidence,
    )
    return conn


def test_research_invention_prioritizes_current_daily_heavy_diagnostic_cohort() -> None:
    conn = _selection_db()
    conn.execute(
        """
        INSERT INTO analysis_runs
          (id, run_id, contract_id, status, selected_topics_json,
           started_at, finished_at, raw_json)
        VALUES (?, ?, 'daily-heavy-intelligence', 'partial_quality_failure', ?,
                '2026-07-29T12:00:00+00:00', '2026-07-29T12:30:00+00:00', '{}')
        """,
        (
            "daily_run_current",
            "run-current",
            json.dumps(["topic_diagnosed_a", "topic_diagnosed_b"]),
        ),
    )
    conn.commit()

    selected = _select_topics(conn, limit=2, run_id="run-current")

    assert [row["id"] for row in selected] == [
        "topic_diagnosed_a",
        "topic_diagnosed_b",
    ]


def test_research_invention_ignores_other_run_and_candidate_only_topics() -> None:
    conn = _selection_db()
    conn.execute(
        """
        INSERT INTO analysis_runs
          (id, run_id, contract_id, status, selected_topics_json,
           started_at, finished_at, raw_json)
        VALUES (?, ?, 'daily-heavy-intelligence', 'partial_quality_failure', ?,
                '2026-07-29T12:00:00+00:00', '2026-07-29T12:30:00+00:00', '{}')
        """,
        (
            "daily_run_other",
            "run-other",
            json.dumps(["topic_candidate_only", "topic_diagnosed_a"]),
        ),
    )
    conn.commit()

    selected = _select_topics(conn, limit=3, run_id="run-current")

    assert [row["id"] for row in selected] == [
        "topic_strength_a",
        "topic_strength_b",
        "topic_diagnosed_a",
    ]


def test_research_invention_continues_current_expansion_cohort_before_global_topics() -> None:
    conn = _selection_db()
    conn.execute(
        """
        INSERT INTO analysis_runs
          (id, run_id, contract_id, status, selected_topics_json,
           started_at, finished_at, raw_json)
        VALUES (?, ?, 'research-expansion', 'completed', ?,
                '2026-08-10T12:00:00+00:00', '2026-08-10T12:30:00+00:00', '{}')
        """,
        (
            "expansion_run_current",
            "run-current",
            json.dumps(["topic_diagnosed_a", "topic_diagnosed_b"]),
        ),
    )
    conn.commit()

    selected = _select_topics(conn, limit=2, run_id="run-current")

    assert [row["id"] for row in selected] == [
        "topic_diagnosed_a",
        "topic_diagnosed_b",
    ]
