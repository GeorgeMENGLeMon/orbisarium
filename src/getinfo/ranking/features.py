from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class FeatureSet:
    features: dict[str, float]
    noise_penalty: float
    explanation: str


def _loads(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _clamp(value: float, low: float = 0, high: float = 1) -> float:
    return max(low, min(high, value))


def _source_for_candidate(conn: sqlite3.Connection, candidate: dict[str, Any]) -> dict[str, Any] | None:
    evidence = _loads(candidate["evidence_json"])
    source_id = evidence.get("source_id")
    if candidate["ref_type"] == "source":
        source_id = candidate["ref_id"]
    if not source_id:
        return None
    row = conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
    return dict(row) if row else None


def _source_type_score(source_type: str | None, platform: str | None) -> float:
    source_type = source_type or ""
    platform = platform or ""
    if source_type in {"personal_collection", "openapi_search", "openapi_global_search", "openapi_hot_list"} or platform == "zhihu":
        return 0.4
    if source_type in {"official_blog", "research_page", "publication_page", "lab_news"}:
        return 0.92
    if source_type in {"official_docs", "developer_events"}:
        return 0.84
    if source_type in {"developer_platform", "finance_policy"}:
        return 0.78
    if source_type in {"market_data", "market_quote", "market_dashboard"} or platform in {"yahoo_finance", "market"}:
        return 0.82
    if source_type == "prediction_market":
        return 0.68
    if source_type in {"paper_index", "paper", "benchmark_page", "dataset_page"}:
        return 0.88
    if source_type in {"github_repo", "github_org"} or platform == "github":
        return 0.8
    if source_type == "personal_blog" or platform == "blog":
        return 0.76
    if source_type in {"personal_x", "x_official"} or platform == "x":
        return 0.55
    return 0.45


def _status_adjustment(status: str | None) -> float:
    return {"active": 0.08, "probation": 0, "candidate": -0.12, "paused": -0.3}.get(
        status or "", -0.05
    )


def _person_weight(conn: sqlite3.Connection, source: dict[str, Any] | None) -> float:
    if not source or not source.get("parent_person_id"):
        return 0.35
    row = conn.execute(
        "SELECT priority, trust_score FROM people WHERE id = ?",
        (source["parent_person_id"],),
    ).fetchone()
    if not row:
        return 0.4
    priority = row["priority"]
    trust = row["trust_score"] or 5
    base = {"p0": 0.92, "p1": 0.76, "p2": 0.58}.get(priority, trust / 10)
    return _clamp(max(base, trust / 10))


def _event_person_weight(conn: sqlite3.Connection, candidate: dict[str, Any]) -> float | None:
    if candidate["ref_type"] != "normalized_event":
        return None
    rows = conn.execute(
        """
        SELECT p.priority, p.trust_score
        FROM event_entities ee
        JOIN people p ON p.id = ee.entity_id
        WHERE ee.event_id = ?
        """,
        (candidate["ref_id"],),
    ).fetchall()
    if not rows:
        return None
    best = 0.35
    for row in rows:
        priority = row["priority"]
        trust = row["trust_score"] or 5
        best = max(best, {"p0": 0.95, "p1": 0.8, "p2": 0.62}.get(priority, trust / 10))
    return _clamp(best)


def _graph_signal(conn: sqlite3.Connection, candidate: dict[str, Any], source: dict[str, Any] | None) -> float:
    if candidate["ref_type"] == "entity_edge":
        return 0.72
    if source and source.get("parent_person_id"):
        rows = conn.execute(
            """
            SELECT COUNT(*) FROM person_edges
            WHERE from_person_id = ? OR to_person_id = ?
            """,
            (source["parent_person_id"], source["parent_person_id"]),
        ).fetchone()
        return _clamp(0.28 + (rows[0] if rows else 0) * 0.08)
    if candidate["ref_type"] == "normalized_event":
        if source and source.get("type") in {"market_data", "market_quote", "market_dashboard"}:
            return 0.5
        rows = conn.execute(
            "SELECT COUNT(*) FROM event_entities WHERE event_id = ?",
            (candidate["ref_id"],),
        ).fetchone()
        linked = rows[0] if rows else 0
        people_rows = conn.execute(
            """
            SELECT COUNT(*)
            FROM event_entities ee
            JOIN people p ON p.id = ee.entity_id
            WHERE ee.event_id = ?
            """,
            (candidate["ref_id"],),
        ).fetchone()
        linked_people = people_rows[0] if people_rows else 0
        return _clamp(linked * 0.18 + linked_people * 0.14)
    return 0.2


def _keyword_score(text: str, keywords: tuple[str, ...]) -> float:
    lowered = text.lower()
    hits = sum(1 for keyword in keywords if keyword in lowered)
    return _clamp(hits / 3)


def _evidence_text(candidate: dict[str, Any], source: dict[str, Any] | None) -> str:
    evidence = _loads(candidate["evidence_json"])
    parts = [candidate["candidate_type"], candidate["ref_type"]]
    if candidate["ref_type"] == "normalized_event":
        normalized = evidence.get("normalized")
        if isinstance(normalized, dict):
            parts.append(json.dumps(normalized, ensure_ascii=False))
        parts.extend(str(evidence.get(key) or "") for key in ("title", "url"))
    else:
        parts.append(json.dumps(evidence, ensure_ascii=False))
    # Source metadata already has independent trust/person/graph features. Mixing
    # profile tags into event text lets prestige manufacture research keywords.
    if source and candidate["ref_type"] != "normalized_event":
        parts.append(json.dumps(source, ensure_ascii=False))
    return " ".join(parts)


def _cross_validation(conn: sqlite3.Connection, candidate: dict[str, Any], source: dict[str, Any] | None) -> float:
    evidence = _loads(candidate["evidence_json"])
    if candidate["ref_type"] == "normalized_event":
        if source and source.get("type") in {"market_data", "market_quote", "market_dashboard"}:
            return 0.65
        row = conn.execute(
            """
            SELECT COUNT(DISTINCT re.source_id)
            FROM normalized_events ne
            JOIN raw_events re ON re.id = ne.raw_event_id
            WHERE ne.fingerprint = (
              SELECT fingerprint FROM normalized_events WHERE id = ?
            )
            """,
            (candidate["ref_id"],),
        ).fetchone()
        count = row[0] if row else 1
        base = 0.25 + max(0, count - 1) * 0.3
        normalized = evidence.get("normalized", {})
        history_count = len(normalized.get("history", [])) if isinstance(normalized, dict) else 0
        org_count = len(normalized.get("org_ids", [])) if isinstance(normalized, dict) else 0
        if source and source.get("type") in {"official_blog", "research_page", "publication_page", "lab_news"}:
            base += min(0.3, history_count * 0.12)
            if org_count:
                base += 0.05
        people_count = conn.execute(
            """
            SELECT COUNT(*)
            FROM event_entities ee
            JOIN people p ON p.id = ee.entity_id
            WHERE ee.event_id = ?
            """,
            (candidate["ref_id"],),
        ).fetchone()
        if people_count and people_count[0]:
            base += min(0.16, people_count[0] * 0.05)
        return _clamp(base)
    if source and source.get("platform") == "x":
        return 0.25
    return 0.55


def _noise_penalty(conn: sqlite3.Connection, candidate: dict[str, Any], source: dict[str, Any] | None) -> float:
    penalty = 0.0
    if source:
        health = conn.execute(
            "SELECT failure_count, success_count FROM source_health WHERE source_id = ?",
            (source["id"],),
        ).fetchone()
        if health:
            total = (health["failure_count"] or 0) + (health["success_count"] or 0)
            if total:
                penalty += 12 * ((health["failure_count"] or 0) / total)
        noisy = conn.execute(
            """
            SELECT COUNT(*) FROM user_feedback
            WHERE target_type = 'source'
              AND target_id = ?
              AND feedback_type IN ('too_noisy', 'ignore_source')
            """,
            (source["id"],),
        ).fetchone()
        penalty += min(10, (noisy[0] if noisy else 0) * 3)
    negative = conn.execute(
        """
        SELECT COUNT(*) FROM user_feedback
        WHERE target_type = 'candidate'
          AND target_id = ?
          AND feedback_type IN ('not_useful', 'too_noisy')
        """,
        (candidate["id"],),
    ).fetchone()
    penalty += min(8, (negative[0] if negative else 0) * 2)
    return min(25, penalty)


def extract_features(conn: sqlite3.Connection, candidate: dict[str, Any]) -> FeatureSet:
    conn.row_factory = sqlite3.Row
    source = _source_for_candidate(conn, candidate)
    text = _evidence_text(candidate, source)
    evidence_count = max(1, candidate["evidence_count"] or 1)
    novelty = _clamp(1 / math.sqrt(evidence_count))
    source_trust = _clamp(
        _source_type_score(
            source.get("type") if source else None,
            source.get("platform") if source else None,
        )
        + _status_adjustment(source.get("status") if source else candidate.get("status"))
    )
    person_weight = _event_person_weight(conn, candidate) or _person_weight(conn, source)
    graph_signal = _graph_signal(conn, candidate, source)
    research_value = max(
        _keyword_score(
            text,
            (
                "paper",
                "arxiv",
                "benchmark",
                "dataset",
                "github",
                "repo",
                "model",
                "eval",
                "research",
                "lab",
            ),
        ),
        0.75 if candidate["candidate_type"] in {"publication", "project", "edge"} else 0,
    )
    if source and source.get("type") in {"market_data", "market_quote", "market_dashboard"}:
        research_value = max(research_value, 0.72)
    learning_value = _keyword_score(
        text,
        (
            "agent",
            "codex",
            "claude code",
            "harness",
            "skill",
            "workflow",
            "interpretability",
            "rl",
            "multimodal",
        ),
    )
    if source and source.get("type") in {"market_data", "market_quote", "market_dashboard"}:
        learning_value = max(learning_value, 0.55)
    actionability = _keyword_score(
        text,
        (
            "code",
            "github",
            "release",
            "tutorial",
            "course",
            "example",
            "tool",
            "api",
            "apply",
            "application",
            "deadline",
            "register",
            "grant",
            "credit",
            "competition",
            "challenge",
            "hackathon",
            "student",
            "scholarship",
            "fellowship",
            "opportunity",
            "opportunity_watch",
        ),
    )
    if source and source.get("type") in {"market_data", "market_quote", "market_dashboard"}:
        actionability = max(actionability, 0.45)
    cross_validation = _cross_validation(conn, candidate, source)
    recency = 1.0
    features = {
        "novelty": novelty,
        "source_trust": source_trust,
        "person_weight": person_weight,
        "graph_signal": graph_signal,
        "research_value": research_value,
        "learning_value": learning_value,
        "actionability": actionability,
        "cross_validation": cross_validation,
        "recency": recency,
    }
    source_label = source["id"] if source else "unknown_source"
    explanation = (
        f"{candidate['candidate_type']} from {source_label}: "
        f"trust={source_trust:.2f}, research={research_value:.2f}, graph={graph_signal:.2f}"
    )
    return FeatureSet(features=features, noise_penalty=_noise_penalty(conn, candidate, source), explanation=explanation)
