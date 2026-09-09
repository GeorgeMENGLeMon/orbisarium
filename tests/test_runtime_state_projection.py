from __future__ import annotations

import sqlite3
from pathlib import Path

from getinfo.runtime.state import (
    export_capsule_to_runtime_state,
    import_runtime_state_to_capsule,
)
from getinfo.storage.migration_runner import apply_migrations
from getinfo.storage.sqlite_capsule import init_sqlite


def _seed_source(
    conn: sqlite3.Connection,
    *,
    source_id: str,
    source_type: str,
    status: str = "active",
) -> None:
    conn.execute(
        """
        INSERT INTO sources (id, name, type, status, raw_json)
        VALUES (?, ?, ?, ?, '{}')
        """,
        (source_id, source_id, source_type, status),
    )
    conn.execute(
        """
        INSERT INTO source_health
          (source_id, success_count, failure_count, last_status, last_run_id, updated_at)
        VALUES (?, 3, 1, 'pass', 'run_seed', '2026-07-29T00:00:00Z')
        """,
        (source_id,),
    )
    conn.execute(
        """
        INSERT INTO raw_events
          (id, source_id, url, title, fetched_at, provenance_json, raw_json)
        VALUES (?, ?, ?, ?, '2026-07-29T00:00:00Z', '{}', '{}')
        """,
        (
            f"raw_{source_id}",
            source_id,
            f"https://example.com/{source_id}",
            source_id,
        ),
    )


def _seed_topic(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    priority: str,
    updated_at: str,
) -> None:
    conn.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES (?, ?, 'active', ?, '{}', '2026-07-01T00:00:00Z', ?)
        """,
        (topic_id, topic_id, priority, updated_at),
    )


def _seed_rejected_opportunity(
    conn: sqlite3.Connection,
    *,
    include_action_derivatives: bool,
) -> None:
    _seed_source(conn, source_id="src_rejected_opp", source_type="developer_events")
    conn.execute(
        """
        INSERT INTO opportunity_events
          (id, normalized_event_id, source_id, origin_run_id, last_seen_run_id,
           canonical_url, title, event_type, lifecycle_status, verification_status,
           eligibility_json, benefits_json, deliverables_json, evidence_ids_json,
           source_urls_json, uncertainty_json, content_fingerprint, event_json,
           first_seen_at, last_seen_at, updated_at)
        VALUES ('opp_rejected', 'norm_rejected', 'src_rejected_opp', 'run_1', 'run_2',
                'https://example.test/listing', 'Generic listing', 'competition',
                'archived', 'rejected', '{}', '[]', '[]', '[]',
                '["https://example.test/listing"]', '[]', 'fingerprint',
                '{"quality_gate":{"decision":"rejected","reason_codes":["entrance_without_concrete_target"]}}',
                '2026-07-29T00:00:00Z', '2026-07-30T00:00:00Z',
                '2026-07-30T00:00:00Z')
        """
    )
    if not include_action_derivatives:
        return
    conn.execute(
        """
        INSERT INTO opportunity_matches
          (event_id, profile_id, eligibility_status, fit_score, fit_dimensions_json,
           matched_reasons_json, gaps_json, rationale, profile_snapshot_json, assessed_at)
        VALUES ('opp_rejected', 'profile', 'eligible', 0.8, '{}', '[]', '[]',
                'stale match', '{}', '2026-07-29T00:00:00Z')
        """
    )
    conn.execute(
        """
        INSERT INTO opportunity_preparation_steps
          (id, event_id, sequence_no, phase, title, status, dependency_ids_json,
           evidence_ids_json, step_json, created_at, updated_at)
        VALUES ('step_rejected', 'opp_rejected', 1, 'eligibility', 'Stale step',
                'planned', '[]', '[]', '{}', '2026-07-29T00:00:00Z',
                '2026-07-29T00:00:00Z')
        """
    )
    conn.execute(
        """
        INSERT INTO opportunity_trackers
          (event_id, status, cadence_hours, source_urls_json, last_checked_at,
           next_check_at, last_fingerprint, change_state, tracker_json, updated_at)
        VALUES ('opp_rejected', 'active', 168, '[]', '2026-07-29T00:00:00Z',
                '2026-08-05T00:00:00Z', 'fingerprint', 'unchanged', '{}',
                '2026-07-29T00:00:00Z')
        """
    )


def test_projected_import_resolves_source_types_without_cloning_source_history(
    tmp_path: Path,
) -> None:
    runtime_db = tmp_path / "runtime.sqlite"
    capsule_db = tmp_path / "run.sqlite"
    init_sqlite(runtime_db)
    with sqlite3.connect(runtime_db) as conn:
        _seed_source(conn, source_id="src_official", source_type="official_blog")
        _seed_source(conn, source_id="src_social", source_type="personal_x")
        conn.commit()

    result = import_runtime_state_to_capsule(
        runtime_state_db=runtime_db,
        capsule_db=capsule_db,
        projection={
            "mode": "projected",
            "source_types": ["official_blog"],
        },
    )

    assert result["projection"]["source_types"] == ["official_blog"]
    assert result["projection"]["resolved_source_ids"] == ["src_official"]
    assert result["projection"]["full_history_source_ids"] == []
    with sqlite3.connect(capsule_db) as conn:
        assert conn.execute("SELECT id FROM sources").fetchall() == [("src_official",)]
        assert conn.execute("SELECT source_id FROM source_health").fetchall() == [
            ("src_official",)
        ]
        assert conn.execute("SELECT COUNT(*) FROM raw_events").fetchone()[0] == 0


def test_projected_import_can_include_bounded_recent_records_for_dynamic_sources(
    tmp_path: Path,
) -> None:
    runtime_db = tmp_path / "runtime.sqlite"
    capsule_db = tmp_path / "run.sqlite"
    init_sqlite(runtime_db)
    with sqlite3.connect(runtime_db) as conn:
        _seed_source(conn, source_id="src_dynamic", source_type="official_blog")
        for index, fetched_at in enumerate(
            (
                "2026-08-07T00:00:00Z",
                "2026-08-08T00:00:00Z",
                "2026-08-09T00:00:00Z",
            ),
            start=1,
        ):
            raw_id = f"raw_dynamic_{index}"
            normalized_id = f"norm_dynamic_{index}"
            document_id = f"doc_dynamic_{index}"
            conn.execute(
                """
                INSERT INTO raw_events
                  (id, source_id, url, title, fetched_at, provenance_json, raw_json)
                VALUES (?, 'src_dynamic', ?, ?, ?, '{}', '{}')
                """,
                (raw_id, f"https://example.com/post-{index}", f"Post {index}", fetched_at),
            )
            conn.execute(
                """
                INSERT INTO normalized_events
                  (id, raw_event_id, canonical_url, fingerprint, normalized_json)
                VALUES (?, ?, ?, ?, '{}')
                """,
                (
                    normalized_id,
                    raw_id,
                    f"https://example.com/post-{index}",
                    f"fp_{index}",
                ),
            )
            conn.execute(
                """
                INSERT INTO source_documents
                  (id, normalized_event_id, raw_event_id, source_url, title, source_type,
                   privacy_scope, license_status, extraction_method, raw_json, created_at,
                   updated_at)
                VALUES (?, ?, ?, ?, ?, 'official_blog', 'public', 'public_reference',
                        'fixture', '{}', ?, ?)
                """,
                (
                    document_id,
                    normalized_id,
                    raw_id,
                    f"https://example.com/post-{index}",
                    f"Post {index}",
                    fetched_at,
                    fetched_at,
                ),
            )
        conn.commit()

    result = import_runtime_state_to_capsule(
        runtime_state_db=runtime_db,
        capsule_db=capsule_db,
        projection={
            "mode": "projected",
            "source_types": ["official_blog"],
            "recent_records_per_source": 2,
        },
    )

    assert result["projection"]["recent_records_per_source"] == 2
    with sqlite3.connect(capsule_db) as conn:
        assert conn.execute("SELECT id FROM raw_events ORDER BY id").fetchall() == [
            ("raw_dynamic_2",),
            ("raw_dynamic_3",),
        ]
        assert conn.execute("SELECT id FROM normalized_events ORDER BY id").fetchall() == [
            ("norm_dynamic_2",),
            ("norm_dynamic_3",),
        ]
        assert conn.execute("SELECT id FROM source_documents ORDER BY id").fetchall() == [
            ("doc_dynamic_2",),
            ("doc_dynamic_3",),
        ]


def test_projected_import_migrates_an_existing_runtime_cache_before_filtering(
    tmp_path: Path,
) -> None:
    runtime_db = tmp_path / "runtime-v23.sqlite"
    capsule_db = tmp_path / "run.sqlite"
    with sqlite3.connect(runtime_db) as conn:
        apply_migrations(conn, target_version=23)
        _seed_source(conn, source_id="src_legacy", source_type="official_blog")
        conn.commit()

    result = import_runtime_state_to_capsule(
        runtime_state_db=runtime_db,
        capsule_db=capsule_db,
        projection={"mode": "projected", "source_types": ["official_blog"]},
    )

    assert result["status"] == "pass"
    with sqlite3.connect(runtime_db) as conn:
        assert conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == 28
        assert conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='opportunity_events'"
        ).fetchone() == ("opportunity_events",)


def test_projected_import_keeps_opportunity_lifecycle_for_selected_sources(
    tmp_path: Path,
) -> None:
    runtime_db = tmp_path / "runtime.sqlite"
    capsule_db = tmp_path / "run.sqlite"
    init_sqlite(runtime_db)
    with sqlite3.connect(runtime_db) as conn:
        _seed_source(conn, source_id="src_opportunity", source_type="developer_events")
        conn.execute(
            """
            INSERT INTO normalized_events
              (id, raw_event_id, canonical_url, fingerprint, normalized_json)
            VALUES ('norm_projection', 'raw_src_opportunity',
                    'https://example.test/opportunity', 'projection', '{}')
            """
        )
        for suffix, updated_at in (
            ("evidence", "2026-07-29T00:00:00Z"),
            ("newer", "2026-07-30T00:00:00Z"),
        ):
            conn.execute(
                """
                INSERT INTO source_documents
                  (id, normalized_event_id, raw_event_id, source_url, title, source_type,
                   privacy_scope, license_status, extraction_method, raw_json, created_at,
                   updated_at)
                VALUES (?, 'norm_projection', 'raw_src_opportunity',
                        'https://example.test/opportunity', ?, 'developer_events', 'public',
                        'public_reference', 'fixture', '{}', ?, ?)
                """,
                (
                    f"doc_projection_{suffix}",
                    f"Projected challenge {suffix}",
                    updated_at,
                    updated_at,
                ),
            )
            conn.execute(
                """
                INSERT INTO document_chunks
                  (id, document_id, chunk_index, block_ids_json, text, char_count,
                   content_hash, raw_json, created_at)
                VALUES (?, ?, 0, '[]', ?, 24, ?, '{}', ?)
                """,
                (
                    f"chunk_projection_{suffix}",
                    f"doc_projection_{suffix}",
                    f"Projected challenge {suffix}",
                    f"hash_projection_{suffix}",
                    updated_at,
                ),
            )
        conn.execute(
            """
            INSERT INTO opportunity_events
              (id, normalized_event_id, source_id, origin_run_id, last_seen_run_id,
               canonical_url, title, event_type, lifecycle_status, verification_status,
               eligibility_json, benefits_json, deliverables_json, evidence_ids_json,
               source_urls_json, uncertainty_json, content_fingerprint, event_json,
               first_seen_at, last_seen_at, updated_at)
            VALUES ('opp_projection', 'norm_projection', 'src_opportunity', 'run_1', 'run_1',
                    'https://example.test/opportunity', 'Projected challenge',
                    'competition', 'open', 'verified', '{}', '[]', '[]',
                    '["chunk_projection_evidence"]',
                    '["https://example.test/opportunity"]', '[]', 'fingerprint', '{}',
                    '2026-07-29T00:00:00Z', '2026-07-29T00:00:00Z',
                    '2026-07-29T00:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO opportunity_matches
              (event_id, profile_id, eligibility_status, fit_score, fit_dimensions_json,
               matched_reasons_json, gaps_json, rationale, profile_snapshot_json, assessed_at)
            VALUES ('opp_projection', 'profile', 'eligible', 0.8, '{}', '[]', '[]',
                    'fit', '{}', '2026-07-29T00:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO opportunity_trackers
              (event_id, status, cadence_hours, source_urls_json, last_checked_at,
               next_check_at, last_fingerprint, change_state, tracker_json, updated_at)
            VALUES ('opp_projection', 'active', 72, '[]', '2026-07-29T00:00:00Z',
                    '2026-08-01T00:00:00Z', 'fingerprint', 'unchanged', '{}',
                    '2026-07-29T00:00:00Z')
            """
        )
        conn.commit()

    import_runtime_state_to_capsule(
        runtime_state_db=runtime_db,
        capsule_db=capsule_db,
        projection={
            "mode": "projected",
            "source_types": ["developer_events"],
            "context_limits": {"source_documents_per_event": 1},
        },
    )

    with sqlite3.connect(capsule_db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM opportunity_events").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM opportunity_matches").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM opportunity_trackers").fetchone()[0] == 1
        assert conn.execute(
            "SELECT COUNT(*) FROM source_documents WHERE id='doc_projection_evidence'"
        ).fetchone()[0] == 1
        assert conn.execute(
            "SELECT COUNT(*) FROM document_chunks WHERE id='chunk_projection_evidence'"
        ).fetchone()[0] == 1


def test_projected_import_drops_action_derivatives_for_rejected_opportunities(
    tmp_path: Path,
) -> None:
    runtime_db = tmp_path / "runtime.sqlite"
    capsule_db = tmp_path / "run.sqlite"
    init_sqlite(runtime_db)
    with sqlite3.connect(runtime_db) as conn:
        _seed_rejected_opportunity(conn, include_action_derivatives=True)
        conn.commit()

    import_runtime_state_to_capsule(
        runtime_state_db=runtime_db,
        capsule_db=capsule_db,
        projection={"mode": "projected", "source_types": ["developer_events"]},
    )

    with sqlite3.connect(capsule_db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM opportunity_events").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM opportunity_matches").fetchone()[0] == 0
        assert conn.execute(
            "SELECT COUNT(*) FROM opportunity_preparation_steps"
        ).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM opportunity_trackers").fetchone()[0] == 0


def test_runtime_export_propagates_rejected_opportunity_cleanup(tmp_path: Path) -> None:
    capsule_db = tmp_path / "run.sqlite"
    runtime_db = tmp_path / "runtime.sqlite"
    init_sqlite(capsule_db)
    init_sqlite(runtime_db)
    with sqlite3.connect(capsule_db) as conn:
        _seed_rejected_opportunity(conn, include_action_derivatives=False)
        conn.commit()
    with sqlite3.connect(runtime_db) as conn:
        _seed_rejected_opportunity(conn, include_action_derivatives=True)
        conn.commit()

    export_capsule_to_runtime_state(
        capsule_db=capsule_db,
        runtime_state_db=runtime_db,
    )

    with sqlite3.connect(runtime_db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM opportunity_matches").fetchone()[0] == 0
        assert conn.execute(
            "SELECT COUNT(*) FROM opportunity_preparation_steps"
        ).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM opportunity_trackers").fetchone()[0] == 0


def test_projected_import_resolves_source_statuses_without_cloning_history(
    tmp_path: Path,
) -> None:
    runtime_db = tmp_path / "runtime.sqlite"
    capsule_db = tmp_path / "run.sqlite"
    init_sqlite(runtime_db)
    with sqlite3.connect(runtime_db) as conn:
        _seed_source(
            conn,
            source_id="src_active",
            source_type="official_blog",
            status="active",
        )
        _seed_source(
            conn,
            source_id="src_probation",
            source_type="personal_blog",
            status="probation",
        )
        _seed_source(
            conn,
            source_id="src_paused",
            source_type="community_forum",
            status="paused",
        )
        conn.commit()

    result = import_runtime_state_to_capsule(
        runtime_state_db=runtime_db,
        capsule_db=capsule_db,
        projection={
            "mode": "projected",
            "source_statuses": ["active", "probation"],
        },
    )

    assert result["projection"]["source_statuses"] == ["active", "probation"]
    assert result["projection"]["resolved_source_ids"] == [
        "src_active",
        "src_probation",
    ]
    with sqlite3.connect(capsule_db) as conn:
        assert conn.execute("SELECT id FROM sources ORDER BY id").fetchall() == [
            ("src_active",),
            ("src_probation",),
        ]
        assert conn.execute("SELECT COUNT(*) FROM raw_events").fetchone()[0] == 0


def test_projected_import_selects_highest_priority_exploration_topics(
    tmp_path: Path,
) -> None:
    runtime_db = tmp_path / "runtime.sqlite"
    capsule_db = tmp_path / "run.sqlite"
    init_sqlite(runtime_db)
    with sqlite3.connect(runtime_db) as conn:
        _seed_topic(
            conn,
            topic_id="topic_running",
            priority="p1",
            updated_at="2026-07-27T00:00:00Z",
        )
        _seed_topic(
            conn,
            topic_id="topic_queued",
            priority="p0",
            updated_at="2026-07-26T00:00:00Z",
        )
        _seed_topic(
            conn,
            topic_id="topic_candidate",
            priority="p0",
            updated_at="2026-07-29T00:00:00Z",
        )
        for topic_id, status, priority in (
            ("topic_running", "running", "p1"),
            ("topic_queued", "queued", "p0"),
            ("topic_candidate", "candidate", "p0"),
        ):
            conn.execute(
                """
                INSERT INTO exploration_tasks
                  (id, topic_id, task_type, status, priority, privacy_scope,
                   query, rationale, task_json, created_at, updated_at)
                VALUES (?, ?, 'web_search', ?, ?, 'public', ?, 'seed', '{}',
                        '2026-07-01T00:00:00Z', '2026-07-29T00:00:00Z')
                """,
                (f"task_{topic_id}", topic_id, status, priority, topic_id),
            )
        conn.commit()

    result = import_runtime_state_to_capsule(
        runtime_state_db=runtime_db,
        capsule_db=capsule_db,
        projection={
            "mode": "projected",
            "queued_exploration_topic_limit": 2,
        },
    )

    assert result["projection"]["resolved_topic_ids"] == [
        "topic_queued",
        "topic_running",
    ]
    with sqlite3.connect(capsule_db) as conn:
        assert conn.execute(
            "SELECT id FROM research_topics ORDER BY id"
        ).fetchall() == [("topic_queued",), ("topic_running",)]
        assert conn.execute(
            "SELECT topic_id FROM exploration_tasks ORDER BY topic_id"
        ).fetchall() == [("topic_queued",), ("topic_running",)]


def test_projected_import_selects_experiment_backlog_topics(
    tmp_path: Path,
) -> None:
    runtime_db = tmp_path / "runtime.sqlite"
    capsule_db = tmp_path / "run.sqlite"
    init_sqlite(runtime_db)
    with sqlite3.connect(runtime_db) as conn:
        for topic_id, priority in (
            ("topic_ready", "p0"),
            ("topic_candidate", "p1"),
            ("topic_done", "p0"),
        ):
            _seed_topic(
                conn,
                topic_id=topic_id,
                priority=priority,
                updated_at="2026-07-29T00:00:00Z",
            )
        for topic_id, status in (
            ("topic_ready", "ready"),
            ("topic_candidate", "candidate"),
            ("topic_done", "completed"),
        ):
            conn.execute(
                """
                INSERT INTO experiment_blueprints
                  (id, topic_id, tier, experiment_type, title, status,
                   blueprint_json, created_at, updated_at)
                VALUES (?, ?, 'smoke_test', 'reproduction', ?, ?, '{}',
                        '2026-07-01T00:00:00Z', '2026-07-29T00:00:00Z')
                """,
                (f"blueprint_{topic_id}", topic_id, topic_id, status),
            )
        conn.commit()

    result = import_runtime_state_to_capsule(
        runtime_state_db=runtime_db,
        capsule_db=capsule_db,
        projection={
            "mode": "projected",
            "experiment_topic_limit": 2,
        },
    )

    assert result["projection"]["resolved_topic_ids"] == [
        "topic_candidate",
        "topic_ready",
    ]
    with sqlite3.connect(capsule_db) as conn:
        assert conn.execute(
            "SELECT topic_id FROM experiment_blueprints ORDER BY topic_id"
        ).fetchall() == [("topic_candidate",), ("topic_ready",)]


def test_projected_import_selects_active_topics_by_priority_then_recency(
    tmp_path: Path,
) -> None:
    runtime_db = tmp_path / "runtime.sqlite"
    capsule_db = tmp_path / "run.sqlite"
    init_sqlite(runtime_db)
    with sqlite3.connect(runtime_db) as conn:
        _seed_topic(
            conn,
            topic_id="topic_p0_old",
            priority="p0",
            updated_at="2026-07-20T00:00:00Z",
        )
        _seed_topic(
            conn,
            topic_id="topic_p0_new",
            priority="p0",
            updated_at="2026-07-29T00:00:00Z",
        )
        _seed_topic(
            conn,
            topic_id="topic_p1_new",
            priority="p1",
            updated_at="2026-07-29T00:00:00Z",
        )
        conn.commit()

    result = import_runtime_state_to_capsule(
        runtime_state_db=runtime_db,
        capsule_db=capsule_db,
        projection={
            "mode": "projected",
            "active_topic_limit": 2,
        },
    )

    assert result["projection"]["resolved_topic_ids"] == [
        "topic_p0_new",
        "topic_p0_old",
    ]


def test_projected_import_bounds_topic_dossier_and_graph_context(
    tmp_path: Path,
) -> None:
    runtime_db = tmp_path / "runtime.sqlite"
    capsule_db = tmp_path / "run.sqlite"
    init_sqlite(runtime_db)
    with sqlite3.connect(runtime_db) as conn:
        _seed_topic(
            conn,
            topic_id="topic_focus",
            priority="p0",
            updated_at="2026-07-29T00:00:00Z",
        )
        conn.execute(
            """
            INSERT INTO research_dossiers
              (id, slug, title, thesis, status, maturity, priority, privacy_scope,
               primary_topic_id, raw_json, created_at, updated_at)
            VALUES
              ('dossier_focus', 'focus', 'Focus', 'Test bounded context', 'active',
               'candidate', 'p0', 'public', 'topic_focus', '{}',
               '2026-07-01T00:00:00Z', '2026-07-29T00:00:00Z')
            """
        )
        for index in range(5):
            event_id = f"event_{index}"
            raw_event_id = f"raw_{index}"
            entity_id = f"entity_{index}"
            conn.execute(
                """
                INSERT INTO raw_events
                  (id, url, title, fetched_at, provenance_json, raw_json)
                VALUES (?, ?, ?, '2026-07-29T00:00:00Z', '{}', '{}')
                """,
                (
                    raw_event_id,
                    f"https://example.com/raw/{index}",
                    raw_event_id,
                ),
            )
            conn.execute(
                """
                INSERT INTO normalized_events
                  (id, raw_event_id, canonical_url, fingerprint, normalized_json)
                VALUES (?, ?, ?, ?, '{}')
                """,
                (
                    event_id,
                    raw_event_id,
                    f"https://example.com/{event_id}",
                    f"fingerprint_{index}",
                ),
            )
            conn.execute(
                """
                INSERT INTO topic_evidence
                  (id, topic_id, evidence_type, ref_id, strength, layer,
                   privacy_level, observed_at, raw_json)
                VALUES (?, 'topic_focus', 'normalized_event', ?, ?, 'fact',
                        'public', ?, '{}')
                """,
                (
                    f"topic_evidence_{index}",
                    event_id,
                    float(index),
                    f"2026-07-{20 + index:02d}T00:00:00Z",
                ),
            )
            for version in range(2):
                conn.execute(
                    """
                    INSERT INTO source_documents
                      (id, normalized_event_id, raw_event_id, source_url, title,
                       extraction_method, raw_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, 'fixture', '{}',
                            '2026-07-01T00:00:00Z', ?)
                    """,
                    (
                        f"document_{index}_{version}",
                        event_id,
                        raw_event_id,
                        f"https://example.com/document/{index}/{version}",
                        f"document {index} version {version}",
                        f"2026-07-{20 + version:02d}T00:00:00Z",
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO artifacts
                      (id, raw_event_id, artifact_type, uri, created_at, raw_json)
                    VALUES (?, ?, 'source_snapshot', ?, ?, '{}')
                    """,
                    (
                        f"artifact_{index}_{version}",
                        raw_event_id,
                        f"file:///artifact/{index}/{version}",
                        f"2026-07-{20 + version:02d}T00:00:00Z",
                    ),
                )
            conn.execute(
                """
                INSERT INTO topic_timeline
                  (id, topic_id, event_date, title, ref_id, importance, raw_json)
                VALUES (?, 'topic_focus', ?, ?, ?, ?, '{}')
                """,
                (
                    f"timeline_{index}",
                    f"2026-07-{20 + index:02d}",
                    event_id,
                    event_id,
                    float(index),
                ),
            )
            conn.execute(
                """
                INSERT INTO entities
                  (id, entity_type, display_name, status, raw_json, created_at, updated_at)
                VALUES (?, 'person', ?, 'candidate', '{}',
                        '2026-07-01T00:00:00Z', '2026-07-29T00:00:00Z')
                """,
                (entity_id, entity_id),
            )
            conn.execute(
                """
                INSERT INTO event_entities (event_id, entity_id, role, confidence)
                VALUES (?, ?, 'author', 0.9)
                """,
                (event_id, entity_id),
            )
            conn.execute(
                """
                INSERT INTO dossier_evidence
                  (id, dossier_id, evidence_id, evidence_type, ref_type, ref_id,
                   relation_type, claim_type, confidence, privacy_scope, position,
                   added_at, raw_json)
                VALUES (?, 'dossier_focus', ?, 'event', 'normalized_event', ?,
                        'supports', 'fact', ?, 'public', ?, ?, '{}')
                """,
                (
                    f"dossier_evidence_{index}",
                    f"evidence_{index}",
                    event_id,
                    float(index),
                    index,
                    f"2026-07-{20 + index:02d}T00:00:00Z",
                ),
            )
        for index in range(1, 5):
            conn.execute(
                """
                INSERT INTO entity_edges
                  (id, from_entity_id, to_entity_id, edge_type, confidence,
                   raw_json, first_seen_at, last_seen_at)
                VALUES (?, 'entity_4', ?, 'mentions', ?, '{}',
                        '2026-07-01T00:00:00Z', ?)
                """,
                (
                    f"edge_{index}",
                    f"entity_{index}",
                    float(index),
                    f"2026-07-{20 + index:02d}T00:00:00Z",
                ),
            )
        for index in range(3):
            conn.execute(
                """
                INSERT INTO dossier_snapshots
                  (id, dossier_id, dossier_version, event_sequence_no, snapshot_json,
                   content_sha256, created_at)
                VALUES (?, 'dossier_focus', ?, ?, ?, ?, ?)
                """,
                (
                    f"snapshot_{index}",
                    index + 1,
                    index + 1,
                    f'{{"version":{index + 1}}}',
                    f"sha_{index}",
                    f"2026-07-{20 + index:02d}T00:00:00Z",
                ),
            )
            conn.execute(
                """
                INSERT INTO exploration_tasks
                  (id, topic_id, task_type, status, priority, privacy_scope,
                   query, rationale, task_json, created_at, updated_at)
                VALUES (?, 'topic_focus', 'web_search', 'queued', 'p0', 'public',
                        ?, 'fixture', '{}', '2026-07-01T00:00:00Z', ?)
                """,
                (
                    f"exploration_task_{index}",
                    f"query {index}",
                    f"2026-07-{20 + index:02d}T00:00:00Z",
                ),
            )
            conn.execute(
                """
                INSERT INTO exploration_runs
                  (id, run_id, task_id, topic_id, status, source_mode,
                   started_at, finished_at, raw_json)
                VALUES (?, ?, ?, 'topic_focus', 'passed', 'web',
                        '2026-07-01T00:00:00Z', ?, '{}')
                """,
                (
                    f"exploration_run_{index}",
                    f"run_{index}",
                    f"exploration_task_{index}",
                    f"2026-07-{20 + index:02d}T00:00:00Z",
                ),
            )
            conn.execute(
                """
                INSERT INTO analysis_runs
                  (id, run_id, status, selected_topics_json, started_at,
                   finished_at, raw_json)
                VALUES (?, ?, 'passed', '["topic_focus"]',
                        '2026-07-01T00:00:00Z', ?, '{}')
                """,
                (
                    f"analysis_run_{index}",
                    f"analysis_contract_run_{index}",
                    f"2026-07-{20 + index:02d}T00:00:00Z",
                ),
            )
            conn.execute(
                """
                INSERT INTO analysis_artifacts
                  (id, analysis_run_id, run_id, topic_id, status, artifact_json,
                   quality_json, source_event_ids_json, created_at, updated_at)
                VALUES (?, ?, ?, 'topic_focus', 'passed', '{}', '{}', '[]', ?, ?)
                """,
                (
                    f"analysis_artifact_{index}",
                    f"analysis_run_{index}",
                    f"analysis_contract_run_{index}",
                    f"2026-07-{20 + index:02d}T00:00:00Z",
                    f"2026-07-{20 + index:02d}T00:00:00Z",
                ),
            )
            conn.execute(
                """
                INSERT INTO analysis_rounds
                  (id, analysis_run_id, topic_id, lane_id, round_index, status,
                   raw_json, created_at)
                VALUES (?, ?, 'topic_focus', 'fixture_lane', 0, 'passed', '{}', ?)
                """,
                (
                    f"analysis_round_{index}",
                    f"analysis_run_{index}",
                    f"2026-07-{20 + index:02d}T00:00:00Z",
                ),
            )
        conn.commit()

    result = import_runtime_state_to_capsule(
        runtime_state_db=runtime_db,
        capsule_db=capsule_db,
        projection={
            "mode": "projected",
            "topic_ids": ["topic_focus"],
            "context_limits": {
                "topic_evidence_per_topic": 2,
                "topic_timeline_per_topic": 2,
                "dossier_evidence_per_dossier": 2,
                "entity_edges_total": 2,
                "source_documents_per_event": 1,
                "artifacts_per_raw_event": 1,
                "dossier_snapshots_per_dossier": 1,
                "exploration_tasks_per_topic": 2,
                "exploration_runs_per_topic": 1,
                "analysis_artifacts_per_topic": 1,
            },
        },
    )

    assert result["projection"]["context_limits"] == {
        "topic_evidence_per_topic": 2,
        "topic_timeline_per_topic": 2,
        "dossier_evidence_per_dossier": 2,
        "entity_edges_total": 2,
        "source_documents_per_event": 1,
        "artifacts_per_raw_event": 1,
        "dossier_snapshots_per_dossier": 1,
        "exploration_tasks_per_topic": 2,
        "exploration_runs_per_topic": 1,
        "analysis_artifacts_per_topic": 1,
    }
    with sqlite3.connect(capsule_db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM topic_evidence").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM topic_timeline").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM dossier_evidence").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM entity_edges").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM source_documents").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM dossier_snapshots").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM exploration_tasks").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM exploration_runs").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM analysis_artifacts").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM analysis_rounds").fetchone()[0] == 1
