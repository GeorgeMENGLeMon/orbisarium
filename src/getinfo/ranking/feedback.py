from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any

from getinfo.ranking.candidate_queue import candidate_fingerprint, upsert_candidate
from getinfo.utils import utc_now


ALLOWED_FEEDBACK = {
    "useful",
    "not_useful",
    "track_person",
    "track_topic",
    "too_noisy",
    "make_learning_path",
    "make_deep_dive",
    "ignore_source",
}


def _feedback_id(target_type: str, target_id: str, feedback_type: str, created_at: str) -> str:
    raw = f"{target_type}:{target_id}:{feedback_type}:{created_at}".encode("utf-8")
    return "fb_" + hashlib.sha256(raw).hexdigest()[:16]


def record_feedback(
    conn: sqlite3.Connection,
    *,
    target_type: str,
    target_id: str,
    feedback_type: str,
    note: str = "",
    weight: float = 1,
) -> str:
    if feedback_type not in ALLOWED_FEEDBACK:
        raise ValueError(f"unsupported feedback_type: {feedback_type}")
    created_at = utc_now()
    raw: dict[str, Any] = {
        "target_type": target_type,
        "target_id": target_id,
        "feedback_type": feedback_type,
        "note": note,
        "weight": weight,
    }
    feedback_id = _feedback_id(target_type, target_id, feedback_type, created_at)
    conn.execute(
        """
        INSERT INTO user_feedback
          (id, target_type, target_id, feedback_type, weight, note, raw_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            feedback_id,
            target_type,
            target_id,
            feedback_type,
            weight,
            note,
            json.dumps(raw, ensure_ascii=False, sort_keys=True),
            created_at,
        ),
    )
    if feedback_type in {"track_person", "track_topic", "make_learning_path", "make_deep_dive"}:
        candidate_type = {
            "track_person": "person",
            "track_topic": "topic",
            "make_learning_path": "report_task",
            "make_deep_dive": "report_task",
        }[feedback_type]
        fingerprint = candidate_fingerprint(candidate_type, feedback_type, target_id, note)
        upsert_candidate(
            conn,
            candidate_type=candidate_type,
            ref_type="feedback",
            ref_id=feedback_id,
            fingerprint=fingerprint,
            priority="p1" if feedback_type.startswith("track_") else "p2",
            evidence=raw,
        )
    conn.commit()
    return feedback_id
