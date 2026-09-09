from __future__ import annotations

import sqlite3

from getinfo.intelligence.research_expansion import (
    _materialize_edition_research_topics,
    _select_topic_signal_rows,
    _select_topics,
)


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
          ref_id TEXT NOT NULL,
          layer TEXT NOT NULL,
          privacy_level TEXT NOT NULL,
          strength REAL NOT NULL
        );
        CREATE TABLE daily_editions (
          id TEXT PRIMARY KEY,
          run_id TEXT NOT NULL,
          product_id TEXT NOT NULL,
          created_at TEXT NOT NULL
        );
        CREATE TABLE daily_edition_items (
          edition_id TEXT NOT NULL,
          normalized_event_id TEXT NOT NULL,
          primary_role TEXT NOT NULL,
          display_rank INTEGER,
          editorial_score REAL NOT NULL
        );
        """
    )
    topics = (
        ("topic_historical", "Historical high-strength topic", "norm_historical", 0.99),
        ("topic_today_a", "Today's first topic", "norm_today_a", 0.62),
        ("topic_today_b", "Today's second topic", "norm_today_b", 0.58),
    )
    for topic_id, title, event_id, strength in topics:
        conn.execute(
            "INSERT INTO research_topics (id, title, status) VALUES (?, ?, 'active')",
            (topic_id, title),
        )
        conn.execute(
            """
            INSERT INTO topic_evidence
              (id, topic_id, evidence_type, ref_id, layer, privacy_level, strength)
            VALUES (?, ?, 'normalized_event', ?, 'fact', 'public', ?)
            """,
            (f"evidence_{topic_id}", topic_id, event_id, strength),
        )
    conn.execute(
        """
        INSERT INTO daily_editions (id, run_id, product_id, created_at)
        VALUES ('edition_current', 'run-current', 'ai_daily_brief_obsidian_private',
                '2026-08-10T07:00:00+00:00')
        """
    )
    conn.executemany(
        """
        INSERT INTO daily_edition_items
          (edition_id, normalized_event_id, primary_role, display_rank, editorial_score)
        VALUES ('edition_current', ?, ?, ?, ?)
        """,
        (
            ("norm_today_b", "dossier", 2, 0.81),
            ("norm_today_a", "headline", 1, 0.88),
            ("norm_historical", "rejected", None, 0.99),
        ),
    )
    conn.commit()
    return conn


def test_research_expansion_prioritizes_current_edition_before_historical_strength() -> None:
    conn = _selection_db()

    selected = _select_topics(conn, limit=2, run_id="run-current")

    assert [row["id"] for row in selected] == ["topic_today_b", "topic_today_a"]


def test_research_expansion_falls_back_to_ranked_topics_without_current_edition() -> None:
    conn = _selection_db()

    selected = _select_topics(conn, limit=2, run_id="run-without-edition")

    assert [row["id"] for row in selected] == ["topic_historical", "topic_today_a"]


def test_topic_signal_selection_preserves_narrative_evidence_without_market_flooding() -> None:
    rows: list[dict[str, object]] = []
    for index in range(40):
        rows.append(
            {
                "ref_id": f"market_{index}",
                "url": f"https://finance.example/quote/{index}",
                "source_type": "market_data",
                "strength": 100 - index,
            }
        )
    rows.extend(
        [
            {
                "ref_id": "official_funding",
                "url": "https://lab.example/funding",
                "source_type": "official_blog",
                "strength": 72,
            },
            {
                "ref_id": "paper_primary",
                "url": "https://arxiv.org/abs/2608.00001",
                "source_type": "paper_index",
                "strength": 70,
            },
            {
                "ref_id": "paper_duplicate_route",
                "url": "https://arxiv.org/abs/2608.00001",
                "source_type": "paper_index",
                "strength": 69,
            },
            {
                "ref_id": "researcher_commentary",
                "url": "https://x.com/researcher/status/1",
                "source_type": "personal_x",
                "strength": 68,
            },
        ]
    )

    selected = _select_topic_signal_rows(rows, limit=30)

    assert sum(row["source_type"] == "market_data" for row in selected) <= 6
    assert {row["ref_id"] for row in selected} >= {
        "official_funding",
        "paper_primary",
        "researcher_commentary",
    }
    assert "paper_duplicate_route" not in {row["ref_id"] for row in selected}


def test_current_edition_items_become_record_bound_research_topics() -> None:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE research_topics (
          id TEXT PRIMARY KEY,
          title TEXT NOT NULL,
          status TEXT NOT NULL,
          priority TEXT,
          main_window_days INTEGER NOT NULL,
          deep_window_days INTEGER NOT NULL,
          extended_window_days INTEGER NOT NULL,
          raw_json TEXT NOT NULL,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL
        );
        CREATE TABLE topic_evidence (
          id TEXT PRIMARY KEY,
          topic_id TEXT NOT NULL,
          evidence_type TEXT NOT NULL,
          ref_id TEXT NOT NULL,
          source_id TEXT,
          evidence_url TEXT,
          strength REAL NOT NULL,
          layer TEXT NOT NULL,
          privacy_level TEXT NOT NULL,
          observed_at TEXT NOT NULL,
          raw_json TEXT NOT NULL,
          UNIQUE(topic_id, evidence_type, ref_id)
        );
        CREATE TABLE topic_timeline (
          id TEXT PRIMARY KEY,
          topic_id TEXT NOT NULL,
          event_date TEXT NOT NULL,
          title TEXT NOT NULL,
          ref_id TEXT,
          source_url TEXT,
          layer TEXT NOT NULL,
          importance REAL NOT NULL,
          raw_json TEXT NOT NULL,
          UNIQUE(topic_id, event_date, title, ref_id)
        );
        CREATE TABLE daily_editions (
          id TEXT PRIMARY KEY,
          run_id TEXT NOT NULL,
          product_id TEXT NOT NULL,
          created_at TEXT NOT NULL
        );
        CREATE TABLE daily_edition_items (
          edition_id TEXT NOT NULL,
          normalized_event_id TEXT NOT NULL,
          record_key TEXT,
          primary_role TEXT NOT NULL,
          display_rank INTEGER,
          editorial_score REAL NOT NULL
        );
        CREATE TABLE normalized_events (
          id TEXT PRIMARY KEY,
          raw_event_id TEXT NOT NULL,
          canonical_url TEXT,
          normalized_json TEXT NOT NULL
        );
        CREATE TABLE raw_events (
          id TEXT PRIMARY KEY,
          source_id TEXT NOT NULL,
          url TEXT,
          title TEXT,
          fetched_at TEXT NOT NULL,
          provenance_json TEXT NOT NULL
        );
        CREATE TABLE sources (
          id TEXT PRIMARY KEY,
          platform TEXT,
          type TEXT
        );
        """
    )
    conn.execute(
        "INSERT INTO sources (id, platform, type) VALUES ('src_lab', 'web', 'official_blog')"
    )
    for event_id, title, rank in (
        ("norm_dossier", "A concrete lab result", 1),
        ("norm_headline", "A second concrete result", 2),
    ):
        conn.execute(
            """
            INSERT INTO raw_events
              (id, source_id, url, title, fetched_at, provenance_json)
            VALUES (?, 'src_lab', ?, ?, '2026-08-10T00:00:00+00:00', '{}')
            """,
            (f"raw_{event_id}", f"https://lab.example/{event_id}", title),
        )
        conn.execute(
            """
            INSERT INTO normalized_events (id, raw_event_id, canonical_url, normalized_json)
            VALUES (?, ?, ?, ?)
            """,
            (
                event_id,
                f"raw_{event_id}",
                f"https://lab.example/{event_id}",
                '{"title": "' + title + '", "published_at": "2026-08-10"}',
            ),
        )
    conn.execute(
        """
        INSERT INTO daily_editions (id, run_id, product_id, created_at)
        VALUES ('edition', 'run-current', 'ai_daily_brief_obsidian_private',
                '2026-08-10T01:00:00+00:00')
        """
    )
    conn.executemany(
        """
        INSERT INTO daily_edition_items
          (edition_id, normalized_event_id, record_key, primary_role, display_rank, editorial_score)
        VALUES ('edition', ?, ?, ?, ?, ?)
        """,
        (
            ("norm_headline", "record-headline", "headline", 1, 0.82),
            ("norm_dossier", "record-dossier", "dossier", 1, 0.78),
        ),
    )

    topic_ids = _materialize_edition_research_topics(
        conn,
        run_id="run-current",
        limit=2,
    )

    assert len(topic_ids) == 2
    assert topic_ids[0].startswith("topic_record_")
    rows = conn.execute(
        """
        SELECT rt.id, rt.title, rt.raw_json, te.ref_id, COUNT(te.id) AS evidence_count
        FROM research_topics rt
        JOIN topic_evidence te ON te.topic_id = rt.id
        GROUP BY rt.id, rt.title, rt.raw_json, te.ref_id
        ORDER BY CASE te.ref_id WHEN 'norm_dossier' THEN 0 ELSE 1 END
        """
    ).fetchall()
    assert [row["ref_id"] for row in rows] == ["norm_dossier", "norm_headline"]
    assert all(row["evidence_count"] == 1 for row in rows)
    assert all('"scope": "edition_record"' in row["raw_json"] for row in rows)


def test_record_bound_research_topics_exclude_bare_market_snapshots() -> None:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE research_topics (
          id TEXT PRIMARY KEY,
          title TEXT NOT NULL,
          status TEXT NOT NULL,
          priority TEXT,
          main_window_days INTEGER NOT NULL,
          deep_window_days INTEGER NOT NULL,
          extended_window_days INTEGER NOT NULL,
          raw_json TEXT NOT NULL,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL
        );
        CREATE TABLE topic_evidence (
          id TEXT PRIMARY KEY,
          topic_id TEXT NOT NULL,
          evidence_type TEXT NOT NULL,
          ref_id TEXT NOT NULL,
          source_id TEXT,
          evidence_url TEXT,
          strength REAL NOT NULL,
          layer TEXT NOT NULL,
          privacy_level TEXT NOT NULL,
          observed_at TEXT NOT NULL,
          raw_json TEXT NOT NULL,
          UNIQUE(topic_id, evidence_type, ref_id)
        );
        CREATE TABLE daily_editions (
          id TEXT PRIMARY KEY,
          run_id TEXT NOT NULL,
          product_id TEXT NOT NULL,
          created_at TEXT NOT NULL
        );
        CREATE TABLE daily_edition_items (
          edition_id TEXT NOT NULL,
          normalized_event_id TEXT NOT NULL,
          record_key TEXT,
          primary_role TEXT NOT NULL,
          display_rank INTEGER,
          editorial_score REAL NOT NULL
        );
        CREATE TABLE normalized_events (
          id TEXT PRIMARY KEY,
          raw_event_id TEXT NOT NULL,
          canonical_url TEXT,
          normalized_json TEXT NOT NULL
        );
        CREATE TABLE raw_events (
          id TEXT PRIMARY KEY,
          source_id TEXT NOT NULL,
          url TEXT,
          title TEXT,
          fetched_at TEXT NOT NULL,
          provenance_json TEXT NOT NULL
        );
        CREATE TABLE sources (
          id TEXT PRIMARY KEY,
          platform TEXT,
          type TEXT
        );
        INSERT INTO daily_editions (id, run_id, product_id, created_at)
        VALUES ('edition', 'run-current', 'ai_daily_brief_obsidian_private',
                '2026-08-10T01:00:00+00:00');
        INSERT INTO sources (id, platform, type)
        VALUES ('src_market', 'yahoo_finance', 'market_data');
        INSERT INTO raw_events
          (id, source_id, url, title, fetched_at, provenance_json)
        VALUES ('raw_market', 'src_market', 'https://finance.example/ETH-USD',
                'Ethereum', '2026-08-10T00:00:00+00:00', '{}');
        INSERT INTO normalized_events
          (id, raw_event_id, canonical_url, normalized_json)
        VALUES ('norm_market', 'raw_market', 'https://finance.example/ETH-USD',
                '{"title": "Ethereum", "price": 4200}');
        INSERT INTO daily_edition_items
          (edition_id, normalized_event_id, record_key, primary_role,
           display_rank, editorial_score)
        VALUES ('edition', 'norm_market', 'market-eth', 'headline', 1, 0.99);
        INSERT INTO research_topics
          (id, title, status, priority, main_window_days, deep_window_days,
           extended_window_days, raw_json, created_at, updated_at)
        VALUES ('topic_record_stale_market', 'Ethereum', 'active', 'p1',
                30, 90, 150,
                '{"scope": "edition_record", "origin_run_id": "run-current"}',
                '2026-08-10T00:00:00+00:00', '2026-08-10T00:00:00+00:00');
        """
    )

    topic_ids = _materialize_edition_research_topics(
        conn,
        run_id="run-current",
        limit=3,
    )

    assert topic_ids == []
    assert conn.execute(
        "SELECT status FROM research_topics WHERE id = 'topic_record_stale_market'"
    ).fetchone()[0] == "archived"
