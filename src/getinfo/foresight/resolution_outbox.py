from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import sqlite3
from dataclasses import dataclass
from typing import Any, Mapping, Protocol

try:
    from psycopg import Error as PsycopgError
except ImportError:  # pragma: no cover - optional production dependency
    class PsycopgError(Exception):
        pass


def _json(value: object) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _event_id(outbox_id: str) -> str:
    digest = hashlib.sha256(
        f"foresight-resolution-event\0{outbox_id}".encode("utf-8")
    ).hexdigest()[:32]
    return f"dossier_event_{digest}"


class _OutboxRepository(Protocol):
    dialect: str

    def _sql(self, statement: str) -> str: ...

    def _read_all(
        self,
        statement: str,
        params: tuple[Any, ...] = (),
    ) -> list[dict[str, Any]]: ...

    def _transaction(self) -> Any: ...


@dataclass(frozen=True)
class ResolutionOutboxMessage:
    outbox_id: str
    dossier_id: str
    forecast_id: str
    resolution_id: str
    event_type: str
    event_payload: Mapping[str, object]
    event_payload_sha256: str
    outbox_hmac_sha256: str
    created_at: str

    @property
    def event_id(self) -> str:
        return _event_id(self.outbox_id)


class ResolutionEventPublishFailure(RuntimeError):
    pass


class ResolutionEventOutbox:
    """Idempotently publish resolution events from the transactional outbox."""

    def __init__(
        self,
        repository: _OutboxRepository,
        *,
        integrity_key: bytes,
        clock: object | None = None,
    ) -> None:
        self.repository = repository
        self.integrity_key = bytes(integrity_key)
        self._clock = clock if callable(clock) else lambda: dt.datetime.now(dt.UTC)

    def publish_pending(
        self,
        *,
        dossier_id: str | None = None,
        limit: int = 100,
    ) -> int:
        params: tuple[Any, ...] = ()
        where = "status='pending'"
        if dossier_id:
            where += " AND dossier_id=?"
            params = (dossier_id,)
        rows = self.repository._read_all(
            f"""
            SELECT * FROM foresight_resolution_outbox
            WHERE {where}
            ORDER BY created_at, outbox_id
            LIMIT {max(1, int(limit))}
            """,
            params,
        )
        published = 0
        for row in rows:
            if self.publish(str(row.get("outbox_id") or "")):
                published += 1
        return published

    def publish(self, outbox_id: str) -> bool:
        try:
            with self.repository._transaction() as executor:
                suffix = (
                    " FOR UPDATE"
                    if self.repository.dialect == "postgres"
                    else ""
                )
                cursor = executor.execute(
                    self.repository._sql(
                        "SELECT * FROM foresight_resolution_outbox "
                        f"WHERE outbox_id=?{suffix}"
                    ),
                    (outbox_id,),
                )
                row = self._row(cursor, cursor.fetchone())
                if row is None:
                    raise ResolutionEventPublishFailure(
                        f"resolution outbox row missing: {outbox_id}"
                    )
                if str(row.get("status") or "") == "published":
                    return False
                if not self._verify_row(row):
                    raise ResolutionEventPublishFailure(
                        f"resolution outbox integrity mismatch: {outbox_id}"
                    )
                dossier_id = str(row.get("dossier_id") or "")
                self._lock_dossier(executor, dossier_id)
                payload = json.loads(
                    str(row.get("event_payload_json") or "{}")
                )
                if not isinstance(payload, dict):
                    raise ResolutionEventPublishFailure(
                        "resolution outbox payload is not an object"
                    )
                event_id = _event_id(outbox_id)
                existing = self._event(executor, event_id)
                if existing is None:
                    sequence = executor.execute(
                        self.repository._sql(
                            """
                            SELECT COALESCE(MAX(sequence_no), 0)
                            FROM dossier_events
                            WHERE dossier_id=?
                            """
                        ),
                        (dossier_id,),
                    )
                    sequence_no = int(sequence.fetchone()[0]) + 1
                    executor.execute(
                        self.repository._sql(
                            """
                            INSERT INTO dossier_events
                              (id, dossier_id, sequence_no, event_type,
                               actor_type, actor_id, payload_json, created_at)
                            VALUES (?, ?, ?, ?, 'system',
                                    'production_foresight_orchestrator', ?, ?)
                            """
                        ),
                        (
                            event_id,
                            dossier_id,
                            sequence_no,
                            str(row.get("event_type") or ""),
                            _json(payload),
                            str(row.get("created_at") or ""),
                        ),
                    )
                else:
                    expected = {
                        "dossier_id": dossier_id,
                        "event_type": str(row.get("event_type") or ""),
                        "actor_type": "system",
                        "actor_id": "production_foresight_orchestrator",
                        "payload_json": _json(payload),
                        "created_at": str(row.get("created_at") or ""),
                    }
                    if any(
                        str(existing.get(key) or "") != value
                        for key, value in expected.items()
                    ):
                        raise ResolutionEventPublishFailure(
                            f"resolution event conflicts with outbox: {event_id}"
                        )
                updated = executor.execute(
                    self.repository._sql(
                        """
                        UPDATE foresight_resolution_outbox
                        SET status='published', published_at=?
                        WHERE outbox_id=? AND status='pending'
                        """
                    ),
                    (
                        self._clock().astimezone(dt.UTC).isoformat(),
                        outbox_id,
                    ),
                )
                if int(updated.rowcount or 0) != 1:
                    refreshed = self._outbox(executor, outbox_id)
                    if (
                        refreshed is None
                        or str(refreshed.get("status") or "") != "published"
                    ):
                        raise ResolutionEventPublishFailure(
                            f"resolution outbox status conflict: {outbox_id}"
                        )
                return True
        except ResolutionEventPublishFailure:
            raise
        except (sqlite3.DatabaseError, PsycopgError) as exc:
            raise ResolutionEventPublishFailure(
                f"resolution event publication failed: {type(exc).__name__}"
            ) from exc

    def _verify_row(self, row: Mapping[str, object]) -> bool:
        try:
            payload = json.loads(str(row.get("event_payload_json") or "{}"))
        except (TypeError, ValueError, json.JSONDecodeError):
            return False
        if not isinstance(payload, dict):
            return False
        payload_sha256, signature = seal_resolution_outbox(
            integrity_key=self.integrity_key,
            outbox_id=str(row.get("outbox_id") or ""),
            dossier_id=str(row.get("dossier_id") or ""),
            forecast_id=str(row.get("forecast_id") or ""),
            resolution_id=str(row.get("resolution_id") or ""),
            event_type=str(row.get("event_type") or ""),
            event_payload=payload,
            created_at=str(row.get("created_at") or ""),
        )
        return hmac.compare_digest(
            str(row.get("event_payload_sha256") or ""),
            payload_sha256,
        ) and hmac.compare_digest(
            str(row.get("outbox_hmac_sha256") or ""),
            signature,
        )

    def _lock_dossier(self, executor: Any, dossier_id: str) -> None:
        suffix = " FOR UPDATE" if self.repository.dialect == "postgres" else ""
        cursor = executor.execute(
            self.repository._sql(
                f"SELECT id FROM research_dossiers WHERE id=?{suffix}"
            ),
            (dossier_id,),
        )
        if cursor.fetchone() is None:
            raise ResolutionEventPublishFailure(
                f"unknown resolution dossier: {dossier_id}"
            )

    def _event(self, executor: Any, event_id: str) -> dict[str, object] | None:
        cursor = executor.execute(
            self.repository._sql(
                "SELECT * FROM dossier_events WHERE id=?"
            ),
            (event_id,),
        )
        return self._row(cursor, cursor.fetchone())

    def _outbox(
        self,
        executor: Any,
        outbox_id: str,
    ) -> dict[str, object] | None:
        cursor = executor.execute(
            self.repository._sql(
                "SELECT * FROM foresight_resolution_outbox WHERE outbox_id=?"
            ),
            (outbox_id,),
        )
        return self._row(cursor, cursor.fetchone())

    @staticmethod
    def _row(cursor: Any, row: object) -> dict[str, object] | None:
        if row is None:
            return None
        if isinstance(row, sqlite3.Row):
            return dict(row)
        if isinstance(row, Mapping):
            return {str(key): value for key, value in row.items()}
        columns = [str(item[0]) for item in cursor.description or ()]
        return dict(zip(columns, row, strict=False))  # type: ignore[arg-type]


def seal_resolution_outbox(
    *,
    integrity_key: bytes,
    outbox_id: str,
    dossier_id: str,
    forecast_id: str,
    resolution_id: str,
    event_type: str,
    event_payload: Mapping[str, object],
    created_at: str,
) -> tuple[str, str]:
    payload_sha256 = hashlib.sha256(
        _json(event_payload).encode("utf-8")
    ).hexdigest()
    envelope = {
        "schema": "foresight.resolution_outbox_seal.v1",
        "outbox_id": outbox_id,
        "dossier_id": dossier_id,
        "forecast_id": forecast_id,
        "resolution_id": resolution_id,
        "event_type": event_type,
        "event_payload_sha256": payload_sha256,
        "created_at": created_at,
    }
    signature = hmac.new(
        integrity_key,
        _json(envelope).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return payload_sha256, signature


__all__ = [
    "ResolutionEventOutbox",
    "ResolutionEventPublishFailure",
    "ResolutionOutboxMessage",
    "seal_resolution_outbox",
]
