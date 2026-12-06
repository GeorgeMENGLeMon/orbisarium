from datetime import UTC, datetime, timedelta

from scripts.simulate_collector_recovery import catch_up_plan, simulate, transition


NOW = datetime(2026, 10, 13, 8, tzinfo=UTC)
BEFORE = "2026-10-12T20:00:00+00:00"


def state():
    return {
        "source_id": "synthetic_official_feed",
        "last_success_at": BEFORE,
        "last_success_content_sha256": "old-content",
        "last_attempt_at": BEFORE,
        "etag": '"old"',
        "last_modified": None,
        "consecutive_failures": 0,
        "unchanged_streak": 0,
        "next_due_at": "2026-10-12T21:00:00+00:00",
        "circuit_state": "closed",
        "cooldown_until": None,
        "raw_json": {"seen_versions": ["old-content"], "cursor": "cursor-old"},
    }


def test_valid_update_is_only_a_candidate_not_canonical_write():
    original = state()
    result = transition(original, {"status": 200, "quality_ok": True, "content_hash": "new", "etag": '"new"'}, now=NOW)
    assert result["state"]["last_success_at"] == NOW.isoformat()
    assert result["state"]["etag"] == '"new"'
    assert result["candidate_signal"] is True
    assert result["canonical_writes"] == 0
    assert original == state()


def test_duplicate_content_does_not_create_another_signal():
    result = transition(state(), {"status": 200, "quality_ok": True, "content_hash": "old-content"}, now=NOW)
    assert result["outcome"] == "duplicate"
    assert result["candidate_signal"] is False


def test_304_is_a_successful_check_not_a_fresh_capture():
    result = transition(state(), {"status": 304}, now=NOW)
    assert result["outcome"] == "unchanged"
    assert result["state"]["last_success_at"] == BEFORE
    assert result["state"]["raw_json"]["last_checked_at"] == NOW.isoformat()
    assert result["candidate_signal"] is False


def test_403_preserves_capture_and_blocks_automatic_retries():
    result = transition(state(), {"status": 403}, now=NOW)
    assert result["state"]["last_success_at"] == BEFORE
    assert result["state"]["etag"] == '"old"'
    assert result["state"]["circuit_state"] == "open"
    assert result["manual_review_required"] is True
    assert catch_up_plan(result["state"], now=NOW + timedelta(days=20))["max_requests"] == 0


def test_429_respects_retry_after_beyond_local_backoff_cap():
    result = transition(state(), {"status": 429, "retry_after": "43200"}, now=NOW)
    assert result["state"]["last_success_at"] == BEFORE
    assert datetime.fromisoformat(result["state"]["next_due_at"]) == NOW + timedelta(hours=12)
    assert catch_up_plan(result["state"], now=NOW + timedelta(hours=1))["max_requests"] == 0


def test_retry_after_http_date_is_supported():
    result = transition(state(), {"status": 429, "retry_after": "Tue, 13 Oct 2026 10:00:00 GMT"}, now=NOW)
    assert result["state"]["next_due_at"] == (NOW + timedelta(hours=2)).isoformat()


def test_offline_catch_up_is_bounded_and_preserves_cursor():
    failed = transition(state(), {"status": "offline"}, now=NOW)
    assert failed["state"]["last_success_at"] == BEFORE
    plan = catch_up_plan(failed["state"], now=NOW + timedelta(days=5))
    assert plan["max_requests"] == 3
    assert plan["lookback_start"] == (NOW + timedelta(days=2)).isoformat()
    assert plan["coverage_gap"] is True
    assert plan["cursor"] == "cursor-old"


def test_failed_quality_never_replaces_validators_or_success():
    result = transition(state(), {"status": 200, "quality_ok": False, "etag": '"login-wall"'}, now=NOW)
    assert result["outcome"] == "quality_rejected"
    assert result["state"]["etag"] == '"old"'
    assert result["state"]["last_success_at"] == BEFORE


def test_storage_pressure_does_not_claim_a_network_attempt_or_delete():
    result = transition(state(), {"status": "storage_pressure"}, now=NOW)
    assert result["outcome"] == "paused_storage"
    assert result["state"]["last_attempt_at"] == BEFORE
    assert result["deletions"] == 0


def test_discovered_sources_remain_inactive_candidates():
    result = transition(state(), {"status": 200, "quality_ok": True, "content_hash": "new", "discovered_urls": ["https://example.org/research.xml"]}, now=NOW)
    assert result["discoveries"] == [{"url": "https://example.org/research.xml", "active": False, "requires_access_and_identity_review": True}]


def test_backoff_and_retry_attempts_are_bounded():
    s = state()
    for i in range(6):
        result = transition(s, {"status": 503}, now=NOW + timedelta(days=i))
        s = result["state"]
    assert result["manual_review_required"] is True
    assert catch_up_plan(s, now=NOW + timedelta(days=20))["max_requests"] == 0


def test_simulation_is_deterministic_and_never_runs_network():
    first = simulate()
    assert first == simulate()
    assert first["network_requests"] == first["canonical_writes"] == first["deletions"] == 0
    assert len(first["cases"]) == 7


def test_offline_cannot_shorten_a_server_retry_after():
    limited = transition(state(), {"status": 429, "retry_after": "43200"}, now=NOW)
    offline = transition(limited["state"], {"status": "offline"}, now=NOW + timedelta(minutes=1))
    assert offline["state"]["next_due_at"] >= limited["state"]["next_due_at"]
    assert catch_up_plan(offline["state"], now=NOW + timedelta(hours=1))["max_requests"] == 0


def test_offline_alone_does_not_mark_a_source_as_repeatedly_failing():
    s = state()
    for i in range(10):
        result = transition(s, {"status": "offline"}, now=NOW + timedelta(days=i))
        s = result["state"]
    assert s["consecutive_failures"] == 0
    assert result["manual_review_required"] is False
    assert catch_up_plan(s, now=NOW + timedelta(days=20))["max_requests"] == 3


def test_changed_content_without_validators_clears_old_validators():
    s = state()
    s["last_modified"] = "Mon, 12 Oct 2026 20:00:00 GMT"
    result = transition(s, {"status": 200, "quality_ok": True, "content_hash": "changed"}, now=NOW)
    assert result["state"]["etag"] is None
    assert result["state"]["last_modified"] is None


def test_304_can_refresh_validators_but_not_capture_time():
    result = transition(state(), {"status": 304, "etag": '"validated"'}, now=NOW)
    assert result["state"]["etag"] == '"validated"'
    assert result["state"]["last_success_at"] == BEFORE


def test_unrepresentable_retry_after_holds_for_manual_review():
    result = transition(state(), {"status": 429, "retry_after": "9" * 100}, now=NOW)
    assert result["manual_review_required"] is True
    assert result["outcome"] == "rate_limited"
    assert result["state"]["raw_json"]["unrepresentable_retry_after"] is True
    assert catch_up_plan(result["state"], now=NOW + timedelta(days=100))["max_requests"] == 0


def test_http_date_retry_after_does_not_round_down():
    now = NOW.replace(microsecond=900000)
    result = transition(state(), {"status": 429, "retry_after": "Tue, 13 Oct 2026 10:00:00 GMT"}, now=now)
    assert datetime.fromisoformat(result["state"]["next_due_at"]) >= NOW + timedelta(hours=2)
