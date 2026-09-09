from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from getinfo.intelligence.opportunity_events import (
    audit_opportunity_events,
    expand_opportunity_events,
)
from getinfo.storage.sqlite_capsule import init_sqlite


NOW = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)


def _profile(path: Path) -> Path:
    path.write_text(
        json.dumps(
            {
                "profile_id": "mengqingliu",
                "facts": {
                    "student_status": True,
                    "education_level": "undergraduate",
                    "fields": ["computer_science", "artificial_intelligence"],
                    "location_country": "CN",
                },
                "interests": [
                    "AI research",
                    "agent systems",
                    "systems and databases",
                    "developer tooling",
                    "finance",
                ],
                "unknowns": [
                    "citizenship_eligibility",
                    "travel_availability",
                    "weekly_time_budget",
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return path


def _seed_opportunity(
    conn: sqlite3.Connection,
    *,
    normalized_id: str = "norm_swift_challenge",
    title: str = "Swift Student Challenge 2026",
    opportunity: dict[str, object] | None = None,
    chunk_text: str | None = None,
) -> None:
    payload = opportunity or {
        "is_opportunity": True,
        "action_type": "competition_or_challenge",
        "event_type": "student_competition",
        "organizer": "Apple",
        "action_required": True,
        "eligibility": ["students", "developers"],
        "eligibility_rules": {
            "student_required": True,
            "allowed_regions": ["global"],
        },
        "benefits": ["award", "developer_recognition"],
        "deliverables": ["student verification", "Swift Playground app submission"],
        "application_open_at": "2026-01-10T00:00:00+08:00",
        "deadline_at": "2026-02-20T23:59:00+08:00",
        "deadline_timezone": "Asia/Shanghai",
        "action_url": "https://developer.apple.com/swift-student-challenge/apply/",
        "deadline_text": "Submit by February 20, 2026 at 11:59 PM China Standard Time.",
        "opportunity_score": 96,
    }
    body = chunk_text or (
        "Apple opens the Swift Student Challenge to eligible students worldwide. "
        "Applicants must provide student verification and submit a Swift Playground app. "
        "The official deadline is February 20, 2026 at 11:59 PM China Standard Time."
    )
    conn.execute(
        """
        INSERT OR IGNORE INTO sources
          (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
        VALUES ('src_apple_developer', 'Apple Developer', 'developer_events', 'web',
                'active', 1, NULL, 'source_coverage', '{}')
        """
    )
    raw_id = f"raw_{normalized_id}"
    conn.execute(
        """
        INSERT OR REPLACE INTO raw_events
          (id, source_id, url, title, fetched_at, provenance_json, raw_json)
        VALUES (?, 'src_apple_developer',
                'https://developer.apple.com/swift-student-challenge/', ?,
                '2026-01-01T00:00:00+00:00',
                '{"collector":"source_coverage","trust_tier":"official"}', '{}')
        """,
        (raw_id, title),
    )
    normalized = {
        "title": title,
        "summary": "Official student developer competition.",
        "section": "opportunity_watch",
        "source_type": "developer_events",
        "topic_ids": ["topic_developer_opportunities"],
        "opportunity": payload,
    }
    conn.execute(
        """
        INSERT OR REPLACE INTO normalized_events
          (id, raw_event_id, canonical_url, fingerprint, normalized_json)
        VALUES (?, ?, 'https://developer.apple.com/swift-student-challenge/', ?, ?)
        """,
        (normalized_id, raw_id, f"fp_{normalized_id}", json.dumps(normalized)),
    )
    document_id = f"doc_{normalized_id}"
    conn.execute(
        """
        INSERT OR REPLACE INTO source_documents
          (id, normalized_event_id, raw_event_id, source_url, title, source_type,
           privacy_scope, license_status, extraction_method, original_artifact_id,
           original_path, raw_json, created_at, updated_at)
        VALUES (?, ?, ?, 'https://developer.apple.com/swift-student-challenge/', ?,
                'developer_events', 'public', 'public_reference', 'test_fixture',
                NULL, NULL, '{}', '2026-01-01T00:00:00+00:00',
                '2026-01-01T00:00:00+00:00')
        """,
        (document_id, normalized_id, raw_id, title),
    )
    conn.execute(
        """
        INSERT OR REPLACE INTO document_chunks
          (id, document_id, chunk_index, block_ids_json, text, char_count,
           content_hash, raw_json, created_at)
        VALUES (?, ?, 0, '[]', ?, ?, ?, '{}', '2026-01-01T00:00:00+00:00')
        """,
        (
            f"chunk_{normalized_id}",
            document_id,
            body,
            len(body),
            f"hash_{abs(hash(body))}",
        ),
    )
    conn.commit()


def test_verified_event_creates_match_preparation_reminders_and_tracker(tmp_path: Path) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(conn)

        result = expand_opportunity_events(
            conn,
            run_id="run_opportunity_verified",
            artifact_dir=tmp_path / "artifacts",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=NOW,
        )

        event = conn.execute("SELECT * FROM opportunity_events").fetchone()
        match = conn.execute("SELECT * FROM opportunity_matches").fetchone()
        reminders = conn.execute(
            "SELECT reminder_kind, remind_at, status FROM opportunity_reminders ORDER BY remind_at"
        ).fetchall()
        steps = conn.execute(
            "SELECT phase, title, due_at, step_json FROM opportunity_preparation_steps ORDER BY sequence_no"
        ).fetchall()
        tracker = conn.execute("SELECT * FROM opportunity_trackers").fetchone()
        reminder_payload = json.loads(
            conn.execute("SELECT reminder_json FROM opportunity_reminders LIMIT 1").fetchone()[0]
        )

    assert result["status"] == "pass"
    assert result["event_count"] == 1
    assert result["verified_event_count"] == 1
    assert event["title"] == "Swift Student Challenge 2026"
    assert event["organizer"] == "Apple"
    assert event["lifecycle_status"] == "upcoming"
    assert event["verification_status"] == "verified"
    assert event["deadline_at"] == "2026-02-20T15:59:00+00:00"
    assert json.loads(event["evidence_ids_json"]) == ["chunk_norm_swift_challenge"]
    assert match["eligibility_status"] == "eligible"
    assert match["fit_score"] >= 0.75
    assert "student" in " ".join(json.loads(match["matched_reasons_json"])).lower()
    assert {row["reminder_kind"] for row in reminders} == {
        "deadline_30d",
        "deadline_14d",
        "deadline_7d",
        "deadline_3d",
        "deadline_1d",
    }
    assert all(row["status"] == "scheduled" for row in reminders)
    assert reminder_payload["delivery_targets"] == [
        "dashboard",
        "daily_flash",
        "studyos_draft",
        "external_calendar_candidate",
    ]
    assert reminder_payload["external_calendar_requires_approval"] is True
    assert len(steps) >= 6
    assert {row["phase"] for row in steps} >= {
        "eligibility",
        "registration",
        "build",
        "submission",
        "final_qa",
    }
    assert any(json.loads(row["step_json"])["origin"] == "source_required" for row in steps)
    assert tracker["status"] == "active"
    assert tracker["cadence_hours"] == 72
    assert tracker["next_check_at"] == "2026-01-04T00:00:00+00:00"
    assert (tmp_path / "artifacts" / "opportunity-events.json").exists()
    assert (tmp_path / "artifacts" / "opportunity-reminders.md").exists()


def test_ambiguous_deadline_queues_verification_without_false_reminder(tmp_path: Path) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    opportunity = {
        "is_opportunity": True,
        "action_type": "competition_or_challenge",
        "organizer": "Example Lab",
        "eligibility": ["students"],
        "deadline_text": "Applications close March 15, 2026.",
        "action_url": "https://example.test/challenge/apply",
    }
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(
            conn,
            normalized_id="norm_ambiguous_deadline",
            title="Example Lab Student Challenge",
            opportunity=opportunity,
            chunk_text="Applications close March 15, 2026. The page does not state a timezone.",
        )
        result = expand_opportunity_events(
            conn,
            run_id="run_opportunity_ambiguous",
            artifact_dir=tmp_path / "artifacts",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=NOW,
        )
        event = conn.execute("SELECT * FROM opportunity_events").fetchone()
        reminder_count = conn.execute("SELECT COUNT(*) FROM opportunity_reminders").fetchone()[0]
        task = conn.execute(
            "SELECT task_type, status, query, task_json FROM exploration_tasks"
        ).fetchone()

    assert result["verification_task_count"] == 1
    assert event["verification_status"] == "partial"
    assert event["lifecycle_status"] == "verifying"
    assert event["deadline_at"] is None
    assert reminder_count == 0
    assert task["task_type"] == "opportunity_verification"
    assert task["status"] == "queued"
    assert "deadline" in task["query"].lower()
    assert json.loads(task["task_json"])["generated_by"] == "opportunity_events.expand"


def test_due_only_scan_repairs_missing_verification_task_for_historical_event(
    tmp_path: Path,
) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(
            conn,
            normalized_id="norm_historical_partial",
            title="Historical Student Challenge",
            opportunity={
                "is_opportunity": True,
                "action_type": "competition_or_challenge",
                "event_type": "competition_or_challenge",
                "organizer": "Example Lab",
                "action_required": True,
                "eligibility": ["students"],
            },
            chunk_text=(
                "Example Lab announces a student challenge. The official application "
                "URL and deadline are not yet published."
            ),
        )
        first = expand_opportunity_events(
            conn,
            run_id="run_historical_seed",
            artifact_dir=tmp_path / "seed",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=NOW,
        )
        assert first["verification_task_count"] == 1
        conn.execute("DELETE FROM exploration_tasks WHERE task_type = 'opportunity_verification'")
        conn.commit()

        repaired = expand_opportunity_events(
            conn,
            run_id="run_historical_repair",
            artifact_dir=tmp_path / "repair",
            profile_path=profile_path,
            ai_mode="deterministic",
            due_only=True,
            now=NOW,
        )
        task = conn.execute(
            "SELECT status, task_json FROM exploration_tasks "
            "WHERE task_type = 'opportunity_verification'"
        ).fetchone()
        audit = audit_opportunity_events(
            conn,
            run_id="run_historical_repair",
            artifact_dir=tmp_path / "audit",
            now=NOW,
        )

    assert repaired["status"] == "no_candidates"
    assert repaired["verification_task_count"] == 1
    assert task is not None
    assert task["status"] == "queued"
    assert json.loads(task["task_json"])["opportunity_event_id"].startswith("opp_")
    assert audit["status"] == "pass"


def test_same_title_opportunities_keep_distinct_verification_task_bindings(
    tmp_path: Path,
) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        for suffix, organizer in (("official", "Example Lab"), ("program", "Example Foundation")):
            _seed_opportunity(
                conn,
                normalized_id=f"norm_shared_title_{suffix}",
                title="Shared Student Challenge",
                opportunity={
                    "is_opportunity": True,
                    "action_type": "competition_or_challenge",
                    "event_type": "competition_or_challenge",
                    "organizer": organizer,
                    "action_required": True,
                    "eligibility": ["students"],
                },
                chunk_text=(
                    f"{organizer} announces the Shared Student Challenge. "
                    "The official deadline and application URL are not yet published."
                ),
            )

        result = expand_opportunity_events(
            conn,
            run_id="run_same_title_opportunities",
            artifact_dir=tmp_path / "artifacts",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=NOW,
        )
        tasks = conn.execute(
            "SELECT query, task_json FROM exploration_tasks "
            "WHERE task_type = 'opportunity_verification' ORDER BY id"
        ).fetchall()
        audit = audit_opportunity_events(
            conn,
            run_id="run_same_title_opportunities_quality",
            artifact_dir=tmp_path / "quality",
            now=NOW,
        )

    event_ids = {
        json.loads(task["task_json"])["opportunity_event_id"] for task in tasks
    }
    assert result["event_count"] == 2
    assert len(tasks) == 2
    assert len(event_ids) == 2
    assert all("Shared Student Challenge" in task["query"] for task in tasks)
    assert audit["status"] == "pass"


def test_repeated_scan_is_idempotent_and_marks_source_change(tmp_path: Path) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(conn)
        first = expand_opportunity_events(
            conn,
            run_id="run_opportunity_first",
            artifact_dir=tmp_path / "first",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=NOW,
        )
        second = expand_opportunity_events(
            conn,
            run_id="run_opportunity_second",
            artifact_dir=tmp_path / "second",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=datetime(2026, 1, 2, tzinfo=UTC),
        )
        conn.execute(
            """
            UPDATE document_chunks
            SET text = text || ' The organizer added a required two-minute demo video.',
                content_hash = 'changed_hash'
            WHERE id = 'chunk_norm_swift_challenge'
            """
        )
        conn.commit()
        third = expand_opportunity_events(
            conn,
            run_id="run_opportunity_third",
            artifact_dir=tmp_path / "third",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=datetime(2026, 1, 3, tzinfo=UTC),
        )
        counts = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in (
                "opportunity_events",
                "opportunity_matches",
                "opportunity_trackers",
            )
        }
        tracker = conn.execute("SELECT change_state FROM opportunity_trackers").fetchone()

    assert first["created_event_count"] == 1
    assert second["created_event_count"] == 0
    assert second["changed_event_count"] == 0
    assert third["changed_event_count"] == 1
    assert counts == {
        "opportunity_events": 1,
        "opportunity_matches": 1,
        "opportunity_trackers": 1,
    }
    assert tracker["change_state"] == "changed"


def test_elapsed_reminder_becomes_due_and_survives_refresh(tmp_path: Path) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(conn)
        expand_opportunity_events(
            conn,
            run_id="run_reminder_initial",
            artifact_dir=tmp_path / "initial",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=NOW,
        )
        expand_opportunity_events(
            conn,
            run_id="run_reminder_due",
            artifact_dir=tmp_path / "due",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=datetime(2026, 1, 22, tzinfo=UTC),
        )
        states = {
            row["reminder_kind"]: row["status"]
            for row in conn.execute(
                "SELECT reminder_kind, status FROM opportunity_reminders"
            )
        }

    assert states["deadline_30d"] == "due"
    assert states["deadline_14d"] == "scheduled"
    assert len(states) == 5


def test_due_only_tracking_skips_until_next_check(tmp_path: Path) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(conn)
        expand_opportunity_events(
            conn,
            run_id="run_tracker_initial",
            artifact_dir=tmp_path / "initial",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=NOW,
        )
        skipped = expand_opportunity_events(
            conn,
            run_id="run_tracker_early",
            artifact_dir=tmp_path / "early",
            profile_path=profile_path,
            ai_mode="deterministic",
            due_only=True,
            now=datetime(2026, 1, 2, tzinfo=UTC),
        )
        before_due = conn.execute(
            "SELECT last_checked_at, next_check_at FROM opportunity_trackers"
        ).fetchone()
        refreshed = expand_opportunity_events(
            conn,
            run_id="run_tracker_due",
            artifact_dir=tmp_path / "due",
            profile_path=profile_path,
            ai_mode="deterministic",
            due_only=True,
            now=datetime(2026, 1, 4, tzinfo=UTC),
        )
        after_due = conn.execute(
            "SELECT last_checked_at, next_check_at FROM opportunity_trackers"
        ).fetchone()

    assert skipped["status"] == "no_candidates"
    assert skipped["event_count"] == 0
    assert before_due["last_checked_at"] == "2026-01-01T00:00:00+00:00"
    assert refreshed["event_count"] == 1
    assert after_due["last_checked_at"] == "2026-01-04T00:00:00+00:00"
    assert after_due["next_check_at"] == "2026-01-07T00:00:00+00:00"


def test_dynamic_extractor_can_split_one_entrance_into_multiple_events(tmp_path: Path) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(
            conn,
            normalized_id="norm_competition_index",
            title="Two current AI competitions",
            chunk_text=(
                "The official index lists a Vision Track due March 1, 2026 at 23:59 UTC "
                "and an Agents Track due March 8, 2026 at 23:59 UTC."
            ),
        )

        def fake_ai_executor(**kwargs: object) -> dict[str, object]:
            assert kwargs["agent_id"] == "opportunity_event_extractor_agent"
            assert kwargs["semantic_review"] is False
            assert kwargs["allow_dispatch"] is False
            return {
                "events": [
                    {
                        "title": "Vision Track",
                        "organizer": "Example Lab",
                        "event_type": "research_competition",
                        "official_url": "https://example.test/vision",
                        "action_url": "https://example.test/vision/apply",
                        "deadline_at": "2026-03-01T23:59:00+00:00",
                        "deadline_timezone": "UTC",
                        "eligibility_rules": {"student_required": False},
                        "benefits": ["prize"],
                        "deliverables": ["model predictions"],
                        "evidence_ids": ["chunk_norm_competition_index"],
                    },
                    {
                        "title": "Agents Track",
                        "organizer": "Example Lab",
                        "event_type": "research_competition",
                        "official_url": "https://example.test/agents",
                        "action_url": "https://example.test/agents/apply",
                        "deadline_at": "2026-03-08T23:59:00+00:00",
                        "deadline_timezone": "UTC",
                        "eligibility_rules": {"student_required": False},
                        "benefits": ["prize"],
                        "deliverables": ["agent trace"],
                        "evidence_ids": ["chunk_norm_competition_index"],
                    },
                ],
                "unresolved_fields": [],
            }

        result = expand_opportunity_events(
            conn,
            run_id="run_opportunity_split",
            artifact_dir=tmp_path / "artifacts",
            profile_path=profile_path,
            ai_mode="dynamic",
            ai_executor=fake_ai_executor,
            now=NOW,
        )
        titles = {
            row[0] for row in conn.execute("SELECT title FROM opportunity_events")
        }

    assert result["event_count"] == 2
    assert titles == {"Vision Track", "Agents Track"}


def test_dynamic_event_cannot_promote_unknown_evidence_ids(tmp_path: Path) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(conn)

        def fake_ai_executor(**kwargs: object) -> dict[str, object]:
            return {
                "events": [
                    {
                        "title": "Invented Priority Challenge",
                        "organizer": "Unknown Lab",
                        "deadline_at": "2026-02-20T23:59:00+08:00",
                        "deadline_timezone": "Asia/Shanghai",
                        "action_url": "https://example.test/invented",
                        "evidence_ids": ["chunk_that_does_not_exist"],
                    }
                ],
                "unresolved_fields": [],
            }

        result = expand_opportunity_events(
            conn,
            run_id="run_unknown_evidence",
            artifact_dir=tmp_path / "artifacts",
            profile_path=profile_path,
            ai_mode="dynamic",
            ai_executor=fake_ai_executor,
            now=NOW,
        )
        titles = [row[0] for row in conn.execute("SELECT title FROM opportunity_events")]

    assert result["event_count"] == 1
    assert titles == ["Swift Student Challenge 2026"]


def test_dynamic_expansion_skips_ai_for_obvious_non_opportunities(tmp_path: Path) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    calls: list[str] = []
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(conn)
        _seed_opportunity(
            conn,
            normalized_id="norm_course_page_preflight",
            title="Stanford CS 224N",
            opportunity={
                "is_opportunity": True,
                "event_type": "student_program",
                "action_type": "student_program",
                "action_required": False,
                "action_url": "https://web.stanford.edu/class/cs224n/",
                "eligibility": ["students"],
            },
            chunk_text="Course notes, lecture schedule, assignments, and archived class materials.",
        )
        _seed_opportunity(
            conn,
            normalized_id="norm_appointment_preflight",
            title="Tino Cuellar joins Anthropic as Chief Global Affairs Officer",
            opportunity={
                "is_opportunity": True,
                "event_type": "employment_opportunity",
                "action_type": "employment_opportunity",
                "action_required": True,
                "action_url": "https://www.anthropic.com/news/tino-cuellar",
            },
            chunk_text="Anthropic announced that Tino Cuellar joined the company in a policy role.",
        )

        def fake_ai_executor(**kwargs: object) -> dict[str, object]:
            evidence_pack = kwargs["evidence_pack"]
            assert isinstance(evidence_pack, dict)
            calls.append(str(evidence_pack["normalized_event_id"]))
            fallback = kwargs["fallback"]
            assert isinstance(fallback, dict)
            return fallback

        result = expand_opportunity_events(
            conn,
            run_id="run_pre_ai_opportunity_gate",
            artifact_dir=tmp_path / "artifacts",
            profile_path=profile_path,
            ai_mode="dynamic",
            ai_executor=fake_ai_executor,
            now=NOW,
        )
        rows = conn.execute(
            "SELECT title, lifecycle_status FROM opportunity_events ORDER BY title"
        ).fetchall()

    assert calls == ["norm_swift_challenge"]
    assert result["pre_ai_rejected_count"] == 2
    assert result["rejected_event_count"] == 2
    assert [row["title"] for row in rows] == [
        "Stanford CS 224N",
        "Swift Student Challenge 2026",
        "Tino Cuellar joins Anthropic as Chief Global Affairs Officer",
    ]
    assert [row["lifecycle_status"] for row in rows] == ["archived", "upcoming", "archived"]


def test_dynamic_extractor_explicit_empty_result_does_not_recreate_fallback_event(
    tmp_path: Path,
) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(
            conn,
            normalized_id="norm_empty_entrance",
            title="Generic opportunity entrance",
            opportunity={
                "is_opportunity": True,
                "event_type": "opportunity_index",
            },
            chunk_text="This page links to several programs but states no concrete open opportunity.",
        )

        def fake_ai_executor(**kwargs: object) -> dict[str, object]:
            return {"events": [], "unresolved_fields": []}

        result = expand_opportunity_events(
            conn,
            run_id="run_explicit_empty",
            artifact_dir=tmp_path / "artifacts",
            profile_path=profile_path,
            ai_mode="dynamic",
            ai_executor=fake_ai_executor,
            now=NOW,
        )
        event_count = conn.execute("SELECT COUNT(*) FROM opportunity_events").fetchone()[0]

    assert result["status"] == "no_candidates"
    assert result["event_count"] == 0
    assert event_count == 0


def test_closed_opportunity_stops_automatic_tracking(tmp_path: Path) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    opportunity = {
        "is_opportunity": True,
        "event_type": "student_competition",
        "organizer": "Example Lab",
        "eligibility": ["students"],
        "deadline_at": "2025-12-20T23:59:00+00:00",
        "deadline_timezone": "UTC",
        "action_url": "https://example.test/closed/apply",
    }
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(
            conn,
            normalized_id="norm_closed_opportunity",
            title="Closed Student Challenge",
            opportunity=opportunity,
            chunk_text="The official deadline was December 20, 2025 at 23:59 UTC.",
        )
        result = expand_opportunity_events(
            conn,
            run_id="run_closed_opportunity",
            artifact_dir=tmp_path / "artifacts",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=NOW,
        )
        event = conn.execute(
            "SELECT lifecycle_status FROM opportunity_events"
        ).fetchone()
        tracker = conn.execute(
            "SELECT status FROM opportunity_trackers"
        ).fetchone()
        reminder_count = conn.execute(
            "SELECT COUNT(*) FROM opportunity_reminders"
        ).fetchone()[0]

    assert result["event_count"] == 1
    assert event["lifecycle_status"] == "closed"
    assert tracker["status"] == "closed"
    assert reminder_count == 0


def test_deadline_must_be_supported_by_the_event_cited_chunk(tmp_path: Path) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(
            conn,
            normalized_id="norm_multi_chunk_index",
            title="AI Competition Index",
            chunk_text="The Vision Track deadline is March 1, 2026 at 23:59 UTC.",
        )
        conn.execute(
            """
            INSERT INTO document_chunks
              (id, document_id, chunk_index, block_ids_json, text, char_count,
               content_hash, raw_json, created_at)
            VALUES ('chunk_agents_track', 'doc_norm_multi_chunk_index', 1, '[]',
                    'The Agents Track deadline is March 8, 2026 at 23:59 UTC.',
                    61, 'hash_agents', '{}', '2026-01-01T00:00:00+00:00')
            """
        )
        conn.commit()

        def fake_ai_executor(**kwargs: object) -> dict[str, object]:
            return {
                "events": [
                    {
                        "title": "Agents Track",
                        "organizer": "Example Lab",
                        "deadline_at": "2026-03-08T23:59:00+00:00",
                        "deadline_timezone": "UTC",
                        "action_url": "https://example.test/agents/apply",
                        "evidence_ids": ["chunk_norm_multi_chunk_index"],
                    }
                ],
                "unresolved_fields": [],
            }

        result = expand_opportunity_events(
            conn,
            run_id="run_cited_chunk_scope",
            artifact_dir=tmp_path / "artifacts",
            profile_path=profile_path,
            ai_mode="dynamic",
            ai_executor=fake_ai_executor,
            now=NOW,
        )
        event = conn.execute(
            "SELECT verification_status, deadline_at FROM opportunity_events"
        ).fetchone()
        reminders = conn.execute(
            "SELECT COUNT(*) FROM opportunity_reminders"
        ).fetchone()[0]

    assert result["status"] == "partial"
    assert event["verification_status"] == "partial"
    assert event["deadline_at"] is None
    assert reminders == 0


def test_non_applicant_appointment_news_is_archived_without_action_derivatives(
    tmp_path: Path,
) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(
            conn,
            normalized_id="norm_appointment_news",
            title="Tino Cuellar joins Anthropic as Chief Global Affairs Officer",
            opportunity={
                "is_opportunity": True,
                "event_type": "employment_opportunity",
                "action_type": "employment_opportunity",
                "action_required": True,
                "action_url": "https://www.anthropic.com/news/tino-cuellar",
                "deadline_text": "Stanford Law School teaching career before serving in the judiciary",
                "organizer": "Anthropic",
            },
            chunk_text=(
                "Anthropic announced that Tino Cuellar joins the company as Chief "
                "Global Affairs Officer. This is an executive appointment announcement."
            ),
        )
        result = expand_opportunity_events(
            conn,
            run_id="run_appointment_news",
            artifact_dir=tmp_path / "artifacts",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=NOW,
        )
        event = conn.execute(
            "SELECT lifecycle_status, verification_status, event_json FROM opportunity_events"
        ).fetchone()
        derivative_counts = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in (
                "opportunity_matches",
                "opportunity_preparation_steps",
                "opportunity_reminders",
                "opportunity_trackers",
            )
        }

    gate = json.loads(event["event_json"])["quality_gate"]
    assert result["rejected_event_count"] == 1
    assert event["lifecycle_status"] == "archived"
    assert event["verification_status"] == "rejected"
    assert "non_applicant_actor" in gate["reason_codes"]
    assert derivative_counts == {
        "opportunity_matches": 0,
        "opportunity_preparation_steps": 0,
        "opportunity_reminders": 0,
        "opportunity_trackers": 0,
    }


def test_timeline_and_generic_careers_entrances_are_archived_with_specific_reasons(
    tmp_path: Path,
) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(
            conn,
            normalized_id="norm_gsoc_timeline",
            title="Google Summer of Code program timeline",
            opportunity={
                "is_opportunity": True,
                "event_type": "program_timeline",
                "organizer": "Google",
                "action_url": "https://developers.google.com/open-source/gsoc/timeline",
            },
            chunk_text=(
                "The program timeline lists contributor announcement, coding, and "
                "evaluation dates. This page is a schedule, not an application form."
            ),
        )
        _seed_opportunity(
            conn,
            normalized_id="norm_generic_careers",
            title="OpenAI Careers",
            opportunity={
                "is_opportunity": True,
                "event_type": "employment",
                "action_type": "careers_index",
                "organizer": "OpenAI",
                "action_url": "https://openai.com/careers/",
            },
            chunk_text="Explore careers at OpenAI and view all jobs across teams and locations.",
        )
        result = expand_opportunity_events(
            conn,
            run_id="run_non_concrete_entrances",
            artifact_dir=tmp_path / "artifacts",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=NOW,
        )
        rows = conn.execute(
            "SELECT title, lifecycle_status, event_json FROM opportunity_events ORDER BY title"
        ).fetchall()
        discovery_tasks = conn.execute(
            "SELECT query, task_json FROM exploration_tasks "
            "WHERE task_type = 'opportunity_entry_discovery' ORDER BY query"
        ).fetchall()
        quality = audit_opportunity_events(
            conn,
            run_id="run_non_concrete_entrances_quality",
            artifact_dir=tmp_path / "quality",
            now=NOW,
        )

    gates = {row["title"]: json.loads(row["event_json"])["quality_gate"] for row in rows}
    assert result["rejected_event_count"] == 2
    assert all(row["lifecycle_status"] == "archived" for row in rows)
    assert "timeline_without_action" in gates["Google Summer of Code program timeline"]["reason_codes"]
    assert "entrance_without_concrete_target" in gates["OpenAI Careers"]["reason_codes"]
    assert len(discovery_tasks) == 2
    assert all(
        json.loads(row["task_json"])["required_outputs"]
        for row in discovery_tasks
    )
    assert all(
        json.loads(row["task_json"])["output_routes"]
        == ["source_discovery", "opportunity_watch"]
        for row in discovery_tasks
    )
    assert quality["status"] == "pass"


def test_timeline_with_explicit_application_window_is_kept_for_event_materialization(
    tmp_path: Path,
) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(
            conn,
            normalized_id="norm_gsoc_action_timeline",
            title="Google Summer of Code Timeline | Google for Developers",
            opportunity={
                "is_opportunity": True,
                "event_type": "credits_or_benefit",
                "action_type": "credits_or_benefit",
                "action_required": True,
                "action_url": "https://developers.google.com/open-source/gsoc/timeline",
                "eligibility": ["developers"],
            },
            chunk_text=(
                "Mentoring organizations can apply to participate from January 22nd "
                "to February 6th. Contributors can submit applications from March "
                "18th to April 2nd."
            ),
        )
        result = expand_opportunity_events(
            conn,
            run_id="run_action_timeline",
            artifact_dir=tmp_path / "artifacts",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=NOW,
        )
        event = conn.execute(
            "SELECT lifecycle_status, verification_status, event_json FROM opportunity_events"
        ).fetchone()

    gate = json.loads(event["event_json"])["quality_gate"]
    assert result["rejected_event_count"] == 0
    assert event["lifecycle_status"] == "verifying"
    assert event["verification_status"] == "partial"
    assert gate["decision"] == "verifying"


def test_non_actionable_course_and_documentation_pages_are_archived(
    tmp_path: Path,
) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(
            conn,
            normalized_id="norm_course_page",
            title="Stanford CS 224N",
            opportunity={
                "is_opportunity": True,
                "event_type": "student_program",
                "action_type": "student_program",
                "action_required": False,
                "action_url": "https://web.stanford.edu/class/cs224n/",
                "eligibility": ["students"],
            },
            chunk_text="Course notes, lecture schedule, assignments, and archived class materials.",
        )
        _seed_opportunity(
            conn,
            normalized_id="norm_docs_page",
            title="Claude documentation",
            opportunity={
                "is_opportunity": True,
                "event_type": "platform_update",
                "action_type": "platform_update",
                "action_required": False,
                "action_url": "https://platform.claude.com/docs/en/home",
                "eligibility": ["developers"],
            },
            chunk_text="Documentation home for API concepts, SDKs, tools, and developer guides.",
        )
        _seed_opportunity(
            conn,
            normalized_id="norm_case_study_page",
            title="How a tax advisory firm builds AI capabilities",
            opportunity={
                "is_opportunity": True,
                "event_type": "competition_or_challenge",
                "action_type": "competition_or_challenge",
                "action_required": True,
                "action_url": "https://example.test/customer-story",
                "deadline_text": "Long before generative AI, the firm standardized its processes",
                "eligibility": ["researchers"],
            },
            chunk_text="Long before generative AI, the firm standardized its internal advisory processes.",
        )
        result = expand_opportunity_events(
            conn,
            run_id="run_non_actionable_pages",
            artifact_dir=tmp_path / "artifacts",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=NOW,
        )
        rows = conn.execute(
            "SELECT lifecycle_status, event_json FROM opportunity_events ORDER BY title"
        ).fetchall()
        derivative_count = sum(
            conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in (
                "opportunity_matches",
                "opportunity_preparation_steps",
                "opportunity_reminders",
                "opportunity_trackers",
            )
        )

    assert result["rejected_event_count"] == 3
    assert derivative_count == 0
    assert all(row["lifecycle_status"] == "archived" for row in rows)
    assert all(
        "non_actionable_source_record"
        in json.loads(row["event_json"])["quality_gate"]["reason_codes"]
        for row in rows
    )


def test_specific_call_without_direct_application_link_stays_in_verification_queue(
    tmp_path: Path,
) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(
            conn,
            normalized_id="norm_neurips_call",
            title="NeurIPS 2026 Call For Competitions",
            opportunity={
                "is_opportunity": True,
                "event_type": "competition_or_challenge",
                "action_type": "competition_or_challenge",
                "action_required": False,
                "action_url": "https://neurips.cc/Conferences/2026/CallForCompetitions",
                "eligibility": ["researchers"],
            },
            chunk_text=(
                "NeurIPS 2026 Call For Competitions invites proposals for new benchmark "
                "and community competition tracks. The exact submission deadline is not present here."
            ),
        )
        result = expand_opportunity_events(
            conn,
            run_id="run_specific_call",
            artifact_dir=tmp_path / "artifacts",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=NOW,
        )
        event = conn.execute(
            "SELECT lifecycle_status, verification_status, event_json FROM opportunity_events"
        ).fetchone()
        task_count = conn.execute(
            "SELECT COUNT(*) FROM exploration_tasks WHERE task_type = 'opportunity_verification'"
        ).fetchone()[0]

    gate = json.loads(event["event_json"])["quality_gate"]
    assert result["rejected_event_count"] == 0
    assert event["lifecycle_status"] == "verifying"
    assert event["verification_status"] == "partial"
    assert gate["decision"] == "verifying"
    assert task_count == 1


def test_specific_program_landings_stay_verifying_while_generic_database_is_archived(
    tmp_path: Path,
) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(
            conn,
            normalized_id="norm_aws_activate",
            title="AWS Activate Credits",
            opportunity={
                "is_opportunity": True,
                "event_type": "credits_or_benefit",
                "action_type": "credits_or_benefit",
                "action_required": True,
                "action_url": "https://aws.amazon.com/startups/credits/",
                "eligibility": ["startups"],
            },
            chunk_text=(
                "Eligible startups can apply for packages ranging from $1,000 to "
                "$200,000 in AWS Activate Credits."
            ),
        )
        _seed_opportunity(
            conn,
            normalized_id="norm_imagine_cup_landing",
            title="Imagine Cup - Student Developer Tools, Resources and Experiences",
            opportunity={
                "is_opportunity": True,
                "event_type": "student_program",
                "action_type": "student_program",
                "action_required": True,
                "action_url": "https://imaginecup.microsoft.com/en-us",
                "eligibility": ["students"],
            },
            chunk_text="Find out how student developers can join Microsoft Imagine Cup.",
        )
        _seed_opportunity(
            conn,
            normalized_id="norm_scholarship_database",
            title="Scholarship Database - DAAD",
            opportunity={
                "is_opportunity": True,
                "event_type": "grant_or_fellowship",
                "action_type": "grant_or_fellowship",
                "action_required": True,
                "action_url": (
                    "https://www2.daad.de/deutschland/stipendium/datenbank/"
                    "en/21148-scholarship-database/"
                ),
                "eligibility": ["students", "researchers"],
            },
            chunk_text=(
                "Welcome to our scholarship database. Find programmes from DAAD and "
                "other funding organisations."
            ),
        )
        result = expand_opportunity_events(
            conn,
            run_id="run_program_landings",
            artifact_dir=tmp_path / "artifacts",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=NOW,
        )
        rows = conn.execute(
            "SELECT title, lifecycle_status, verification_status, event_json "
            "FROM opportunity_events ORDER BY title"
        ).fetchall()

    by_title = {row["title"]: row for row in rows}
    assert result["rejected_event_count"] == 1
    for title in (
        "AWS Activate Credits",
        "Imagine Cup - Student Developer Tools, Resources and Experiences",
    ):
        assert by_title[title]["lifecycle_status"] == "verifying"
        assert by_title[title]["verification_status"] == "partial"
    database = by_title["Scholarship Database - DAAD"]
    assert database["lifecycle_status"] == "archived"
    assert database["verification_status"] == "rejected"
    assert "entrance_without_concrete_target" in json.loads(database["event_json"])[
        "quality_gate"
    ]["reason_codes"]


def test_entry_discovery_requeues_terminal_task_only_after_source_content_changes(
    tmp_path: Path,
) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(
            conn,
            normalized_id="norm_requeue_careers",
            title="OpenAI Careers",
            opportunity={
                "is_opportunity": True,
                "event_type": "employment",
                "action_type": "careers_index",
                "action_url": "https://openai.com/careers/",
            },
            chunk_text="Explore current teams and view all jobs.",
        )
        expand_opportunity_events(
            conn,
            run_id="run_requeue_seed",
            artifact_dir=tmp_path / "seed",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=NOW,
        )
        conn.execute(
            "UPDATE exploration_tasks SET status = 'completed' "
            "WHERE task_type = 'opportunity_entry_discovery'"
        )
        conn.commit()

        expand_opportunity_events(
            conn,
            run_id="run_requeue_unchanged",
            artifact_dir=tmp_path / "unchanged",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=NOW,
        )
        unchanged_status = conn.execute(
            "SELECT status FROM exploration_tasks "
            "WHERE task_type = 'opportunity_entry_discovery'"
        ).fetchone()[0]

        conn.execute(
            "UPDATE document_chunks SET text = ?, content_hash = ? "
            "WHERE document_id = 'doc_norm_requeue_careers'",
            (
                "Explore current teams and view all jobs. The listing changed today.",
                "hash_requeue_changed",
            ),
        )
        conn.commit()
        expand_opportunity_events(
            conn,
            run_id="run_requeue_changed",
            artifact_dir=tmp_path / "changed",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=NOW,
        )
        changed_status = conn.execute(
            "SELECT status FROM exploration_tasks "
            "WHERE task_type = 'opportunity_entry_discovery'"
        ).fetchone()[0]

    assert unchanged_status == "completed"
    assert changed_status == "queued"


def test_concrete_rolling_job_and_ongoing_credits_remain_actionable_without_deadlines(
    tmp_path: Path,
) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(
            conn,
            normalized_id="norm_rolling_job",
            title="Research Engineer, Agent Systems",
            opportunity={
                "is_opportunity": True,
                "event_type": "job_opening",
                "action_type": "apply",
                "action_required": True,
                "rolling": True,
                "organizer": "Example AI Lab",
                "action_url": "https://example.test/jobs/research-engineer-agent-systems/apply",
                "eligibility": ["developers"],
            },
            chunk_text=(
                "Apply for the Research Engineer, Agent Systems role. Applications "
                "are reviewed on a rolling basis while the position remains open."
            ),
        )
        _seed_opportunity(
            conn,
            normalized_id="norm_ongoing_credits",
            title="Student cloud research credits",
            opportunity={
                "is_opportunity": True,
                "event_type": "developer_credits",
                "action_type": "claim",
                "action_required": True,
                "ongoing": True,
                "organizer": "Example Cloud",
                "action_url": "https://example.test/students/credits/activate",
                "eligibility": ["students"],
                "benefits": ["cloud credits"],
            },
            chunk_text=(
                "Eligible students can claim cloud research credits now by activating "
                "the student offer on the official page. The offer is currently available."
            ),
        )
        result = expand_opportunity_events(
            conn,
            run_id="run_ongoing_actions",
            artifact_dir=tmp_path / "artifacts",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=NOW,
        )
        events = conn.execute(
            "SELECT title, lifecycle_status, verification_status FROM opportunity_events ORDER BY title"
        ).fetchall()
        tracker_count = conn.execute("SELECT COUNT(*) FROM opportunity_trackers").fetchone()[0]
        reminder_count = conn.execute("SELECT COUNT(*) FROM opportunity_reminders").fetchone()[0]
        quality = audit_opportunity_events(
            conn,
            run_id="run_ongoing_actions_quality",
            artifact_dir=tmp_path / "quality",
            now=NOW,
        )

    by_title = {row["title"]: row for row in events}
    assert result["rejected_event_count"] == 0
    assert result["verified_event_count"] == 2
    assert by_title["Research Engineer, Agent Systems"]["lifecycle_status"] == "rolling"
    assert by_title["Research Engineer, Agent Systems"]["verification_status"] == "verified_rolling"
    assert by_title["Student cloud research credits"]["lifecycle_status"] == "open"
    assert by_title["Student cloud research credits"]["verification_status"] == "verified_ongoing"
    assert tracker_count == 2
    assert reminder_count == 0
    assert quality["status"] == "pass"


def test_title_matched_get_now_cta_promotes_official_page_as_ongoing_action(
    tmp_path: Path,
) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(
            conn,
            normalized_id="norm_student_pack_get_now",
            title="GitHub Student Developer Pack",
            opportunity={
                "is_opportunity": True,
                "event_type": "credits_or_benefit",
                "action_type": "credits_or_benefit",
                "action_required": False,
                "ongoing": False,
                "organizer": "GitHub",
                "eligibility": ["students", "developers"],
                "benefits": ["free developer tools"],
            },
            chunk_text=(
                "The best developer tools, free for students. "
                "Get your GitHub Student Developer Pack now."
            ),
        )
        result = expand_opportunity_events(
            conn,
            run_id="run_student_pack_get_now",
            artifact_dir=tmp_path / "artifacts",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=NOW,
        )
        event = conn.execute(
            "SELECT verification_status, lifecycle_status, event_json "
            "FROM opportunity_events"
        ).fetchone()
        quality = audit_opportunity_events(
            conn,
            run_id="run_student_pack_get_now_quality",
            artifact_dir=tmp_path / "quality",
            now=NOW,
            min_verified_events=1,
        )

    event_payload = json.loads(event["event_json"])
    assert result["verified_event_count"] == 1
    assert event["verification_status"] == "verified_ongoing"
    assert event["lifecycle_status"] == "open"
    assert event_payload["action_url"] == event_payload["canonical_url"]
    assert event_payload["quality_gate"]["decision"] == "accepted"
    assert quality["status"] == "pass"


def test_unrelated_get_now_cta_does_not_promote_an_opportunity(tmp_path: Path) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(
            conn,
            normalized_id="norm_unrelated_get_now",
            title="Student research credits",
            opportunity={
                "is_opportunity": True,
                "event_type": "credits_or_benefit",
                "action_type": "credits_or_benefit",
                "organizer": "Example Lab",
                "eligibility": ["students"],
            },
            chunk_text=(
                "Student research credits are described on this page. "
                "Get your GitHub Student Developer Pack now."
            ),
        )
        result = expand_opportunity_events(
            conn,
            run_id="run_unrelated_get_now",
            artifact_dir=tmp_path / "artifacts",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=NOW,
        )
        event = conn.execute(
            "SELECT verification_status, event_json FROM opportunity_events"
        ).fetchone()

    event_payload = json.loads(event["event_json"])
    assert result["verified_event_count"] == 0
    assert event["verification_status"] == "partial"
    assert event_payload["action_url"] == ""
    assert event_payload["quality_gate"]["decision"] == "verifying"


def test_quality_gate_rejects_broken_preparation_route(tmp_path: Path) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(conn)
        expand_opportunity_events(
            conn,
            run_id="run_quality_seed",
            artifact_dir=tmp_path / "seed",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=NOW,
        )
        healthy = audit_opportunity_events(
            conn,
            run_id="run_quality_healthy",
            artifact_dir=tmp_path / "healthy",
            now=NOW,
        )
        conn.execute("DELETE FROM opportunity_preparation_steps")
        conn.commit()
        broken = audit_opportunity_events(
            conn,
            run_id="run_quality_broken",
            artifact_dir=tmp_path / "broken",
            now=NOW,
        )

    assert healthy["status"] == "pass"
    assert healthy["diagnostics"] == []
    assert broken["status"] == "partial_quality_failure"
    assert broken["diagnostics"][0]["code"] == "missing_preparation_route"
    assert (tmp_path / "broken" / "opportunity-quality.json").exists()


def test_quality_gate_can_require_at_least_one_verified_event(tmp_path: Path) -> None:
    db = tmp_path / "runtime.sqlite"
    init_sqlite(db)
    profile_path = _profile(tmp_path / "personal-opportunity-profile.yaml")
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        _seed_opportunity(
            conn,
            normalized_id="norm_unverified_call",
            title="Example AI Challenge 2026",
            opportunity={
                "is_opportunity": True,
                "event_type": "competition_or_challenge",
                "action_type": "competition_or_challenge",
                "action_required": True,
                "organizer": "Example Lab",
                "action_url": "https://example.test/challenges/example-ai-2026",
                "eligibility": ["students"],
            },
            chunk_text=(
                "Example Lab announces the Example AI Challenge 2026 for students. "
                "Application dates and the final submission deadline will be published later."
            ),
        )
        expanded = expand_opportunity_events(
            conn,
            run_id="run_unverified_opportunity",
            artifact_dir=tmp_path / "expanded",
            profile_path=profile_path,
            ai_mode="deterministic",
            now=NOW,
        )
        quality = audit_opportunity_events(
            conn,
            run_id="run_unverified_opportunity_quality",
            artifact_dir=tmp_path / "quality",
            now=NOW,
            min_verified_events=1,
        )

    assert expanded["verified_event_count"] == 0
    assert quality["status"] == "partial_quality_failure"
    assert quality["verified_event_count"] == 0
    assert quality["required_verified_event_count"] == 1
    assert any(
        diagnostic["code"] == "insufficient_verified_events"
        for diagnostic in quality["diagnostics"]
    )
