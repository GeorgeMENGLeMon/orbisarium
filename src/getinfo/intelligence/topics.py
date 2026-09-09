from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from getinfo.collectors.common import trim_text
from getinfo.utils import append_jsonl, utc_now

TOPIC_LABELS = {
    "topic_agent_runtime": "Agent Runtime",
    "topic_kernel_design_autoresearch": "Kernel Design AutoResearch",
    "topic_ai_for_science": "AI for Science",
    "topic_formal_reasoning": "Formal Reasoning",
    "topic_research_workflow": "Research Workflow",
    "topic_human_loop_artifacts": "Human-in-the-loop Artifacts",
    "topic_safety_runtime": "Safety Runtime",
    "topic_developer_platforms": "Developer Platforms",
    "topic_ai_capital": "AI Capital",
    "topic_ai_infra": "AI Infrastructure",
    "topic_learning_path": "Learning Path",
    "topic_lab_survey": "Lab Survey",
    "topic_ai_research_methods": "AI Research Methods",
    "topic_personal_research_queue": "Personal Research Queue",
    "topic_people_labs": "People and Labs",
    "topic_policy_finance": "Policy and Finance",
    "topic_community_signals": "Community Signals",
}


def select_active_topics_by_ids(
    conn: sqlite3.Connection,
    topic_ids: tuple[str, ...] | list[str],
) -> list[dict[str, Any]]:
    """Return requested active topics in caller order with research aggregates."""

    requested = list(dict.fromkeys(str(item) for item in topic_ids if str(item).strip()))
    if not requested:
        return []
    placeholders = ",".join("?" for _ in requested)
    rows = conn.execute(
        f"""
        SELECT
          rt.id,
          rt.title,
          COUNT(te.id) AS evidence_count,
          AVG(te.strength) AS avg_strength,
          SUM(CASE WHEN te.layer = 'fact' THEN 1 ELSE 0 END) AS fact_count,
          SUM(CASE WHEN te.layer = 'commentary' THEN 1 ELSE 0 END) AS commentary_count,
          SUM(CASE WHEN te.privacy_level != 'public' THEN 1 ELSE 0 END) AS private_count
        FROM research_topics rt
        JOIN topic_evidence te ON te.topic_id = rt.id
        WHERE rt.status = 'active'
          AND te.evidence_type != 'source_candidate'
          AND rt.id IN ({placeholders})
        GROUP BY rt.id, rt.title
        """,
        requested,
    ).fetchall()
    by_id = {str(row["id"]): dict(row) for row in rows}
    return [by_id[topic_id] for topic_id in requested if topic_id in by_id]


def _digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:size]


def _loads(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _parse_event_date(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return datetime.now(UTC).strftime("%Y-%m-%d")
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC).strftime("%Y-%m-%d")
    except ValueError:
        pass
    match = re.search(r"(20\d{2})[-/](\d{2})[-/](\d{2})", text)
    if match:
        return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"
    return text[:10]


def _has_any(text: str, tokens: tuple[str, ...]) -> bool:
    for token in tokens:
        escaped = re.escape(token)
        if re.search(rf"(?<![a-z0-9]){escaped}(?![a-z0-9])", text):
            return True
    return False


def _is_agent_runtime_topic(lowered: str) -> bool:
    return _has_any(
        lowered,
        (
            "agent runtime",
            "agentic workflow",
            "agentic coding",
            "coding agent",
            "cloud agent",
            "tool-calling agent",
            "tool calling agent",
            "tool-use agent",
            "tool use agent",
            "policy-adherent tool-calling",
            "computer use",
            "planner",
            "multi-agent",
            "workflow",
            "runtime",
        ),
    )


def _is_safety_runtime_topic(lowered: str) -> bool:
    return _has_any(lowered, ("transparency", "interpretability", "misalignment", "misuse", "debugging", "safety"))


def _is_ai_for_science_topic(lowered: str) -> bool:
    return _has_any(
        lowered,
        (
            "scientific",
            "science",
            "biology",
            "biomedical",
            "clinical",
            "chemistry",
            "drug",
            "protein",
            "lab",
            "ontology",
            "metadata",
        ),
    )


def _is_formal_reasoning_topic(lowered: str) -> bool:
    return _has_any(lowered, ("proof", "theorem", "formal", "lemma", "lean", "isabelle")) or (
        "reasoning" in lowered and _has_any(lowered, ("math", "mathematical", "proof", "theorem", "formal"))
    )


def _is_research_workflow_topic(lowered: str) -> bool:
    return _has_any(
        lowered,
        (
            "research workflow",
            "workflow artifact",
            "reproducibility",
            "reproducible",
            "replication",
            "benchmark suite",
            "leaderboard",
            "evaluation protocol",
            "dataset curation",
            "github repo",
            "code repository",
            "open-source implementation",
            "papers with code",
        ),
    )


def _is_developer_platform_topic(lowered: str) -> bool:
    return _has_any(lowered, ("developer", "api", "platform", "cloud", "release", "changelog"))


def _is_ai_capital_topic(lowered: str) -> bool:
    return _has_any(lowered, ("nvidia", "market", "stock", "rate", "crypto", "semiconductor", "capital"))


def _is_ai_infra_topic(lowered: str) -> bool:
    return _has_any(lowered, ("gpu", "inference", "serving", "memory", "latency", "datacenter"))


def _topic_supported_by_text(topic_id: str, lowered: str) -> bool:
    if topic_id == "topic_agent_runtime":
        return _is_agent_runtime_topic(lowered)
    if topic_id == "topic_safety_runtime":
        return _is_safety_runtime_topic(lowered)
    if topic_id == "topic_ai_for_science":
        return _is_ai_for_science_topic(lowered)
    if topic_id == "topic_formal_reasoning":
        return _is_formal_reasoning_topic(lowered)
    if topic_id == "topic_research_workflow":
        return _is_research_workflow_topic(lowered)
    if topic_id == "topic_developer_platforms":
        return _is_developer_platform_topic(lowered)
    if topic_id == "topic_ai_capital":
        return _is_ai_capital_topic(lowered)
    if topic_id == "topic_ai_infra":
        return _is_ai_infra_topic(lowered)
    return True


def _fallback_topic_for_source(source_type: str) -> str:
    source_type = source_type.lower()
    if source_type in {"paper", "paper_index", "arxiv", "openalex"}:
        return "topic_ai_research_methods"
    if source_type == "market_data":
        return "topic_ai_capital"
    if source_type == "finance_policy":
        return "topic_policy_finance"
    if source_type in {"developer_platform", "developer_events", "developer_qna"}:
        return "topic_developer_platforms"
    if source_type == "personal_collection":
        return "topic_personal_research_queue"
    if source_type in {"personal_homepage", "personal_blog", "university_lab_news"}:
        return "topic_people_labs"
    if source_type in {"community_search", "community_forum"}:
        return "topic_community_signals"
    if source_type in {"official_blog", "research_page"}:
        return "topic_ai_for_science"
    return "topic_ai_research_methods"


def infer_topic_ids(text: str, *, source_type: str = "") -> list[str]:
    lowered = text.lower()
    topics: list[str] = []
    if _is_agent_runtime_topic(lowered):
        topics.append("topic_agent_runtime")
    if _is_safety_runtime_topic(lowered):
        topics.append("topic_safety_runtime")
    if _is_ai_for_science_topic(lowered):
        topics.append("topic_ai_for_science")
    if _is_formal_reasoning_topic(lowered):
        topics.append("topic_formal_reasoning")
    if _is_research_workflow_topic(lowered):
        topics.append("topic_research_workflow")
    if _has_any(lowered, ("html", "artifact", "visual", "human", "dashboard", "interface")):
        topics.append("topic_human_loop_artifacts")
    if _is_developer_platform_topic(lowered):
        topics.append("topic_developer_platforms")
    if _is_ai_capital_topic(lowered):
        topics.append("topic_ai_capital")
    if _is_ai_infra_topic(lowered):
        topics.append("topic_ai_infra")
    return list(dict.fromkeys(topics)) or [_fallback_topic_for_source(source_type)]


def refine_topic_ids(topic_ids: list[str], text: str, *, source_type: str = "") -> list[str]:
    lowered = text.lower()
    filtered = [
        topic_id
        for topic_id in dict.fromkeys(str(topic_id) for topic_id in topic_ids if str(topic_id).startswith("topic_"))
        if _topic_supported_by_text(topic_id, lowered)
    ]
    return filtered or infer_topic_ids(text, source_type=source_type)


def _ensure_topic(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    title: str | None = None,
    priority: str | None = None,
    raw: dict[str, Any] | None = None,
    main_window_days: int = 30,
    deep_window_days: int = 90,
    extended_window_days: int = 150,
) -> None:
    now = utc_now()
    conn.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, main_window_days, deep_window_days, extended_window_days,
           raw_json, created_at, updated_at)
        VALUES (?, ?, 'active', ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          title=COALESCE(NULLIF(?, ''), research_topics.title),
          priority=COALESCE(excluded.priority, research_topics.priority),
          main_window_days=excluded.main_window_days,
          deep_window_days=excluded.deep_window_days,
          extended_window_days=excluded.extended_window_days,
          raw_json=excluded.raw_json,
          updated_at=excluded.updated_at
        """,
        (
            topic_id,
            title or TOPIC_LABELS.get(topic_id, topic_id.replace("topic_", "").replace("_", " ").title()),
            priority,
            main_window_days,
            deep_window_days,
            extended_window_days,
            json.dumps(raw or {"seed": "topic_assignment"}, ensure_ascii=False, sort_keys=True),
            now,
            now,
            str(title or "").strip(),
        ),
    )


def _privacy_level(source_platform: str, normalized: dict[str, Any], provenance: dict[str, Any]) -> str:
    if normalized.get("privacy_level"):
        return str(normalized["privacy_level"])
    if provenance.get("privacy_level"):
        return str(provenance["privacy_level"])
    if source_platform == "zhihu":
        return "private_personalized"
    return "public"


def _evidence_layer(normalized: dict[str, Any], source_platform: str) -> str:
    if normalized.get("commentary_source") or source_platform in {"x", "hacker_news", "discourse", "v2ex"}:
        return "commentary"
    if normalized.get("privacy_level") == "private_personalized" or source_platform == "zhihu":
        return "commentary"
    return "fact"


def _upsert_topic_evidence(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    normalized_event_id: str,
    source_id: str | None,
    source_url: str | None,
    strength: float,
    layer: str,
    privacy_level: str,
    raw: dict[str, Any],
) -> None:
    evidence_id = f"topic_ev_{_digest(topic_id, normalized_event_id)}"
    conn.execute(
        """
        INSERT INTO topic_evidence
          (id, topic_id, evidence_type, ref_id, source_id, evidence_url, strength,
           layer, privacy_level, observed_at, raw_json)
        VALUES (?, ?, 'normalized_event', ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, evidence_type, ref_id) DO UPDATE SET
          source_id=excluded.source_id,
          evidence_url=excluded.evidence_url,
          strength=MAX(topic_evidence.strength, excluded.strength),
          layer=excluded.layer,
          privacy_level=excluded.privacy_level,
          observed_at=excluded.observed_at,
          raw_json=excluded.raw_json
        """,
        (
            evidence_id,
            topic_id,
            normalized_event_id,
            source_id,
            source_url,
            strength,
            layer,
            privacy_level,
            utc_now(),
            json.dumps(raw, ensure_ascii=False, sort_keys=True),
        ),
    )


def _upsert_timeline_point(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    event_date: str,
    title: str,
    ref_id: str | None,
    source_url: str | None,
    layer: str,
    importance: float,
    raw: dict[str, Any],
) -> None:
    timeline_id = f"topic_tl_{_digest(topic_id, event_date, title, ref_id)}"
    conn.execute(
        """
        INSERT INTO topic_timeline
          (id, topic_id, event_date, title, ref_id, source_url, layer, importance, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, event_date, title, ref_id) DO UPDATE SET
          source_url=excluded.source_url,
          layer=excluded.layer,
          importance=MAX(topic_timeline.importance, excluded.importance),
          raw_json=excluded.raw_json
        """,
        (
            timeline_id,
            topic_id,
            event_date,
            trim_text(title, 260),
            ref_id,
            source_url,
            layer,
            importance,
            json.dumps(raw, ensure_ascii=False, sort_keys=True),
        ),
    )


def _cleanup_stale_topic_assignments(
    conn: sqlite3.Connection,
    *,
    trace_path: Path,
    source_ids: tuple[str, ...] | None = None,
) -> int:
    cleanup_count = _cleanup_internal_synthesis_assignments(
        conn,
        trace_path=trace_path,
    )
    scoped_sources = tuple(dict.fromkeys(str(item) for item in (source_ids or ()) if str(item)))
    source_filter = ""
    params: tuple[str, ...] = ()
    if scoped_sources:
        source_filter = f"AND re.source_id IN ({','.join('?' for _ in scoped_sources)})"
        params = scoped_sources
    rows = conn.execute(
        f"""
        SELECT DISTINCT
          ne.id AS normalized_event_id,
          ne.normalized_json,
          re.source_id,
          re.url AS source_url,
          s.type AS source_type
        FROM topic_evidence te
        JOIN normalized_events ne ON ne.id = te.ref_id
        JOIN raw_events re ON re.id = ne.raw_event_id
        LEFT JOIN sources s ON s.id = re.source_id
        WHERE te.evidence_type = 'normalized_event'
          {source_filter}
        """,
        params,
    ).fetchall()
    for row in rows:
        normalized = _loads(row["normalized_json"])
        text = f"{normalized.get('title') or ''} {normalized.get('summary') or ''}"
        source_type = str(row["source_type"] or "")
        normalized_event_id = str(row["normalized_event_id"])
        if _is_internal_synthesis_event(
            normalized,
            source_url=str(row["source_url"] or ""),
            source_type=source_type,
        ):
            cur = conn.execute(
                "DELETE FROM topic_evidence WHERE evidence_type = 'normalized_event' AND ref_id = ?",
                (normalized_event_id,),
            )
            timeline_cur = conn.execute("DELETE FROM topic_timeline WHERE ref_id = ?", (normalized_event_id,))
            cleanup_count += int(cur.rowcount or 0) + int(timeline_cur.rowcount or 0)
            continue
        explicit_topic_ids = [
            str(topic_id)
            for topic_id in normalized.get("topic_ids", [])
            if str(topic_id).startswith("topic_")
        ]
        topic_assignment_mode = str(
            normalized.get("topic_assignment_mode") or ""
        ).strip().lower()
        topic_ids = (
            list(dict.fromkeys(explicit_topic_ids))
            if topic_assignment_mode == "pinned" and explicit_topic_ids
            else refine_topic_ids(explicit_topic_ids, text, source_type=source_type)
        )
        placeholders = ",".join("?" for _topic_id in topic_ids)
        if not placeholders:
            continue
        cur = conn.execute(
            f"""
            DELETE FROM topic_evidence
            WHERE evidence_type = 'normalized_event'
              AND ref_id = ?
              AND topic_id NOT IN ({placeholders})
              AND topic_id NOT LIKE 'topic_record_%'
            """,
            (normalized_event_id, *topic_ids),
        )
        timeline_cur = conn.execute(
            f"""
            DELETE FROM topic_timeline
            WHERE ref_id = ?
              AND topic_id NOT IN ({placeholders})
              AND topic_id NOT LIKE 'topic_record_%'
            """,
            (normalized_event_id, *topic_ids),
        )
        cleanup_count += int(cur.rowcount or 0) + int(timeline_cur.rowcount or 0)
    orphan_cur = conn.execute(
        """
        DELETE FROM topic_timeline
        WHERE ref_id IS NOT NULL
          AND ref_id LIKE 'norm_%'
          AND NOT EXISTS (
            SELECT 1
            FROM topic_evidence te
            WHERE te.evidence_type = 'normalized_event'
              AND te.ref_id = topic_timeline.ref_id
              AND te.topic_id = topic_timeline.topic_id
          )
        """
    )
    cleanup_count += int(orphan_cur.rowcount or 0)
    if cleanup_count:
        append_jsonl(
            trace_path,
            {
                "event": "topic.stale_assignments_cleaned",
                "count": cleanup_count,
                "at": utc_now(),
            },
        )
    return cleanup_count


def _is_internal_synthesis_event(
    normalized: dict[str, Any],
    *,
    source_url: str,
    source_type: str,
) -> bool:
    normalized_source_type = str(normalized.get("source_type") or "").strip().lower()
    url = source_url.strip().lower()
    return bool(
        normalized_source_type == "deep_research_synthesis"
        or source_type.strip().lower() == "deep_research_synthesis"
        or url.startswith("getinfo://exploration-synthesis/")
        or url.startswith("internal://synthesis/")
    )


def _cleanup_internal_synthesis_assignments(
    conn: sqlite3.Connection,
    *,
    trace_path: Path,
) -> int:
    rows = conn.execute(
        """
        SELECT DISTINCT
          ne.id AS normalized_event_id,
          ne.normalized_json,
          re.source_id,
          re.url AS source_url,
          s.type AS source_type
        FROM topic_evidence te
        JOIN normalized_events ne ON ne.id = te.ref_id
        JOIN raw_events re ON re.id = ne.raw_event_id
        LEFT JOIN sources s ON s.id = re.source_id
        WHERE te.evidence_type = 'normalized_event'
        """
    ).fetchall()
    cleanup_count = 0
    for row in rows:
        normalized = _loads(row["normalized_json"])
        if not _is_internal_synthesis_event(
            normalized,
            source_url=str(row["source_url"] or ""),
            source_type=str(row["source_type"] or ""),
        ):
            continue
        normalized_event_id = str(row["normalized_event_id"])
        evidence_cur = conn.execute(
            "DELETE FROM topic_evidence WHERE evidence_type = 'normalized_event' AND ref_id = ?",
            (normalized_event_id,),
        )
        timeline_cur = conn.execute(
            "DELETE FROM topic_timeline WHERE ref_id = ?",
            (normalized_event_id,),
        )
        removed = int(evidence_cur.rowcount or 0) + int(timeline_cur.rowcount or 0)
        cleanup_count += removed
        if removed:
            append_jsonl(
                trace_path,
                {
                    "event": "topic.internal_synthesis_removed",
                    "normalized_event_id": normalized_event_id,
                    "source_id": str(row["source_id"] or ""),
                    "source_url": str(row["source_url"] or ""),
                    "count": removed,
                    "at": utc_now(),
                },
            )
    return cleanup_count


def assign_topics_and_backfill(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    main_window_days: int = 30,
    deep_window_days: int = 90,
    extended_window_days: int = 150,
    max_events: int = 500,
    source_ids: tuple[str, ...] | None = None,
    focus_topic_ids: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    conn.row_factory = sqlite3.Row
    trace_path = artifact_dir / "topic-backfill.jsonl"
    scoped_sources = tuple(dict.fromkeys(str(item) for item in (source_ids or ()) if str(item)))
    focused_topics = tuple(
        dict.fromkeys(str(item) for item in (focus_topic_ids or ()) if str(item).startswith("topic_"))
    )
    stale_cleanup_count = _cleanup_stale_topic_assignments(
        conn,
        trace_path=trace_path,
        source_ids=scoped_sources or None,
    )
    source_filter = ""
    params: list[Any] = [run_id]
    if scoped_sources:
        source_filter = f"AND re.source_id IN ({','.join('?' for _ in scoped_sources)})"
        params.extend(scoped_sources)
    params.append(max_events)
    rows = conn.execute(
        f"""
        SELECT
          ne.id AS normalized_event_id,
          ne.normalized_json,
          re.source_id,
          re.url,
          re.provenance_json,
          re.fetched_at,
          s.platform AS source_platform,
          s.type AS source_type,
          ss.final_score,
          ss.status AS score_status
        FROM normalized_events ne
        JOIN raw_events re ON re.id = ne.raw_event_id
        LEFT JOIN sources s ON s.id = re.source_id
        LEFT JOIN candidate_items ci ON ci.ref_type = 'normalized_event' AND ci.ref_id = ne.id
        LEFT JOIN signal_scores ss ON ss.candidate_id = ci.id AND ss.run_id = ?
        WHERE 1=1
          {source_filter}
        ORDER BY COALESCE(ss.final_score, 0) DESC, re.fetched_at DESC
        LIMIT ?
        """,
        tuple(params),
    ).fetchall()

    topic_ids_seen: set[str] = set()
    evidence_count = 0
    timeline_count = 0
    for row in rows:
        normalized = _loads(row["normalized_json"])
        provenance = _loads(row["provenance_json"])
        text = f"{normalized.get('title') or ''} {normalized.get('summary') or ''}"
        explicit_topic_ids = [
            str(topic_id)
            for topic_id in normalized.get("topic_ids", [])
            if str(topic_id).startswith("topic_")
        ]
        source_type = str(row["source_type"] or "")
        source_id = str(row["source_id"] or "")
        if _is_internal_synthesis_event(
            normalized,
            source_url=str(row["url"] or ""),
            source_type=source_type,
        ):
            conn.execute(
                """
                DELETE FROM topic_evidence
                WHERE evidence_type = 'normalized_event'
                  AND ref_id = ?
                """,
                (row["normalized_event_id"],),
            )
            timeline_cur = conn.execute(
                """
                DELETE FROM topic_timeline
                WHERE ref_id = ?
                """,
                (row["normalized_event_id"],),
            )
            append_jsonl(
                trace_path,
                {
                    "event": "topic.internal_synthesis_skipped",
                    "normalized_event_id": row["normalized_event_id"],
                    "source_id": source_id,
                    "source_type": source_type,
                    "at": utc_now(),
                },
            )
            continue
        topic_assignment_mode = str(
            normalized.get("topic_assignment_mode") or ""
        ).strip().lower()
        topic_ids = (
            list(dict.fromkeys(explicit_topic_ids))
            if topic_assignment_mode == "pinned" and explicit_topic_ids
            else refine_topic_ids(explicit_topic_ids, text, source_type=source_type)
        )
        topic_ids = list(dict.fromkeys([*topic_ids, *focused_topics]))
        placeholders = ",".join("?" for _topic_id in topic_ids)
        if placeholders:
            conn.execute(
                f"""
                DELETE FROM topic_evidence
                WHERE evidence_type = 'normalized_event'
                  AND ref_id = ?
                  AND topic_id NOT IN ({placeholders})
                  AND topic_id NOT LIKE 'topic_record_%'
                """,
                (row["normalized_event_id"], *topic_ids),
            )
            timeline_cur = conn.execute(
                f"""
                DELETE FROM topic_timeline
                WHERE ref_id = ?
                  AND topic_id NOT IN ({placeholders})
                  AND topic_id NOT LIKE 'topic_record_%'
                """,
                (row["normalized_event_id"], *topic_ids),
            )
        source_platform = str(row["source_platform"] or "")
        layer = _evidence_layer(normalized, source_platform)
        privacy = _privacy_level(source_platform, normalized, provenance)
        strength = float(row["final_score"] or 50.0)
        try:
            research_priority = float(normalized.get("research_priority"))
        except (TypeError, ValueError):
            research_priority = 0.0
        if normalized.get("user_curated") and research_priority:
            strength = max(strength, max(0.0, min(100.0, research_priority)))
        event_date = _parse_event_date(normalized.get("published_at") or row["fetched_at"])
        for topic_id in topic_ids:
            topic_ids_seen.add(topic_id)
            record_title = (
                str(normalized.get("title") or "").strip()
                if topic_id.startswith("topic_record_")
                and topic_id in explicit_topic_ids
                else None
            )
            _ensure_topic(
                conn,
                topic_id=topic_id,
                title=record_title,
                priority=normalized.get("priority"),
                main_window_days=main_window_days,
                deep_window_days=deep_window_days,
                extended_window_days=extended_window_days,
                raw={"source": "assign_topics_and_backfill", "example_title": normalized.get("title")},
            )
            _upsert_topic_evidence(
                conn,
                topic_id=topic_id,
                normalized_event_id=row["normalized_event_id"],
                source_id=row["source_id"],
                source_url=row["url"],
                strength=strength,
                layer=layer,
                privacy_level=privacy,
                raw={
                    "normalized": normalized,
                    "provenance": provenance,
                    "score_status": row["score_status"],
                    "research_attention_priority": research_priority,
                },
            )
            evidence_count += 1
            _upsert_timeline_point(
                conn,
                topic_id=topic_id,
                event_date=event_date,
                title=str(normalized.get("title") or row["normalized_event_id"]),
                ref_id=row["normalized_event_id"],
                source_url=row["url"],
                layer=layer,
                importance=strength,
                raw={"kind": "current_or_collected_event", "source_id": row["source_id"]},
            )
            timeline_count += 1
            history = normalized.get("history")
            if isinstance(history, list):
                for point in history:
                    if not isinstance(point, dict):
                        continue
                    history_title = str(point.get("title") or normalized.get("title") or "History point")
                    history_url = str(point.get("url") or row["url"] or "")
                    _upsert_timeline_point(
                        conn,
                        topic_id=topic_id,
                        event_date=_parse_event_date(point.get("date") or point.get("published_at")),
                        title=history_title,
                        ref_id=row["normalized_event_id"],
                        source_url=history_url,
                        layer=layer,
                        importance=max(45.0, strength - 10.0),
                        raw={"kind": "normalized_history_point", "parent_event_id": row["normalized_event_id"]},
                    )
                    timeline_count += 1

    conn.commit()
    result = {
        "status": "pass",
        "topic_count": len(topic_ids_seen),
        "evidence_count": evidence_count,
        "timeline_count": timeline_count,
        "topic_ids": sorted(topic_ids_seen),
        "stale_cleanup_count": stale_cleanup_count,
        "selected_event_count": len(rows),
        "source_ids": list(scoped_sources),
        "focus_topic_ids": list(focused_topics),
    }
    append_jsonl(trace_path, {"event": "topic_backfill.completed", **result, "at": utc_now()})
    return result
