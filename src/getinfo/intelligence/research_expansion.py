from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import urllib.parse
from pathlib import Path
from typing import Any

from getinfo.collectors.common import trim_text
from getinfo.intelligence.ai_agents import run_quality_checked_ai_agent
from getinfo.intelligence.agent_quality_loop import (
    LIVE_AI_SUCCESS_STATUSES,
    classify_formal_agent_output,
    load_accepted_primary_agent_receipts,
)
from getinfo.intelligence.corporate_lab_strategy import build_corporate_lab_strategy
from getinfo.intelligence.topics import select_active_topics_by_ids
from getinfo.utils import append_jsonl, utc_now

RESEARCH_EXPANSION_LANES = (
    "contextual_excavation_gate_agent",
    "lab_strategy_agent",
    "paper_lineage_agent",
    "reproduction_planner_agent",
    "insight_mining_agent",
    "exploration_planner_agent",
    "deep_loop_critique_agent",
    "deep_loop_synthesis_agent",
)
SEMANTIC_REVIEW_LANES = {"deep_loop_critique_agent", "deep_loop_synthesis_agent"}
RESEARCH_EXPANSION_CHECKPOINT_VERSION = "accepted-prior-and-evidence-v3"

_EXACT_URL_RE = re.compile(r"https?://[^\s<>\]\[)]+", re.I)
_NAMED_DOCUMENT_RE = re.compile(
    r"(?<![A-Za-z0-9_.-])(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\."
    r"(?:md|markdown|txt|rst|json|jsonl|ya?ml|toml|pdf|html?|ipynb|py|sh|sql)"
    r"(?![A-Za-z0-9_.-])",
    re.I,
)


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


def _ordered_unique(values: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        clean = value.strip().rstrip(".,;:")
        key = clean.casefold()
        if clean and key not in seen:
            seen.add(key)
            ordered.append(clean)
    return ordered


def _atomic_evidence_targets(task: dict[str, Any]) -> list[str]:
    existing = task.get("evidence_targets")
    if isinstance(existing, list):
        targets = _ordered_unique([str(item) for item in existing if str(item).strip()])
        if targets:
            return targets
    query = str(task.get("query") or "")
    exact_urls = _ordered_unique(_EXACT_URL_RE.findall(query))
    named_documents = _ordered_unique(_NAMED_DOCUMENT_RE.findall(query))
    return _ordered_unique([*exact_urls, *named_documents])


def _atomic_target_tokens(targets: list[str], *, query: str) -> list[str]:
    """Compile human evidence descriptions into stable machine identities.

    The planner may describe a single paper with both its ``abs`` and ``pdf``
    URLs, or wrap a repository path in prose.  Atomic acceptance must count the
    underlying evidence product once instead of requiring every wording to
    appear verbatim in a captured document.
    """

    candidates = targets or _ordered_unique(
        [*_EXACT_URL_RE.findall(query), *_NAMED_DOCUMENT_RE.findall(query)]
    )
    has_named_documents = any(_NAMED_DOCUMENT_RE.search(str(item or "")) for item in candidates)
    tokens: list[str] = []
    for candidate in candidates:
        text = str(candidate or "").strip()
        if not text:
            continue
        arxiv_match = re.search(
            r"(?:arxiv\.org/(?:abs|pdf|html)/)(\d{4}\.\d{4,5}(?:v\d+)?)",
            text,
            flags=re.I,
        )
        if arxiv_match:
            tokens.append(arxiv_match.group(1))
            continue
        named_documents = _NAMED_DOCUMENT_RE.findall(text)
        if named_documents:
            tokens.extend(named_documents)
            continue
        url_match = _EXACT_URL_RE.search(text)
        if not url_match:
            continue
        url = url_match.group(0).rstrip(".,;:")
        parsed = urllib.parse.urlsplit(url)
        host = (parsed.hostname or "").casefold()
        path = parsed.path.rstrip("/")
        # A GitHub repository URL is a container needed for direct hydration,
        # not a separately readable evidence product.
        if (
            host == "github.com"
            and len([part for part in path.split("/") if part]) <= 2
            and has_named_documents
        ):
            continue
        tokens.append(url)
    return _ordered_unique(tokens)


def _normalize_exploration_task_contract(task: dict[str, Any]) -> dict[str, Any]:
    """Compile a broad research prompt into one auditable evidence product.

    Adjacent questions remain useful, but they must become child tasks instead
    of silently expanding the completion boundary of the current task.
    """

    normalized = dict(task)
    targets = _atomic_evidence_targets(normalized)
    target_tokens = _atomic_target_tokens(
        targets,
        query=str(normalized.get("query") or ""),
    )
    task_type = str(normalized.get("task_type") or "evidence_retrieval")
    target_label = ", ".join(targets) if targets else str(normalized.get("query") or task_type)
    success_criteria = normalized.get("success_criteria")
    if not isinstance(success_criteria, list) or not any(str(item).strip() for item in success_criteria):
        success_criteria = [
            (
                f"Capture readable primary-source content for every declared evidence target: {target_label}."
                if targets
                else f"Capture at least one readable primary evidence product for: {target_label}."
            ),
            "Return an evidence-linked synthesis limited to this task's declared target product.",
        ]
    non_goals = normalized.get("non_goals")
    if not isinstance(non_goals, list):
        non_goals = []
    non_goals = _ordered_unique(
        [
            *[str(item) for item in non_goals if str(item).strip()],
            (
                "Do not investigate repository history, commits, releases, issues, downstream adoption, "
                "or unrelated experiments unless each is queued as a separate task."
            ),
            (
                "Do not treat adjacent unresolved questions as blockers for this evidence product; "
                "emit each one as a bounded child task."
            ),
        ]
    )
    acceptance = normalized.get("atomic_acceptance")
    acceptance = dict(acceptance) if isinstance(acceptance, dict) else {}
    acceptance.setdefault("required_target_tokens", target_tokens)
    acceptance.setdefault("minimum_target_matches", len(target_tokens) if target_tokens else 0)
    acceptance.setdefault("minimum_document_chars", 120)
    acceptance.setdefault("minimum_distinct_urls", max(1, len(target_tokens)))
    spec = normalized.get("research_task_spec")
    spec = dict(spec) if isinstance(spec, dict) else {}
    provider_hints = spec.get("provider_hints")
    provider_hints = list(provider_hints) if isinstance(provider_hints, list) else []
    target_text = " ".join([*targets, str(normalized.get("query") or "")]).casefold()
    if "github.com" in target_text or any("/" in target and not target.startswith("http") for target in targets):
        provider_hints.append("github_repos")
    if "arxiv" in target_text:
        provider_hints.extend(["arxiv_api", "openalex"])
    spec["provider_hints"] = _ordered_unique([str(item) for item in provider_hints])
    spec.setdefault("evidence_expectations", [])
    spec.setdefault("output_routes", ["source_documents", "document_chunks", "analysis_artifact"])
    return {
        **normalized,
        "contract_version": "atomic_exploration_v1",
        "objective": str(normalized.get("objective") or normalized.get("rationale") or normalized.get("query") or ""),
        "evidence_targets": targets,
        "required_evidence": targets or ["one readable primary evidence product"],
        "success_criteria": [str(item) for item in success_criteria if str(item).strip()],
        "non_goals": non_goals,
        "atomic_acceptance": acceptance,
        "minimum_independent_sources": int(normalized.get("minimum_independent_sources") or 1),
        "minimum_verified_source_families": int(normalized.get("minimum_verified_source_families") or 1),
        # Atomic evidence products should preserve and surface ordinary source
        # inconsistencies (for example, a typo in a paper's repository URL)
        # without turning a successfully captured primary document into a
        # failed retrieval. High/critical contradictions still block in the
        # investigation completion gate.
        "allow_noncritical_gaps": True,
        "research_task_spec": spec,
    }


def _analysis_run_id(run_id: str) -> str:
    return f"research_expansion_{_digest(run_id)}"


def _round_id(analysis_run_id: str, topic_id: str, lane_id: str) -> str:
    return f"research_expansion_round_{_digest(analysis_run_id, topic_id, lane_id)}"


def _artifact_id(analysis_run_id: str, topic_id: str, lane_id: str) -> str:
    return f"research_expansion_artifact_{_digest(analysis_run_id, topic_id, lane_id)}"


def _hypothesis_id(topic_id: str, title: str) -> str:
    return f"hypothesis_{_digest(topic_id, title)}"


def _task_id(topic_id: str, task_type: str, query: str) -> str:
    return f"explore_{_digest(topic_id, task_type, query)}"


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (table_name,),
        ).fetchone()
        is not None
    )


def _daily_edition_topic_ids(conn: sqlite3.Connection, *, run_id: str | None) -> list[str]:
    if not run_id or not all(
        _table_exists(conn, table)
        for table in ("daily_editions", "daily_edition_items", "topic_evidence")
    ):
        return []
    edition = conn.execute(
        """
        SELECT id
        FROM daily_editions
        WHERE run_id = ?
        ORDER BY
          CASE WHEN product_id = 'ai_daily_brief_obsidian_private' THEN 0 ELSE 1 END,
          created_at DESC,
          id DESC
        LIMIT 1
        """,
        (run_id,),
    ).fetchone()
    if edition is None:
        return []
    rows = conn.execute(
        """
        SELECT te.topic_id,
               MIN(CASE dei.primary_role WHEN 'dossier' THEN 0 ELSE 1 END) AS role_rank,
               MIN(COALESCE(dei.display_rank, 999999)) AS display_rank,
               MAX(dei.editorial_score) AS editorial_score
        FROM daily_edition_items dei
        JOIN topic_evidence te
          ON te.ref_id = dei.normalized_event_id
         AND te.evidence_type = 'normalized_event'
        JOIN research_topics rt
          ON rt.id = te.topic_id
         AND rt.status = 'active'
        WHERE dei.edition_id = ?
          AND dei.primary_role IN ('dossier', 'headline')
        GROUP BY te.topic_id
        ORDER BY role_rank ASC, display_rank ASC, editorial_score DESC, te.topic_id ASC
        """,
        (str(edition[0]),),
    ).fetchall()
    return list(dict.fromkeys(str(row[0]) for row in rows if str(row[0]).strip()))


def _materialize_edition_research_topics(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    limit: int,
) -> list[str]:
    """Create narrow, persistent research objects for the current edition."""
    required_tables = (
        "daily_editions",
        "daily_edition_items",
        "normalized_events",
        "raw_events",
        "sources",
        "research_topics",
        "topic_evidence",
    )
    if limit <= 0 or not all(_table_exists(conn, table) for table in required_tables):
        return []
    edition = conn.execute(
        """
        SELECT id
        FROM daily_editions
        WHERE run_id = ?
        ORDER BY
          CASE WHEN product_id = 'ai_daily_brief_obsidian_private' THEN 0 ELSE 1 END,
          created_at DESC,
          id DESC
        LIMIT 1
        """,
        (run_id,),
    ).fetchone()
    if edition is None:
        return []
    rows = conn.execute(
        """
        SELECT
          dei.normalized_event_id,
          dei.record_key,
          dei.primary_role,
          dei.display_rank,
          dei.editorial_score,
          ne.canonical_url,
          ne.normalized_json,
          re.source_id,
          re.url,
          re.title AS raw_title,
          re.fetched_at,
          re.provenance_json,
          s.platform AS source_platform,
          s.type AS source_type
        FROM daily_edition_items dei
        JOIN normalized_events ne ON ne.id = dei.normalized_event_id
        JOIN raw_events re ON re.id = ne.raw_event_id
        LEFT JOIN sources s ON s.id = re.source_id
        WHERE dei.edition_id = ?
          AND dei.primary_role IN ('dossier', 'headline')
          AND LOWER(COALESCE(s.type, '')) NOT IN
              ('market_data', 'market_quote', 'market_dashboard')
          AND LOWER(COALESCE(s.platform, '')) NOT IN
              ('finance', 'yahoo_finance')
        ORDER BY
          CASE dei.primary_role WHEN 'dossier' THEN 0 ELSE 1 END,
          COALESCE(dei.display_rank, 999999),
          dei.editorial_score DESC,
          dei.normalized_event_id
        LIMIT ?
        """,
        (str(edition[0]), limit),
    ).fetchall()
    now = utc_now()
    topic_ids: list[str] = []
    has_timeline = _table_exists(conn, "topic_timeline")
    for row in rows:
        source_type = str(row["source_type"] or "").strip().lower()
        source_platform = str(row["source_platform"] or "").strip().lower()
        # A quote is supporting evidence for a catalyst, not a standalone
        # research object.  This also protects resumed runs whose edition was
        # produced before the report-level market quality gate existed.
        if source_type in {"market_data", "market_quote", "market_dashboard"} or source_platform in {
            "finance",
            "yahoo_finance",
        }:
            continue
        normalized = _loads(row["normalized_json"])
        provenance = _loads(row["provenance_json"])
        event_id = str(row["normalized_event_id"])
        record_key = str(row["record_key"] or row["canonical_url"] or row["url"] or event_id)
        topic_id = f"topic_record_{_digest(record_key)}"
        title = trim_text(str(normalized.get("title") or row["raw_title"] or event_id), 260)
        source_url = str(row["canonical_url"] or row["url"] or "")
        platform = source_platform
        privacy_level = str(
            normalized.get("privacy_level")
            or provenance.get("privacy_level")
            or ("private_personalized" if platform == "zhihu" else "public")
        )
        layer = (
            "commentary"
            if normalized.get("commentary_source")
            or platform in {"x", "hacker_news", "discourse", "v2ex", "zhihu"}
            else "fact"
        )
        editorial_score = float(row["editorial_score"] or 0.0)
        strength = editorial_score * 100.0 if editorial_score <= 1.0 else editorial_score
        strength = max(0.0, min(100.0, strength))
        topic_raw = {
            "scope": "edition_record",
            "origin_run_id": run_id,
            "normalized_event_id": event_id,
            "record_key": record_key,
            "primary_role": str(row["primary_role"]),
            "source_type": str(row["source_type"] or ""),
            "source_url": source_url,
        }
        conn.execute(
            """
            INSERT INTO research_topics
              (id, title, status, priority, main_window_days, deep_window_days,
               extended_window_days, raw_json, created_at, updated_at)
            VALUES (?, ?, 'active', ?, 30, 90, 150, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
              title=excluded.title,
              status='active',
              priority=excluded.priority,
              raw_json=excluded.raw_json,
              updated_at=excluded.updated_at
            """,
            (
                topic_id,
                title,
                "p0" if str(row["primary_role"]) == "dossier" else "p1",
                json.dumps(topic_raw, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO topic_evidence
              (id, topic_id, evidence_type, ref_id, source_id, evidence_url,
               strength, layer, privacy_level, observed_at, raw_json)
            VALUES (?, ?, 'normalized_event', ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(topic_id, evidence_type, ref_id) DO UPDATE SET
              source_id=excluded.source_id,
              evidence_url=excluded.evidence_url,
              strength=excluded.strength,
              layer=excluded.layer,
              privacy_level=excluded.privacy_level,
              observed_at=excluded.observed_at,
              raw_json=excluded.raw_json
            """,
            (
                f"topic_ev_{_digest(topic_id, event_id)}",
                topic_id,
                event_id,
                str(row["source_id"] or ""),
                source_url,
                strength,
                layer,
                privacy_level,
                now,
                json.dumps(topic_raw, ensure_ascii=False, sort_keys=True),
            ),
        )
        if has_timeline:
            event_date = str(normalized.get("published_at") or row["fetched_at"] or now)[:10]
            conn.execute(
                """
                INSERT INTO topic_timeline
                  (id, topic_id, event_date, title, ref_id, source_url, layer,
                   importance, raw_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(topic_id, event_date, title, ref_id) DO UPDATE SET
                  source_url=excluded.source_url,
                  layer=excluded.layer,
                  importance=excluded.importance,
                  raw_json=excluded.raw_json
                """,
                (
                    f"topic_tl_{_digest(topic_id, event_date, event_id)}",
                    topic_id,
                    event_date,
                    title,
                    event_id,
                    source_url,
                    layer,
                    strength,
                    json.dumps({**topic_raw, "kind": "edition_record"}, ensure_ascii=False, sort_keys=True),
                ),
            )
        topic_ids.append(topic_id)
    active_topic_ids = set(topic_ids)
    stale_rows = conn.execute(
        """
        SELECT id, raw_json
        FROM research_topics
        WHERE id LIKE 'topic_record_%'
          AND status = 'active'
        """
    ).fetchall()
    for stale_row in stale_rows:
        raw = _loads(stale_row["raw_json"])
        if (
            raw.get("scope") == "edition_record"
            and raw.get("origin_run_id") == run_id
            and str(stale_row["id"]) not in active_topic_ids
        ):
            conn.execute(
                "UPDATE research_topics SET status = 'archived', updated_at = ? WHERE id = ?",
                (now, str(stale_row["id"])),
            )
    return list(dict.fromkeys(topic_ids))


def _select_topics(
    conn: sqlite3.Connection,
    *,
    limit: int,
    run_id: str | None = None,
) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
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
        GROUP BY rt.id, rt.title
        ORDER BY avg_strength DESC, evidence_count DESC, rt.id ASC
        LIMIT ?
        """,
        (max(limit * 3, limit + 8),),
    ).fetchall()
    ranked = [dict(row) for row in rows]
    edition_topic_ids = _daily_edition_topic_ids(conn, run_id=run_id)
    edition_topics: dict[str, dict[str, Any]] = {}
    if edition_topic_ids:
        placeholders = ",".join("?" for _ in edition_topic_ids)
        edition_rows = conn.execute(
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
            tuple(edition_topic_ids),
        ).fetchall()
        edition_topics = {str(row["id"]): dict(row) for row in edition_rows}

    selected: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(topic: dict[str, Any] | None) -> None:
        if topic is None or len(selected) >= limit:
            return
        topic_id = str(topic.get("id") or "")
        if not topic_id or topic_id in seen:
            return
        selected.append(topic)
        seen.add(topic_id)

    for topic_id in edition_topic_ids:
        add(edition_topics.get(topic_id))
    for topic in ranked:
        add(topic)
    return selected[:limit]


def _select_topic_signal_rows(
    rows: list[dict[str, Any]],
    *,
    limit: int = 30,
) -> list[dict[str, Any]]:
    """Keep topic context broad without letting snapshots or derived hits dominate it."""
    if limit <= 0:
        return []

    deduplicated: list[tuple[int, dict[str, Any]]] = []
    seen: set[str] = set()
    for position, row in enumerate(rows):
        identity = str(row.get("canonical_url") or row.get("url") or row.get("ref_id") or "")
        identity = identity.strip().rstrip("/").casefold()
        if not identity or identity in seen:
            continue
        seen.add(identity)
        deduplicated.append((position, row))

    market_budget = min(6, max(1, limit // 5))
    derived_budget = min(4, max(1, limit // 7))
    market = [item for item in deduplicated if item[1].get("source_type") == "market_data"]
    derived = [
        item
        for item in deduplicated
        if item[1].get("source_type") == "deep_research_agent"
    ]
    narrative = [
        item
        for item in deduplicated
        if item[1].get("source_type") not in {"market_data", "deep_research_agent"}
    ]

    chosen = [*market[:market_budget], *derived[:derived_budget]]
    narrative_budget = max(0, limit - len(chosen))
    chosen.extend(narrative[:narrative_budget])
    chosen.sort(key=lambda item: item[0])
    return [row for _, row in chosen[:limit]]


def _topic_context(conn: sqlite3.Connection, topic_id: str) -> dict[str, Any]:
    evidence_rows = conn.execute(
        """
        SELECT te.*, ne.normalized_json, ne.canonical_url, re.url,
               re.title AS raw_title, s.name AS source_name,
               s.type AS source_type, s.platform AS source_platform
        FROM topic_evidence te
        LEFT JOIN normalized_events ne ON ne.id = te.ref_id AND te.evidence_type = 'normalized_event'
        LEFT JOIN raw_events re ON re.id = ne.raw_event_id
        LEFT JOIN sources s ON s.id = re.source_id
        WHERE te.topic_id = ?
          AND te.evidence_type != 'source_candidate'
        ORDER BY te.strength DESC, te.observed_at DESC
        LIMIT 500
        """,
        (topic_id,),
    ).fetchall()
    evidence_rows = _select_topic_signal_rows([dict(row) for row in evidence_rows], limit=30)
    timeline_rows = conn.execute(
        """
        SELECT *
        FROM topic_timeline
        WHERE topic_id = ?
        ORDER BY event_date DESC, importance DESC
        LIMIT 40
        """,
        (topic_id,),
    ).fetchall()
    publication_rows = conn.execute(
        """
        SELECT DISTINCT p.*
        FROM publications p
        LEFT JOIN event_entities ee ON ee.entity_id = p.id OR ee.entity_id = p.entity_id
        LEFT JOIN topic_evidence te ON te.ref_id = ee.event_id
        WHERE te.topic_id = ?
           OR p.raw_json LIKE ?
           OR LOWER(p.title) LIKE '%world model%'
           OR LOWER(p.title) LIKE '%benchmark%'
           OR LOWER(p.title) LIKE '%agent%'
        ORDER BY p.published_at DESC, p.id ASC
        LIMIT 12
        """,
        (topic_id, f"%{topic_id}%"),
    ).fetchall()
    edge_rows = conn.execute(
        """
        SELECT ee.*
        FROM entity_edges ee
        WHERE ee.evidence_event_id IN (
          SELECT ref_id FROM topic_evidence WHERE topic_id = ? AND evidence_type = 'normalized_event'
        )
        ORDER BY ee.last_seen_at DESC
        LIMIT 20
        """,
        (topic_id,),
    ).fetchall()
    lab_rows = conn.execute(
        """
        SELECT *
        FROM labs
        ORDER BY id ASC
        LIMIT 12
        """
    ).fetchall()
    document_rows = conn.execute(
        """
        SELECT
          sd.id AS document_id,
          sd.normalized_event_id,
          sd.source_url,
          sd.title,
          sd.privacy_scope,
          dc.id AS chunk_id,
          dc.chunk_index,
          dc.text,
          dc.char_count
        FROM source_documents sd
        JOIN document_chunks dc ON dc.document_id = sd.id
        WHERE sd.normalized_event_id IN (
          SELECT ref_id FROM topic_evidence
          WHERE topic_id = ? AND evidence_type != 'source_candidate'
        )
           OR sd.source_url IN (
          SELECT evidence_url FROM topic_evidence
          WHERE topic_id = ?
            AND evidence_type != 'source_candidate'
            AND evidence_url IS NOT NULL
        )
        ORDER BY dc.chunk_index ASC, sd.id ASC
        LIMIT 24
        """,
        (topic_id, topic_id),
    ).fetchall()
    signals: list[dict[str, Any]] = []
    for row in evidence_rows:
        normalized = _loads(row["normalized_json"])
        signals.append(
            {
                "normalized_event_id": row["ref_id"],
                "title": normalized.get("title") or row["raw_title"],
                "summary": normalized.get("summary") or "",
                "url": row["url"] or row["evidence_url"],
                "source_name": row["source_name"],
                "source_type": row["source_type"],
                "source_platform": row["source_platform"],
                "strength": row["strength"],
                "layer": row["layer"],
                "privacy_level": row["privacy_level"],
                "user_curated": bool(normalized.get("user_curated")),
                "research_priority": normalized.get("research_priority"),
                "research_target": bool(normalized.get("research_target")),
            }
        )
    publications = []
    for row in publication_rows:
        raw = _loads(row["raw_json"])
        evidence_rows = conn.execute(
            """
            SELECT DISTINCT evidence_id, dossier_id, source_document_id, document_chunk_id
            FROM dossier_evidence
            WHERE ref_type='publication' AND ref_id=?
            ORDER BY dossier_id ASC, evidence_id ASC
            """,
            (row["id"],),
        ).fetchall()
        publications.append(
            {
                **dict(row),
                "authors": [str(author) for author in raw.get("authors", []) if str(author)],
                "topic_ids": [str(topic) for topic in raw.get("topic_ids", []) if str(topic)],
                "source_route": str(raw.get("source_route") or raw.get("provenance", {}).get("route") or ""),
                "dossier_evidence_ids": sorted(
                    {str(item["evidence_id"]) for item in evidence_rows if item["evidence_id"]}
                ),
                "dossier_ids": sorted(
                    {str(item["dossier_id"]) for item in evidence_rows if item["dossier_id"]}
                ),
                "source_document_ids": sorted(
                    {
                        str(item["source_document_id"])
                        for item in evidence_rows
                        if item["source_document_id"]
                    }
                ),
                "document_chunk_ids": sorted(
                    {
                        str(item["document_chunk_id"])
                        for item in evidence_rows
                        if item["document_chunk_id"]
                    }
                ),
            }
        )
    return {
        "signals": signals,
        "timeline": [dict(row) for row in timeline_rows],
        "publications": publications,
        "edges": [dict(row) for row in edge_rows],
        "labs": [dict(row) for row in lab_rows],
        "source_documents": [dict(row) for row in document_rows],
    }


def _titles(items: list[dict[str, Any]], key: str = "title", limit: int = 5) -> list[str]:
    return [str(item.get(key) or "Untitled") for item in items[:limit]]


def _contextual_excavation_payload(topic: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    signals = context["signals"]
    publications = context["publications"]
    edges = context["edges"]
    documents = context.get("source_documents", [])
    timeline = context.get("timeline", [])
    source_types = sorted({str(signal.get("source_type") or "unknown") for signal in signals})
    source_names = sorted({str(signal.get("source_name") or "") for signal in signals if str(signal.get("source_name") or "")})
    privacy_levels = sorted({str(signal.get("privacy_level") or "public") for signal in signals})
    avg_strength = float(topic.get("avg_strength") or 0)
    evidence_count = int(topic.get("evidence_count") or len(signals))
    fact_count = int(topic.get("fact_count") or 0)
    commentary_count = int(topic.get("commentary_count") or 0)
    source_diversity = len(source_types)
    priority_bonus = 16 if str(topic.get("priority") or "").lower() in {"p0", "high"} else 14
    document_bonus = min(len(documents), 8) * 5
    paper_bonus = min(len(publications), 6) * 4
    graph_bonus = min(len(edges), 8) * 2
    timeline_bonus = min(len(timeline), 12)
    diversity_bonus = min(source_diversity, 5) * 5
    score = min(
        100.0,
        priority_bonus
        + avg_strength * 0.55
        + min(evidence_count, 12) * 2.5
        + diversity_bonus
        + document_bonus
        + paper_bonus
        + graph_bonus
        + timeline_bonus,
    )
    risks: list[str] = []
    if evidence_count < 3 or source_diversity < 2:
        risks.append("single_item_information_barrier")
    if not documents:
        risks.append("metadata_only_analysis_risk")
    if not publications:
        risks.append("missing_paper_or_method_lineage")
    if commentary_count > fact_count and fact_count < 2:
        risks.append("commentary_over_fact_risk")
    if not edges:
        risks.append("missing_people_lab_graph")

    context_requirements = [
        "author_or_lab_prior_knowledge",
        "paper_lineage_and_adjacent_work",
        "cross_source_validation",
        "historical_topic_timeline",
        "mechanism_and_reproduction_context",
    ]
    if any(level != "public" for level in privacy_levels):
        context_requirements.append("public_validation_for_private_prior")
    if not edges:
        context_requirements.append("people_lab_graph_backfill")
    if not documents:
        context_requirements.append("source_document_grounding")

    topic_title = str(topic["title"])
    tasks = [
        {
            "task_type": "contextual_backfill",
            "query": f"{topic_title} background related developments last 90 days labs papers projects",
            "status": "queued" if score >= 65 else "candidate",
            "priority": "p0",
            "privacy_scope": "public",
            "auto_queue_eligible": True,
            "rationale": "Do not analyze the item in isolation; gather adjacent developments before synthesis.",
        },
        {
            "task_type": "author_knowledge_backfill",
            "query": f"{topic_title} author lab prior work talks papers GitHub strategy",
            "status": "candidate",
            "priority": "p0",
            "privacy_scope": "public",
            "auto_queue_eligible": True,
            "rationale": "Do not analyze the item in isolation; infer what knowledge and research program the author/lab brings into this article.",
        },
        {
            "task_type": "adjacent_topic_search",
            "query": f"{topic_title} adjacent research areas methods benchmarks applications",
            "status": "candidate",
            "priority": "p0",
            "privacy_scope": "public",
            "auto_queue_eligible": True,
            "rationale": "Do not analyze the item in isolation; find neighboring concepts that the source may compress or omit.",
        },
        {
            "task_type": "cross_source_validation",
            "query": f"{topic_title} official paper code independent researcher commentary validation",
            "status": "candidate",
            "priority": "p0",
            "privacy_scope": "public",
            "auto_queue_eligible": True,
            "rationale": "Do not analyze the item in isolation; verify claims across official, paper, code, and researcher evidence.",
        },
    ]
    if not publications:
        tasks.append(
            {
                "task_type": "paper_lineage_search",
                "query": f"{topic_title} arXiv OpenAlex Semantic Scholar Papers with Code lineage",
                "status": "candidate",
                "priority": "p0",
                "privacy_scope": "public",
                "auto_queue_eligible": True,
                "rationale": "Recover the technical lineage before turning this signal into a research judgment.",
            }
        )

    return {
        "topic_id": topic["id"],
        "lane_id": "contextual_excavation_gate_agent",
        "summary": (
            f"{topic_title} has excavation score {score:.1f}. The item should be interpreted through surrounding "
            "sources, author/lab prior knowledge, adjacent research areas, and cross-source validation before it is rendered."
        ),
        "excavation_value_score": round(score, 1),
        "source_diversity": source_diversity,
        "evidence_count": evidence_count,
        "source_types": source_types,
        "source_names": source_names[:8],
        "risks": risks,
        "context_requirements": context_requirements,
        "excavation_modes": [
            "contextual_backfill_before_synthesis",
            "author_lab_strategy_mapping",
            "paper_lineage_search",
            "adjacent_topic_search",
            "contradiction_and_counterfactual_check",
            "reproduction_or_experiment_probe",
            "opportunity_vector_mining",
        ],
        "tasks": tasks,
        "decision": "deep_dig" if score >= 75 else "contextual_backfill_first" if score >= 55 else "watchlist_until_more_evidence",
    }


def _lab_strategy_payload(topic: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    labs = context["labs"]
    publications = context["publications"]
    signals = context["signals"]
    documents = context.get("source_documents", [])
    lab_names = [str(lab.get("name") or lab.get("id")) for lab in labs if str(lab.get("name") or lab.get("id"))]
    paper_titles = _titles(publications)
    source_types = sorted({str(signal.get("source_type") or "unknown") for signal in signals})
    if lab_names:
        summary = (
            f"{topic['title']} should be read as a possible lab strategy signal across "
            f"{', '.join(lab_names[:3])}, supported by {len(publications)} linked paper records "
            f"and {len(documents)} source-document chunks."
        )
    else:
        summary = (
            f"{topic['title']} has enough evidence for lab-strategy tracking, but canonical lab resolution "
            f"is still incomplete. Source-document chunks available: {len(documents)}."
        )
    corporate = build_corporate_lab_strategy(context, topic=topic)
    return {
        "topic_id": topic["id"],
        "lane_id": "lab_strategy_agent",
        "summary": summary,
        "labs": lab_names,
        "paper_titles": paper_titles,
        "source_types": source_types,
        "evidence_priority": [
            "official/lab/researcher sources",
            "papers/code",
            "researcher commentary",
            "media/community commentary",
        ],
        "strategy_questions": [
            "Is this a one-off result or a repeated lab research program?",
            "Which papers, demos, jobs, talks, and repos support the same direction?",
            "What capability would the lab need to show next for this to become a confirmed trajectory?",
        ],
        "needs": ["lab_homepage_backfill", "researcher_channels", "jobs_and_talks_scan"],
        "lab_strategy_card": corporate["lab_strategy_card"],
        "cross_lab_movement_map": corporate["cross_lab_movement_map"],
        "resource_allocation_signal": corporate["resource_allocation_signal"],
        "developer_pain_points": corporate["developer_pain_points"],
    }


def _paper_lineage_payload(topic: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    publications = context["publications"]
    prior_work = []
    follow_up = []
    nodes = []
    for index, publication in enumerate(publications[:6]):
        title = str(publication.get("title") or "Untitled paper")
        url = str(publication.get("canonical_url") or publication.get("pdf_url") or "")
        publication_id = str(publication.get("id") or "")
        evidence_ids = sorted(
            {
                str(item)
                for item in publication.get("dossier_evidence_ids") or []
                if str(item).strip()
            }
        )
        if publication_id and url:
            nodes.append(
                {
                    "publication_id": publication_id,
                    "title": title,
                    "url": url,
                    "node_type": "focal_paper" if index == 0 else "related_work",
                    "source_route": str(publication.get("source_route") or "unknown"),
                    "evidence_ids": evidence_ids,
                }
            )
        prior_work.append(
            {
                "publication_id": publication_id,
                "title": title,
                "url": url,
                "role": "linked_or_prior_work_candidate",
                "source_route": str(publication.get("source_route") or "unknown"),
                "evidence_ids": evidence_ids,
            }
        )
        follow_up.append(
            {
                "title": f"Follow-up search for {title}",
                "url": url,
                "query": f"{title} code benchmark follow-up citation",
            }
        )
    if publications:
        summary = (
            f"{topic['title']} currently has {len(publications)} linked paper records. The next step is to "
            "separate prior work, method inheritance, benchmark lineage, and follow-up implementation evidence."
        )
    else:
        summary = (
            f"{topic['title']} does not yet have linked papers; treat paper lineage as an exploration task, "
            "not a finished explanation."
        )
    return {
        "topic_id": topic["id"],
        "lane_id": "paper_lineage_agent",
        "lineage_summary": summary,
        "nodes": nodes,
        "edges": [],
        "prior_work": prior_work,
        "related_work": prior_work[:3],
        "follow_up_candidates": follow_up,
        "lineage_questions": [
            "Which older paper introduced the core method or benchmark?",
            "Which newer paper, repo, or lab note extends it?",
            "Which author/lab cluster appears repeatedly across the lineage?",
        ],
    }


def _reproduction_plan_payload(topic: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    publications = context["publications"]
    first_paper = publications[0] if publications else {}
    paper_title = str(first_paper.get("title") or topic["title"])
    has_paper = bool(publications)
    return {
        "topic_id": topic["id"],
        "lane_id": "reproduction_planner_agent",
        "target": paper_title,
        "dataset": (
            "Use the paper's released dataset or benchmark. If unavailable, build a small fixture from public examples "
            "that exercises the same input/output structure."
        ),
        "code_availability": (
            "Check official project page, author GitHub, Papers with Code, Hugging Face, and linked lab repos before "
            "writing new code."
        ),
        "compute_estimate": "Start with a laptop-scale smoke test; escalate to single-GPU only after the baseline runs.",
        "minimal_experiment": (
            "Reproduce one baseline claim, one central ablation, and one failure case. Record environment, data slice, "
            "metric, and expected-vs-observed behavior."
        ),
        "evaluation_metric": "Use the paper's primary metric plus one robustness/failure-mode metric.",
        "blocked_reason": "" if has_paper else "No canonical paper is linked yet; run paper lineage backfill first.",
        "steps": [
            "Create a paper note with abstract, method map, dataset, code, metric, and limitation fields.",
            "Run the smallest baseline or fixture that can falsify the central claim.",
            "Change one component only: data filter, verifier, reward, retriever, optimizer, or prompt.",
            "Log the result as a reproducibility note and feed unresolved gaps into exploration_tasks.",
        ],
    }


def _insight_mining_payload(topic: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    signals = context["signals"]
    publications = context["publications"]
    labs = context["labs"]
    evidence_ids = [str(signal["normalized_event_id"]) for signal in signals if signal.get("normalized_event_id")]
    lab_name = str(labs[0].get("name")) if labs else "unresolved lab"
    paper_title = str(publications[0].get("title")) if publications else "unresolved paper lineage"
    latent = [
        {
            "connection": (
                f"{topic['title']} may connect {lab_name}, {paper_title}, and the current evidence stream into "
                "a research-program trajectory rather than a single news item."
            ),
            "layer": "inference",
            "evidence_ids": evidence_ids[:8],
            "uncertainty": "medium",
        }
    ]
    if context.get("source_documents"):
        latent.append(
            {
                "connection": "Document chunks provide first-class grounding, so this topic can be re-read before synthesis rather than inferred from metadata only.",
                "layer": "fact",
                "evidence_ids": [str(row.get("chunk_id")) for row in context["source_documents"][:4]],
                "uncertainty": "low",
            }
        )
    contradictions = [
        {
            "claim": "The topic looks strategically important.",
            "counterpoint": "Importance is not confirmed until official/paper/code evidence repeats across time.",
            "evidence_ids": evidence_ids[:8],
        }
    ]
    opportunities = [
        {
            "opportunity": f"Build a private deep-dive notebook for {topic['title']} with lab strategy, paper lineage, and reproduction notes.",
            "why_now": "The topic has enough signal strength to justify backfill, but unresolved evidence gaps still create early-mover learning value.",
            "required_evidence": ["official source", "paper/code lineage", "researcher/lab graph", "implementation feasibility"],
        }
    ]
    return {
        "topic_id": topic["id"],
        "lane_id": "insight_mining_agent",
        "latent_connections": latent,
        "hypotheses": [
            {
                "title": f"{topic['title']}: evidence-to-experiment trajectory needs validation",
                "claim": (
                    f"{topic['title']} should be treated as a research direction only if the next backfill finds "
                    "repeatable methods, code, benchmark movement, lab continuity, or credible negative evidence."
                ),
                "test": (
                    "Run a 30/90-day backfill over papers, code, lab pages, researcher commentary, and implementation attempts; "
                    "require at least two independent evidence families before promoting the direction."
                ),
                "falsification": "Downgrade if evidence remains only headlines, commentary, or source-local claims with no experiment surface.",
                "layer": "inference",
                "confidence": 0.66 if evidence_ids else 0.42,
                "evidence_ids": evidence_ids[:8],
            }
        ],
        "contradictions": contradictions,
        "opportunity_vectors": opportunities,
    }


def _exploration_tasks_payload(topic: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    topic_title = str(topic["title"])
    has_private = any(signal.get("privacy_level") != "public" for signal in context["signals"])
    tasks = [
        {
            "task_type": "source_document_reread",
            "query": f"{topic_title} source document chunk reread claims mechanisms gaps",
            "status": "queued" if context.get("source_documents") else "candidate",
            "priority": "p0",
            "privacy_scope": "public",
            "auto_queue_eligible": True,
            "rationale": "Re-read source chunks before final synthesis so the next report is grounded in original text.",
        },
        {
            "task_type": "lab_strategy_backfill",
            "query": f"{topic_title} lab strategy papers talks jobs GitHub",
            "status": "candidate",
            "priority": "p0",
            "privacy_scope": "public",
            "auto_queue_eligible": True,
            "rationale": "Confirm whether the topic is a repeated lab/research-team program.",
        },
        {
            "task_type": "paper_lineage_search",
            "query": f"{topic_title} prior work citations follow-up code benchmark",
            "status": "candidate",
            "priority": "p0",
            "privacy_scope": "public",
            "auto_queue_eligible": True,
            "rationale": "Recover the paper lineage before rendering strong research conclusions.",
        },
        {
            "task_type": "reproduction_probe",
            "query": f"{topic_title} implementation repo dataset evaluation baseline",
            "status": "candidate",
            "priority": "p1",
            "privacy_scope": "public",
            "auto_queue_eligible": True,
            "rationale": "Find the fastest path from information to experiment.",
        },
    ]
    if has_private:
        tasks.append(
            {
                "task_type": "private_prior_cross_validation",
                "query": f"{topic_title} public validation for private personalized clue",
                "status": "candidate",
                "priority": "p1",
                "privacy_scope": "private_local",
                "auto_queue_eligible": False,
                "rationale": "Private/browser evidence must not become public fact without public validation.",
            }
        )
    return {"topic_id": topic["id"], "lane_id": "exploration_planner_agent", "tasks": tasks}


def _lane_payload(topic: dict[str, Any], context: dict[str, Any], lane_id: str) -> dict[str, Any]:
    if lane_id == "contextual_excavation_gate_agent":
        return _contextual_excavation_payload(topic, context)
    if lane_id == "lab_strategy_agent":
        return _lab_strategy_payload(topic, context)
    if lane_id == "paper_lineage_agent":
        return _paper_lineage_payload(topic, context)
    if lane_id == "reproduction_planner_agent":
        return _reproduction_plan_payload(topic, context)
    if lane_id == "insight_mining_agent":
        return _insight_mining_payload(topic, context)
    if lane_id == "exploration_planner_agent":
        return _exploration_tasks_payload(topic, context)
    if lane_id == "deep_loop_critique_agent":
        has_docs = bool(context.get("source_documents"))
        gaps = [
            *([] if has_docs else ["missing_source_document_chunks"]),
            *([] if len(context.get("signals", [])) >= 2 else ["thin_cross_source_evidence"]),
            *([] if context.get("publications") else ["missing_paper_lineage"]),
        ]
        return {
            "topic_id": topic["id"],
            "lane_id": lane_id,
            "summary": "Critique checks whether synthesis is grounded in source chunks and whether another search/backfill round is needed.",
            "needs_research": bool(gaps),
            "gaps": gaps,
            "next_action": "execute_exploration_tasks" if gaps else "synthesize_with_current_evidence",
        }
    if lane_id == "deep_loop_synthesis_agent":
        prior_outputs = _specialist_lane_outputs(context)
        source_rows = [row for row in context.get("source_documents", []) if isinstance(row, dict)]
        evidence_ids = _ordered_unique(
            [
                str(item)
                for row in source_rows[:8]
                for item in (row.get("normalized_event_id"), row.get("chunk_id"))
                if item
            ]
        )
        source_urls = _ordered_unique(
            [str(row.get("source_url") or "") for row in source_rows[:8]]
        )
        return {
            "topic_id": topic["id"],
            "lane_id": lane_id,
            "summary": "Synthesis combines original chunks, topic evidence, paper lineage, lab strategy, and exploration tasks into the next analysis artifact.",
            "loop_state": {
                "source_document_chunks": len(context.get("source_documents", [])),
                "signals": len(context.get("signals", [])),
                "publications": len(context.get("publications", [])),
                "edges": len(context.get("edges", [])),
            },
            "cross_lane_synthesis": {
                "accepted_lanes": list(prior_outputs),
                "consensus": ["Source-document evidence must bound every formal conclusion."],
                "disagreements": [],
                "missing_evidence": ["Live AI synthesis is required for a formal research judgment."],
                "accepted_contributions": list(prior_outputs),
                "rejected_contributions": [],
            },
            "integrated_findings": [
                {
                    "claim": "The deterministic fallback preserves the evidence boundary but is not a completed research synthesis.",
                    "claim_type": "fact",
                    "evidence_ids": evidence_ids,
                    "source_urls": source_urls,
                    "mechanism": "Only accepted specialist lanes and captured source-document chunks are admitted to synthesis.",
                    "uncertainty": "high",
                }
            ],
            "research_hypotheses": [
                {
                    "hypothesis": "A live synthesis may identify a testable mechanism after reconciling accepted lane outputs.",
                    "evidence_ids": evidence_ids,
                    "falsification": "Reject if the accepted evidence does not support a bounded causal or comparative claim.",
                    "experiment": "Run the live synthesis and execute the smallest evidence-bound reproduction proposed by the accepted reproduction lane.",
                }
            ],
            "method_transfer": [
                {
                    "source_method": "evidence-bound specialist synthesis",
                    "target_domain": "the current research topic",
                    "transfers_unchanged": ["claim-level evidence binding", "explicit uncertainty"],
                    "adaptations_required": ["topic-specific baselines and evaluation metrics"],
                    "validation": "Compare the transferred protocol against a topic-specific baseline.",
                }
            ],
            "experiment_protocol": {
                "objective": "Validate one bounded synthesis hypothesis.",
                "baseline": "The strongest accepted reproduction-lane baseline.",
                "variables": ["the proposed intervention"],
                "controls": ["fixed evidence set and evaluation boundary"],
                "metrics": ["topic-specific correctness and outcome metric"],
                "repetitions": "Specify before execution.",
                "compute": "Derive from the accepted reproduction lane.",
                "success_criteria": ["The hypothesis survives the declared falsification test."],
                "failure_criteria": ["The result depends on unsupported evidence or an untracked confounder."],
            },
            "personal_research_paths": [
                {
                    "path": "reproduce",
                    "prerequisites": ["Read the admitted evidence and accepted reproduction plan."],
                    "steps": ["Run the smallest controlled experiment before extending the claim."],
                    "deliverable": "An evidence-linked experiment result.",
                }
            ],
            "next_moves": [
                {
                    "action": "run_live_synthesis",
                    "rationale": "The fallback is diagnostic-only.",
                    "evidence_needed": evidence_ids,
                    "completion_criterion": "A semantic critic accepts the integrated artifact.",
                }
            ],
            "judgment": "Deterministic fallback only; do not promote as completed research.",
            "uncertainty": "high",
        }
    raise ValueError(f"unknown research expansion lane: {lane_id}")


def _specialist_lane_outputs(context: dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw_outputs = context.get("specialist_lane_outputs")
    if not isinstance(raw_outputs, dict):
        return {}
    return {
        str(lane_id): {
            str(key): value
            for key, value in payload.items()
            if not str(key).startswith("_")
        }
        for lane_id, payload in raw_outputs.items()
        if isinstance(payload, dict)
    }


def _ordered_referenced_evidence_ids(value: Any) -> list[str]:
    found: list[str] = []

    def visit(item: Any, *, field: str = "") -> None:
        if isinstance(item, dict):
            for key, nested in item.items():
                visit(nested, field=str(key))
            return
        if isinstance(item, list):
            if field in {
                "evidence_ids",
                "document_chunk_ids",
                "source_document_ids",
            }:
                for nested in item:
                    text = str(nested or "").strip()
                    if text and text not in found:
                        found.append(text)
                return
            for nested in item:
                visit(nested, field=field)

    visit(value)
    return found


def _context_with_referenced_source_documents(
    conn: sqlite3.Connection,
    context: dict[str, Any],
    outputs: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Put exact source chunks cited by accepted lanes back into synthesis context."""

    referenced_ids = _ordered_referenced_evidence_ids(outputs)
    if not referenced_ids:
        return context
    placeholders = ",".join("?" for _ in referenced_ids)
    rows = [
        dict(row)
        for row in conn.execute(
            f"""
            SELECT
              sd.id AS document_id,
              sd.normalized_event_id,
              sd.source_url,
              sd.title,
              sd.privacy_scope,
              dc.id AS chunk_id,
              dc.chunk_index,
              dc.text,
              dc.char_count
            FROM source_documents sd
            JOIN document_chunks dc ON dc.document_id = sd.id
            WHERE dc.id IN ({placeholders})
               OR sd.id IN ({placeholders})
               OR sd.normalized_event_id IN ({placeholders})
            """,
            tuple([*referenced_ids, *referenced_ids, *referenced_ids]),
        ).fetchall()
    ]
    rows_by_reference: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        for value in (
            row.get("chunk_id"),
            row.get("document_id"),
            row.get("normalized_event_id"),
        ):
            if value:
                rows_by_reference.setdefault(str(value), []).append(row)
    prioritized: list[dict[str, Any]] = []
    seen_chunks: set[str] = set()
    for evidence_id in referenced_ids:
        for row in rows_by_reference.get(evidence_id, []):
            chunk_id = str(row.get("chunk_id") or "")
            if chunk_id and chunk_id not in seen_chunks:
                prioritized.append(row)
                seen_chunks.add(chunk_id)
    for row in context.get("source_documents", []):
        if not isinstance(row, dict):
            continue
        chunk_id = str(row.get("chunk_id") or "")
        if chunk_id and chunk_id in seen_chunks:
            continue
        prioritized.append(row)
        if chunk_id:
            seen_chunks.add(chunk_id)
    return {**context, "source_documents": prioritized}


def _evidence_context_signature(context: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(context, dict):
        return {}

    def records(rows: Any, fields: tuple[str, ...]) -> list[list[str]]:
        if not isinstance(rows, list):
            return []
        values = {
            tuple(str(row.get(field) or "") for field in fields)
            for row in rows
            if isinstance(row, dict)
        }
        return [list(value) for value in sorted(values)]

    return {
        "source_documents": records(
            context.get("source_documents"),
            ("chunk_id", "document_id", "normalized_event_id", "source_url"),
        ),
        "signals": records(
            context.get("signals"),
            ("normalized_event_id", "url", "layer", "privacy_level"),
        ),
        "publications": records(
            context.get("publications"),
            ("id", "canonical_url", "published_at"),
        ),
        "timeline": records(
            context.get("timeline"),
            ("id", "ref_id", "source_url", "event_date"),
        ),
    }


def _accepted_prior_output_digest(
    outputs: dict[str, dict[str, Any]],
    *,
    context: dict[str, Any] | None = None,
) -> str:
    sanitized = _specialist_lane_outputs({"specialist_lane_outputs": outputs})
    encoded = json.dumps(
        {
            "checkpoint_version": RESEARCH_EXPANSION_CHECKPOINT_VERSION,
            "accepted_prior_outputs": sanitized,
            "evidence_context": _evidence_context_signature(context),
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _evidence_catalog(context: dict[str, Any]) -> dict[str, set[str]]:
    """Return record-level evidence-ID to source-URL bindings.

    Only records supplied by the persisted topic context are admitted. Prior
    specialist prose is intentionally excluded: a lane may help interpret an
    evidence record, but it cannot mint a new source identity.
    """

    bindings: dict[str, set[str]] = {}

    def values(row: dict[str, Any], keys: tuple[str, ...]) -> list[str]:
        result: list[str] = []
        for key in keys:
            value = row.get(key)
            candidates = value if isinstance(value, list) else [value]
            result.extend(str(item).strip() for item in candidates if str(item or "").strip())
        return result

    def bind_records(
        rows: Any,
        *,
        id_keys: tuple[str, ...],
        url_keys: tuple[str, ...],
    ) -> None:
        if not isinstance(rows, list):
            return
        for row in rows:
            if not isinstance(row, dict):
                continue
            record_ids = values(row, id_keys)
            record_urls = {url.rstrip(".,;") for url in values(row, url_keys)}
            if not record_urls:
                continue
            for evidence_id in record_ids:
                bindings.setdefault(evidence_id, set()).update(record_urls)

    bind_records(
        context.get("source_documents", []),
        id_keys=("normalized_event_id", "document_id", "chunk_id", "evidence_ids"),
        url_keys=("source_url", "canonical_url", "url", "evidence_url"),
    )
    bind_records(
        context.get("signals", []),
        id_keys=("normalized_event_id", "evidence_id", "evidence_ids"),
        url_keys=("url", "source_url", "canonical_url", "evidence_url"),
    )
    bind_records(
        context.get("publications", []),
        id_keys=(
            "id",
            "publication_id",
            "dossier_evidence_ids",
            "source_document_ids",
            "document_chunk_ids",
        ),
        url_keys=("canonical_url", "pdf_url", "url", "source_url"),
    )
    bind_records(
        context.get("timeline", []),
        id_keys=("id", "ref_id", "evidence_id", "normalized_event_id"),
        url_keys=("source_url", "url", "evidence_url"),
    )
    bind_records(
        context.get("edges", []),
        id_keys=("id", "edge_id", "evidence_event_id", "evidence_ids"),
        url_keys=("source_url", "url", "evidence_url"),
    )
    return bindings


def _repair_synthesis_citation_bindings(
    payload: dict[str, Any],
    *,
    context: dict[str, Any],
) -> list[dict[str, Any]]:
    """Repair citation representation without admitting unsupported evidence.

    The topic identity is a grouping key, so remove it when a model copies it
    into claim-level evidence IDs. Add a missing canonical URL only when the
    cited evidence record proves it. All other unknown evidence IDs and URLs
    remain untouched so the strict validator still rejects fabricated or
    mismatched citations.
    """

    bindings = _evidence_catalog(context)
    topic_identities = {
        str(value).strip()
        for value in (
            payload.get("topic_id"),
            (payload.get("loop_state") or {}).get("topic_id")
            if isinstance(payload.get("loop_state"), dict)
            else None,
        )
        if str(value or "").strip()
    }
    findings = payload.get("integrated_findings")
    if not isinstance(findings, list):
        return []
    repairs: list[dict[str, Any]] = []
    for finding_index, finding in enumerate(findings):
        if not isinstance(finding, dict):
            continue
        raw_ids = finding.get("evidence_ids")
        raw_urls = finding.get("source_urls")
        if isinstance(raw_ids, list) and topic_identities:
            filtered_ids: list[Any] = []
            for evidence_id in raw_ids:
                clean_id = evidence_id.strip() if isinstance(evidence_id, str) else ""
                if clean_id and clean_id in topic_identities:
                    repairs.append(
                        {
                            "evidence_id": clean_id,
                            "finding_index": finding_index,
                            "repair": "non_evidence_topic_id_removed",
                        }
                    )
                    continue
                filtered_ids.append(evidence_id)
            if len(filtered_ids) != len(raw_ids):
                finding["evidence_ids"] = filtered_ids
                raw_ids = filtered_ids
        if (
            not isinstance(raw_ids, list)
            or not isinstance(raw_urls, list)
            or any(not isinstance(item, str) for item in raw_urls)
        ):
            continue
        normalized_urls = {
            source_url.strip().rstrip(".,;")
            for source_url in raw_urls
            if source_url.strip()
        }
        cited_ids = [str(item or "").strip() for item in raw_ids if str(item or "").strip()]
        cited_url_union = {
            source_url
            for evidence_id in cited_ids
            for source_url in bindings.get(evidence_id, set())
        }
        # A URL that belongs to no cited record is a true mismatch. Keep it
        # untouched so the validator reports the error instead of laundering
        # it through canonical-URL augmentation.
        if not normalized_urls or not normalized_urls.issubset(cited_url_union):
            continue
        for evidence_id in cited_ids:
            bound_urls = bindings.get(evidence_id)
            if not evidence_id or not bound_urls or bound_urls.intersection(normalized_urls):
                continue
            source_url = sorted(bound_urls, key=lambda item: (len(item), item))[0]
            raw_urls.append(source_url)
            normalized_urls.add(source_url)
            repairs.append(
                {
                    "evidence_id": evidence_id,
                    "finding_index": finding_index,
                    "source_url": source_url,
                }
            )
    return repairs


def _synthesis_grounding_blockers(
    payload: dict[str, Any],
    *,
    context: dict[str, Any],
) -> list[str]:
    """Validate the formal synthesis schema and its claim-level citations."""

    blockers: list[str] = []
    expected_objects = ("loop_state", "cross_lane_synthesis", "experiment_protocol")
    expected_lists = (
        "integrated_findings",
        "research_hypotheses",
        "method_transfer",
        "personal_research_paths",
        "next_moves",
    )
    for field in expected_objects:
        value = payload.get(field)
        if not isinstance(value, dict):
            blockers.append(f"invalid_synthesis_field_type:{field}")
        elif not value:
            blockers.append(f"empty_synthesis_field:{field}")
    for field in expected_lists:
        value = payload.get(field)
        if not isinstance(value, list):
            blockers.append(f"invalid_synthesis_field_type:{field}")
        elif not value:
            blockers.append(f"empty_synthesis_field:{field}")

    evidence_bindings = _evidence_catalog(context)
    allowed_urls = {url for urls in evidence_bindings.values() for url in urls}

    def require_string(item: dict[str, Any], field: str, *, path: str) -> None:
        value = item.get(field)
        if not isinstance(value, str):
            blockers.append(f"invalid_synthesis_item_field_type:{path}.{field}")
        elif not value.strip():
            blockers.append(f"missing_synthesis_item_field:{path}.{field}")

    def require_string_list(
        item: dict[str, Any],
        field: str,
        *,
        path: str,
        allow_empty: bool = False,
    ) -> None:
        value = item.get(field)
        if not isinstance(value, list) or any(not isinstance(entry, str) for entry in value):
            blockers.append(f"invalid_synthesis_item_field_type:{path}.{field}")
        elif not allow_empty and not any(entry.strip() for entry in value):
            blockers.append(f"missing_synthesis_item_field:{path}.{field}")

    def validate_citations(item: dict[str, Any], *, path: str, require_urls: bool) -> None:
        raw_ids = item.get("evidence_ids")
        if (
            not isinstance(raw_ids, list)
            or not raw_ids
            or any(not isinstance(evidence_id, str) for evidence_id in raw_ids)
        ):
            blockers.append(f"missing_synthesis_evidence_ids:{path}")
            cited_ids: list[str] = []
        else:
            cited_ids = []
            for evidence_id in raw_ids:
                clean_id = evidence_id.strip()
                if not clean_id or clean_id not in evidence_bindings:
                    blockers.append(f"unknown_synthesis_evidence_id:{clean_id or '<empty>'}")
                else:
                    cited_ids.append(clean_id)
        if not require_urls:
            return
        raw_urls = item.get("source_urls")
        if (
            not isinstance(raw_urls, list)
            or not raw_urls
            or any(not isinstance(source_url, str) for source_url in raw_urls)
        ):
            blockers.append(f"missing_synthesis_source_urls:{path}")
            return
        cited_urls: list[str] = []
        for source_url in raw_urls:
            clean_url = source_url.strip().rstrip(".,;")
            if not clean_url or clean_url not in allowed_urls:
                blockers.append(f"unknown_synthesis_source_url:{clean_url or '<empty>'}")
            else:
                cited_urls.append(clean_url)
        cited_url_set = set(cited_urls)
        for evidence_id in cited_ids:
            if not evidence_bindings[evidence_id].intersection(cited_url_set):
                blockers.append(f"unbound_synthesis_evidence_id:{evidence_id}")
        for source_url in cited_urls:
            if not any(source_url in evidence_bindings[evidence_id] for evidence_id in cited_ids):
                blockers.append(f"unbound_synthesis_source_url:{source_url}")

    loop_state = payload.get("loop_state")
    if isinstance(loop_state, dict):
        recognized_shape = False

        def validate_count_map(value: Any, *, path: str) -> None:
            if not isinstance(value, dict) or not value:
                blockers.append(f"invalid_synthesis_item_field_type:{path}")
                return
            for field, count in value.items():
                if (
                    not isinstance(field, str)
                    or not field.strip()
                    or isinstance(count, bool)
                    or not isinstance(count, int)
                    or count < 0
                ):
                    blockers.append(
                        f"invalid_synthesis_item_field_type:{path}.{field}"
                    )

        def validate_string_map(value: Any, *, path: str) -> None:
            if not isinstance(value, dict) or not value:
                blockers.append(f"invalid_synthesis_item_field_type:{path}")
                return
            for field, status in value.items():
                if (
                    not isinstance(field, str)
                    or not field.strip()
                    or not isinstance(status, str)
                    or not status.strip()
                ):
                    blockers.append(
                        f"invalid_synthesis_item_field_type:{path}.{field}"
                    )

        flat_count_fields = ("source_document_chunks", "signals", "publications", "edges")
        for field in flat_count_fields:
            if field not in loop_state:
                continue
            recognized_shape = True
            value = loop_state[field]
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                blockers.append(f"invalid_synthesis_item_field_type:loop_state.{field}")
        for field in (
            "counts",
            "serialized_section_counts",
            "fallback_reported_counts",
            "pack_declared_topic_counts",
            "pack_reported_counts",
            "reported_inventory_from_fallback",
        ):
            if field in loop_state:
                recognized_shape = True
                validate_count_map(loop_state[field], path=f"loop_state.{field}")
        if "accepted_lane_count" in loop_state:
            value = loop_state["accepted_lane_count"]
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                blockers.append(
                    "invalid_synthesis_item_field_type:loop_state.accepted_lane_count"
                )
        if "accepted_lanes" in loop_state:
            require_string_list(loop_state, "accepted_lanes", path="loop_state", allow_empty=True)
        if "inventory_state" in loop_state:
            inventory_state = loop_state["inventory_state"]
            if not isinstance(inventory_state, dict):
                blockers.append(
                    "invalid_synthesis_item_field_type:loop_state.inventory_state"
                )
            else:
                inventory_count_shape = False
                for field in ("displayed_arrays", "fallback_reported_counts"):
                    if field not in inventory_state:
                        continue
                    inventory_count_shape = True
                    validate_count_map(
                        inventory_state[field],
                        path=f"loop_state.inventory_state.{field}",
                    )
                recognized_shape = recognized_shape or inventory_count_shape
                if not inventory_count_shape:
                    blockers.append(
                        "invalid_synthesis_item_field_type:loop_state.inventory_state"
                    )
        if "count_reconciliation" in loop_state:
            reconciliation = loop_state["count_reconciliation"]
            if isinstance(reconciliation, str):
                recognized_shape = True
                require_string(
                    loop_state,
                    "count_reconciliation",
                    path="loop_state",
                )
            elif not isinstance(reconciliation, dict):
                blockers.append(
                    "invalid_synthesis_item_field_type:loop_state.count_reconciliation"
                )
            else:
                reconciliation_count_shape = False
                for field in (
                    "visible_arrays",
                    "fallback_reported",
                    "fallback_reported_counts",
                ):
                    if field not in reconciliation:
                        continue
                    reconciliation_count_shape = True
                    validate_count_map(
                        reconciliation[field],
                        path=f"loop_state.count_reconciliation.{field}",
                    )
                recognized_shape = recognized_shape or reconciliation_count_shape
                if not reconciliation_count_shape:
                    blockers.append(
                        "invalid_synthesis_item_field_type:loop_state.count_reconciliation"
                    )
                if "status" in reconciliation:
                    require_string(
                        reconciliation,
                        "status",
                        path="loop_state.count_reconciliation",
                    )
        if "topic_reported_evidence_count" in loop_state:
            recognized_shape = True
            value = loop_state["topic_reported_evidence_count"]
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                blockers.append(
                    "invalid_synthesis_item_field_type:loop_state.topic_reported_evidence_count"
                )
        if "accepted_specialist_lanes" in loop_state:
            value = loop_state["accepted_specialist_lanes"]
            if isinstance(value, list):
                require_string_list(
                    loop_state,
                    "accepted_specialist_lanes",
                    path="loop_state",
                    allow_empty=True,
                )
            elif isinstance(value, bool) or not isinstance(value, int) or value < 0:
                blockers.append(
                    "invalid_synthesis_item_field_type:loop_state.accepted_specialist_lanes"
                )
        for field in (
            "open_gates",
            "resolved",
            "primary_blockers",
            "active_blockers",
            "resolved_in_this_loop",
        ):
            if field in loop_state:
                require_string_list(loop_state, field, path="loop_state", allow_empty=True)
        for field in (
            "current_phase",
            "current_stage",
            "phase",
            "topic_id",
            "evidence_boundary",
            "deduplication_key",
            "deduplication_rule",
            "promotion_rule",
            "synthesis_status",
        ):
            if field in loop_state:
                require_string(loop_state, field, path="loop_state")
        if "empirical_status" in loop_state:
            empirical_status = loop_state["empirical_status"]
            if isinstance(empirical_status, str):
                require_string(loop_state, "empirical_status", path="loop_state")
            else:
                validate_string_map(
                    empirical_status,
                    path="loop_state.empirical_status",
                )
        if "experiment_readiness" in loop_state:
            recognized_shape = True
            validate_string_map(
                loop_state["experiment_readiness"],
                path="loop_state.experiment_readiness",
            )
        for field in ("stage", "promotion_gate"):
            if field in loop_state:
                require_string(loop_state, field, path="loop_state")
        if "reproduction_state" in loop_state:
            reproduction_state = loop_state["reproduction_state"]
            if not isinstance(reproduction_state, dict):
                blockers.append(
                    "invalid_synthesis_item_field_type:loop_state.reproduction_state"
                )
            elif "current_status" in reproduction_state:
                require_string(
                    reproduction_state,
                    "current_status",
                    path="loop_state.reproduction_state",
                )
        if not recognized_shape:
            blockers.append("invalid_synthesis_loop_state_schema")

    cross_lane = payload.get("cross_lane_synthesis")
    if isinstance(cross_lane, dict):
        for field in (
            "accepted_lanes",
            "disagreements",
            "missing_evidence",
            "accepted_contributions",
            "rejected_contributions",
        ):
            require_string_list(cross_lane, field, path="cross_lane_synthesis", allow_empty=True)
        require_string_list(cross_lane, "consensus", path="cross_lane_synthesis")

    findings = payload.get("integrated_findings")
    if isinstance(findings, list):
        for index, item in enumerate(findings):
            path = f"integrated_findings[{index}]"
            if not isinstance(item, dict):
                blockers.append(f"invalid_synthesis_item_type:{path}")
                continue
            for field in ("claim", "mechanism", "uncertainty"):
                require_string(item, field, path=path)
            claim_type = item.get("claim_type")
            claim_type = claim_type.strip().lower() if isinstance(claim_type, str) else ""
            if claim_type not in {"fact", "commentary", "inference", "forecast"}:
                blockers.append(f"invalid_synthesis_claim_type:{path}")
            validate_citations(item, path=path, require_urls=True)

    hypotheses = payload.get("research_hypotheses")
    if isinstance(hypotheses, list):
        for index, item in enumerate(hypotheses):
            path = f"research_hypotheses[{index}]"
            if not isinstance(item, dict):
                blockers.append(f"invalid_synthesis_item_type:{path}")
                continue
            for field in ("hypothesis", "falsification", "experiment"):
                require_string(item, field, path=path)
            validate_citations(item, path=path, require_urls=False)

    method_transfer = payload.get("method_transfer")
    if isinstance(method_transfer, list):
        for index, item in enumerate(method_transfer):
            path = f"method_transfer[{index}]"
            if not isinstance(item, dict):
                blockers.append(f"invalid_synthesis_item_type:{path}")
                continue
            for field in ("source_method", "target_domain", "validation"):
                require_string(item, field, path=path)
            for field in ("transfers_unchanged", "adaptations_required"):
                require_string_list(item, field, path=path)

    protocol = payload.get("experiment_protocol")
    if isinstance(protocol, dict):
        for field in ("objective", "baseline", "repetitions", "compute"):
            require_string(protocol, field, path="experiment_protocol")
        for field in ("variables", "controls", "metrics", "success_criteria", "failure_criteria"):
            require_string_list(protocol, field, path="experiment_protocol")

    personal_paths = payload.get("personal_research_paths")
    if isinstance(personal_paths, list):
        for index, item in enumerate(personal_paths):
            path = f"personal_research_paths[{index}]"
            if not isinstance(item, dict):
                blockers.append(f"invalid_synthesis_item_type:{path}")
                continue
            for field in ("path", "deliverable"):
                require_string(item, field, path=path)
            for field in ("prerequisites", "steps"):
                require_string_list(item, field, path=path)

    next_moves = payload.get("next_moves")
    if isinstance(next_moves, list):
        for index, item in enumerate(next_moves):
            path = f"next_moves[{index}]"
            if not isinstance(item, dict):
                blockers.append(f"invalid_synthesis_item_type:{path}")
                continue
            for field in ("action", "rationale", "completion_criterion"):
                require_string(item, field, path=path)
            require_string_list(item, "evidence_needed", path=path)

    for field in ("judgment", "uncertainty"):
        value = payload.get(field)
        if not isinstance(value, str):
            blockers.append(f"invalid_synthesis_field_type:{field}")
        elif not value.strip():
            blockers.append(f"empty_synthesis_field:{field}")
    return sorted(set(blockers))


def _compile_synthesis_loop_state(
    payload: dict[str, Any],
    *,
    context: dict[str, Any],
) -> None:
    """Add trusted runtime inventory to a model-authored research loop state.

    The model owns the semantic research state (causal status, unresolved
    evidence, thresholds, and other rich analysis). The runtime owns the
    auditable inventory that was actually supplied to synthesis. Keeping both
    in one object lets the validator check a canonical operational shape
    without replacing or flattening the model's useful research state.
    """

    loop_state = payload.get("loop_state")
    if not isinstance(loop_state, dict) or not loop_state:
        return

    specialist_outputs = _specialist_lane_outputs(context)

    def row_count(field: str) -> int:
        rows = context.get(field)
        return len(rows) if isinstance(rows, (list, tuple)) else 0

    accepted_lanes = sorted(specialist_outputs)
    runtime_counts = {
        "accepted_specialist_lanes": len(accepted_lanes),
        "edges": row_count("edges"),
        "publications": row_count("publications"),
        "signals": row_count("signals"),
        "source_document_chunks": row_count("source_documents"),
    }
    # Do not overwrite model-provided canonical fields. If they are malformed,
    # the strict validator must still reject them rather than laundering them
    # through runtime-derived values.
    loop_state.setdefault("pack_reported_counts", runtime_counts)
    loop_state.setdefault("accepted_specialist_lanes", accepted_lanes)
    loop_state.setdefault("accepted_lane_count", len(accepted_lanes))
    topic_id = payload.get("topic_id")
    if isinstance(topic_id, str) and topic_id.strip():
        loop_state.setdefault("topic_id", topic_id.strip())

    remaining_blockers = loop_state.get("remaining_blockers")
    if (
        "active_blockers" not in loop_state
        and isinstance(remaining_blockers, list)
        and all(isinstance(item, str) for item in remaining_blockers)
    ):
        loop_state["active_blockers"] = list(remaining_blockers)


def _has_live_ai_completion(payload: dict[str, Any]) -> bool:
    receipt = payload.get("_ai") if isinstance(payload.get("_ai"), dict) else {}
    status = str(receipt.get("status") or "missing").strip().lower()
    provider = str(receipt.get("provider") or "missing").strip().lower()
    fallback_used = bool(receipt.get("fallback_used") or receipt.get("fallback"))
    non_live_providers = {"", "missing", "deterministic", "off", "none", "disabled", "fallback"}
    return (
        status in LIVE_AI_SUCCESS_STATUSES
        and provider not in non_live_providers
        and not fallback_used
    )


def _merge_quality_blockers(payload: dict[str, Any], blockers: list[str]) -> None:
    if not blockers:
        return
    quality = dict(payload.get("_quality") if isinstance(payload.get("_quality"), dict) else {})
    quality["status"] = "fail"
    quality["blockers"] = sorted(
        {
            *[str(item) for item in quality.get("blockers") or []],
            *[str(item) for item in blockers],
        }
    )
    payload["_quality"] = quality


def _classify_lane_payload(
    payload: dict[str, Any],
    *,
    lane_id: str,
    ai_mode: str | None,
    context: dict[str, Any],
) -> dict[str, Any]:
    normalized_mode = str(ai_mode or "").strip().lower()
    require_live_ai = normalized_mode not in {"", "0", "false", "no", "off", "none"}
    if lane_id == "deep_loop_synthesis_agent":
        _compile_synthesis_loop_state(payload, context=context)
        citation_repairs = _repair_synthesis_citation_bindings(payload, context=context)
        if citation_repairs:
            payload["_grounding_repairs"] = citation_repairs
        grounding_blockers = _synthesis_grounding_blockers(payload, context=context)
        _merge_quality_blockers(payload, grounding_blockers)
        if not _has_live_ai_completion(payload):
            _merge_quality_blockers(payload, ["synthesis_requires_live_ai"])
            if not require_live_ai:
                quality = payload.get("_quality") if isinstance(payload.get("_quality"), dict) else {}
                return {
                    "accepted": False,
                    "status": "diagnostic_only",
                    "blockers": sorted({str(item) for item in quality.get("blockers") or []}),
                    "ai_status": str((payload.get("_ai") or {}).get("status") or "missing"),
                    "quality_status": str(quality.get("status") or "fail"),
                    "semantic_status": str(quality.get("semantic_status") or "missing"),
                }
        # Formal synthesis always needs a live execution and a passing quality
        # receipt, even when the surrounding contract runs in diagnostic mode.
        require_live_ai = True
    return classify_formal_agent_output(
        payload,
        require_live_ai=require_live_ai,
        require_semantic_review=(normalized_mode == "dynamic" and lane_id in SEMANTIC_REVIEW_LANES),
    )


def _context_pack(topic: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    return {
        "topic": topic,
        "signals": context.get("signals", [])[:12],
        "timeline": context.get("timeline", [])[:12],
        "publications": context.get("publications", [])[:8],
        "edges": context.get("edges", [])[:10],
        "labs": context.get("labs", [])[:8],
        "specialist_lane_outputs": _specialist_lane_outputs(context),
        "source_document_chunks": [
            {
                "document_id": row.get("document_id"),
                "normalized_event_id": row.get("normalized_event_id"),
                "chunk_id": row.get("chunk_id"),
                "title": row.get("title"),
                "source_url": row.get("source_url"),
                "chunk_index": row.get("chunk_index"),
                "privacy_scope": (
                    str(row.get("privacy_scope") or "").strip()
                    if str(row.get("privacy_scope") or "").strip()
                    in {
                        "public",
                        "private",
                        "private_personalized",
                        "personalized_timeline",
                        "private_prior",
                        "local_private",
                        "restricted",
                    }
                    else "restricted"
                ),
                "evidence_ids": [
                    str(item)
                    for item in (row.get("normalized_event_id"), row.get("chunk_id"))
                    if item
                ],
                "text": trim_text(str(row.get("text") or ""), 1200),
            }
            for row in context.get("source_documents", [])[:24]
        ],
    }


def _lane_contract(lane_id: str) -> dict[str, Any]:
    common = {"topic_id": "topic id", "lane_id": lane_id, "summary": "grounded lane summary"}
    if lane_id == "contextual_excavation_gate_agent":
        return {
            **common,
            "excavation_value_score": 75,
            "source_diversity": 2,
            "evidence_count": 3,
            "risks": ["single_item_information_barrier"],
            "context_requirements": ["author_or_lab_prior_knowledge", "paper_lineage_and_adjacent_work"],
            "excavation_modes": ["contextual_backfill_before_synthesis"],
            "tasks": [{"task_type": "contextual_backfill", "query": "query", "rationale": "why", "status": "candidate"}],
            "decision": "contextual_backfill_first",
        }
    if lane_id == "lab_strategy_agent":
        return {**common, "labs": ["lab"], "strategy_questions": ["question"], "needs": ["source to verify"]}
    if lane_id == "paper_lineage_agent":
        return {**common, "lineage_summary": "paper lineage", "prior_work": [], "related_work": [], "follow_up_candidates": []}
    if lane_id == "reproduction_planner_agent":
        return {
            **common,
            "target": "paper or system",
            "dataset": "dataset",
            "code_availability": "repo status",
            "compute_estimate": "estimate",
            "minimal_experiment": "first experiment",
            "evaluation_metric": "metric",
            "blocked_reason": "",
            "steps": ["step"],
        }
    if lane_id == "insight_mining_agent":
        return {**common, "latent_connections": [], "hypotheses": [], "contradictions": [], "opportunity_vectors": []}
    if lane_id == "exploration_planner_agent":
        return {
            **common,
            "tasks": [
                {
                    "task_type": "paper_lineage_search",
                    "query": "one bounded evidence product query",
                    "objective": "one auditable investigation objective",
                    "evidence_targets": ["exact URL, document path, paper, dataset, or benchmark target"],
                    "required_evidence": ["evidence needed to satisfy this task only"],
                    "success_criteria": ["machine-checkable completion criterion"],
                    "non_goals": ["adjacent questions that must become separate child tasks"],
                    "status": "candidate",
                }
            ],
        }
    if lane_id == "deep_loop_critique_agent":
        return {**common, "needs_research": True, "gaps": ["gap"], "next_action": "execute_exploration_tasks"}
    if lane_id == "deep_loop_synthesis_agent":
        return {
            **common,
            "loop_state": {
                "topic_id": "topic id",
                "phase": "integrated_synthesis_complete | empirical_execution_blocked",
                "pack_reported_counts": {
                    "accepted_specialist_lanes": 4,
                    "source_document_chunks": 24,
                    "signals": 4,
                    "publications": 2,
                    "edges": 8,
                },
                "accepted_specialist_lanes": ["accepted lane id"],
                "active_blockers": ["bounded unresolved evidence or execution blocker"],
                "resolved_in_this_loop": ["what this synthesis resolved"],
                "experiment_readiness": {
                    "schema_inspection": "runnable | blocked",
                    "faithful_reproduction": "runnable | blocked pending artifacts",
                },
                "evidence_boundary": "what evidence was admitted to formal synthesis",
                "deduplication_rule": "how repeated records and source families were counted",
                "promotion_rule": "what must be true before claims or experiments are promoted",
            },
            "cross_lane_synthesis": {
                "accepted_lanes": ["lane id"],
                "consensus": ["cross-lane consensus"],
                "disagreements": ["material disagreement"],
                "missing_evidence": ["bounded evidence gap"],
                "accepted_contributions": ["accepted contribution"],
                "rejected_contributions": ["rejected or unsupported contribution"],
            },
            "integrated_findings": [
                {
                    "claim": "one bounded finding",
                    "claim_type": "fact | commentary | inference | forecast",
                    "evidence_ids": ["exact evidence ids from the evidence pack"],
                    "source_urls": ["exact source URLs from the evidence pack"],
                    "mechanism": "why the evidence supports the finding",
                    "uncertainty": "low | medium | high",
                }
            ],
            "research_hypotheses": [
                {
                    "hypothesis": "separately falsifiable hypothesis",
                    "evidence_ids": ["exact evidence ids"],
                    "falsification": "what result would reject it",
                    "experiment": "bounded test",
                }
            ],
            "method_transfer": [
                {
                    "source_method": "method extracted from the evidence",
                    "target_domain": "where it may transfer",
                    "transfers_unchanged": ["invariant element"],
                    "adaptations_required": ["required domain adaptation"],
                    "validation": "how to test the transfer",
                }
            ],
            "experiment_protocol": {
                "objective": "experiment objective",
                "baseline": "fixed comparison baseline",
                "variables": ["independent variables"],
                "controls": ["controlled conditions"],
                "metrics": ["evaluation metrics"],
                "repetitions": "repeat count and statistical summary",
                "compute": "hardware and budget",
                "success_criteria": ["acceptance threshold"],
                "failure_criteria": ["falsification threshold"],
            },
            "personal_research_paths": [
                {
                    "path": "learn | build | reproduce | extend",
                    "prerequisites": ["conditional prerequisites"],
                    "steps": ["concrete steps"],
                    "deliverable": "inspectable output",
                }
            ],
            "next_moves": [
                {
                    "action": "next action",
                    "rationale": "why it follows from the synthesis",
                    "evidence_needed": ["evidence ids or source targets"],
                    "completion_criterion": "machine-checkable completion condition",
                }
            ],
            "judgment": "synthesis judgment",
            "uncertainty": "medium",
        }
    return common


def _ai_lane_payload(
    *,
    topic: dict[str, Any],
    context: dict[str, Any],
    lane_id: str,
    fallback: dict[str, Any],
    artifact_dir: Path,
    run_id: str,
    ai_mode: str | None,
) -> dict[str, Any]:
    task = {
        "contextual_excavation_gate_agent": (
            "Decide whether this signal is worth deep excavation and how to excavate it. "
            "Do not judge it from the single item alone: require surrounding sources, author/lab prior knowledge, "
            "adjacent topics, historical timeline, cross-source validation, and evidence gaps before synthesis."
        ),
        "lab_strategy_agent": "Infer lab/team strategy from official, paper, source-document, people graph, and timeline evidence.",
        "paper_lineage_agent": "Build paper lineage: prior work, related work, follow-up candidates, citations/code/benchmark gaps.",
        "reproduction_planner_agent": "Turn the evidence into a concrete reproduction or experiment plan with blockers.",
        "insight_mining_agent": "Mine hidden connections, hypotheses, contradictions, early opportunities, and uncertainty.",
        "exploration_planner_agent": (
            "Create atomic next exploration contracts that collectors/search providers can finish and audit. "
            "Each task must produce exactly one bounded evidence product and must include objective, evidence_targets, "
            "required_evidence, success_criteria, and non_goals. Split document reading, repository history, issues, "
            "benchmark methodology, leaderboard results, deployment evidence, and reproduction into separate tasks. "
            "Never make adjacent unknowns blockers for the current task; queue them as separate tasks."
        ),
        "deep_loop_critique_agent": "Critique whether this topic is ready for synthesis or needs another search/backfill loop.",
        "deep_loop_synthesis_agent": (
            "Synthesize the research loop state into one integrated, evidence-bound research artifact. "
            "Use evidence_pack.specialist_lane_outputs as accepted upstream work: reconcile it rather than "
            "redoing isolated summaries. Bind every integrated finding to exact evidence_ids and source_urls "
            "from the pack; topic.id is a grouping identity, never an evidence id. Duplicated chunks are not "
            "independent corroboration. Separate bundled causal "
            "claims into falsifiable hypotheses. Specify the experiment baseline, variables, controls, metrics, "
            "repetitions, compute, success criteria, and failure criteria. Explain method-transfer boundaries: "
            "what transfers unchanged, what must adapt, and how to validate it. Because no user hardware or "
            "skill profile may be present, express personal research fit as conditional learn/build/reproduce/extend "
            "paths instead of inventing personal facts. Preserve disagreement, rejected contributions, uncertainty, "
            "and missing evidence. Return the complete output contract, not a prose-only judgment."
        ),
    }.get(lane_id, "Analyze this topic using only the evidence pack.")
    payload = run_quality_checked_ai_agent(
        agent_id=lane_id,
        task=task,
        evidence_pack={"fallback": fallback, **_context_pack(topic, context)},
        output_contract=_lane_contract(lane_id),
        artifact_dir=artifact_dir,
        run_id=run_id,
        mode=ai_mode,
        fallback=fallback,
        timeout=120,
        max_attempts=3,
        min_total_text_chars=520 if lane_id.endswith("_critique_agent") else 700,
        semantic_review=lane_id in SEMANTIC_REVIEW_LANES,
        allow_dispatch=False,
    )
    if "topic_id" not in payload:
        payload["topic_id"] = topic["id"]
    payload["lane_id"] = lane_id
    return payload


def _write_lane_artifact(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    analysis_run_id: str,
    topic_id: str,
    lane_id: str,
    payload: dict[str, Any],
) -> str:
    out_dir = artifact_dir / "analysis"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{topic_id}.{lane_id}.research-expansion.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    artifact_id = _artifact_id(analysis_run_id, topic_id, lane_id)
    now = utc_now()
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type,
           size_bytes, created_at, raw_json)
        VALUES (?, ?, NULL, 'research_expansion_lane_json', ?, NULL, 'application/json', ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          uri=excluded.uri,
          size_bytes=excluded.size_bytes,
          created_at=excluded.created_at,
          raw_json=excluded.raw_json
        """,
        (
            artifact_id,
            run_id,
            str(path),
            path.stat().st_size,
            now,
            json.dumps({"topic_id": topic_id, "lane_id": lane_id}, ensure_ascii=False, sort_keys=True),
        ),
    )
    return artifact_id


def _write_lane_attempt_artifact(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    analysis_run_id: str,
    topic_id: str,
    lane_id: str,
    payload: dict[str, Any],
    acceptance: dict[str, Any],
    preserved_artifact_id: str,
) -> dict[str, str]:
    """Persist a failed refresh without replacing the last accepted lane.

    The canonical lane artifact is a last-known-good research result. Provider
    outages and failed refreshes are immutable attempt diagnostics, not new
    canonical state.
    """

    attempted_at = utc_now()
    payload_json = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    attempt_digest = _digest(
        analysis_run_id,
        topic_id,
        lane_id,
        attempted_at,
        payload_json,
        size=20,
    )
    status = re.sub(
        r"[^a-z0-9_.-]+",
        "_",
        str(acceptance.get("status") or "failed_attempt").strip().lower(),
    ).strip("_") or "failed_attempt"
    stamp = re.sub(r"[^0-9A-Za-z]+", "", attempted_at)
    out_dir = artifact_dir / "analysis-attempts" / topic_id / lane_id
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{stamp}.{status}.{attempt_digest}.json"
    envelope = {
        "schema_version": "research-expansion-attempt-v1",
        "analysis_run_id": analysis_run_id,
        "topic_id": topic_id,
        "lane_id": lane_id,
        "attempted_at": attempted_at,
        "acceptance": acceptance,
        "preserved_last_known_good": True,
        "preserved_artifact_id": preserved_artifact_id,
        "payload": payload,
    }
    rendered = json.dumps(envelope, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    path.write_text(rendered, encoding="utf-8")
    artifact_id = f"research_expansion_attempt_{attempt_digest}"
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type,
           size_bytes, created_at, raw_json)
        VALUES (?, ?, NULL, 'research_expansion_lane_attempt_json', ?, ?,
                'application/json', ?, ?, ?)
        ON CONFLICT(id) DO NOTHING
        """,
        (
            artifact_id,
            run_id,
            str(path),
            hashlib.sha256(rendered.encode("utf-8")).hexdigest(),
            path.stat().st_size,
            attempted_at,
            json.dumps(
                {
                    "topic_id": topic_id,
                    "lane_id": lane_id,
                    "status": status,
                    "preserved_artifact_id": preserved_artifact_id,
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
        ),
    )
    return {"artifact_id": artifact_id, "uri": str(path)}


def _recover_accepted_lane_receipt(
    *,
    artifact_dir: Path,
    run_id: str,
    topic_id: str,
    lane_id: str,
    upstream_lane_digest: str,
    ai_mode: str | None,
    context: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]] | None:
    """Revalidate immutable model receipts before spending another model call."""

    for receipt in load_accepted_primary_agent_receipts(
        artifact_dir,
        agent_id=lane_id,
        run_id=run_id,
        topic_id=topic_id,
    ):
        output = receipt.get("output")
        if not isinstance(output, dict):
            continue
        # JSON round-trip prevents formal validators from mutating the stored
        # owner-only receipt while adding current grounding repairs.
        payload = json.loads(json.dumps(output, ensure_ascii=False, sort_keys=True))
        payload["_upstream_lane_digest"] = upstream_lane_digest
        acceptance = _classify_lane_payload(
            payload,
            lane_id=lane_id,
            ai_mode=ai_mode,
            context=context,
        )
        if not acceptance["accepted"]:
            continue
        payload["_recovery"] = {
            "kind": "accepted_primary_agent_receipt",
            "context_id": str(receipt.get("context_id") or ""),
            "completed_at": str(receipt.get("completed_at") or ""),
            "receipt_path": str(receipt.get("receipt_path") or ""),
            "revalidated_at": utc_now(),
        }
        return payload, acceptance, receipt
    return None


def _persist_canonical_lane_round(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    analysis_run_id: str,
    topic_id: str,
    lane_id: str,
    payload: dict[str, Any],
    status: str,
) -> str:
    artifact_id = _write_lane_artifact(
        conn,
        run_id=run_id,
        artifact_dir=artifact_dir,
        analysis_run_id=analysis_run_id,
        topic_id=topic_id,
        lane_id=lane_id,
        payload=payload,
    )
    conn.execute(
        """
        INSERT INTO analysis_rounds
          (id, analysis_run_id, topic_id, lane_id, round_index, status, artifact_id,
           summary, raw_json, created_at)
        VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?)
        ON CONFLICT(analysis_run_id, topic_id, lane_id, round_index) DO UPDATE SET
          status=excluded.status,
          artifact_id=excluded.artifact_id,
          summary=excluded.summary,
          raw_json=excluded.raw_json
        """,
        (
            _round_id(analysis_run_id, topic_id, lane_id),
            analysis_run_id,
            topic_id,
            lane_id,
            status,
            artifact_id,
            str(payload.get("summary") or payload.get("lineage_summary") or ""),
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
            utc_now(),
        ),
    )
    return artifact_id


def _persist_hypotheses(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    hypotheses: list[dict[str, Any]],
) -> int:
    now = utc_now()
    count = 0
    for hypothesis in hypotheses:
        title = trim_text(str(hypothesis.get("title") or ""), 260)
        if not title:
            continue
        hypothesis_id = _hypothesis_id(topic_id, title)
        evidence_ids = [str(item) for item in hypothesis.get("evidence_ids", []) if str(item)]
        payload = {**hypothesis, "status": str(hypothesis.get("status") or "candidate")}
        conn.execute(
            """
            INSERT INTO research_hypotheses
              (id, topic_id, title, layer, status, confidence, evidence_ids_json,
               hypothesis_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(topic_id, title) DO UPDATE SET
              layer=excluded.layer,
              status=excluded.status,
              confidence=excluded.confidence,
              evidence_ids_json=excluded.evidence_ids_json,
              hypothesis_json=excluded.hypothesis_json,
              updated_at=excluded.updated_at
            """,
            (
                hypothesis_id,
                topic_id,
                title,
                str(hypothesis.get("layer") or "inference"),
                str(payload["status"]),
                float(hypothesis.get("confidence") or 0),
                json.dumps(evidence_ids, ensure_ascii=False),
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        count += 1
    return count


def _persist_exploration_tasks(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    tasks: list[dict[str, Any]],
    origin_run_id: str,
    analysis_run_id: str,
) -> int:
    now = utc_now()
    count = 0
    for task in tasks:
        task = _normalize_exploration_task_contract(task)
        task_type = str(task.get("task_type") or "")
        query = trim_text(str(task.get("query") or ""), 400)
        if not task_type or not query:
            continue
        payload = {
            **task,
            "status": str(task.get("status") or "candidate"),
            "generated_by": "research_expansion.mine",
            "origin_run_id": origin_run_id,
            "analysis_run_id": analysis_run_id,
        }
        conn.execute(
            """
            INSERT INTO exploration_tasks
              (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
               query, rationale, task_json, created_at, updated_at)
            VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
              status=excluded.status,
              priority=excluded.priority,
              privacy_scope=excluded.privacy_scope,
              rationale=excluded.rationale,
              task_json=excluded.task_json,
              updated_at=excluded.updated_at
            """,
            (
                _task_id(topic_id, task_type, query),
                topic_id,
                task_type,
                str(payload["status"]),
                str(task.get("priority") or "p1"),
                str(task.get("privacy_scope") or "public"),
                query,
                str(task.get("rationale") or ""),
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        count += 1
    return count


def run_research_expansion(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    top_clusters: int = 5,
    lanes: tuple[str, ...] = RESEARCH_EXPANSION_LANES,
    ai_mode: str | None = None,
    topic_ids: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    conn.row_factory = sqlite3.Row
    trace_path = artifact_dir / "research-expansion.jsonl"
    if topic_ids is not None and not tuple(
        str(item).strip() for item in topic_ids if str(item).strip()
    ):
        result = {
            "status": "blocked_missing_topic_scope",
            "run_id": run_id,
            "analysis_run_id": None,
            "topic_count": 0,
            "selected_topic_ids": [],
            "round_count": 0,
            "resumed_round_count": 0,
            "recovered_round_count": 0,
            "accepted_round_count": 0,
            "blocked_round_count": 0,
            "failed_quality_round_count": 0,
            "hypothesis_count": 0,
            "exploration_task_count": 0,
            "lane_ids": list(lanes),
        }
        append_jsonl(
            trace_path,
            {
                "event": "research_expansion.blocked_missing_topic_scope",
                **result,
                "at": utc_now(),
            },
        )
        return result
    if topic_ids is not None:
        topics = select_active_topics_by_ids(conn, topic_ids)
    else:
        edition_topic_ids = _materialize_edition_research_topics(
            conn,
            run_id=run_id,
            limit=top_clusters,
        )
        topics = (
            select_active_topics_by_ids(conn, edition_topic_ids)
            if edition_topic_ids
            else _select_topics(conn, limit=top_clusters, run_id=run_id)
        )
        if edition_topic_ids:
            append_jsonl(
                trace_path,
                {
                    "event": "research_expansion.edition_topics_materialized",
                    "run_id": run_id,
                    "topic_ids": edition_topic_ids,
                    "at": utc_now(),
                },
            )
    analysis_run_id = _analysis_run_id(run_id)
    now = utc_now()
    conn.execute(
        """
        INSERT INTO analysis_runs
          (id, run_id, contract_id, status, selected_topics_json, started_at, finished_at, raw_json)
        VALUES (?, ?, 'research-expansion', 'running', ?, ?, NULL, ?)
        ON CONFLICT(id) DO UPDATE SET
          status='running',
          selected_topics_json=excluded.selected_topics_json,
          started_at=excluded.started_at,
          finished_at=NULL,
          raw_json=excluded.raw_json
        """,
        (
            analysis_run_id,
            run_id,
            json.dumps([topic["id"] for topic in topics], ensure_ascii=False),
            now,
            json.dumps({"lane_ids": list(lanes), "top_clusters": top_clusters}, ensure_ascii=False, sort_keys=True),
        ),
    )
    # A long-running model lane may be terminated by the service wall-clock
    # budget. Persist the run anchor before the first remote call so completed
    # lanes can be resumed instead of recomputed.
    conn.commit()
    round_count = 0
    resumed_round_count = 0
    recovered_round_count = 0
    accepted_round_count = 0
    blocked_round_count = 0
    failed_quality_round_count = 0
    hypothesis_count = 0
    exploration_task_count = 0
    for topic in topics:
        topic_id = str(topic["id"])
        context = _topic_context(conn, topic_id)
        lane_payloads: dict[str, dict[str, Any]] = {}
        lane_acceptance: dict[str, dict[str, Any]] = {}
        persisted_rounds = {
            str(row["lane_id"]): row
            for row in conn.execute(
                """
                SELECT lane_id, status, artifact_id, raw_json
                FROM analysis_rounds
                WHERE analysis_run_id = ? AND topic_id = ? AND round_index = 1
                """,
                (analysis_run_id, topic_id),
            ).fetchall()
        }
        for lane_id in lanes:
            accepted_prior_outputs = {
                prior_lane_id: prior_payload
                for prior_lane_id, prior_payload in lane_payloads.items()
                if lane_acceptance.get(prior_lane_id, {}).get("accepted")
            }
            evidence_context = (
                _context_with_referenced_source_documents(
                    conn,
                    context,
                    accepted_prior_outputs,
                )
                if lane_id == "deep_loop_synthesis_agent"
                else context
            )
            upstream_lane_digest = _accepted_prior_output_digest(
                accepted_prior_outputs,
                context=evidence_context,
            )
            lane_context = {
                **evidence_context,
                "specialist_lane_outputs": accepted_prior_outputs,
            }
            persisted = persisted_rounds.get(lane_id)
            if persisted is not None:
                payload = _loads(str(persisted["raw_json"] or ""))
                acceptance = _classify_lane_payload(
                    payload,
                    lane_id=lane_id,
                    ai_mode=ai_mode,
                    context=lane_context,
                )
                checkpoint_matches = (
                    str(payload.get("_upstream_lane_digest") or "") == upstream_lane_digest
                )
                if checkpoint_matches and acceptance["accepted"]:
                    prior_status = str(persisted["status"] or "")
                    if prior_status != "completed":
                        conn.execute(
                            """
                            UPDATE analysis_rounds
                            SET status='completed'
                            WHERE analysis_run_id=? AND topic_id=? AND lane_id=? AND round_index=1
                            """,
                            (analysis_run_id, topic_id, lane_id),
                        )
                        conn.commit()
                    lane_payloads[lane_id] = payload
                    lane_acceptance[lane_id] = acceptance
                    round_count += 1
                    resumed_round_count += 1
                    accepted_round_count += 1
                    append_jsonl(
                        trace_path,
                        {
                            "event": "research_expansion.lane_resumed",
                            "topic_id": topic_id,
                            "lane_id": lane_id,
                            "status": "completed",
                            "prior_status": prior_status,
                            "reclassified": prior_status != "completed",
                            "upstream_lane_digest": upstream_lane_digest,
                            "at": utc_now(),
                        },
                    )
                    continue
                append_jsonl(
                    trace_path,
                    {
                        "event": "research_expansion.lane_checkpoint_invalidated",
                        "topic_id": topic_id,
                        "lane_id": lane_id,
                        "reason": (
                            "upstream_lane_digest_changed"
                            if not checkpoint_matches
                            else "formal_acceptance_changed"
                        ),
                        "stored_upstream_lane_digest": str(payload.get("_upstream_lane_digest") or ""),
                        "current_upstream_lane_digest": upstream_lane_digest,
                        "blockers": acceptance.get("blockers", []),
                        "at": utc_now(),
                    },
                )
            recovered = _recover_accepted_lane_receipt(
                artifact_dir=artifact_dir,
                run_id=run_id,
                topic_id=topic_id,
                lane_id=lane_id,
                upstream_lane_digest=upstream_lane_digest,
                ai_mode=ai_mode,
                context=lane_context,
            )
            if recovered is not None:
                payload, acceptance, receipt = recovered
                lane_payloads[lane_id] = payload
                lane_acceptance[lane_id] = acceptance
                artifact_id = _persist_canonical_lane_round(
                    conn,
                    run_id=run_id,
                    artifact_dir=artifact_dir,
                    analysis_run_id=analysis_run_id,
                    topic_id=topic_id,
                    lane_id=lane_id,
                    payload=payload,
                    status=acceptance["status"],
                )
                round_count += 1
                recovered_round_count += 1
                accepted_round_count += 1
                append_jsonl(
                    trace_path,
                    {
                        "event": "research_expansion.lane_recovered",
                        "topic_id": topic_id,
                        "lane_id": lane_id,
                        "status": acceptance["status"],
                        "artifact_id": artifact_id,
                        "receipt_context_id": str(receipt.get("context_id") or ""),
                        "receipt_completed_at": str(receipt.get("completed_at") or ""),
                        "upstream_lane_digest": upstream_lane_digest,
                        "at": utc_now(),
                    },
                )
                conn.commit()
                continue
            fallback_payload = _lane_payload(topic, lane_context, lane_id)
            payload = _ai_lane_payload(
                topic=topic,
                context=lane_context,
                lane_id=lane_id,
                fallback=fallback_payload,
                artifact_dir=artifact_dir,
                run_id=run_id,
                ai_mode=ai_mode,
            )
            payload["_upstream_lane_digest"] = upstream_lane_digest
            lane_payloads[lane_id] = payload
            acceptance = _classify_lane_payload(
                payload,
                lane_id=lane_id,
                ai_mode=ai_mode,
                context=lane_context,
            )
            lane_acceptance[lane_id] = acceptance
            preserve_last_known_good = bool(
                persisted is not None
                and str(persisted["status"] or "") == "completed"
                and not acceptance["accepted"]
            )
            attempt_artifact: dict[str, str] | None = None
            if preserve_last_known_good:
                attempt_artifact = _write_lane_attempt_artifact(
                    conn,
                    run_id=run_id,
                    artifact_dir=artifact_dir,
                    analysis_run_id=analysis_run_id,
                    topic_id=topic_id,
                    lane_id=lane_id,
                    payload=payload,
                    acceptance=acceptance,
                    preserved_artifact_id=str(persisted["artifact_id"] or ""),
                )
            else:
                _persist_canonical_lane_round(
                    conn,
                    run_id=run_id,
                    artifact_dir=artifact_dir,
                    analysis_run_id=analysis_run_id,
                    topic_id=topic_id,
                    lane_id=lane_id,
                    payload=payload,
                    status=acceptance["status"],
                )
            append_jsonl(
                trace_path,
                {
                    "event": "research_expansion.lane_finished",
                    "topic_id": topic_id,
                    "lane_id": lane_id,
                    "status": acceptance["status"],
                    "blockers": acceptance["blockers"],
                    "preserved_last_known_good": preserve_last_known_good,
                    "attempt_artifact_uri": (
                        attempt_artifact.get("uri") if attempt_artifact is not None else None
                    ),
                    "at": utc_now(),
                },
            )
            round_count += 1
            if acceptance["accepted"]:
                accepted_round_count += 1
            elif acceptance["status"] == "blocked_model_unavailable":
                blocked_round_count += 1
            else:
                failed_quality_round_count += 1
            # Lane-level durability is intentional: it bounds lost work to one
            # model lane if systemd, the provider, or the host interrupts a run.
            conn.commit()
        insight_payload = (
            lane_payloads.get("insight_mining_agent", {})
            if lane_acceptance.get("insight_mining_agent", {}).get("accepted")
            else {}
        )
        excavation_payload = (
            lane_payloads.get("contextual_excavation_gate_agent", {})
            if lane_acceptance.get("contextual_excavation_gate_agent", {}).get("accepted")
            else {}
        )
        planner_payload = (
            lane_payloads.get("exploration_planner_agent", {})
            if lane_acceptance.get("exploration_planner_agent", {}).get("accepted")
            else {}
        )
        hypothesis_count += _persist_hypotheses(
            conn,
            topic_id=topic_id,
            hypotheses=[item for item in insight_payload.get("hypotheses", []) if isinstance(item, dict)],
        )
        exploration_task_count += _persist_exploration_tasks(
            conn,
            topic_id=topic_id,
            origin_run_id=run_id,
            analysis_run_id=analysis_run_id,
            tasks=[
                item
                for item in [
                    *excavation_payload.get("tasks", []),
                    *planner_payload.get("tasks", []),
                ]
                if isinstance(item, dict)
            ],
        )
    run_status = (
        "completed"
        if accepted_round_count == round_count
        else "blocked_model_unavailable"
        if accepted_round_count == 0 and blocked_round_count
        else "partial_quality_failure"
    )
    conn.execute(
        "UPDATE analysis_runs SET status = ?, finished_at = ? WHERE id = ?",
        (run_status, utc_now(), analysis_run_id),
    )
    conn.commit()
    result = {
        "status": "pass" if run_status == "completed" else run_status,
        "analysis_run_id": analysis_run_id,
        "topic_count": len(topics),
        "round_count": round_count,
        "resumed_round_count": resumed_round_count,
        "recovered_round_count": recovered_round_count,
        "accepted_round_count": accepted_round_count,
        "blocked_round_count": blocked_round_count,
        "failed_quality_round_count": failed_quality_round_count,
        "hypothesis_count": hypothesis_count,
        "exploration_task_count": exploration_task_count,
        "lane_ids": list(lanes),
    }
    append_jsonl(trace_path, {"event": "research_expansion.completed", **result, "at": utc_now()})
    return result
