from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Iterator, Sequence
from urllib.parse import urlsplit


_SUCCESS_STATUSES = {
    "pass",
    "passed",
    "success",
    "healthy",
    "healthy_new",
    "healthy_updated",
    "healthy_unchanged",
}


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _loads(value: Any) -> dict[str, Any]:
    if not value:
        return {}
    try:
        loaded = json.loads(str(value))
    except (TypeError, ValueError, json.JSONDecodeError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _iso(value: datetime) -> str:
    return _aware(value).isoformat()


def _deterministic_jitter(source_id: str, interval_minutes: int) -> int:
    span = max(2, min(30, max(1, interval_minutes) // 10))
    digest = hashlib.sha256(source_id.encode("utf-8")).digest()
    return 1 + int.from_bytes(digest[:4], "big") % span


@dataclass(frozen=True)
class DispatchBudget:
    max_sources: int = 24
    max_requests: int = 80
    max_wall_seconds: int = 300
    max_per_host: int = 2
    max_bytes: int = 64 * 1024 * 1024
    lease_seconds: int = 900

    def __post_init__(self) -> None:
        for name, value in asdict(self).items():
            if int(value) <= 0:
                raise ValueError(f"{name} must be positive")


@dataclass(frozen=True)
class SourceDispatchItem:
    source_id: str
    canonical_url: str
    host: str
    source_type: str
    expected_requests: int
    expected_wall_ms: int
    expected_bytes: int
    next_due_at: str


@dataclass(frozen=True)
class DispatchBatch:
    id: str
    status: str
    run_id: str
    step_id: str
    claimed_at: str
    lease_expires_at: str
    items: tuple[SourceDispatchItem, ...]
    budget: DispatchBudget

    @property
    def source_ids(self) -> tuple[str, ...]:
        return tuple(item.source_id for item in self.items)

    def as_result(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "batch_id": self.id,
            "run_id": self.run_id,
            "step_id": self.step_id,
            "claimed_at": self.claimed_at,
            "lease_expires_at": self.lease_expires_at,
            "source_count": len(self.items),
            "source_ids": list(self.source_ids),
            "expected_request_count": sum(item.expected_requests for item in self.items),
            "expected_wall_ms": sum(item.expected_wall_ms for item in self.items),
            "expected_bytes": sum(item.expected_bytes for item in self.items),
            "items": [asdict(item) for item in self.items],
            "budget": asdict(self.budget),
        }


@dataclass(frozen=True)
class SourceAttemptOutcome:
    source_id: str
    status: str
    request_count: int = 0
    duration_ms: int = 0
    bytes_received: int = 0
    new_document_count: int = 0
    updated_document_count: int = 0
    unchanged_document_count: int = 0
    error_type: str | None = None
    retry_after_seconds: int | None = None
    content_sha256: str | None = None
    etag: str | None = None
    last_modified: str | None = None
    raw: dict[str, Any] | None = None


class AdaptiveSourceDispatcher:
    """Lease a bounded set of due sources and adapt cadence from real outcomes."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        started = not self.connection.in_transaction
        if started:
            self.connection.execute("BEGIN IMMEDIATE")
        try:
            yield self.connection
            if started:
                self.connection.commit()
        except Exception:
            if started and self.connection.in_transaction:
                self.connection.rollback()
            raise

    def _source_policy(self, source_id: str, raw_json: Any) -> tuple[int, str]:
        raw = _loads(raw_json)
        policy = raw.get("refresh_policy")
        if not isinstance(policy, dict):
            policy = {}
        governed = self.connection.execute(
            "SELECT refresh_policy_json, canonical_url FROM source_universe_sources WHERE id=?",
            (source_id,),
        ).fetchone()
        if governed is not None:
            governed_policy = _loads(governed["refresh_policy_json"])
            if governed_policy:
                policy = governed_policy
            canonical_url = str(governed["canonical_url"] or "")
        else:
            canonical_url = ""
        candidate_raw = raw.get("candidate_raw")
        if not canonical_url and isinstance(candidate_raw, dict):
            canonical_url = str(candidate_raw.get("url") or candidate_raw.get("canonical_url") or "")
        canonical_url = canonical_url or str(raw.get("url") or raw.get("canonical_url") or "")
        return max(15, int(policy.get("interval_minutes") or 24 * 60)), canonical_url

    def _initial_anchor(self, source_id: str, raw_json: Any) -> datetime | None:
        raw = _loads(raw_json)
        candidates = [
            raw.get("last_successful_capture_at"),
            raw.get("last_capture_at"),
        ]
        health = self.connection.execute(
            """
            SELECT updated_at, success_count, failure_count, last_status
            FROM source_health WHERE source_id=?
            """,
            (source_id,),
        ).fetchone()
        if health is not None and (
            int(health["success_count"] or 0) > 0
            or int(health["failure_count"] or 0) > 0
            or bool(health["last_status"])
        ):
            candidates.append(health["updated_at"])
        receipt = self.connection.execute(
            "SELECT MAX(captured_at) AS captured_at FROM source_capture_receipts_v2 WHERE source_id=?",
            (source_id,),
        ).fetchone()
        if receipt is not None:
            candidates.append(receipt["captured_at"])
        parsed: list[datetime] = []
        for value in candidates:
            if not value:
                continue
            try:
                parsed.append(datetime.fromisoformat(str(value).replace("Z", "+00:00")))
            except ValueError:
                continue
        return max((_aware(value) for value in parsed), default=None)

    def ensure_states(
        self,
        *,
        now: datetime,
        source_types: Sequence[str] = (),
        source_ids: Sequence[str] = (),
    ) -> int:
        where = [
            "s.status IN ('candidate', 'probation', 'active')",
            (
                "EXISTS (SELECT 1 FROM source_universe_sources u "
                "WHERE u.id=s.id AND u.lifecycle_status NOT IN "
                "('rejected', 'disabled', 'blocked'))"
            ),
        ]
        params: list[str] = []
        if source_types:
            where.append(f"type IN ({','.join('?' for _ in source_types)})")
            params.extend(str(value) for value in source_types)
        if source_ids:
            where.append(f"id IN ({','.join('?' for _ in source_ids)})")
            params.extend(str(value) for value in source_ids)
        rows = self.connection.execute(
            f"SELECT s.id, s.raw_json FROM sources s WHERE {' AND '.join(where)} ORDER BY s.id",
            tuple(params),
        ).fetchall()
        inserted = 0
        with self._transaction() as executor:
            for row in rows:
                source_id = str(row["id"])
                if executor.execute(
                    "SELECT 1 FROM source_dispatch_state WHERE source_id=?",
                    (source_id,),
                ).fetchone() is not None:
                    continue
                interval, _ = self._source_policy(source_id, row["raw_json"])
                jitter = _deterministic_jitter(source_id, interval)
                anchor = self._initial_anchor(source_id, row["raw_json"])
                next_due = (
                    anchor + timedelta(minutes=interval + jitter)
                    if anchor is not None
                    else _aware(now)
                )
                timestamp = _iso(now)
                executor.execute(
                    """
                    INSERT INTO source_dispatch_state (
                      source_id, next_due_at, activity_ewma, failure_ewma,
                      consecutive_failures, cost_ewma_ms, cost_ewma_bytes,
                      cost_ewma_requests, unchanged_streak, circuit_state,
                      created_at, updated_at, raw_json
                    ) VALUES (?, ?, 0, 0, 0, 0, 0, 1, 0, 'closed', ?, ?, ?)
                    """,
                    (
                        source_id,
                        _iso(next_due),
                        timestamp,
                        timestamp,
                        _json(
                            {
                                "base_interval_minutes": interval,
                                "initial_jitter_minutes": jitter if anchor is not None else 0,
                                "initial_due_reason": (
                                    "last_capture_plus_interval"
                                    if anchor is not None
                                    else "never_captured"
                                ),
                            }
                        ),
                    ),
                )
                inserted += 1
        return inserted

    def release_expired_leases(self, *, now: datetime) -> int:
        with self._transaction() as executor:
            cursor = executor.execute(
                """
                UPDATE source_dispatch_state
                SET lease_owner=NULL, lease_batch_id=NULL, lease_expires_at=NULL, updated_at=?
                WHERE lease_expires_at IS NOT NULL AND lease_expires_at <= ?
                """,
                (_iso(now), _iso(now)),
            )
        return int(cursor.rowcount)

    def claim_due(
        self,
        *,
        run_id: str,
        step_id: str,
        now: datetime,
        budget: DispatchBudget,
        source_types: Sequence[str] = (),
        source_ids: Sequence[str] = (),
    ) -> DispatchBatch:
        self.ensure_states(
            now=now,
            source_types=source_types,
            source_ids=source_ids,
        )
        self.release_expired_leases(now=now)
        where = [
            "s.status IN ('candidate', 'probation', 'active')",
            (
                "EXISTS (SELECT 1 FROM source_universe_sources u "
                "WHERE u.id=s.id AND u.lifecycle_status NOT IN "
                "('rejected', 'disabled', 'blocked'))"
            ),
            "d.next_due_at <= ?",
            "(d.lease_expires_at IS NULL OR d.lease_expires_at <= ?)",
            "(d.circuit_state != 'open' OR d.cooldown_until IS NULL OR d.cooldown_until <= ?)",
        ]
        params: list[Any] = [_iso(now), _iso(now), _iso(now)]
        if source_types:
            where.append(f"s.type IN ({','.join('?' for _ in source_types)})")
            params.extend(str(value) for value in source_types)
        if source_ids:
            where.append(f"s.id IN ({','.join('?' for _ in source_ids)})")
            params.extend(str(value) for value in source_ids)
        rows = self.connection.execute(
            f"""
            SELECT s.id, s.type, s.tier, s.raw_json, d.*
            FROM sources s
            JOIN source_dispatch_state d ON d.source_id=s.id
            WHERE {' AND '.join(where)}
            ORDER BY d.next_due_at, COALESCE(s.tier, 999), s.id
            """,
            tuple(params),
        ).fetchall()

        selected: list[SourceDispatchItem] = []
        host_counts: dict[str, int] = {}
        requests = 0
        wall_ms = 0
        byte_count = 0
        for row in rows:
            interval, canonical_url = self._source_policy(str(row["source_id"]), row["raw_json"])
            host = (urlsplit(canonical_url).hostname or "unknown").lower()
            expected_requests = max(1, int(math.ceil(float(row["cost_ewma_requests"] or 1))))
            expected_wall_ms = max(1_000, int(math.ceil(float(row["cost_ewma_ms"] or 0))))
            expected_bytes = max(0, int(math.ceil(float(row["cost_ewma_bytes"] or 0))))
            if host_counts.get(host, 0) >= budget.max_per_host:
                continue
            if len(selected) >= budget.max_sources:
                break
            if requests + expected_requests > budget.max_requests:
                continue
            if wall_ms + expected_wall_ms > budget.max_wall_seconds * 1_000:
                continue
            if byte_count + expected_bytes > budget.max_bytes:
                continue
            selected.append(
                SourceDispatchItem(
                    source_id=str(row["source_id"]),
                    canonical_url=canonical_url,
                    host=host,
                    source_type=str(row["type"] or ""),
                    expected_requests=expected_requests,
                    expected_wall_ms=expected_wall_ms,
                    expected_bytes=expected_bytes,
                    next_due_at=str(row["next_due_at"]),
                )
            )
            host_counts[host] = host_counts.get(host, 0) + 1
            requests += expected_requests
            wall_ms += expected_wall_ms
            byte_count += expected_bytes

        batch_id = "source_dispatch_" + uuid.uuid4().hex
        lease_expires = _aware(now) + timedelta(seconds=budget.lease_seconds)
        if selected:
            with self._transaction() as executor:
                for item in selected:
                    executor.execute(
                        """
                        UPDATE source_dispatch_state
                        SET lease_owner=?, lease_batch_id=?, lease_expires_at=?,
                            last_attempt_at=?,
                            circuit_state=CASE WHEN circuit_state='open' THEN 'half_open' ELSE circuit_state END,
                            updated_at=?
                        WHERE source_id=?
                        """,
                        (
                            f"{run_id}:{step_id}",
                            batch_id,
                            _iso(lease_expires),
                            _iso(now),
                            _iso(now),
                            item.source_id,
                        ),
                    )
        return DispatchBatch(
            id=batch_id,
            status="pass" if selected else "no_due_sources",
            run_id=run_id,
            step_id=step_id,
            claimed_at=_iso(now),
            lease_expires_at=_iso(lease_expires),
            items=tuple(selected),
            budget=budget,
        )

    def complete(
        self,
        *,
        batch_id: str,
        outcomes: Sequence[SourceAttemptOutcome],
        now: datetime,
    ) -> dict[str, Any]:
        completed = 0
        failures = 0
        with self._transaction() as executor:
            for outcome in outcomes:
                state = executor.execute(
                    """
                    SELECT d.*, s.raw_json AS source_raw_json
                    FROM source_dispatch_state d
                    JOIN sources s ON s.id=d.source_id
                    WHERE d.source_id=? AND d.lease_batch_id=?
                    """,
                    (outcome.source_id, batch_id),
                ).fetchone()
                if state is None:
                    continue
                base_interval, _ = self._source_policy(
                    outcome.source_id,
                    state["source_raw_json"],
                )
                normalized_status = outcome.status.strip().lower()
                success = normalized_status in _SUCCESS_STATUSES
                changed = outcome.new_document_count + outcome.updated_document_count > 0
                unchanged = outcome.unchanged_document_count > 0 and not changed
                previous_failures = int(state["consecutive_failures"] or 0)
                previous_streak = int(state["unchanged_streak"] or 0)
                activity = 0.7 * float(state["activity_ewma"] or 0) + 0.3 * (1.0 if changed else 0.0)
                failure_ewma = 0.7 * float(state["failure_ewma"] or 0) + 0.3 * (0.0 if success else 1.0)
                jitter = _deterministic_jitter(outcome.source_id, base_interval)
                if success:
                    consecutive_failures = 0
                    unchanged_streak = previous_streak + 1 if unchanged else 0
                    if changed:
                        interval = max(15, base_interval // 2)
                    elif unchanged:
                        interval = int(base_interval * min(4.0, 1.0 + 0.5 * unchanged_streak))
                    else:
                        interval = base_interval
                    circuit_state = "closed"
                    cooldown_until = None
                    next_due = _aware(now) + timedelta(minutes=interval + jitter)
                    last_success_at = _iso(now)
                else:
                    failures += 1
                    consecutive_failures = previous_failures + 1
                    unchanged_streak = previous_streak
                    backoff_minutes = min(7 * 24 * 60, max(30, base_interval) * (2 ** min(consecutive_failures, 5)))
                    if outcome.retry_after_seconds:
                        backoff_minutes = max(
                            backoff_minutes,
                            math.ceil(outcome.retry_after_seconds / 60),
                        )
                    next_due = _aware(now) + timedelta(minutes=backoff_minutes + jitter)
                    circuit_state = "open" if consecutive_failures >= 3 else "closed"
                    cooldown_until = _iso(next_due) if circuit_state == "open" else None
                    last_success_at = state["last_success_at"]

                alpha = 0.3
                cost_ms = (1 - alpha) * float(state["cost_ewma_ms"] or 0) + alpha * max(0, outcome.duration_ms)
                cost_bytes = (1 - alpha) * float(state["cost_ewma_bytes"] or 0) + alpha * max(0, outcome.bytes_received)
                cost_requests = (1 - alpha) * float(state["cost_ewma_requests"] or 1) + alpha * max(1, outcome.request_count)
                raw = _loads(state["raw_json"])
                raw["last_outcome"] = {
                    "status": outcome.status,
                    "completed_at": _iso(now),
                    "new_document_count": outcome.new_document_count,
                    "updated_document_count": outcome.updated_document_count,
                    "unchanged_document_count": outcome.unchanged_document_count,
                    "error_type": outcome.error_type,
                }
                executor.execute(
                    """
                    UPDATE source_dispatch_state
                    SET next_due_at=?, last_success_at=?,
                        last_success_content_sha256=COALESCE(?, last_success_content_sha256),
                        etag=COALESCE(?, etag), last_modified=COALESCE(?, last_modified),
                        activity_ewma=?, failure_ewma=?, consecutive_failures=?,
                        cost_ewma_ms=?, cost_ewma_bytes=?, cost_ewma_requests=?,
                        unchanged_streak=?, cooldown_until=?, circuit_state=?,
                        lease_owner=NULL, lease_batch_id=NULL, lease_expires_at=NULL,
                        updated_at=?, raw_json=?
                    WHERE source_id=?
                    """,
                    (
                        _iso(next_due),
                        last_success_at,
                        outcome.content_sha256,
                        outcome.etag,
                        outcome.last_modified,
                        activity,
                        failure_ewma,
                        consecutive_failures,
                        cost_ms,
                        cost_bytes,
                        cost_requests,
                        unchanged_streak,
                        cooldown_until,
                        circuit_state,
                        _iso(now),
                        _json(raw),
                        outcome.source_id,
                    ),
                )
                attempt_id = "source_dispatch_attempt_" + hashlib.sha256(
                    f"{batch_id}\0{outcome.source_id}".encode("utf-8")
                ).hexdigest()[:32]
                executor.execute(
                    """
                    INSERT INTO source_dispatch_attempts (
                      id, batch_id, source_id, started_at, completed_at, status,
                      request_count, duration_ms, bytes_received, new_document_count,
                      updated_document_count, unchanged_document_count, error_type,
                      retry_after_seconds, raw_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(batch_id, source_id) DO NOTHING
                    """,
                    (
                        attempt_id,
                        batch_id,
                        outcome.source_id,
                        str(state["last_attempt_at"] or _iso(now)),
                        _iso(now),
                        outcome.status,
                        max(0, outcome.request_count),
                        max(0, outcome.duration_ms),
                        max(0, outcome.bytes_received),
                        max(0, outcome.new_document_count),
                        max(0, outcome.updated_document_count),
                        max(0, outcome.unchanged_document_count),
                        outcome.error_type,
                        outcome.retry_after_seconds,
                        _json(outcome.raw or {}),
                    ),
                )
                completed += 1
        return {
            "status": "pass" if completed == len(outcomes) else "partial",
            "batch_id": batch_id,
            "completed_count": completed,
            "failure_count": failures,
        }
