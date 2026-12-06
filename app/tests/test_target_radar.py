from __future__ import annotations

import sqlite3
from pathlib import Path

from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.collectors.target_radar_x_bridge import project_public_following_seed
from getinfo.reporting.target_radar import build_target_radar_daily_report
from getinfo.intelligence.target_radar_analysis import analyze_target_radar_daily
from getinfo.intelligence.target_radar import (
    PERSON_CHANNEL_MATRIX,
    LAB_CHANNEL_MATRIX,
    bind_target_radar_activity,
    build_target_radar_daily_snapshot,
    get_target_radar_target,
    list_target_activity,
    list_target_radar_targets,
    sync_target_radar_registry,
)


def _connection(tmp_path: Path) -> sqlite3.Connection:
    database = init_sqlite(tmp_path / "target-radar.sqlite")
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    return connection


def test_sync_target_radar_registry_projects_18_people_and_22_p0_labs(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    connection = _connection(tmp_path)

    receipt = sync_target_radar_registry(connection, repo_root=repo_root)

    assert receipt["person_count"] == 18
    assert receipt["lab_count"] == 22
    assert receipt["target_count"] == 40
    assert connection.execute("SELECT COUNT(*) FROM people").fetchone()[0] == 18
    assert connection.execute("SELECT COUNT(*) FROM labs").fetchone()[0] == 22
    assert (
        connection.execute(
            "SELECT COUNT(*) FROM entity_profiles_v2 WHERE entity_type IN ('person', 'lab')"
        ).fetchone()[0]
        == 40
    )
    assert (
        connection.execute(
            "SELECT COUNT(*) FROM labs WHERE name LIKE '%NeoLab%'"
        ).fetchone()[0]
        == 0
    )
    assert connection.execute(
        """
        SELECT COUNT(DISTINCT parent_person_id)
        FROM sources
        WHERE type='personal_x' AND parent_person_id IS NOT NULL
        """
    ).fetchone()[0] == 17
    assert receipt["person_x_source_count"] == 17
    assert receipt["person_x_missing_ids"] == ["person_kaiming_he"]
    assert connection.execute(
        """
        SELECT COUNT(*)
        FROM source_universe_sources source
        JOIN entities entity ON entity.id=source.parent_entity_id
        WHERE entity.entity_type='lab'
        """
    ).fetchone()[0] == 22
    assert connection.execute(
        """
        SELECT COUNT(*)
        FROM sources
        WHERE type IN ('official_lab_research', 'public_interest_lab',
                       'university_lab_news', 'seminar_page')
          AND status IN ('candidate', 'probation', 'active')
          AND json_extract(raw_json, '$.target_radar') = 1
        """
    ).fetchone()[0] == 22
    connection.close()


def test_target_list_exposes_complete_source_matrix_and_tracking_health(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    connection = _connection(tmp_path)
    sync_target_radar_registry(connection, repo_root=repo_root)

    payload = list_target_radar_targets(connection, now="2026-08-31T12:00:00+08:00")

    assert payload["date"] == "2026-08-31"
    assert payload["timezone"] == "Asia/Shanghai"
    assert payload["summary"] == {
        "targetCount": 40,
        "personCount": 18,
        "labCount": 22,
        "personalizedTargetCount": 0,
        "todayActivityCount": 0,
        "capturedTargetCount": 0,
        "averageSourceCoverage": 15,
        "sourceFailureCount": 0,
    }
    karpathy = next(
        item for item in payload["items"] if item["id"] == "person_andrej_karpathy"
    )
    assert karpathy["type"] == "person"
    assert {entry["channelType"] for entry in karpathy["sourceMatrix"]} == set(
        PERSON_CHANNEL_MATRIX
    )
    assert any(
        entry["channelType"] == "x" and entry["status"] == "available"
        for entry in karpathy["sourceMatrix"]
    )
    sakana = next(item for item in payload["items"] if item["displayName"] == "Sakana AI")
    assert sakana["type"] == "lab"
    assert {entry["channelType"] for entry in sakana["sourceMatrix"]} == set(
        LAB_CHANNEL_MATRIX
    )
    assert any(
        entry["channelType"] == "research" and entry["status"] == "available"
        for entry in sakana["sourceMatrix"]
    )
    assert sakana["freshnessStatus"] == "never_captured"
    connection.close()


def test_public_following_seed_is_visible_and_used_only_as_a_ranking_prior(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    connection = _connection(tmp_path)
    sync_target_radar_registry(connection, repo_root=repo_root)
    project_public_following_seed(
        connection,
        {
            "status": "pass",
            "mode": "personalized_public_fallback",
            "capturedAt": "2026-08-31T08:00:00Z",
            "profile": {"id": "user-1", "handle": "Georgelm8"},
            "matchedTargets": [
                {
                    "entityId": "person_andrej_karpathy",
                    "screenName": "karpathy",
                    "sourceUrl": "https://x.com/karpathy",
                    "relationship": "user_public_following",
                }
            ],
            "researchCandidates": [],
        },
    )
    _insert_activity(
        connection,
        event_id="personalized_today",
        entity_id="person_andrej_karpathy",
        role="author",
        fetched_at="2026-08-31T02:00:00Z",
        published_at="2026-08-31T09:30:00+08:00",
        title="A public research update about world models and agent evaluation",
    )

    targets = list_target_radar_targets(
        connection, now="2026-08-31T12:00:00+08:00"
    )
    karpathy = next(
        item for item in targets["items"] if item["id"] == "person_andrej_karpathy"
    )
    assert targets["summary"]["personalizedTargetCount"] == 1
    assert karpathy["personalizedFollowingSeed"] is True
    snapshot = build_target_radar_daily_snapshot(
        connection,
        now="2026-08-31T12:00:00+08:00",
        selection_limit=1,
        selection_minimum=1,
    )
    assert snapshot["personalizedTargetCount"] == 1
    assert snapshot["selectedActivity"][0]["personalizedFollowingSeed"] is True
    connection.close()


def _insert_activity(
    connection: sqlite3.Connection,
    *,
    event_id: str,
    entity_id: str,
    role: str,
    fetched_at: str,
    published_at: str | None,
    title: str,
    source_id: str = "src_test",
) -> None:
    normalized = {"text": title}
    if published_at:
        normalized["published_at"] = published_at
    connection.execute(
        """
        INSERT INTO raw_events
          (id, source_id, url, title, fetched_at, provenance_json, raw_json)
        VALUES (?, ?, ?, ?, ?, '{}', ?)
        """,
        (
            event_id,
            source_id,
            f"https://example.com/{event_id}",
            title,
            fetched_at,
            __import__("json").dumps(normalized),
        ),
    )
    connection.execute(
        """
        INSERT INTO normalized_events
          (id, raw_event_id, canonical_url, fingerprint, normalized_json)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            f"normalized_{event_id}",
            event_id,
            f"https://example.com/{event_id}",
            f"fingerprint_{event_id}",
            __import__("json").dumps(normalized),
        ),
    )
    connection.execute(
        """
        INSERT INTO event_entities (event_id, entity_id, role, confidence, evidence)
        VALUES (?, ?, ?, 0.95, ?)
        """,
        (event_id, entity_id, role, f"binding:{role}"),
    )
    connection.commit()


def _insert_unbound_activity(
    connection: sqlite3.Connection,
    *,
    event_id: str,
    source_id: str,
    published_at: str,
    title: str,
) -> None:
    payload = __import__("json").dumps(
        {"text": title, "published_at": published_at},
        ensure_ascii=False,
    )
    connection.execute(
        """
        INSERT INTO raw_events
          (id, source_id, url, title, fetched_at, provenance_json, raw_json)
        VALUES (?, ?, ?, ?, ?, '{}', ?)
        """,
        (
            event_id,
            source_id,
            f"https://example.com/{event_id}",
            title,
            published_at,
            payload,
        ),
    )
    connection.execute(
        """
        INSERT INTO normalized_events
          (id, raw_event_id, canonical_url, fingerprint, normalized_json)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            f"normalized_{event_id}",
            event_id,
            f"https://example.com/{event_id}",
            f"fingerprint_{event_id}",
            payload,
        ),
    )
    connection.commit()


def test_target_detail_separates_official_mentions_and_timestamp_basis(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    connection = _connection(tmp_path)
    sync_target_radar_registry(connection, repo_root=repo_root)
    target_id = "person_andrej_karpathy"
    _insert_activity(
        connection,
        event_id="official_today",
        entity_id=target_id,
        role="author",
        fetched_at="2026-08-31T02:00:00Z",
        published_at="2026-08-31T09:30:00+08:00",
        title="A public research update",
    )
    _insert_activity(
        connection,
        event_id="mention_today",
        entity_id=target_id,
        role="external_mention",
        fetched_at="2026-08-31T04:00:00Z",
        published_at="2026-08-31T11:00:00+08:00",
        title="A peer comments on the update",
    )
    _insert_activity(
        connection,
        event_id="observed_today",
        entity_id=target_id,
        role="official_source",
        fetched_at="2026-08-31T05:00:00Z",
        published_at=None,
        title="An item without a reliable publication time",
    )
    _insert_activity(
        connection,
        event_id="old_event",
        entity_id=target_id,
        role="author",
        fetched_at="2026-08-29T05:00:00Z",
        published_at="2026-08-29T12:00:00+08:00",
        title="An older update",
    )

    detail = get_target_radar_target(
        connection,
        entity_id=target_id,
        now="2026-08-31T12:00:00+08:00",
        window_days=30,
    )

    assert detail["todayActivityCount"] == 2
    assert [item["id"] for item in detail["officialActivity"][:2]] == [
        "observed_today",
        "official_today",
    ]
    assert [item["id"] for item in detail["mentionActivity"]] == ["mention_today"]
    observed = detail["officialActivity"][0]
    assert observed["timestampBasis"] == "fetched_at"
    assert observed["publishedAt"] == ""
    assert observed["observedAt"] == "2026-08-31T05:00:00Z"
    assert any(item["id"] == "old_event" for item in detail["recentActivity"])

    snapshot = build_target_radar_daily_snapshot(
        connection,
        now="2026-08-31T12:00:00+08:00",
        selection_limit=2,
        selection_minimum=1,
    )
    assert {item["id"] for item in snapshot["selectedActivity"]} == {
        "official_today",
        "mention_today",
    }
    assert snapshot["sourceObservationCount"] == 1
    connection.close()


def test_target_detail_projects_bound_official_research_products(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    connection = _connection(tmp_path)
    sync_target_radar_registry(connection, repo_root=repo_root)
    target_id = "person_andrej_karpathy"
    _insert_activity(
        connection,
        event_id="karpathy_paper_product",
        entity_id=target_id,
        role="author",
        fetched_at="2026-08-31T02:00:00Z",
        published_at="2026-08-30T09:30:00+08:00",
        title="Deep Visual-Semantic Alignments",
        source_id="src_karpathy_deep_visual_semantic_alignments",
    )
    _insert_activity(
        connection,
        event_id="karpathy_code_product",
        entity_id=target_id,
        role="author",
        fetched_at="2026-08-31T03:00:00Z",
        published_at="2026-08-29T09:30:00+08:00",
        title="autoresearch repository update",
        source_id="src_karpathy_autoresearch",
    )

    detail = get_target_radar_target(
        connection,
        entity_id=target_id,
        now="2026-08-31T12:00:00+08:00",
        window_days=30,
    )

    paper = detail["profileSections"]["papers"][0]
    assert paper == {
        "title": "Deep Visual-Semantic Alignments",
        "url": "https://example.com/karpathy_paper_product",
        "sourceName": "Deep Visual-Semantic Alignments for Generating Image Descriptions",
        "sourceType": "paper_author_watch",
        "publishedAt": "2026-08-30T09:30:00+08:00",
        "activityKind": "paper",
    }
    code = detail["profileSections"]["codeRepositories"][0]
    assert code["title"] == "autoresearch repository update"
    assert code["url"] == "https://example.com/karpathy_code_product"
    assert code["sourceType"] == "github_repo"
    assert detail["profileSections"]["projects"][0] == code
    connection.close()


def test_target_source_health_uses_only_accepted_source_events_as_receipt_fallback(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    connection = _connection(tmp_path)
    sync_target_radar_registry(connection, repo_root=repo_root)
    target_id = "person_andrej_karpathy"
    _insert_activity(
        connection,
        event_id="rejected_x_capture",
        entity_id=target_id,
        role="author",
        fetched_at="2026-08-31T01:00:00Z",
        published_at="2026-08-31T08:00:00+08:00",
        title="X login wall",
        source_id="src_x_karpathy",
    )
    connection.execute(
        "UPDATE raw_events SET provenance_json=? WHERE id=?",
        (__import__("json").dumps({"quarantined": True}), "rejected_x_capture"),
    )
    connection.commit()

    rejected_only = get_target_radar_target(
        connection,
        entity_id=target_id,
        now="2026-08-31T12:00:00+08:00",
    )
    x_source = next(
        source for source in rejected_only["sources"] if source["id"] == "src_x_karpathy"
    )
    assert x_source["healthStatus"] == "never_captured"
    assert x_source["acceptedEventCount"] == 0

    _insert_activity(
        connection,
        event_id="accepted_x_capture",
        entity_id=target_id,
        role="author",
        fetched_at="2026-08-31T02:00:00Z",
        published_at="2026-08-31T09:00:00+08:00",
        title="A verified public research update about world models",
        source_id="src_x_karpathy",
    )
    accepted = get_target_radar_target(
        connection,
        entity_id=target_id,
        now="2026-08-31T12:00:00+08:00",
    )
    x_source = next(
        source for source in accepted["sources"] if source["id"] == "src_x_karpathy"
    )
    assert x_source["healthStatus"] == "captured"
    assert x_source["lastCapturedAt"] == "2026-08-31T02:00:00Z"
    assert x_source["acceptedEventCount"] == 1
    assert x_source["healthBasis"] == "accepted_event"
    target = next(
        item
        for item in list_target_radar_targets(
            connection, now="2026-08-31T12:00:00+08:00"
        )["items"]
        if item["id"] == target_id
    )
    assert target["freshnessStatus"] == "captured"
    assert target["lastCapturedAt"] == "2026-08-31T02:00:00Z"
    connection.close()


def test_nested_x_publication_time_is_normalized_and_drives_daily_selection(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    connection = _connection(tmp_path)
    sync_target_radar_registry(connection, repo_root=repo_root)
    _insert_activity(
        connection,
        event_id="nested_x_today",
        entity_id="person_andrej_karpathy",
        role="author",
        fetched_at="2026-08-31T03:11:07+00:00",
        published_at=None,
        title="A detailed research thread about agent verification and world models",
        source_id="src_x_karpathy",
    )
    connection.execute(
        "UPDATE raw_events SET provenance_json=?, raw_json=? WHERE id=?",
        (
            __import__("json").dumps({"collector": "x_sources"}),
            __import__("json").dumps(
                {
                    "item": {
                        "full_text": (
                            "A detailed research thread about agent verification, "
                            "world models, benchmarks, and open source experiments."
                        ),
                        "is_reply": False,
                        "published_at": "Sun Aug 30 18:30:00 +0000 2026",
                    }
                }
            ),
            "nested_x_today",
        ),
    )
    connection.commit()

    activity = list_target_activity(
        connection,
        entity_id="person_andrej_karpathy",
        scope="official",
        limit=10,
        offset=0,
    )["items"]
    snapshot = build_target_radar_daily_snapshot(
        connection,
        now="2026-08-31T12:00:00+08:00",
        selection_limit=1,
        selection_minimum=1,
    )

    assert activity[0]["publishedAt"] == "2026-08-31T02:30:00+08:00"
    assert activity[0]["timestampBasis"] == "published_at"
    assert activity[0]["activityKind"] == "x_post"
    assert snapshot["selectedActivity"][0]["id"] == "nested_x_today"
    assert snapshot["selectedActivity"][0]["recencyClass"] == "today"
    connection.close()


def test_daily_snapshot_uses_only_dated_signals_and_labels_recent_carryover(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    connection = _connection(tmp_path)
    sync_target_radar_registry(connection, repo_root=repo_root)
    target_id = "lab_sakana_ai_research"
    for index in range(10):
        _insert_activity(
            connection,
            event_id=f"today_signal_{index:02d}",
            entity_id=target_id,
            role="official_source",
            fetched_at="2026-08-31T03:00:00Z",
            published_at=f"2026-08-31T{index + 8:02d}:00:00+08:00",
            title=f"Research release {index:02d}",
        )
    for index in range(15):
        _insert_activity(
            connection,
            event_id=f"recent_signal_{index:02d}",
            entity_id=target_id,
            role="official_source",
            fetched_at="2026-08-31T03:00:00Z",
            published_at=f"2026-08-{30 - index:02d}T09:00:00+08:00",
            title=f"Recent research release {index:02d}",
        )
    for index in range(3):
        _insert_activity(
            connection,
            event_id=f"source_observation_{index:02d}",
            entity_id=target_id,
            role="official_source",
            fetched_at="2026-08-31T03:00:00Z",
            published_at=None,
            title=f"Research homepage {index:02d}",
        )

    snapshot = build_target_radar_daily_snapshot(
        connection,
        now="2026-08-31T23:00:00+08:00",
        selection_limit=20,
        selection_minimum=15,
    )

    assert snapshot["status"] == "pass"
    assert snapshot["todayPublishedActivityCount"] == 10
    assert snapshot["recentCarryoverActivityCount"] == 15
    assert snapshot["sourceObservationCount"] == 3
    assert snapshot["selectedTodayCount"] == 10
    assert snapshot["selectedRecentCount"] == 10
    assert snapshot["qualifiedActivityCount"] == 25
    assert snapshot["retainedOutsideBriefCount"] == 5
    assert all(
        item["timestampBasis"] == "published_at"
        for item in snapshot["selectedActivity"]
    )
    assert {item["recencyClass"] for item in snapshot["selectedActivity"]} == {
        "today",
        "recent",
    }
    connection.close()


def test_target_activity_scope_filters_without_dropping_full_history(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    connection = _connection(tmp_path)
    sync_target_radar_registry(connection, repo_root=repo_root)
    target_id = "lab_sakana_ai_research"
    _insert_activity(
        connection,
        event_id="lab_official",
        entity_id=target_id,
        role="official_source",
        fetched_at="2026-08-31T01:00:00Z",
        published_at="2026-08-31T08:30:00+08:00",
        title="Lab release",
    )
    _insert_activity(
        connection,
        event_id="lab_mention",
        entity_id=target_id,
        role="external_mention",
        fetched_at="2026-08-31T02:00:00Z",
        published_at="2026-08-31T09:00:00+08:00",
        title="Independent review",
    )

    official = list_target_activity(
        connection, entity_id=target_id, scope="official", limit=10, offset=0
    )
    mentions = list_target_activity(
        connection, entity_id=target_id, scope="mentions", limit=10, offset=0
    )
    all_items = list_target_activity(
        connection, entity_id=target_id, scope="all", limit=10, offset=0
    )

    assert [item["id"] for item in official["items"]] == ["lab_official"]
    assert [item["id"] for item in mentions["items"]] == ["lab_mention"]
    assert {item["id"] for item in all_items["items"]} == {
        "lab_official",
        "lab_mention",
    }
    assert all_items["total"] == 2
    connection.close()


def test_target_activity_hides_rejected_or_quarantined_captures(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    connection = _connection(tmp_path)
    sync_target_radar_registry(connection, repo_root=repo_root)
    target_id = "lab_openai_research"
    _insert_activity(
        connection,
        event_id="rejected_openai_page",
        entity_id=target_id,
        role="official_source",
        fetched_at="2026-08-31T01:00:00Z",
        published_at=None,
        title="Research",
        source_id="src_openai_research",
    )
    connection.execute(
        "UPDATE raw_events SET provenance_json=?, raw_json=? WHERE id=?",
        (
            __import__("json").dumps(
                {"collector": "source_coverage", "quarantined": True}
            ),
            __import__("json").dumps(
                {
                    "item": {
                        "raw": {
                            "fetch_validation": {
                                "status": "reject",
                                "reasons": ["failed_http_status"],
                            }
                        }
                    }
                }
            ),
            "rejected_openai_page",
        ),
    )
    connection.commit()

    activity = list_target_activity(
        connection,
        entity_id=target_id,
        scope="all",
        limit=20,
        offset=0,
    )
    snapshot = build_target_radar_daily_snapshot(
        connection,
        now="2026-08-31T12:00:00+08:00",
    )

    assert activity["total"] == 0
    assert snapshot["qualifiedActivityCount"] == 0
    assert snapshot["selectedActivityCount"] == 0
    connection.close()


def test_target_activity_binding_uses_owned_person_and_lab_sources_idempotently(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    connection = _connection(tmp_path)
    sync_target_radar_registry(connection, repo_root=repo_root)
    _insert_unbound_activity(
        connection,
        event_id="karpathy_owned_post",
        source_id="src_x_karpathy",
        published_at="2026-08-31T09:00:00+08:00",
        title="Karpathy post",
    )
    _insert_unbound_activity(
        connection,
        event_id="sakana_owned_post",
        source_id="src_sakana_ai_research",
        published_at="2026-08-31T09:30:00+08:00",
        title="Sakana release",
    )

    first = bind_target_radar_activity(connection)
    second = bind_target_radar_activity(connection)

    assert first == {
        "status": "pass",
        "candidate_event_count": 2,
        "inserted_binding_count": 2,
        "existing_binding_count": 0,
    }
    assert second["inserted_binding_count"] == 0
    assert second["existing_binding_count"] == 2
    assert connection.execute(
        "SELECT role FROM event_entities WHERE event_id='karpathy_owned_post'"
    ).fetchone()[0] == "author"
    sakana_binding = connection.execute(
        "SELECT entity_id, role FROM event_entities WHERE event_id='sakana_owned_post'"
    ).fetchone()
    assert tuple(sakana_binding) == ("lab_sakana_ai_research", "official_source")
    connection.close()


def test_target_activity_binding_skips_quarantined_exact_paper_mismatches(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    connection = _connection(tmp_path)
    sync_target_radar_registry(connection, repo_root=repo_root)
    _insert_unbound_activity(
        connection,
        event_id="false_react_fallback",
        source_id="src_react_paper",
        published_at="2026-08-30T09:00:00+08:00",
        title="An unrelated OpenAlex result",
    )
    connection.execute(
        "UPDATE raw_events SET provenance_json=?, raw_json=? WHERE id=?",
        (
            __import__("json").dumps(
                {
                    "collector": "paper_sources",
                    "query": "id:2210.03629",
                    "quarantined": True,
                    "quality_status": "exact_paper_mismatch",
                }
            ),
            __import__("json").dumps(
                {
                    "query": "id:2210.03629",
                    "entry": {"canonical_url": "https://example.com/random"},
                }
            ),
            "false_react_fallback",
        ),
    )
    connection.commit()

    result = bind_target_radar_activity(connection)

    assert result["candidate_event_count"] == 0
    assert result["inserted_binding_count"] == 0
    assert connection.execute(
        "SELECT COUNT(*) FROM event_entities WHERE event_id='false_react_fallback'"
    ).fetchone()[0] == 0
    connection.close()


def test_source_coverage_page_snapshot_never_becomes_daily_news(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    connection = _connection(tmp_path)
    sync_target_radar_registry(connection, repo_root=repo_root)
    _insert_activity(
        connection,
        event_id="arc_research_directory",
        entity_id="lab_arc_institute_research",
        role="official_source",
        fetched_at="2026-08-31T03:00:00Z",
        published_at="2026-08-26T09:00:00+08:00",
        title="Featured Research | Arc Institute",
        source_id="src_arc_institute_research",
    )
    connection.execute(
        "UPDATE raw_events SET provenance_json=?, raw_json=? WHERE id=?",
        (
            __import__("json").dumps(
                {"collector": "source_coverage", "fetch_method": "urllib_html"}
            ),
            __import__("json").dumps(
                {
                    "item": {
                        "fetch_method": "urllib_html",
                        "is_source_observation": True,
                    }
                }
            ),
            "arc_research_directory",
        ),
    )
    connection.commit()

    activity = list_target_activity(
        connection,
        entity_id="lab_arc_institute_research",
        scope="official",
        limit=10,
        offset=0,
    )["items"]
    snapshot = build_target_radar_daily_snapshot(
        connection,
        now="2026-08-31T12:00:00+08:00",
        selection_limit=20,
        selection_minimum=1,
    )

    assert activity[0]["activityKind"] == "source_observation"
    assert activity[0]["briefEligible"] is False
    assert snapshot["selectedActivityCount"] == 0
    assert snapshot["sourceObservationCount"] == 1
    target = get_target_radar_target(
        connection,
        entity_id="lab_arc_institute_research",
        now="2026-08-31T12:00:00+08:00",
    )
    targets = list_target_radar_targets(
        connection,
        now="2026-08-31T12:00:00+08:00",
    )
    target_row = next(item for item in targets["items"] if item["id"] == target["id"])
    assert target["todayActivityCount"] == 0
    assert target_row["todayActivityCount"] == 0
    connection.close()


def test_dated_source_coverage_listing_item_becomes_published_update(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    connection = _connection(tmp_path)
    sync_target_radar_registry(connection, repo_root=repo_root)
    _insert_activity(
        connection,
        event_id="anthropic_research_release",
        entity_id="lab_anthropic_research",
        role="official_source",
        fetched_at="2026-08-31T03:00:00Z",
        published_at="2026-08-28T09:00:00+08:00",
        title="Automated researchers mitigate alignment failures",
        source_id="src_anthropic_research",
    )
    connection.execute(
        "UPDATE raw_events SET provenance_json=?, raw_json=? WHERE id=?",
        (
            __import__("json").dumps({"collector": "source_coverage"}),
            __import__("json").dumps(
                {
                    "item": {
                        "fetch_method": "html_listing_item",
                        "is_source_observation": False,
                    }
                }
            ),
            "anthropic_research_release",
        ),
    )
    connection.commit()

    activity = list_target_activity(
        connection,
        entity_id="lab_anthropic_research",
        scope="official",
        limit=10,
        offset=0,
    )["items"]
    snapshot = build_target_radar_daily_snapshot(
        connection,
        now="2026-08-31T12:00:00+08:00",
        selection_limit=20,
        selection_minimum=1,
    )

    assert activity[0]["activityKind"] == "published_update"
    assert activity[0]["briefEligible"] is True
    assert snapshot["selectedActivity"][0]["id"] == "anthropic_research_release"
    connection.close()


def test_short_conversational_x_reply_stays_in_history_but_not_daily_brief(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    connection = _connection(tmp_path)
    sync_target_radar_registry(connection, repo_root=repo_root)
    _insert_activity(
        connection,
        event_id="short_social_reply",
        entity_id="person_andrej_karpathy",
        role="author",
        fetched_at="2026-08-31T03:00:00Z",
        published_at="2026-08-31T09:00:00+08:00",
        title="@someone lightning fast!",
        source_id="src_x_karpathy",
    )
    connection.execute(
        "UPDATE raw_events SET raw_json=? WHERE id=?",
        (
            __import__("json").dumps(
                {"item": {"is_reply": True, "full_text": "@someone lightning fast!"}}
            ),
            "short_social_reply",
        ),
    )
    connection.commit()

    activity = list_target_activity(
        connection,
        entity_id="person_andrej_karpathy",
        scope="official",
        limit=10,
        offset=0,
    )["items"]
    snapshot = build_target_radar_daily_snapshot(
        connection,
        now="2026-08-31T12:00:00+08:00",
        selection_limit=20,
        selection_minimum=1,
    )

    assert activity[0]["briefEligible"] is False
    assert snapshot["selectedActivityCount"] == 0
    assert snapshot["lowValueActivityCount"] == 1
    connection.close()


def test_daily_snapshot_selects_twenty_but_retains_all_qualified_activity(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    connection = _connection(tmp_path)
    sync_target_radar_registry(connection, repo_root=repo_root)
    target_rows = connection.execute(
        """
        SELECT id, entity_type, raw_json
        FROM entities
        WHERE entity_type IN ('person', 'lab')
        ORDER BY entity_type, id
        """
    ).fetchall()
    selected_targets = []
    seen_buckets: set[str] = set()
    for row in target_rows:
        raw = __import__("json").loads(row["raw_json"] or "{}")
        bucket = (
            "person"
            if row["entity_type"] == "person"
            else str(raw.get("family_id") or "lab")
        )
        if bucket not in seen_buckets:
            seen_buckets.add(bucket)
            selected_targets.append((str(row["id"]), bucket))
    assert {bucket for _target_id, bucket in selected_targets} >= {
        "person",
        "lab_radar_frontier_core",
        "lab_radar_emerging_core",
        "lab_radar_academic_public",
    }
    for index in range(24):
        target_id, _bucket = selected_targets[index % len(selected_targets)]
        _insert_activity(
            connection,
            event_id=f"daily_{index:02d}",
            entity_id=target_id,
            role="author" if target_id.startswith("person_") else "official_source",
            fetched_at=f"2026-08-31T{index % 12:02d}:00:00Z",
            published_at=f"2026-08-31T{8 + index % 12:02d}:00:00+08:00",
            title=f"Qualified update {index:02d}",
        )

    snapshot = build_target_radar_daily_snapshot(
        connection,
        now="2026-08-31T23:00:00+08:00",
        selection_limit=20,
        selection_minimum=15,
    )

    assert snapshot["status"] == "pass"
    assert snapshot["qualifiedActivityCount"] == 24
    assert snapshot["selectedActivityCount"] == 20
    assert snapshot["retainedOutsideBriefCount"] == 4
    assert len({item["id"] for item in snapshot["selectedActivity"]}) == 20
    assert {item["targetBucket"] for item in snapshot["selectedActivity"]} >= {
        "person",
        "frontier_lab",
        "emerging_lab",
        "academic_public_lab",
    }
    for item in snapshot["selectedActivity"]:
        assert item["targetUrl"] == f"/?page=target&id={item['targetId']}"
    assert list_target_activity(
        connection,
        entity_id=selected_targets[0][0],
        scope="all",
        limit=200,
        offset=0,
    )["total"] == 6
    connection.close()


def test_daily_report_is_clickable_and_exposes_honest_provider_degradation(
    tmp_path: Path,
) -> None:
    repo_root = Path(__file__).resolve().parents[1]
    connection = _connection(tmp_path)
    sync_target_radar_registry(connection, repo_root=repo_root)
    project_public_following_seed(
        connection,
        {
            "status": "pass",
            "mode": "personalized_public_fallback",
            "capturedAt": "2026-08-31T08:00:00Z",
            "profile": {"id": "user-1", "handle": "Georgelm8"},
            "matchedTargets": [
                {
                    "entityId": "person_andrej_karpathy",
                    "screenName": "karpathy",
                    "sourceUrl": "https://x.com/karpathy",
                    "relationship": "user_public_following",
                }
            ],
            "researchCandidates": [],
        },
    )
    for index in range(15):
        _insert_activity(
            connection,
            event_id=f"report_{index:02d}",
            entity_id="person_andrej_karpathy",
            role="author",
            fetched_at=f"2026-08-31T{index % 12:02d}:00:00Z",
            published_at=f"2026-08-31T{8 + index % 12:02d}:00:00+08:00",
            title=f"Report update {index:02d}",
        )

    result = build_target_radar_daily_report(
        connection,
        artifact_dir=tmp_path / "artifacts",
        now="2026-08-31T23:00:00+08:00",
        provider_status={
            "cpa": {"status": "unavailable", "reason": "missing_credentials"},
            "deepseek": {"status": "unavailable", "reason": "missing_credentials"},
        },
        analysis={
            "analysisStatus": "degraded",
            "primary": {
                "_ai": {
                    "status": "pass",
                    "provider": "cpa_chatgpt",
                    "model": "gpt-5.6-sol",
                },
                "items": [
                    {
                        "eventId": "report_00",
                        "factSummary": "A source-bounded factual explanation.",
                        "factSummaryZh": "基于来源的事实说明（source-bounded factual explanation）。",
                        "significance": "A cautious significance assessment.",
                        "significanceZh": "审慎的重要性判断（significance assessment）。",
                        "evidenceBoundary": "The source does not report benchmark results.",
                        "evidenceBoundaryZh": "来源没有报告基准测试结果（benchmark results）。",
                        "relationshipSignals": [],
                        "confidence": 0.8,
                        "sourceUrls": ["https://example.com/report_00"],
                    },
                    {
                        "eventId": "report_01",
                        "factSummary": "A second source-bounded explanation.",
                        "factSummaryZh": "第二条基于来源的事实说明。",
                        "significance": "The significance remains in English only.",
                        "significanceZh": "",
                        "relationshipSignals": [],
                        "confidence": 0.8,
                        "sourceUrls": ["https://example.com/report_01"],
                    }
                ]
            },
            "review": {"itemReviews": []},
        },
    )

    assert result["status"] == "pass"
    assert result["analysisStatus"] == "degraded"
    assert result["selectedActivityCount"] == 15
    html = Path(result["htmlPath"]).read_text(encoding="utf-8")
    markdown = Path(result["markdownPath"]).read_text(encoding="utf-8")
    payload = __import__("json").loads(Path(result["jsonPath"]).read_text(encoding="utf-8"))
    assert "?page=target&amp;id=person_andrej_karpathy" in html
    assert "分析降级" not in html
    assert "主分析完成 · 独立复核待补" in html
    assert "尚未配置可用的独立复核服务" in html
    assert "missing_credentials" not in html
    assert "A source-bounded factual explanation." in html
    assert "A cautious significance assessment." in html
    assert "基于来源的事实说明（source-bounded factual explanation）。" in html
    assert "审慎的重要性判断（significance assessment）。" in html
    assert "证据边界" in html
    assert "The source does not report benchmark results." in html
    assert "来源没有报告基准测试结果（benchmark results）。" in html
    assert '<details class="evidence-boundary">' in html
    assert html.count('class="translation-toggle"') == 2
    assert 'aria-label="显示中文术语保留版"' in html
    assert '<span class="translation-toggle-label">EN</span>' in html
    assert '<span class="translation-toggle-label">中</span>' in html
    assert 'class="translation-toggle" type="button" aria-pressed="false"' in html
    assert 'class="translation-toggle" type="button" aria-pressed="false" disabled' in html
    assert 'data-translation-state="source"' in html
    assert 'aria-label="中文译文不可用"' in html
    assert 'data-language="source"' in html
    assert 'data-language="bilingual" hidden' in html
    assert 'button.setAttribute("aria-pressed", String(showBilingual))' in html
    assert 'button.dataset.translationState = showBilingual ? "bilingual" : "source"' in html
    assert 'button.dataset.language =' not in html
    assert '.translation-toggle {' in html
    assert 'width:58px' in html
    assert 'height:28px' in html
    assert 'transform:translateX(27px)' in html
    assert '.analysis-copy { padding:36px 0 0 14px; }' in html
    assert '@media (prefers-reduced-motion:reduce)' in html
    assert '>译</span>' not in html
    assert "你的公开 Following" in html
    assert "overflow-wrap:anywhere" in html
    assert "[Andrej Karpathy](/?page=target&id=person_andrej_karpathy)" in markdown
    assert "个性化来源: `你的公开 Following`" in markdown
    assert "第二条基于来源的事实说明。" not in markdown
    assert payload["providerStatus"]["cpa"]["status"] == "unavailable"
    connection.close()


def test_target_radar_model_routes_are_provider_locked() -> None:
    config = __import__("json").loads(
        Path("config/research-agents.yaml").read_text(encoding="utf-8")
    )

    synthesis = config["agents"]["target_radar_synthesis_agent"]
    review = config["agents"]["target_radar_public_review_agent"]

    assert synthesis == {
        "capability_route": "basic_json",
        "provider": "cpa_chatgpt",
        "provider_chain": ["cpa_chatgpt"],
        "model": "gpt-6.1-sol",
        "reasoning_effort": "xhigh",
        "api_style": "responses",
        "timeout": 900,
    }
    assert review["provider"] == "deepseek"
    assert review["provider_chain"] == ["deepseek", "siliconflow"]
    assert review["capability_route"] == "basic_json"


def test_target_radar_analysis_uses_governed_public_only_routes(
    tmp_path: Path,
    monkeypatch,
) -> None:
    calls: list[dict[str, object]] = []
    selected = {
        "id": "event_1",
        "targetId": "person_andrej_karpathy",
        "targetName": "Andrej Karpathy",
        "targetType": "person",
        "targetBucket": "person",
        "role": "author",
        "scope": "official",
        "title": "A public research update",
        "summary": "Public summary",
        "url": "https://example.com/event_1",
        "sourceId": "src_karpathy_x",
        "publishedAt": "2026-08-31T08:00:00+08:00",
        "observedAt": "2026-08-31T08:05:00+08:00",
        "timestampBasis": "published_at",
        "confidence": 0.95,
    }
    snapshot = {
        "status": "pass",
        "date": "2026-08-31",
        "timezone": "Asia/Shanghai",
        "selectedActivity": [selected],
        "selectedActivityCount": 1,
    }

    def fake_agent(**kwargs: object) -> dict[str, object]:
        calls.append(kwargs)
        if kwargs["agent_id"] == "target_radar_synthesis_agent":
            return {
                "items": [],
                "crossSignals": [],
                "unresolvedGaps": [],
                "_ai": {
                    "status": "pass",
                    "provider": "cpa_chatgpt",
                    "model": "gpt-5.6-sol",
                },
            }
        return {
            "verdict": "blocked",
            "itemReviews": [],
            "unsupportedClaims": [],
            "_ai": {
                "status": "skipped_missing_credentials",
                "provider": "deepseek",
                "model": "deepseek-v4-pro",
            },
        }

    monkeypatch.setattr(
        "getinfo.intelligence.target_radar_analysis.build_target_radar_daily_snapshot",
        lambda *_args, **_kwargs: snapshot,
    )
    monkeypatch.setattr(
        "getinfo.intelligence.target_radar_analysis.run_ai_json_agent",
        fake_agent,
    )

    connection = sqlite3.connect(":memory:")
    try:
        result = analyze_target_radar_daily(
            connection,
            artifact_dir=tmp_path,
            run_id="target-radar-analysis-test",
        )
    finally:
        connection.close()

    assert [call["agent_id"] for call in calls] == [
        "target_radar_synthesis_agent",
        "target_radar_public_review_agent",
    ]
    assert [call["mode"] for call in calls] == ["dynamic", "dynamic"]
    assert calls[0]["evidence_pack"]["privacy_scope"] == "public"
    assert calls[1]["evidence_pack"]["privateEvidenceIncluded"] is False
    assert result["providerStatus"]["cpa"]["status"] == "verified"
    assert result["providerStatus"]["deepseek"]["status"] == "unavailable"
    assert result["analysisStatus"] == "degraded"
