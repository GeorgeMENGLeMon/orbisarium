from __future__ import annotations

import hashlib
import json
import sqlite3
from typing import Any, Iterable

from getinfo.ranking.features import extract_features
from getinfo.utils import utc_now


ALGORITHM_VERSION = "signal-ranker-v3"
WEIGHTS = {
    "novelty": 0.12,
    "source_trust": 0.16,
    "person_weight": 0.12,
    "graph_signal": 0.14,
    "research_value": 0.14,
    "learning_value": 0.12,
    "actionability": 0.08,
    "cross_validation": 0.08,
    "recency": 0.04,
}


def _score_id(candidate_id: str, run_id: str | None, created_at: str) -> str:
    raw = f"{candidate_id}:{run_id or 'manual'}:{created_at}".encode("utf-8")
    return "score_" + hashlib.sha256(raw).hexdigest()[:16]


def _candidate_status(score: float, candidate: dict[str, Any]) -> str:
    if candidate.get("_official_promote") or candidate.get("_market_promote"):
        return "accepted"
    if score >= 80:
        return "accepted"
    if score >= 65:
        return "shortlisted"
    if score >= 45:
        return "candidate"
    if candidate.get("priority") in {"p0", "p1"}:
        return "candidate"
    return "rejected"


def _loads(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _resolved_opportunity_promotion(
    conn: sqlite3.Connection,
    candidate: dict[str, Any],
) -> tuple[bool, bool, str]:
    """Return whether a candidate has a verified, still-actionable opportunity event.

    Keyword extraction is discovery only. It must not award ranking points until the
    opportunity lifecycle has checked the concrete target, applicant action, and
    availability against cited source chunks.
    """
    if candidate["ref_type"] != "normalized_event":
        return False, False, "not_normalized_event"
    try:
        rows = conn.execute(
            """
            SELECT lifecycle_status, verification_status, deadline_at, event_json
            FROM opportunity_events
            WHERE normalized_event_id = ?
            ORDER BY updated_at DESC, id DESC
            """,
            (candidate["ref_id"],),
        ).fetchall()
    except sqlite3.OperationalError:
        return False, False, "lifecycle_not_available"
    if not rows:
        return False, False, "lifecycle_unresolved"

    observed_reasons: list[str] = []
    for row in rows:
        payload = _loads(row["event_json"])
        gate = payload.get("quality_gate") if isinstance(payload.get("quality_gate"), dict) else {}
        decision = str(gate.get("decision") or "unresolved")
        reason_codes = [str(item) for item in gate.get("reason_codes", []) if str(item)]
        observed_reasons.extend(reason_codes)
        lifecycle_status = str(row["lifecycle_status"] or "")
        verification_status = str(row["verification_status"] or "")
        active = lifecycle_status in {"open", "upcoming", "closing", "rolling"}
        verified = verification_status in {
            "verified",
            "verified_rolling",
            "verified_ongoing",
        }
        if decision == "accepted" and active and verified:
            deadline_supported = bool(
                row["deadline_at"]
                or gate.get("deadline_text_supported")
                or gate.get("rolling_supported")
                or gate.get("ongoing_supported")
            )
            return True, deadline_supported, "verified_active_opportunity"

    reason = "+".join(dict.fromkeys(observed_reasons))
    if not reason:
        states = sorted(
            {
                f"{str(row['lifecycle_status'] or 'unknown')}/{str(row['verification_status'] or 'unknown')}"
                for row in rows
            }
        )
        reason = "+".join(states) or "lifecycle_unresolved"
    return False, False, reason


def _official_signal_bonus(conn: sqlite3.Connection, candidate: dict[str, Any]) -> tuple[float, str | None]:
    if candidate["ref_type"] != "normalized_event":
        return 0.0, None
    evidence = _loads(candidate.get("evidence_json"))
    normalized = evidence.get("normalized", {})
    source_id = evidence.get("source_id")
    if not source_id or not isinstance(normalized, dict):
        return 0.0, None
    source_row = conn.execute("SELECT type, platform, raw_json FROM sources WHERE id = ?", (source_id,)).fetchone()
    if not source_row:
        return 0.0, None
    source_type = source_row["type"] or ""
    if source_type not in {
        "official_blog",
        "research_page",
        "publication_page",
        "lab_news",
        "official_docs",
        "developer_events",
        "developer_platform",
    }:
        return 0.0, None
    priority = normalized.get("priority")
    history_count = len(normalized.get("history", [])) if isinstance(normalized.get("history"), list) else 0
    org_count = len(normalized.get("org_ids", [])) if isinstance(normalized.get("org_ids"), list) else 0
    if priority not in {"p0", "p1"}:
        return 0.0, None
    bonus = 0.0
    explanation_parts: list[str] = []
    if priority == "p0":
        bonus += 3.0
    else:
        bonus += 1.5
    bonus += min(4.0, history_count * 1.5)
    bonus += min(1.5, org_count * 0.5)
    if source_type in {"research_page", "publication_page"}:
        bonus += 1.0
    opportunity = normalized.get("opportunity")
    opportunity_bonus = 0.0
    if isinstance(opportunity, dict) and opportunity.get("is_opportunity"):
        promotable, deadline_supported, resolution_reason = _resolved_opportunity_promotion(
            conn,
            candidate,
        )
        if promotable:
            opportunity_score = float(opportunity.get("opportunity_score") or 0)
            opportunity_bonus += min(10.0, opportunity_score / 10)
            if opportunity.get("action_required"):
                opportunity_bonus += 2.0
            if deadline_supported:
                opportunity_bonus += 2.0
            if "students" in (opportunity.get("eligibility") or []):
                opportunity_bonus += 1.0
            opportunity_bonus = min(15.0, opportunity_bonus)
            bonus += opportunity_bonus
        explanation_parts.append(
            f"opportunity_bonus={opportunity_bonus:.2f} ({resolution_reason})"
        )
    capped = min(18.0 if opportunity_bonus else 8.0, bonus)
    explanation_parts.insert(0, f"official_bonus={capped:.2f}")
    return capped, ", ".join(explanation_parts)


def _market_signal_bonus(conn: sqlite3.Connection, candidate: dict[str, Any]) -> tuple[float, str | None]:
    if candidate["ref_type"] != "normalized_event":
        return 0.0, None
    evidence = _loads(candidate.get("evidence_json"))
    normalized = evidence.get("normalized", {})
    source_id = evidence.get("source_id")
    if not source_id or not isinstance(normalized, dict):
        return 0.0, None
    source_row = conn.execute("SELECT type, platform FROM sources WHERE id = ?", (source_id,)).fetchone()
    if not source_row:
        return 0.0, None
    source_type = source_row["type"] or ""
    platform = source_row["platform"] or ""
    if source_type not in {"market_data", "market_quote", "market_dashboard"} and platform not in {
        "yahoo_finance",
        "market",
    }:
        return 0.0, None

    priority = normalized.get("priority")
    quote = normalized.get("quote") if isinstance(normalized.get("quote"), dict) else {}
    group_id = str(normalized.get("group_id") or "")
    topic_ids = normalized.get("topic_ids") if isinstance(normalized.get("topic_ids"), list) else []
    change_percent = quote.get("change_percent") if isinstance(quote, dict) else None
    try:
        abs_change = abs(float(change_percent))
    except (TypeError, ValueError):
        abs_change = 0.0

    bonus = 0.0
    parts: list[str] = []
    if priority == "p0":
        bonus += 6.0
    elif priority == "p1":
        bonus += 3.0
    if group_id in {"ai_equities", "semiconductors", "cloud_infra", "rates", "crypto"}:
        bonus += 3.0
    if {"topic_ai_capital", "topic_ai_infra"} & set(str(topic) for topic in topic_ids):
        bonus += 3.0
    if abs_change >= 5:
        bonus += 6.0
    elif abs_change >= 2:
        bonus += 4.0
    elif abs_change >= 1:
        bonus += 2.0

    capped = min(18.0, bonus)
    parts.append(f"market_bonus={capped:.2f}")
    if abs_change:
        parts.append(f"abs_change={abs_change:.2f}%")
    if group_id:
        parts.append(f"group={group_id}")
    return capped, ", ".join(parts)


def _x_reply_content_cap(
    conn: sqlite3.Connection,
    candidate: dict[str, Any],
) -> tuple[float | None, str | None]:
    """Keep conversational X replies as context without promoting them as headlines."""
    if candidate["ref_type"] != "normalized_event":
        return None, None
    evidence = _loads(candidate.get("evidence_json"))
    normalized = evidence.get("normalized", {})
    source_id = evidence.get("source_id")
    if not source_id or not isinstance(normalized, dict) or not normalized.get("is_reply"):
        return None, None
    source_row = conn.execute(
        "SELECT type, platform FROM sources WHERE id = ?",
        (source_id,),
    ).fetchone()
    if not source_row or (
        source_row["platform"] != "x"
        and source_row["type"] not in {"personal_x", "x_official"}
    ):
        return None, None

    content = str(
        normalized.get("content_text")
        or normalized.get("summary")
        or normalized.get("title")
        or evidence.get("title")
        or ""
    ).strip()
    lowered = content.lower()
    evidence_markers = (
        "arxiv",
        "doi",
        "github",
        "paper",
        "dataset",
        "benchmark",
        "ablation",
        "experiment",
        "results",
        "accuracy",
        "latency",
        "throughput",
        "release",
        "source code",
        "论文",
        "数据集",
        "基准",
        "实验",
        "消融",
        "代码",
    )
    marker_hits = sum(1 for marker in evidence_markers if marker in lowered)
    has_link = "http://" in lowered or "https://" in lowered
    evidence_rich = (
        len(content) >= 180
        or (has_link and marker_hits >= 1)
        or (len(content) >= 100 and marker_hits >= 2)
    )
    if evidence_rich:
        return None, None
    return 59.0, (
        "x_reply_content_cap=59.00 "
        f"(context_only,length={len(content)},evidence_markers={marker_hits})"
    )


def _should_promote_official_candidate(conn: sqlite3.Connection, candidate: dict[str, Any], score: float) -> bool:
    if candidate["ref_type"] != "normalized_event" or score < 78:
        return False
    evidence = _loads(candidate.get("evidence_json"))
    normalized = evidence.get("normalized", {})
    source_id = evidence.get("source_id")
    if not source_id or not isinstance(normalized, dict):
        return False
    source_row = conn.execute("SELECT type FROM sources WHERE id = ?", (source_id,)).fetchone()
    if not source_row:
        return False
    source_type = source_row["type"] or ""
    history_count = len(normalized.get("history", [])) if isinstance(normalized.get("history"), list) else 0
    priority = normalized.get("priority")
    return source_type in {"research_page", "publication_page", "official_blog"} and priority == "p0" and history_count >= 1


def _should_promote_market_candidate(conn: sqlite3.Connection, candidate: dict[str, Any], score: float) -> bool:
    if candidate["ref_type"] != "normalized_event" or score < 68:
        return False
    evidence = _loads(candidate.get("evidence_json"))
    normalized = evidence.get("normalized", {})
    source_id = evidence.get("source_id")
    if not source_id or not isinstance(normalized, dict):
        return False
    source_row = conn.execute("SELECT type, platform FROM sources WHERE id = ?", (source_id,)).fetchone()
    if not source_row:
        return False
    source_type = source_row["type"] or ""
    platform = source_row["platform"] or ""
    if source_type not in {"market_data", "market_quote", "market_dashboard"} and platform not in {
        "yahoo_finance",
        "market",
    }:
        return False
    quote = normalized.get("quote") if isinstance(normalized.get("quote"), dict) else {}
    try:
        abs_change = abs(float(quote.get("change_percent")))
    except (TypeError, ValueError):
        abs_change = 0.0
    return normalized.get("priority") == "p0" and abs_change >= 1.0


def _write_signal_event(
    conn: sqlite3.Connection,
    *,
    candidate: dict[str, Any],
    score: float,
    features: dict[str, float],
    explanation: str,
) -> None:
    if candidate["ref_type"] != "normalized_event":
        return
    evidence = _loads(candidate.get("evidence_json"))
    source_id = evidence.get("source_id")
    fact_status = "candidate_signal"
    if source_id:
        source_row = conn.execute("SELECT platform, type, raw_json FROM sources WHERE id = ?", (source_id,)).fetchone()
        if source_row:
            source_raw = _loads(source_row["raw_json"])
            if source_row["platform"] == "x" or source_row["type"] in {"personal_x", "x_official"}:
                fact_status = "commentary_source"
            elif source_row["platform"] == "zhihu" or source_raw.get("privacy", {}).get("visibility") == "private_personalized":
                fact_status = "private_personalized_signal"
            elif source_row["type"] in {"market_data", "market_quote", "market_dashboard"} or source_row["platform"] in {
                "yahoo_finance",
                "market",
            }:
                fact_status = "market_snapshot_requires_cross_check"
    sid = "sig_" + hashlib.sha256(candidate["id"].encode("utf-8")).hexdigest()[:16]
    conn.execute(
        """
        INSERT INTO signal_events (id, normalized_event_id, branch, score, signal_json)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          score=excluded.score,
          signal_json=excluded.signal_json
        """,
        (
            sid,
            candidate["ref_id"],
            "daily_brief",
            score,
            json.dumps(
                {
                    "candidate_id": candidate["id"],
                    "features": features,
                    "explanation": explanation,
                    "fact_status": fact_status,
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
        ),
    )


def score_candidates(
    conn: sqlite3.Connection,
    *,
    run_id: str | None = None,
    limit: int | None = None,
    source_ids: Iterable[str] | None = None,
    candidate_types: Iterable[str] | None = None,
    max_age_days: int | None = None,
) -> dict[str, Any]:
    conn.row_factory = sqlite3.Row
    scoped_sources = tuple(
        dict.fromkeys(str(item) for item in (source_ids or ()) if str(item))
    )
    requested_types = tuple(
        dict.fromkeys(str(item) for item in (candidate_types or ()) if str(item))
    )
    query = """
        SELECT ci.* FROM candidate_items ci
        WHERE ci.status IN ('candidate', 'shortlisted', 'accepted')
    """
    params: list[Any] = []
    if requested_types:
        placeholders = ",".join("?" for _ in requested_types)
        query += f" AND ci.candidate_type IN ({placeholders})"
        params.extend(requested_types)
    if scoped_sources:
        placeholders = ",".join("?" for _ in scoped_sources)
        query += f"""
          AND (
            (ref_type = 'normalized_event'
             AND json_extract(evidence_json, '$.source_id') IN ({placeholders}))
            OR (ref_type = 'source' AND ref_id IN ({placeholders}))
          )
        """
        params.extend(scoped_sources)
        params.extend(scoped_sources)
    normalized_max_age_days: int | None = None
    if max_age_days is not None:
        normalized_max_age_days = int(max_age_days)
        if normalized_max_age_days <= 0:
            raise ValueError("max_age_days must be greater than zero")
        query += """
          AND COALESCE(
            datetime(json_extract(ci.evidence_json, '$.normalized.published_at')),
            datetime(ci.last_seen_at)
          ) >= datetime('now', ?)
        """
        params.append(f"-{normalized_max_age_days} days")
    query += """
      ORDER BY
        CASE WHEN EXISTS (
          SELECT 1 FROM signal_scores prior_score
          WHERE prior_score.candidate_id = ci.id
        ) THEN 1 ELSE 0 END,
        ci.last_seen_at DESC,
        ci.id ASC
    """
    if limit is not None:
        query += " LIMIT ?"
        params.append(limit)
    candidates = [dict(row) for row in conn.execute(query, params).fetchall()]
    scored: list[dict[str, Any]] = []
    for candidate in candidates:
        feature_set = extract_features(conn, candidate)
        weighted_sum = sum(
            WEIGHTS[name] * feature_set.features.get(name, 0) for name in WEIGHTS
        )
        official_bonus, official_explanation = _official_signal_bonus(conn, candidate)
        market_bonus, market_explanation = _market_signal_bonus(conn, candidate)
        final_score = max(
            0.0,
            min(
                100.0,
                100 * weighted_sum - feature_set.noise_penalty + official_bonus + market_bonus,
            ),
        )
        content_cap, content_cap_explanation = _x_reply_content_cap(conn, candidate)
        if content_cap is not None:
            final_score = min(final_score, content_cap)
        candidate["_official_promote"] = _should_promote_official_candidate(conn, candidate, final_score)
        candidate["_market_promote"] = _should_promote_market_candidate(conn, candidate, final_score)
        status = _candidate_status(final_score, candidate)
        now = utc_now()
        explanation = feature_set.explanation
        if official_explanation:
            explanation = f"{explanation}, {official_explanation}"
        if market_explanation:
            explanation = f"{explanation}, {market_explanation}"
        if content_cap_explanation:
            explanation = f"{explanation}, {content_cap_explanation}"
        conn.execute(
            """
            INSERT INTO signal_scores
              (id, candidate_id, run_id, algorithm_version, features_json, final_score,
               noise_penalty, llm_adjustment, llm_review_json, explanation, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 0, NULL, ?, ?, ?)
            """,
            (
                _score_id(candidate["id"], run_id, now),
                candidate["id"],
                run_id,
                ALGORITHM_VERSION,
                json.dumps(feature_set.features, ensure_ascii=False, sort_keys=True),
                final_score,
                feature_set.noise_penalty,
                explanation,
                status,
                now,
            ),
        )
        conn.execute(
            "UPDATE candidate_items SET status = ? WHERE id = ?",
            (status, candidate["id"]),
        )
        if status == "accepted":
            _write_signal_event(
                conn,
                candidate=candidate,
                score=final_score,
                features=feature_set.features,
                explanation=explanation,
            )
        scored.append(
            {
                "candidate_id": candidate["id"],
                "score": round(final_score, 2),
                "status": status,
                "explanation": explanation,
            }
        )
    conn.commit()
    return {
        "status": "pass",
        "scored_count": len(scored),
        "source_ids": list(scoped_sources),
        "candidate_types": list(requested_types),
        "max_age_days": normalized_max_age_days,
        "scored": scored,
    }
