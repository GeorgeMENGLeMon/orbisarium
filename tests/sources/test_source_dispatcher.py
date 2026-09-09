from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from getinfo.sources.dispatcher import (
    AdaptiveSourceDispatcher,
    DispatchBudget,
    SourceAttemptOutcome,
)
from getinfo.storage.sqlite_capsule import init_sqlite


NOW = datetime(2026, 8, 9, 12, 0, tzinfo=UTC)


def _source(
    connection: sqlite3.Connection,
    source_id: str,
    *,
    url: str,
    interval_minutes: int = 60,
    governed: bool = True,
) -> None:
    connection.execute(
        """
        INSERT INTO sources
          (id, name, type, platform, status, tier, collector, raw_json)
        VALUES (?, ?, 'official_blog', 'web', 'active', 1, 'source_coverage', ?)
        """,
        (
            source_id,
            source_id,
            json.dumps(
                {
                    "url": url,
                    "refresh_policy": {"interval_minutes": interval_minutes},
                }
            ),
        ),
    )
    if governed:
        connection.execute(
            """
            INSERT INTO source_universe_sources
              (id, identity_key, display_name, source_type, canonical_url,
               lifecycle_status, trust_ceiling, parent_entity_id, privacy_scope,
               quality_json, admission_json, refresh_policy_json, created_at,
               updated_at, raw_json)
            VALUES (?, ?, ?, 'official_blog', ?, 'canonical_verified', 'public_fact',
                    NULL, 'public', '{}', '{}', ?, ?, ?, '{}')
            """,
            (
                source_id,
                f"url:{url}",
                source_id,
                url,
                json.dumps({"interval_minutes": interval_minutes}),
                NOW.isoformat(),
                NOW.isoformat(),
            ),
        )


def _force_due(connection: sqlite3.Connection, *source_ids: str) -> None:
    for source_id in source_ids:
        connection.execute(
            "UPDATE source_dispatch_state SET next_due_at=? WHERE source_id=?",
            ((NOW - timedelta(minutes=1)).isoformat(), source_id),
        )
    connection.commit()


def test_claim_due_enforces_source_request_and_host_budgets(tmp_path: Path) -> None:
    database = init_sqlite(tmp_path / "runtime.sqlite")
    with sqlite3.connect(database) as connection:
        _source(connection, "src_a", url="https://one.example/a")
        _source(connection, "src_b", url="https://one.example/b")
        _source(connection, "src_c", url="https://two.example/c")
        _source(connection, "src_d", url="https://three.example/d")
        connection.commit()
        dispatcher = AdaptiveSourceDispatcher(connection)
        dispatcher.ensure_states(now=NOW)
        _force_due(connection, "src_a", "src_b", "src_c", "src_d")

        batch = dispatcher.claim_due(
            run_id="dispatch_run",
            step_id="claim_public",
            now=NOW,
            source_types=("official_blog",),
            budget=DispatchBudget(
                max_sources=3,
                max_requests=3,
                max_wall_seconds=300,
                max_per_host=1,
                lease_seconds=600,
            ),
        )

        assert batch.status == "pass"
        assert len(batch.items) == 3
        assert len({item.host for item in batch.items}) == 3
        assert sum(item.expected_requests for item in batch.items) <= 3
        assert {item.source_id for item in batch.items}.issubset(
            {"src_a", "src_b", "src_c", "src_d"}
        )

        second = dispatcher.claim_due(
            run_id="dispatch_run_2",
            step_id="claim_public",
            now=NOW,
            source_types=("official_blog",),
            budget=DispatchBudget(max_sources=8, max_requests=8, max_per_host=8),
        )
        assert not ({item.source_id for item in batch.items} & {item.source_id for item in second.items})


def test_no_due_sources_never_falls_back_to_a_broad_scan(tmp_path: Path) -> None:
    database = init_sqlite(tmp_path / "runtime.sqlite")
    with sqlite3.connect(database) as connection:
        _source(connection, "src_future", url="https://future.example/news")
        connection.commit()
        dispatcher = AdaptiveSourceDispatcher(connection)
        dispatcher.ensure_states(now=NOW)
        connection.execute(
            "UPDATE source_dispatch_state SET next_due_at=? WHERE source_id='src_future'",
            ((NOW + timedelta(hours=1)).isoformat(),),
        )
        connection.commit()

        batch = dispatcher.claim_due(
            run_id="dispatch_none",
            step_id="claim_public",
            now=NOW,
            source_types=("official_blog",),
            budget=DispatchBudget(max_sources=8, max_requests=8),
        )

        assert batch.status == "no_due_sources"
        assert batch.items == ()


def test_dispatcher_never_claims_ungoverned_discovery_candidates(tmp_path: Path) -> None:
    database = init_sqlite(tmp_path / "runtime.sqlite")
    with sqlite3.connect(database) as connection:
        _source(
            connection,
            "src_governed",
            url="https://example.org/governed",
            governed=True,
        )
        _source(
            connection,
            "src_unreviewed_discovery",
            url="https://example.org/unreviewed",
            governed=False,
        )
        connection.commit()
        dispatcher = AdaptiveSourceDispatcher(connection)

        inserted = dispatcher.ensure_states(now=NOW)
        batch = dispatcher.claim_due(
            run_id="dispatch_governed_only",
            step_id="claim_public",
            now=NOW,
            budget=DispatchBudget(max_sources=8, max_requests=8, max_per_host=8),
        )

        assert inserted == 1
        assert batch.source_ids == ("src_governed",)
        assert connection.execute(
            "SELECT 1 FROM source_dispatch_state WHERE source_id='src_unreviewed_discovery'"
        ).fetchone() is None


def test_never_captured_source_is_due_immediately_but_still_budget_limited(
    tmp_path: Path,
) -> None:
    database = init_sqlite(tmp_path / "runtime.sqlite")
    with sqlite3.connect(database) as connection:
        _source(connection, "src_new_a", url="https://one.example/a")
        _source(connection, "src_new_b", url="https://two.example/b")
        connection.execute(
            """
            INSERT INTO source_health (
              source_id, success_count, failure_count, last_status, updated_at
            ) VALUES ('src_new_a', 0, 0, NULL, ?)
            """,
            (NOW.isoformat(),),
        )
        connection.commit()
        dispatcher = AdaptiveSourceDispatcher(connection)

        inserted = dispatcher.ensure_states(now=NOW)
        initialized_health_due = datetime.fromisoformat(
            connection.execute(
                "SELECT next_due_at FROM source_dispatch_state WHERE source_id='src_new_a'"
            ).fetchone()[0]
        )
        batch = dispatcher.claim_due(
            run_id="dispatch_new",
            step_id="claim_public",
            now=NOW,
            source_types=("official_blog",),
            budget=DispatchBudget(max_sources=1, max_requests=1),
        )

        assert inserted == 2
        assert initialized_health_due <= NOW
        assert batch.status == "pass"
        assert len(batch.items) == 1


def test_completion_adapts_cadence_and_opens_a_failure_circuit(tmp_path: Path) -> None:
    database = init_sqlite(tmp_path / "runtime.sqlite")
    with sqlite3.connect(database) as connection:
        _source(connection, "src_changed", url="https://changed.example/news")
        _source(connection, "src_unchanged", url="https://unchanged.example/news")
        _source(connection, "src_failed", url="https://failed.example/news")
        connection.commit()
        dispatcher = AdaptiveSourceDispatcher(connection)
        dispatcher.ensure_states(now=NOW)

        _force_due(connection, "src_changed", "src_unchanged", "src_failed")
        batch = dispatcher.claim_due(
            run_id="dispatch_complete",
            step_id="claim_public",
            now=NOW,
            budget=DispatchBudget(max_sources=3, max_requests=3, max_per_host=3),
        )
        dispatcher.complete(
            batch_id=batch.id,
            outcomes=(
                SourceAttemptOutcome(
                    source_id="src_changed",
                    status="healthy_updated",
                    request_count=1,
                    updated_document_count=1,
                ),
                SourceAttemptOutcome(
                    source_id="src_unchanged",
                    status="healthy_unchanged",
                    request_count=1,
                    unchanged_document_count=1,
                ),
                SourceAttemptOutcome(
                    source_id="src_failed",
                    status="failed_transport_or_capture",
                    request_count=1,
                    error_type="TimeoutError",
                ),
            ),
            now=NOW + timedelta(minutes=1),
        )

        changed_due = datetime.fromisoformat(
            connection.execute(
                "SELECT next_due_at FROM source_dispatch_state WHERE source_id='src_changed'"
            ).fetchone()[0]
        )
        unchanged_due = datetime.fromisoformat(
            connection.execute(
                "SELECT next_due_at FROM source_dispatch_state WHERE source_id='src_unchanged'"
            ).fetchone()[0]
        )
        failed_state = connection.execute(
            """
            SELECT consecutive_failures, circuit_state, next_due_at
            FROM source_dispatch_state WHERE source_id='src_failed'
            """
        ).fetchone()
        assert changed_due < unchanged_due
        assert failed_state[0] == 1
        assert failed_state[1] == "closed"

        for attempt in range(2, 4):
            attempt_now = NOW + timedelta(hours=attempt)
            _force_due(connection, "src_failed")
            retry_batch = dispatcher.claim_due(
                run_id=f"dispatch_fail_{attempt}",
                step_id="claim_public",
                now=attempt_now,
                source_ids=("src_failed",),
                budget=DispatchBudget(max_sources=1, max_requests=1),
            )
            dispatcher.complete(
                batch_id=retry_batch.id,
                outcomes=(
                    SourceAttemptOutcome(
                        source_id="src_failed",
                        status="failed_transport_or_capture",
                        request_count=1,
                        error_type="TimeoutError",
                    ),
                ),
                now=attempt_now + timedelta(minutes=1),
            )

        final_state = connection.execute(
            """
            SELECT consecutive_failures, circuit_state, cooldown_until, lease_batch_id
            FROM source_dispatch_state WHERE source_id='src_failed'
            """
        ).fetchone()
        assert final_state[0] == 3
        assert final_state[1] == "open"
        assert final_state[2]
        assert final_state[3] is None


def test_expired_lease_can_be_reclaimed(tmp_path: Path) -> None:
    database = init_sqlite(tmp_path / "runtime.sqlite")
    with sqlite3.connect(database) as connection:
        _source(connection, "src_lease", url="https://lease.example/news")
        connection.commit()
        dispatcher = AdaptiveSourceDispatcher(connection)
        dispatcher.ensure_states(now=NOW)
        _force_due(connection, "src_lease")

        first = dispatcher.claim_due(
            run_id="lease_one",
            step_id="claim_public",
            now=NOW,
            source_ids=("src_lease",),
            budget=DispatchBudget(max_sources=1, max_requests=1, lease_seconds=30),
        )
        assert first.source_ids == ("src_lease",)

        released = dispatcher.release_expired_leases(now=NOW + timedelta(seconds=31))
        second = dispatcher.claim_due(
            run_id="lease_two",
            step_id="claim_public",
            now=NOW + timedelta(seconds=31),
            source_ids=("src_lease",),
            budget=DispatchBudget(max_sources=1, max_requests=1),
        )

        assert released == 1
        assert second.source_ids == ("src_lease",)
