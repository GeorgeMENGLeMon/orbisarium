from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
import sqlite3

from getinfo.reporting.edition_selection import (
    EditionCandidate,
    daily_edition_content_id,
    persist_daily_edition,
    select_daily_edition,
)
from getinfo.reporting.family import (
    SignalRecord,
    _edition_fresh_for_headline,
    _market_snapshot_headline_ready,
    _score_is_headline_pool_eligible,
)
from getinfo.storage.sqlite_capsule import init_sqlite


def _candidate(
    index: int,
    *,
    source_id: str | None = None,
    route: str = "research",
    topic_id: str | None = None,
    deep_ready: bool = False,
    grounded: bool = True,
    capture_success: bool = True,
    headline_eligible: bool = True,
    fresh_for_headline: bool = True,
    index_like: bool = False,
) -> EditionCandidate:
    published_at = datetime.now(timezone.utc) - timedelta(hours=index)
    return EditionCandidate(
        record_id=f"event-{index:02d}",
        record_key=f"record-{index:02d}",
        title=f"Concrete research event {index}",
        source_url=f"https://example.com/posts/{index}",
        source_id=source_id or f"source-{index % 9}",
        route=route,
        topic_id=topic_id or f"topic-{index % 7}",
        org_id=f"org-{index % 8}",
        published_at=published_at.isoformat(),
        fact_status="public_fact",
        privacy_scope="public",
        capture_success=capture_success,
        content_complete=True,
        grounded=grounded,
        index_like=index_like,
        headline_eligible=headline_eligible,
        fresh_for_headline=fresh_for_headline,
        deep_analysis_ready=deep_ready,
        renderable=deep_ready,
        evidence_ids=(f"chunk-{index}",),
        importance=max(0.0, 0.96 - index * 0.012),
        novelty=max(0.0, 0.92 - index * 0.01),
        personal_fit=0.8,
        convergence=0.75,
        actionability=0.7,
        freshness=max(0.0, 0.98 - index * 0.02),
        evidence_quality=0.9,
    )


def test_select_daily_edition_separates_headlines_dossiers_and_archive() -> None:
    candidates = [_candidate(index, deep_ready=index < 7) for index in range(27)]

    manifest = select_daily_edition(candidates)

    assert manifest.status == "ready"
    assert len(manifest.headline_desk_ids) == 20
    assert 3 <= len(manifest.dossier_ids) <= 5
    assert len(manifest.archive_ids) == 7
    assert not manifest.rejected_ids
    assert set(manifest.headline_ids).isdisjoint(manifest.dossier_ids)
    assert set(manifest.headline_desk_ids) == set(manifest.headline_ids) | set(
        manifest.dossier_ids
    )
    assert len({item.record_id for item in manifest.items}) == len(candidates)


def test_select_daily_edition_binds_exactly_one_dossier_record_per_required_topic() -> None:
    candidates = [
        _candidate(index, topic_id="topic-a", deep_ready=True)
        for index in range(5)
    ]
    candidates.extend(
        [
            _candidate(5, topic_id="topic-b", deep_ready=True),
            _candidate(6, topic_id="topic-c", deep_ready=True),
        ]
    )
    candidates.extend(
        _candidate(index, topic_id=f"topic-{index}")
        for index in range(7, 24)
    )

    manifest = select_daily_edition(
        candidates,
        headline_min=20,
        headline_max=20,
        dossier_min=3,
        dossier_max=3,
        required_dossier_topic_ids=("topic-a", "topic-b", "topic-c"),
    )

    assert manifest.status == "ready"
    assert len(manifest.headline_desk_ids) == 20
    assert len(manifest.dossier_ids) == 3
    assert manifest.dossier_topic_ids == ("topic-a", "topic-b", "topic-c")
    assert len(set(manifest.dossier_topic_ids)) == 3


def test_editorial_score_prioritizes_research_importance_over_document_length() -> None:
    evidence_heavy_case_study = replace(
        _candidate(1),
        evidence_quality=1.0,
        importance=0.48,
        freshness=0.88,
    )
    high_value_research_signal = replace(
        _candidate(2),
        evidence_quality=0.73,
        importance=0.71,
        freshness=0.99,
    )

    assert (
        high_value_research_signal.editorial_score
        > evidence_heavy_case_study.editorial_score
    )


def test_select_daily_edition_never_promotes_snapshots_or_failed_captures() -> None:
    candidates = [_candidate(index, deep_ready=index < 4) for index in range(18)]
    candidates.extend(
        [
            _candidate(30, capture_success=False),
            _candidate(31, grounded=False),
            _candidate(32, headline_eligible=False),
            _candidate(33, index_like=True),
            _candidate(34, fresh_for_headline=False),
        ]
    )

    manifest = select_daily_edition(candidates)

    assert len(manifest.headline_desk_ids) == 18
    assert set(manifest.rejected_ids) == {
        "event-30",
        "event-31",
        "event-32",
        "event-33",
        "event-34",
    }
    reasons = {item.record_id: item.reason for item in manifest.items}
    assert reasons["event-30"] == "capture_failed"
    assert reasons["event-31"] == "missing_grounded_evidence"
    assert reasons["event-32"] == "not_a_concrete_event"
    assert reasons["event-33"] == "index_or_homepage_snapshot"
    assert reasons["event-34"] == "outside_daily_freshness_window"


def test_select_daily_edition_reports_honest_coverage_and_depth_deficits() -> None:
    candidates = [_candidate(index, deep_ready=index == 0) for index in range(9)]

    manifest = select_daily_edition(candidates)

    assert manifest.status == "degraded_coverage_and_research_depth"
    assert manifest.coverage["headline_target_min"] == 15
    assert manifest.coverage["headline_count"] == 9
    assert manifest.coverage["dossier_target_min"] == 3
    assert manifest.coverage["dossier_count"] == 1
    assert manifest.coverage["headline_deficit"] == 6
    assert manifest.coverage["dossier_deficit"] == 2


def test_bare_market_snapshot_is_not_headline_ready_without_catalyst_analysis() -> None:
    record = SignalRecord(
        normalized_event_id="market-btc",
        title="Bitcoin",
        summary="Bitcoin market snapshot.",
        source_url="https://finance.yahoo.com/quote/BTC-USD",
        source_id="src_market_yahoo",
        source_name="Yahoo Finance",
        source_type="market_data",
        source_platform="yahoo_finance",
        score=90,
        score_status="accepted",
        fact_status="public_fact",
        published_at="2026-08-10T00:00:00Z",
        topics=("topic_ai_capital",),
        org_ids=(),
        history=(),
        branch="daily_brief",
        privacy_level="public",
        commentary_source=False,
    )

    assert _market_snapshot_headline_ready(record, None) is False


def test_non_market_research_event_does_not_require_finance_catalyst_analysis() -> None:
    record = SignalRecord(
        normalized_event_id="paper-kernel",
        title="A new production kernel benchmark",
        summary="The paper evaluates generated kernels under production workloads.",
        source_url="https://arxiv.org/abs/2601.00227",
        source_id="src_arxiv_cs_lg",
        source_name="arXiv",
        source_type="paper_index",
        source_platform="arxiv",
        score=90,
        score_status="accepted",
        fact_status="public_fact",
        published_at="2026-08-10T00:00:00Z",
        topics=("topic_ai_infra",),
        org_ids=(),
        history=(),
        branch="daily_brief",
        privacy_level="public",
        commentary_source=False,
    )

    assert _market_snapshot_headline_ready(record, None) is True


def test_authoritative_candidate_scores_can_enter_the_editorial_headline_pool() -> None:
    assert _score_is_headline_pool_eligible(
        source_type="official_blog",
        source_platform="web",
        score_status="candidate",
        score=55.0,
        normalized={"title": "A concrete lab research release"},
    )
    assert _score_is_headline_pool_eligible(
        source_type="paper_index",
        source_platform="arxiv",
        score_status="candidate",
        score=60.0,
        normalized={"title": "A concrete paper release"},
    )
    assert _score_is_headline_pool_eligible(
        source_type="personal_x",
        source_platform="x",
        score_status="candidate",
        score=52.0,
        normalized={"title": "A researcher post", "is_reply": False},
    )


def test_editorial_headline_pool_rejects_internal_evidence_and_x_replies() -> None:
    assert not _score_is_headline_pool_eligible(
        source_type="deep_research_agent",
        source_platform="getinformation",
        score_status="candidate",
        score=90.0,
        normalized={"title": "Supporting exploration evidence"},
    )
    assert not _score_is_headline_pool_eligible(
        source_type="personal_x",
        source_platform="x",
        score_status="candidate",
        score=59.0,
        normalized={"title": "A reply", "is_reply": True},
    )
    assert not _score_is_headline_pool_eligible(
        source_type="community_forum",
        source_platform="web",
        score_status="candidate",
        score=64.9,
        normalized={"title": "An unpromoted forum comment"},
    )


def test_select_daily_edition_applies_source_diversity_without_dropping_archive() -> None:
    candidates = [
        _candidate(index, source_id="one-lab", deep_ready=index < 6)
        for index in range(12)
    ]
    candidates.extend(
        _candidate(index, source_id=f"independent-{index}", deep_ready=index < 17)
        for index in range(12, 29)
    )

    manifest = select_daily_edition(candidates, max_per_source=3)

    selected_from_one_lab = [
        item
        for item in manifest.items
        if item.record_id in manifest.headline_desk_ids and item.source_id == "one-lab"
    ]
    assert len(selected_from_one_lab) == 3
    assert len(manifest.headline_desk_ids) == 20
    assert len(manifest.archive_ids) == 9


def test_persist_daily_edition_writes_one_immutable_membership_per_record(
    tmp_path,
) -> None:
    database_path = init_sqlite(tmp_path / "runtime.sqlite")
    candidates = [_candidate(index, deep_ready=index < 4) for index in range(18)]
    manifest = select_daily_edition(candidates)

    with sqlite3.connect(database_path) as connection:
        result = persist_daily_edition(
            connection,
            edition_id="edition-run-1-private",
            run_id="run-1",
            edition_date="2026-08-09",
            product_id="ai_daily_brief_obsidian_private",
            manifest=manifest,
            candidates={candidate.record_id: candidate for candidate in candidates},
            created_at="2026-08-09T00:00:00Z",
        )
        edition = connection.execute(
            "SELECT * FROM daily_editions WHERE id = ?",
            ("edition-run-1-private",),
        ).fetchone()
        items = connection.execute(
            "SELECT normalized_event_id, primary_role, item_json "
            "FROM daily_edition_items WHERE edition_id = ?",
            ("edition-run-1-private",),
        ).fetchall()

    assert result["item_count"] == 18
    assert edition is not None
    assert edition[4] == manifest.status
    assert len(items) == 18
    assert len({row[0] for row in items}) == 18
    assert {row[1] for row in items} <= {"headline", "dossier", "archive", "rejected"}
    assert all(json.loads(row[2])["record_id"] == row[0] for row in items)


def test_daily_edition_content_id_versions_changed_manifests_without_mutating_history(
    tmp_path,
) -> None:
    database_path = init_sqlite(tmp_path / "runtime.sqlite")
    first_candidates = [_candidate(index, deep_ready=index < 4) for index in range(18)]
    second_candidates = [*first_candidates, _candidate(18, deep_ready=True)]
    first_manifest = select_daily_edition(first_candidates)
    second_manifest = select_daily_edition(second_candidates)

    first_id = daily_edition_content_id(
        run_id="run-1",
        product_id="ai_daily_brief_obsidian_private",
        manifest=first_manifest,
    )
    repeated_id = daily_edition_content_id(
        run_id="run-1",
        product_id="ai_daily_brief_obsidian_private",
        manifest=first_manifest,
    )
    second_id = daily_edition_content_id(
        run_id="run-1",
        product_id="ai_daily_brief_obsidian_private",
        manifest=second_manifest,
    )

    assert first_id == repeated_id
    assert first_id != second_id

    with sqlite3.connect(database_path) as connection:
        persist_daily_edition(
            connection,
            edition_id=first_id,
            run_id="run-1",
            edition_date="2026-08-09",
            product_id="ai_daily_brief_obsidian_private",
            manifest=first_manifest,
            candidates={candidate.record_id: candidate for candidate in first_candidates},
            created_at="2026-08-09T00:00:00Z",
        )
        persist_daily_edition(
            connection,
            edition_id=second_id,
            run_id="run-1",
            edition_date="2026-08-09",
            product_id="ai_daily_brief_obsidian_private",
            manifest=second_manifest,
            candidates={candidate.record_id: candidate for candidate in second_candidates},
            created_at="2026-08-09T00:01:00Z",
        )
        editions = connection.execute(
            "SELECT id, manifest_sha256 FROM daily_editions ORDER BY created_at"
        ).fetchall()

    assert len(editions) == 2
    assert [row[0] for row in editions] == [first_id, second_id]
    assert editions[0][1] != editions[1][1]


def test_daily_freshness_uses_publication_date_or_recent_capture_for_undated_items(
    tmp_path,
) -> None:
    database_path = init_sqlite(tmp_path / "runtime.sqlite")
    as_of = datetime(2026, 8, 9, tzinfo=timezone.utc)

    def record(
        event_id: str,
        published_at: str,
        *,
        source_type: str = "official_blog",
    ) -> SignalRecord:
        return SignalRecord(
            normalized_event_id=event_id,
            title=f"Event {event_id}",
            summary="Concrete source event.",
            source_url=f"https://example.com/posts/{event_id}",
            source_id="source-fixture",
            source_name="Fixture",
            source_type=source_type,
            source_platform="web",
            score=80,
            score_status="accepted",
            fact_status="public_fact",
            published_at=published_at,
            topics=("topic-ai",),
            org_ids=(),
            history=(),
            branch="daily_brief",
            privacy_level="public",
            commentary_source=False,
        )

    with sqlite3.connect(database_path) as connection:
        connection.execute(
            "INSERT INTO sources (id, name, type, platform, status, tier, collector, raw_json) "
            "VALUES ('source-fixture', 'Fixture', 'official_blog', 'web', 'active', 1, 'fixture', '{}')"
        )
        for event_id, fetched_at in (
            ("old-published", "2026-08-08T00:00:00Z"),
            ("recent-undated", "2026-08-08T00:00:00Z"),
            ("recent-undated-repository", "2026-08-08T00:00:00Z"),
            ("recent-dated-repository", "2026-08-08T00:00:00Z"),
            ("recent-twitter-date", "2026-08-08T00:00:00Z"),
            ("old-twitter-date", "2026-08-08T00:00:00Z"),
            ("old-undated", "2026-06-01T00:00:00Z"),
        ):
            raw_id = f"raw-{event_id}"
            connection.execute(
                "INSERT INTO raw_events (id, source_id, url, title, fetched_at, provenance_json, raw_json) "
                "VALUES (?, 'source-fixture', ?, ?, ?, '{}', '{}')",
                (raw_id, f"https://example.com/{event_id}", event_id, fetched_at),
            )
            connection.execute(
                "INSERT INTO normalized_events (id, raw_event_id, canonical_url, fingerprint, normalized_json) "
                "VALUES (?, ?, ?, ?, '{}')",
                (event_id, raw_id, f"https://example.com/{event_id}", event_id),
            )

        assert not _edition_fresh_for_headline(
            connection,
            record("old-published", "2026-05-01T00:00:00Z"),
            as_of=as_of,
        )
        assert _edition_fresh_for_headline(
            connection,
            record("recent-undated", ""),
            as_of=as_of,
        )
        assert not _edition_fresh_for_headline(
            connection,
            record("recent-undated-repository", "", source_type="github_repo"),
            as_of=as_of,
        )
        assert not _edition_fresh_for_headline(
            connection,
            record(
                "recent-dated-repository",
                "2026-08-08T00:00:00Z",
                source_type="github_repo",
            ),
            as_of=as_of,
        )
        assert _edition_fresh_for_headline(
            connection,
            record(
                "recent-twitter-date",
                "Sun Aug 02 03:00:09 +0000 2026",
                source_type="personal_x",
            ),
            as_of=as_of,
        )
        assert not _edition_fresh_for_headline(
            connection,
            record(
                "old-twitter-date",
                "Sun May 31 22:39:45 +0000 2026",
                source_type="personal_x",
            ),
            as_of=as_of,
        )
        assert not _edition_fresh_for_headline(
            connection,
            record("old-undated", ""),
            as_of=as_of,
        )
