from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from getinfo.collectors.common import ensure_runtime_source
from getinfo.ranking.candidate_queue import build_candidate_queue
from getinfo.ranking.feedback import record_feedback
from getinfo.ranking.ranker import _write_signal_event, score_candidates
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.storage.sync_registry import sync_people, sync_sources
from getinfo.utils import utc_now


def _conn(tmp_path: Path) -> sqlite3.Connection:
    db = tmp_path / "signal.sqlite"
    init_sqlite(db)
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    sync_sources(conn, "config/sources-registry.yaml")
    sync_people(conn, "config/people-registry.yaml")
    return conn


def _insert_normalized_event(
    conn: sqlite3.Connection,
    *,
    raw_id: str,
    source_id: str,
    title: str,
    url: str,
    normalized_id: str,
    normalized: dict[str, object],
) -> None:
    conn.execute(
        """
        INSERT INTO raw_events (id, source_id, url, title, fetched_at, provenance_json, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            raw_id,
            source_id,
            url,
            title,
            utc_now(),
            json.dumps({"collector": "fixture"}, sort_keys=True),
            json.dumps({"title": title}, sort_keys=True),
        ),
    )
    conn.execute(
        """
        INSERT INTO normalized_events
          (id, raw_event_id, canonical_url, fingerprint, normalized_json)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            normalized_id,
            raw_id,
            url,
            url,
            json.dumps(normalized, ensure_ascii=False, sort_keys=True),
        ),
    )
    conn.commit()


def test_candidate_queue_dedupes_same_normalized_event(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _insert_normalized_event(
            conn,
            raw_id="raw_1",
            source_id="src_openai_news",
            title="New agent eval benchmark with GitHub code",
            url="https://openai.com/news/agent-eval",
            normalized_id="norm_1",
            normalized={"title": "New agent eval benchmark with GitHub code"},
        )

        first = build_candidate_queue(conn)
        second = build_candidate_queue(conn)

        rows = conn.execute("SELECT * FROM candidate_items WHERE ref_id = 'norm_1'").fetchall()
        assert first["candidate_count"] >= 1
        assert second["candidate_count"] >= 1
        assert len(rows) == 1
        assert rows[0]["evidence_count"] == 2


def test_candidate_queue_can_limit_a_golden_run_to_selected_sources(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _insert_normalized_event(
            conn,
            raw_id="raw_focus",
            source_id="src_openai_news",
            title="Focused source event",
            url="https://openai.com/news/focused",
            normalized_id="norm_focus",
            normalized={"title": "Focused source event"},
        )
        _insert_normalized_event(
            conn,
            raw_id="raw_other",
            source_id="src_x_karpathy",
            title="Unrelated historical event",
            url="https://x.com/karpathy/status/other",
            normalized_id="norm_other",
            normalized={"title": "Unrelated historical event"},
        )

        result = build_candidate_queue(conn, source_ids=("src_openai_news",))
        refs = {
            (row["ref_type"], row["ref_id"])
            for row in conn.execute(
                "SELECT ref_type, ref_id FROM candidate_items ORDER BY ref_type, ref_id"
            )
        }

    assert result["source_ids"] == ["src_openai_news"]
    assert ("normalized_event", "norm_focus") in refs
    assert ("normalized_event", "norm_other") not in refs
    assert all(ref_type in {"normalized_event", "source"} for ref_type, _ in refs)


def test_candidate_queue_commits_once_for_the_whole_build(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        for index in range(3):
            _insert_normalized_event(
                conn,
                raw_id=f"raw_batch_{index}",
                source_id="src_openai_news",
                title=f"Batch research signal {index}",
                url=f"https://openai.com/research/batch-{index}",
                normalized_id=f"norm_batch_{index}",
                normalized={"title": f"Batch research signal {index}"},
            )

        statements: list[str] = []
        conn.set_trace_callback(statements.append)
        build_candidate_queue(conn)
        conn.set_trace_callback(None)

        commits = [statement for statement in statements if statement.strip() == "COMMIT"]
        assert commits == ["COMMIT"]


def test_signal_ranker_scores_research_signal_above_generic_x_source(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _insert_normalized_event(
            conn,
            raw_id="raw_research",
            source_id="src_openai_news",
            title="Agent benchmark paper with GitHub repo and dataset",
            url="https://openai.com/news/agent-benchmark",
            normalized_id="norm_research",
            normalized={
                "title": "Agent benchmark paper with GitHub repo and dataset",
                "summary": "Research paper, eval benchmark, dataset, and code release for agents.",
            },
        )
        _insert_normalized_event(
            conn,
            raw_id="raw_x",
            source_id="src_x_karpathy",
            title="Interesting thought",
            url="https://x.com/karpathy/status/1",
            normalized_id="norm_x",
            normalized={"title": "Interesting thought"},
        )
        build_candidate_queue(conn)
        result = score_candidates(conn, run_id="rank_test")

        scores = {
            row["ref_id"]: row["final_score"]
            for row in conn.execute(
                """
                SELECT ci.ref_id, ss.final_score
                FROM candidate_items ci
                JOIN signal_scores ss ON ss.candidate_id = ci.id
                WHERE ci.ref_id IN ('norm_research', 'norm_x')
                """
            ).fetchall()
        }
        assert result["scored_count"] >= 2
        assert scores["norm_research"] > scores["norm_x"]


def test_signal_ranker_can_scope_scoring_to_selected_sources(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _insert_normalized_event(
            conn,
            raw_id="raw_rank_focus",
            source_id="src_openai_news",
            title="Focused research signal",
            url="https://openai.com/research/focused-signal",
            normalized_id="norm_rank_focus",
            normalized={"title": "Focused research signal"},
        )
        _insert_normalized_event(
            conn,
            raw_id="raw_rank_unrelated",
            source_id="src_simonw_blog",
            title="Unrelated historical signal",
            url="https://example.com/unrelated-signal",
            normalized_id="norm_rank_unrelated",
            normalized={"title": "Unrelated historical signal"},
        )
        build_candidate_queue(conn)

        result = score_candidates(
            conn,
            run_id="rank_source_scope",
            source_ids=("src_openai_news",),
        )

        scored_refs = {
            row["ref_id"]
            for row in conn.execute(
                """
                SELECT ci.ref_id
                FROM candidate_items ci
                JOIN signal_scores ss ON ss.candidate_id = ci.id
                WHERE ss.run_id = 'rank_source_scope'
                """
            ).fetchall()
        }
        assert result["scored_count"] == 2
        assert result["source_ids"] == ["src_openai_news"]
        assert scored_refs == {"norm_rank_focus", "src_openai_news"}


def test_accepted_high_quality_event_enters_signal_events(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _insert_normalized_event(
            conn,
            raw_id="raw_high_signal",
            source_id="src_openai_news",
            title="Agent eval benchmark paper with GitHub repo dataset and API",
            url="https://openai.com/news/high-signal-agent-eval",
            normalized_id="norm_high_signal",
            normalized={
                "title": "Agent eval benchmark paper with GitHub repo dataset and API",
                "summary": "Research paper for agent workflow harness evals with code, dataset, benchmark, API, and tutorial.",
            },
        )
        _insert_normalized_event(
            conn,
            raw_id="raw_high_signal_blog",
            source_id="src_simonw_blog",
            title="Agent eval benchmark paper with GitHub repo dataset and API",
            url="https://openai.com/news/high-signal-agent-eval",
            normalized_id="norm_high_signal_blog",
            normalized={
                "title": "Agent eval benchmark paper with GitHub repo dataset and API",
                "summary": "Independent analysis confirms the agent eval benchmark, code, dataset, API, and tutorial.",
            },
        )
        for idx, entity_id in enumerate(("entity_agent_eval", "entity_github_repo", "entity_dataset")):
            conn.execute(
                """
                INSERT INTO event_entities (event_id, entity_id, role, confidence, evidence)
                VALUES (?, ?, ?, ?, ?)
                """,
                ("norm_high_signal", entity_id, f"role_{idx}", 0.9, "fixture"),
            )
        conn.commit()

        build_candidate_queue(conn)
        score_candidates(conn, run_id="accepted_test")

        candidate = conn.execute(
            "SELECT status FROM candidate_items WHERE ref_id = 'norm_high_signal'"
        ).fetchone()
        signal = conn.execute(
            "SELECT * FROM signal_events WHERE normalized_event_id = 'norm_high_signal'"
        ).fetchone()

        assert candidate is not None
        assert candidate["status"] == "accepted"
        assert signal is not None


def test_official_history_event_gets_signal_promotion_bonus(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _insert_normalized_event(
            conn,
            raw_id="raw_official",
            source_id="src_openai_research",
            title="AI as a Scientific Collaborator",
            url="https://openai.com/research/scientific-collaborator",
            normalized_id="norm_official",
            normalized={
                "title": "AI as a Scientific Collaborator",
                "summary": "Official research workflow paper with artifact, proof, benchmark, and validation framing.",
                "priority": "p0",
                "history": [
                    {"date": "2026-01-27", "title": "Paper", "url": "https://example.com/paper"},
                    {"date": "2026-05-29", "title": "Follow-up", "url": "https://example.com/followup"},
                ],
                "org_ids": ["org_openai"],
                "topic_ids": ["topic_ai_for_science", "topic_research_workflow"],
            },
        )
        for idx, entity_id in enumerate(("topic_ai_for_science", "topic_research_workflow", "org_openai")):
            conn.execute(
                """
                INSERT INTO event_entities (event_id, entity_id, role, confidence, evidence)
                VALUES (?, ?, ?, ?, ?)
                """,
                ("norm_official", entity_id, f"role_{idx}", 0.9, "fixture"),
            )
        conn.commit()

        build_candidate_queue(conn)
        score_candidates(conn, run_id="official_bonus_test")

        candidate = conn.execute(
            "SELECT status FROM candidate_items WHERE ref_id = 'norm_official'"
        ).fetchone()
        signal = conn.execute(
            "SELECT * FROM signal_events WHERE normalized_event_id = 'norm_official'"
        ).fetchone()

        assert candidate is not None
        assert candidate["status"] == "accepted"
        assert signal is not None


def test_market_data_candidate_is_shortlisted_for_finance_info(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        ensure_runtime_source(
            conn,
            source_id="src_market_yahoo",
            name="Yahoo Finance Quote Snapshot",
            source_type="market_data",
            platform="yahoo_finance",
            collector="market_data",
            status="probation",
        )
        _insert_normalized_event(
            conn,
            raw_id="raw_market_nvda",
            source_id="src_market_yahoo",
            title="NVIDIA",
            url="https://finance.yahoo.com/quote/NVDA",
            normalized_id="norm_market_nvda",
                normalized={
                    "title": "NVIDIA",
                    "summary": "NVIDIA: 210.69 USD (+2.95%). AI infrastructure bellwether market move.",
                    "priority": "p0",
                    "topic_ids": ["topic_ai_capital", "topic_ai_infra"],
                    "section": "market_data",
                    "symbol": "NVDA",
                "quote": {"price": 210.69, "change_percent": 2.95, "source": "fixture"},
            },
        )

        build_candidate_queue(conn)
        score_candidates(conn, run_id="market_rank_test")

        row = conn.execute(
            """
            SELECT ci.status, ss.final_score, ss.status AS score_status
            FROM candidate_items ci
            JOIN signal_scores ss ON ss.candidate_id = ci.id
            WHERE ci.ref_id = 'norm_market_nvda'
            ORDER BY ss.final_score DESC
            LIMIT 1
            """
        ).fetchone()

        assert row is not None
        assert row["final_score"] >= 65
        assert row["status"] in {"shortlisted", "accepted"}
        assert row["score_status"] in {"shortlisted", "accepted"}
        signal = conn.execute(
            "SELECT signal_json FROM signal_events WHERE normalized_event_id = 'norm_market_nvda'"
        ).fetchone()
        assert signal is not None
        assert json.loads(signal["signal_json"])["fact_status"] == "market_snapshot_requires_cross_check"


def test_feedback_records_user_signal_and_creates_tracking_candidate(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        feedback_id = record_feedback(
            conn,
            target_type="person",
            target_id="person_new_researcher",
            feedback_type="track_person",
            note="mentioned by Karpathy and has agent papers",
        )

        feedback = conn.execute("SELECT * FROM user_feedback WHERE id = ?", (feedback_id,)).fetchone()
        candidate = conn.execute(
            "SELECT * FROM candidate_items WHERE ref_type = 'feedback' AND ref_id = ?",
            (feedback_id,),
        ).fetchone()

        assert feedback is not None
        assert candidate is not None
        assert candidate["candidate_type"] == "person"
        assert candidate["status"] == "candidate"


def test_private_personalized_source_marks_signal_fact_status(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _insert_normalized_event(
            conn,
            raw_id="raw_private",
            source_id="src_zhihu_collection_747285069",
            title="Private high-value learning path note",
            url="https://www.zhihu.com/question/1/answer/2",
            normalized_id="norm_private",
            normalized={
                "title": "Private high-value learning path note",
                "summary": "Course map, MLSys labs, benchmark links, and deep learning path notes.",
                "topic_ids": ["topic_research_workflow"],
            },
        )
        for idx, entity_id in enumerate(("entity_course", "entity_lab", "entity_repo")):
            conn.execute(
                """
                INSERT INTO event_entities (event_id, entity_id, role, confidence, evidence)
                VALUES (?, ?, ?, ?, ?)
                """,
                ("norm_private", entity_id, f"role_{idx}", 0.95, "fixture"),
            )
        conn.commit()

        build_candidate_queue(conn)
        candidate = conn.execute(
            "SELECT * FROM candidate_items WHERE ref_id = 'norm_private'"
        ).fetchone()
        assert candidate is not None
        _write_signal_event(
            conn,
            candidate=dict(candidate),
            score=82.0,
            features={"source_trust": 0.4},
            explanation="private-source fixture",
        )

        signal = conn.execute(
            "SELECT signal_json FROM signal_events WHERE normalized_event_id = 'norm_private'"
        ).fetchone()
        assert signal is not None
        payload = json.loads(signal["signal_json"])
        assert payload["fact_status"] == "private_personalized_signal"
