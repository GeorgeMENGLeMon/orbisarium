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
        assert rows[0]["evidence_count"] == 1


def test_candidate_queue_event_lane_excludes_source_and_graph_candidates(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _insert_normalized_event(
            conn,
            raw_id="raw_event_lane",
            source_id="src_openai_news",
            title="Fresh event lane item",
            url="https://openai.com/news/fresh-event-lane",
            normalized_id="norm_event_lane",
            normalized={"title": "Fresh event lane item"},
        )

        result = build_candidate_queue(conn, candidate_types=("event",))
        rows = conn.execute(
            "SELECT candidate_type, ref_type, ref_id FROM candidate_items ORDER BY id"
        ).fetchall()

    assert result["candidate_types"] == ["event"]
    assert [tuple(row) for row in rows] == [
        ("event", "normalized_event", "norm_event_lane")
    ]


def test_candidate_observation_time_changes_only_when_evidence_changes(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _insert_normalized_event(
            conn,
            raw_id="raw_observation_time",
            source_id="src_openai_news",
            title="Observation time item",
            url="https://openai.com/news/observation-time",
            normalized_id="norm_observation_time",
            normalized={"title": "Observation time item"},
        )
        build_candidate_queue(conn, candidate_types=("event",))
        first = conn.execute(
            "SELECT evidence_count, last_seen_at FROM candidate_items WHERE ref_id='norm_observation_time'"
        ).fetchone()

        build_candidate_queue(conn, candidate_types=("event",))
        second = conn.execute(
            "SELECT evidence_count, last_seen_at FROM candidate_items WHERE ref_id='norm_observation_time'"
        ).fetchone()

    assert tuple(first) == tuple(second)


def test_ranker_does_not_rewrite_candidate_observation_time(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _insert_normalized_event(
            conn,
            raw_id="raw_rank_time",
            source_id="src_openai_news",
            title="Rank without freshness mutation",
            url="https://openai.com/news/rank-time",
            normalized_id="norm_rank_time",
            normalized={"title": "Rank without freshness mutation"},
        )
        build_candidate_queue(conn, candidate_types=("event",))
        before = conn.execute(
            "SELECT last_seen_at FROM candidate_items WHERE ref_id='norm_rank_time'"
        ).fetchone()[0]

        result = score_candidates(
            conn,
            run_id="rank_time_test",
            candidate_types=("event",),
        )
        after = conn.execute(
            "SELECT last_seen_at FROM candidate_items WHERE ref_id='norm_rank_time'"
        ).fetchone()[0]

    assert result["candidate_types"] == ["event"]
    assert before == after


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


def test_signal_ranker_keeps_trivial_high_prestige_x_reply_out_of_headlines(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _insert_normalized_event(
            conn,
            raw_id="raw_x_trivial_reply",
            source_id="src_x_karpathy",
            title="@threejs I was curious and gave your feedback to Opus. TIL!",
            url="https://x.com/karpathy/status/2084080419029549276",
            normalized_id="norm_x_trivial_reply",
            normalized={
                "title": "@threejs I was curious and gave your feedback to Opus. TIL!",
                "summary": "@threejs I was curious and gave your feedback to Opus. TIL!",
                "content_text": "@threejs I was curious and gave your feedback to Opus. TIL!",
                "priority": "p0",
                "section": "x_timeline",
                "commentary_source": True,
                "is_reply": True,
                "replying_to": "threejs",
            },
        )
        for entity_id, role in (
            ("person_andrej_karpathy", "author"),
            ("entity_threejs", "mentioned_project"),
            ("entity_opus", "mentioned_model"),
            ("topic_agent_runtime", "topic"),
        ):
            conn.execute(
                """
                INSERT INTO event_entities (event_id, entity_id, role, confidence, evidence)
                VALUES (?, ?, ?, 1.0, 'fixture')
                """,
                ("norm_x_trivial_reply", entity_id, role),
            )
        for index in range(7):
            conn.execute(
                """
                INSERT INTO person_edges
                  (id, from_person_id, to_person_id, edge_type, confidence, evidence,
                   first_seen_at, last_seen_at)
                VALUES (?, 'person_andrej_karpathy', ?, 'mentions', 0.9, 'fixture', ?, ?)
                """,
                (
                    f"edge_karpathy_{index}",
                    f"person_fixture_{index}",
                    utc_now(),
                    utc_now(),
                ),
            )
        conn.commit()

        build_candidate_queue(conn, candidate_types=("event",))
        score_candidates(
            conn,
            run_id="rank_trivial_x_reply",
            candidate_types=("event",),
        )

        row = conn.execute(
            """
            SELECT ci.status, ss.final_score, ss.features_json, ss.explanation
            FROM candidate_items ci
            JOIN signal_scores ss ON ss.candidate_id = ci.id
            WHERE ci.ref_id = 'norm_x_trivial_reply'
              AND ss.run_id = 'rank_trivial_x_reply'
            """
        ).fetchone()

    assert row is not None
    assert row["final_score"] < 65
    assert row["status"] not in {"shortlisted", "accepted"}
    assert json.loads(row["features_json"])["research_value"] == 0.0
    assert "x_reply_content_cap" in row["explanation"]


def test_signal_ranker_does_not_cap_evidence_rich_x_reply(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        content = (
            "We evaluated the method on 12 agent benchmark tasks. The verifier reduced "
            "tool-call failures by 31%, with the full dataset, ablations, and code at "
            "https://github.com/example/agent-verifier and the paper at https://arxiv.org/abs/2608.00001."
        )
        _insert_normalized_event(
            conn,
            raw_id="raw_x_evidence_reply",
            source_id="src_x_karpathy",
            title=content,
            url="https://x.com/karpathy/status/2084080419029549277",
            normalized_id="norm_x_evidence_reply",
            normalized={
                "title": content,
                "summary": content,
                "content_text": content,
                "priority": "p0",
                "section": "x_timeline",
                "commentary_source": True,
                "is_reply": True,
                "replying_to": "researcher",
            },
        )
        conn.commit()

        build_candidate_queue(conn, candidate_types=("event",))
        score_candidates(
            conn,
            run_id="rank_evidence_x_reply",
            candidate_types=("event",),
        )

        row = conn.execute(
            """
            SELECT ci.status, ss.final_score, ss.explanation
            FROM candidate_items ci
            JOIN signal_scores ss ON ss.candidate_id = ci.id
            WHERE ci.ref_id = 'norm_x_evidence_reply'
              AND ss.run_id = 'rank_evidence_x_reply'
            """
        ).fetchone()

    assert row is not None
    assert "x_reply_content_cap" not in row["explanation"]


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


def test_signal_ranker_can_limit_daily_scoring_to_fresh_events(tmp_path: Path) -> None:
    with _conn(tmp_path) as conn:
        _insert_normalized_event(
            conn,
            raw_id="raw_rank_fresh",
            source_id="src_openai_news",
            title="Fresh daily research signal",
            url="https://openai.com/research/fresh-daily-signal",
            normalized_id="norm_rank_fresh",
            normalized={
                "title": "Fresh daily research signal",
                "published_at": utc_now(),
            },
        )
        _insert_normalized_event(
            conn,
            raw_id="raw_rank_archive",
            source_id="src_openai_news",
            title="Historical research archive",
            url="https://openai.com/research/historical-archive",
            normalized_id="norm_rank_archive",
            normalized={
                "title": "Historical research archive",
                "published_at": "2024-01-01T00:00:00Z",
            },
        )
        build_candidate_queue(
            conn,
            source_ids=("src_openai_news",),
            candidate_types=("event",),
        )

        result = score_candidates(
            conn,
            run_id="rank_fresh_daily",
            source_ids=("src_openai_news",),
            candidate_types=("event",),
            max_age_days=21,
        )

        scored_refs = {
            row["ref_id"]
            for row in conn.execute(
                """
                SELECT ci.ref_id
                FROM candidate_items ci
                JOIN signal_scores ss ON ss.candidate_id = ci.id
                WHERE ss.run_id = 'rank_fresh_daily'
                """
            ).fetchall()
        }

    assert result["max_age_days"] == 21
    assert scored_refs == {"norm_rank_fresh"}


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


def test_rejected_opportunity_metadata_cannot_boost_an_official_story_to_accepted(
    tmp_path: Path,
) -> None:
    with _conn(tmp_path) as conn:
        _insert_normalized_event(
            conn,
            raw_id="raw_false_opportunity",
            source_id="src_openai_news",
            title="How HSP GRUPPE builds AI capabilities for tax advisory",
            url="https://openai.com/index/hsp-gruppe",
            normalized_id="norm_false_opportunity",
            normalized={
                "title": "How HSP GRUPPE builds AI capabilities for tax advisory",
                "summary": (
                    "A customer story about using ChatGPT Enterprise to improve tax "
                    "advisory workflows and professional-service capacity."
                ),
                "priority": "p0",
                "opportunity": {
                    "is_opportunity": True,
                    "action_required": True,
                    "action_type": "competition_or_challenge",
                    "deadline_text": (
                        "Long before generative AI, the firm standardized its processes"
                    ),
                    "eligibility": ["researchers"],
                    "keyword_hits": ["challenge", "apply"],
                    "opportunity_score": 96,
                },
            },
        )
        now = utc_now()
        conn.execute(
            """
            INSERT INTO opportunity_events
              (id, normalized_event_id, source_id, origin_run_id, last_seen_run_id,
               canonical_url, official_url, action_url, title, organizer, event_type,
               lifecycle_status, verification_status, eligibility_json, benefits_json,
               deliverables_json, evidence_ids_json, source_urls_json, uncertainty_json,
               content_fingerprint, event_json, first_seen_at, last_seen_at, updated_at)
            VALUES
              ('opp_false_story', 'norm_false_opportunity', 'src_openai_news',
               'opportunity_resolution', 'opportunity_resolution',
               'https://openai.com/index/hsp-gruppe',
               'https://openai.com/index/hsp-gruppe', NULL,
               'How HSP GRUPPE builds AI capabilities for tax advisory', 'OpenAI',
               'competition_or_challenge', 'archived', 'rejected',
               '[]', '[]', '[]', '[]',
               '["https://openai.com/index/hsp-gruppe"]', '[]', 'fixture',
               '{"quality_gate":{"decision":"rejected","reason_codes":["non_actionable_source_record"]}}',
               ?, ?, ?)
            """,
            (now, now, now),
        )
        conn.commit()

        build_candidate_queue(conn, candidate_types=("event",))
        score_candidates(
            conn,
            run_id="rank_rejected_opportunity",
            candidate_types=("event",),
        )
        row = conn.execute(
            """
            SELECT ci.status, ss.final_score, ss.explanation
            FROM candidate_items ci
            JOIN signal_scores ss ON ss.candidate_id = ci.id
            WHERE ci.ref_id = 'norm_false_opportunity'
              AND ss.run_id = 'rank_rejected_opportunity'
            """
        ).fetchone()

    assert row is not None
    assert row["status"] != "accepted"
    assert "opportunity_bonus=0.00" in row["explanation"]
    assert "non_actionable_source_record" in row["explanation"]


def test_verified_active_opportunity_can_receive_the_official_opportunity_bonus(
    tmp_path: Path,
) -> None:
    with _conn(tmp_path) as conn:
        _insert_normalized_event(
            conn,
            raw_id="raw_verified_opportunity",
            source_id="src_openai_news",
            title="AI Student Developer Challenge opens applications",
            url="https://openai.com/events/student-developer-challenge",
            normalized_id="norm_verified_opportunity",
            normalized={
                "title": "AI Student Developer Challenge opens applications",
                "summary": (
                    "University students can apply by August 15 with an AI project "
                    "for cloud credits, mentorship, and awards."
                ),
                "priority": "p0",
                "opportunity": {
                    "is_opportunity": True,
                    "action_required": True,
                    "action_type": "competition_or_challenge",
                    "deadline_text": "Apply by August 15, 2026.",
                    "eligibility": ["students"],
                    "opportunity_score": 96,
                },
            },
        )
        now = utc_now()
        conn.execute(
            """
            INSERT INTO opportunity_events
              (id, normalized_event_id, source_id, origin_run_id, last_seen_run_id,
               canonical_url, official_url, action_url, title, organizer, event_type,
               lifecycle_status, verification_status, deadline_at,
               eligibility_json, benefits_json, deliverables_json, evidence_ids_json,
               source_urls_json, uncertainty_json, content_fingerprint, event_json,
               first_seen_at, last_seen_at, updated_at)
            VALUES
              ('opp_verified_challenge', 'norm_verified_opportunity', 'src_openai_news',
               'opportunity_resolution', 'opportunity_resolution',
               'https://openai.com/events/student-developer-challenge',
               'https://openai.com/events/student-developer-challenge',
               'https://openai.com/events/student-developer-challenge/apply',
               'AI Student Developer Challenge opens applications', 'OpenAI',
               'competition_or_challenge', 'closing', 'verified',
               '2026-08-15T23:59:00Z', '["students"]', '["cloud_credits"]',
               '["project"]', '["chunk_application"]',
               '["https://openai.com/events/student-developer-challenge"]', '[]',
               'fixture',
               '{"quality_gate":{"decision":"accepted","reason_codes":["actionable_opportunity_supported"],"deadline_text_supported":true}}',
               ?, ?, ?)
            """,
            (now, now, now),
        )
        conn.commit()

        build_candidate_queue(conn, candidate_types=("event",))
        score_candidates(
            conn,
            run_id="rank_verified_opportunity",
            candidate_types=("event",),
        )
        row = conn.execute(
            """
            SELECT ss.final_score, ss.explanation
            FROM candidate_items ci
            JOIN signal_scores ss ON ss.candidate_id = ci.id
            WHERE ci.ref_id = 'norm_verified_opportunity'
              AND ss.run_id = 'rank_verified_opportunity'
            """
        ).fetchone()

    assert row is not None
    assert "verified_active_opportunity" in row["explanation"]
    assert "opportunity_bonus=14.60" in row["explanation"]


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
