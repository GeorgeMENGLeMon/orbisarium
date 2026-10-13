#!/usr/bin/env python3
"""Offline policy probe using source_dispatch_state field names, never a scheduler."""

from __future__ import annotations

import argparse
import json
import math
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any


def _time(value: str) -> datetime:
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("timestamps require a timezone")
    return result


def _retry_seconds(value: Any, now: datetime) -> int:
    if value is None:
        return 0
    text = str(value).strip()
    if text.isdecimal() and len(text) > 12:
        raise OverflowError("Retry-After deadline is not representable")
    try:
        return max(0, int(text))
    except ValueError:
        try:
            date = parsedate_to_datetime(str(value))
            if date.tzinfo is None:
                return 0
            return max(0, math.ceil((date - now).total_seconds()))
        except (ValueError, TypeError, OverflowError):
            return 0


def transition(
    state: dict[str, Any],
    attempt: dict[str, Any],
    *,
    now: datetime,
    interval_seconds: int = 3600,
    max_backoff_seconds: int = 21600,
) -> dict[str, Any]:
    """Return a policy proposal, without network, database or canonical writes."""
    if now.tzinfo is None or interval_seconds <= 0 or max_backoff_seconds <= 0:
        raise ValueError("positive intervals and timezone-aware time required")
    s = deepcopy(state)
    raw = s.setdefault("raw_json", {})
    result = {
        "state": s,
        "candidate_signal": False,
        "canonical_writes": 0,
        "deletions": 0,
        "manual_review_required": False,
        "discoveries": [],
    }
    status = attempt.get("status")
    if status == "storage_pressure":
        result["outcome"] = "paused_storage"
        return result
    s["last_attempt_at"] = now.isoformat()
    if status == "offline":
        raw["offline_attempts"] = raw.get("offline_attempts", 0) + 1
        seconds = min(max_backoff_seconds, 300 * (2 ** min(raw["offline_attempts"] - 1, 10)))
        deadline = now + timedelta(seconds=seconds)
        if s.get("cooldown_until"):
            deadline = max(deadline, _time(s["cooldown_until"]))
        s["next_due_at"] = s["cooldown_until"] = deadline.isoformat()
        result["manual_review_required"] = raw.get("manual_review_required") is True
        result["outcome"] = "offline"
        return result
    success = status == 200 and attempt.get("quality_ok") is True and bool(attempt.get("content_hash"))
    unchanged = status == 304 and bool(s.get("last_success_content_sha256"))
    if success or unchanged:
        s.update(consecutive_failures=0, circuit_state="closed", cooldown_until=None)
        raw["manual_review_required"] = False
        raw["offline_attempts"] = 0
        raw.pop("unrepresentable_retry_after", None)
        raw["last_checked_at"] = now.isoformat()
        s["next_due_at"] = (now + timedelta(seconds=interval_seconds)).isoformat()
        if unchanged:
            for field in ("etag", "last_modified"):
                if field in attempt:
                    s[field] = attempt[field]
            s["unchanged_streak"] = s.get("unchanged_streak", 0) + 1
            result["outcome"] = "unchanged"
            return result
        digest = attempt["content_hash"]
        changed_representation = digest != s.get("last_success_content_sha256")
        seen = raw.setdefault("seen_versions", [])
        duplicate = digest == s.get("last_success_content_sha256") or digest in seen
        result["outcome"] = "duplicate" if duplicate else "updated"
        result["candidate_signal"] = not duplicate
        s["last_success_at"] = now.isoformat()
        s["last_success_content_sha256"] = digest
        s["unchanged_streak"] = s.get("unchanged_streak", 0) + 1 if duplicate else 0
        if digest not in seen:
            seen.append(digest)
        raw["seen_versions"] = seen[-128:]
        for field in ("etag", "last_modified"):
            if changed_representation or field in attempt:
                s[field] = attempt.get(field)
        if "cursor" in attempt:
            raw["cursor"] = attempt["cursor"]
        result["discoveries"] = [
            {"url": url, "active": False, "requires_access_and_identity_review": True}
            for url in sorted(set(attempt.get("discovered_urls", [])))[:5]
        ]
        return result

    failures = s.get("consecutive_failures", 0) + 1
    s["consecutive_failures"] = failures
    local_backoff = min(max_backoff_seconds, 300 * (2 ** min(failures - 1, 10)))
    try:
        retry_after = _retry_seconds(attempt.get("retry_after"), now)
        s["next_due_at"] = (now + timedelta(seconds=max(local_backoff, retry_after))).isoformat()
    except OverflowError:
        raw["unrepresentable_retry_after"] = True
    s["cooldown_until"] = s["next_due_at"]
    blocked = status in (401, 403, "robots_denied", "login_wall", "challenge")
    manual = blocked or failures >= 6 or raw.get("unrepresentable_retry_after") is True
    s["circuit_state"] = "open" if manual else "half_open"
    raw["manual_review_required"] = manual
    result["manual_review_required"] = manual
    result["outcome"] = (
        "blocked" if blocked else "rate_limited" if status == 429 else
        "offline" if status == "offline" else "quality_rejected" if status in (200, 304) else "failed"
    )
    return result


def catch_up_plan(state: dict[str, Any], *, now: datetime) -> dict[str, Any]:
    """Bound one resume to three requests and 72 hours; missed history stays visible."""
    if now.tzinfo is None:
        raise ValueError("timestamps require a timezone")
    raw = state.get("raw_json", {})
    floor = now - timedelta(hours=72)
    success = _time(state["last_success_at"]) if state.get("last_success_at") else None
    waiting = bool(state.get("next_due_at") and _time(state["next_due_at"]) > now)
    disabled = raw.get("manual_review_required") is True or waiting
    return {
        "max_requests": 0 if disabled else 1 if state.get("circuit_state") == "half_open" else 3,
        "lookback_start": max(floor, success).isoformat() if success else floor.isoformat(),
        "coverage_gap": success is None or success < floor,
        "cursor": raw.get("cursor"),
        "etag": state.get("etag"),
        "last_modified": state.get("last_modified"),
        "automatic_execution": False,
    }


def simulate() -> dict[str, Any]:
    now = datetime(2026, 10, 13, 8, tzinfo=UTC)
    seed = {
        "source_id": "synthetic_official_feed",
        "last_attempt_at": "2026-10-12T20:00:00+00:00",
        "last_success_at": "2026-10-12T20:00:00+00:00",
        "last_success_content_sha256": "old-content",
        "etag": '"old"', "last_modified": None,
        "next_due_at": "2026-10-12T21:00:00+00:00",
        "consecutive_failures": 0, "unchanged_streak": 0,
        "circuit_state": "closed", "cooldown_until": None,
        "raw_json": {"seen_versions": ["old-content"], "cursor": "cursor-old"},
    }
    attempts = {
        "successful_update": {"status": 200, "quality_ok": True, "content_hash": "new-content"},
        "duplicate": {"status": 200, "quality_ok": True, "content_hash": "old-content"},
        "http_403": {"status": 403},
        "http_429": {"status": 429, "retry_after": "43200"},
        "offline_recovery": {"status": "offline"},
        "unchanged_page": {"status": 304},
        "important_source_discovery": {"status": 200, "quality_ok": True, "content_hash": "research-release", "discovered_urls": ["https://example.org/research.xml"]},
    }
    cases = {name: transition(seed, attempt, now=now) for name, attempt in attempts.items()}
    cases["offline_recovery"]["resume_plan"] = catch_up_plan(cases["offline_recovery"]["state"], now=now + timedelta(days=5))
    return {
        "schema_version": 1, "dataset": "SYNTHETIC", "mode": "offline_policy_simulation",
        "time_basis": "fixed UTC fixture clock, not actual capture time",
        "network_requests": 0, "canonical_writes": 0, "deletions": 0,
        "schedulers_enabled": False, "cases": cases,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    text = json.dumps(simulate(), sort_keys=True, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as handle:
            handle.write(text)
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
