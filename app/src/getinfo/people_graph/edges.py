from __future__ import annotations

import hashlib
import sqlite3

from getinfo.utils import utc_now


def edge_id(from_person_id: str, to_person_id: str, edge_type: str) -> str:
    raw = f"{from_person_id}:{to_person_id}:{edge_type}".encode("utf-8")
    return "edge_" + hashlib.sha256(raw).hexdigest()[:16]


def record_edge(
    conn: sqlite3.Connection,
    *,
    from_person_id: str,
    to_person_id: str,
    edge_type: str,
    confidence: float,
    evidence: str,
) -> str:
    eid = edge_id(from_person_id, to_person_id, edge_type)
    now = utc_now()
    conn.execute(
        """
        INSERT INTO person_edges
          (id, from_person_id, to_person_id, edge_type, confidence, evidence, first_seen_at, last_seen_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          confidence=excluded.confidence,
          evidence=excluded.evidence,
          last_seen_at=excluded.last_seen_at
        """,
        (eid, from_person_id, to_person_id, edge_type, confidence, evidence, now, now),
    )
    conn.commit()
    return eid
