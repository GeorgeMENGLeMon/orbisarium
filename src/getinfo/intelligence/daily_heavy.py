from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.collectors.common import trim_text
from getinfo.intelligence.ai_agents import run_quality_checked_ai_agent
from getinfo.intelligence.agent_quality_loop import (
    build_agent_shared_context,
    classify_formal_agent_output,
    load_accepted_primary_agent_receipts,
)
from getinfo.intelligence.corporate_lab_strategy import build_corporate_lab_strategy
from getinfo.intelligence.expert_corpus import (
    collect_expert_corpus_documents,
    expand_expert_corpus_with_openalex_papers,
    load_expert_corpus_from_db,
    sync_expert_corpus_seed,
)
from getinfo.intelligence.experiment_context import experiment_result_context_for_topic
from getinfo.intelligence.expert_lens import load_expert_lens_profiles
from getinfo.intelligence.expert_lens_depth_runner import run_expert_lens_depth_loop
from getinfo.intelligence.research_action_loop import research_action_context_for_topic
from getinfo.intelligence.topics import select_active_topics_by_ids
from getinfo.utils import append_jsonl, utc_now

LANES = (
    "source_coverage_agent",
    "paper_research_agent",
    "people_graph_agent",
    "platform_product_agent",
    "community_signal_agent",
    "market_finance_agent",
    "teaching_agent",
    "skeptical_qa_agent",
    "synthesis_forecast_agent",
)
SEMANTIC_REVIEW_LANES = {"skeptical_qa_agent", "synthesis_forecast_agent"}

ANALYSIS_RUBRIC_VERSION = "analysis-first-rubric-v1"
ANALYSIS_PHASES = {"pre_experiment", "post_experiment"}

PRE_EXPERIMENT_EPISTEMIC_LIMITS = {
    "completeness_limited_by_selection": (
        "The selected evidence is sufficient to define a research plan, but it does not "
        "establish exhaustive coverage."
    ),
    "external_url_requirement_not_met_by_internal_receipts": (
        "The current claim is grounded in frozen dossier evidence, but external result "
        "URLs must be attached before final promotion."
    ),
    "generalization_not_established": (
        "Generalization remains an experiment-bound claim and cannot be asserted before "
        "the post-experiment review."
    ),
    "quantitative_efficacy_not_established": (
        "Quantitative efficacy remains an experiment-bound claim and cannot be asserted "
        "before the post-experiment review."
    ),
    "experiment_results_not_available": (
        "No experiment result is expected yet in the pre-experiment planning phase; "
        "measured claims remain restricted until the lifecycle runs."
    ),
    "research_actions_not_executed": (
        "Research actions are planned but not yet executed in the pre-experiment phase; "
        "execution claims remain restricted until receipts exist."
    ),
}

SCOPABLE_POST_EXPERIMENT_LIMITS = {
    "completeness_limited_by_selection",
    "external_url_requirement_not_met_by_internal_receipts",
    "experiment_results_not_available",
    "experiment_receipts_not_fully_inspectable",
    "no_public_fact_evidence",
    "research_actions_not_executed",
}

def _env_bool(name: str, *, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off", "none"}


def _env_int(name: str, *, default: int, minimum: int = 0) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return max(minimum, int(raw))
    except ValueError:
        return default


def _env_float(name: str, *, default: float, minimum: float = 1.0) -> float:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return max(minimum, float(raw))
    except ValueError:
        return default


def _daily_heavy_lane_ai_mode(ai_mode: str | None) -> str | None:
    return os.environ.get("GETINFO_DAILY_HEAVY_LANE_AI_MODE", ai_mode)


def _daily_heavy_record_ai_mode(ai_mode: str | None) -> str | None:
    return os.environ.get("GETINFO_DAILY_HEAVY_RECORD_AI_MODE", ai_mode)

RESEARCH_EXPANSION_LANES = {
    "lab_strategy_agent",
    "paper_lineage_agent",
    "reproduction_planner_agent",
    "insight_mining_agent",
    "exploration_planner_agent",
}

TOPIC_TEACHING_LENSES = {
    "topic_formal_reasoning": {
        "mechanism": (
            "Treat formal-reasoning signals as search-plus-verification systems, not as one-shot answers. "
            "The useful question is how a model proposes proof plans, decomposes lemmas, searches alternatives, "
            "and uses external or human verification to prune wrong paths."
        ),
        "prerequisites": ["formal problem definition", "lemma graph", "proof assistant basics", "self-verification"],
        "steps": [
            "Rewrite the problem as definitions, known tools, constraints, and target statement.",
            "Generate multiple proof plans with explicit theorem and lemma dependencies.",
            "Search for counterexamples and verify local steps before compressing the final proof.",
            "Port stable subclaims into Lean/Isabelle or a human-auditable lemma graph.",
        ],
    },
    "topic_ai_for_science": {
        "mechanism": (
            "Treat AI-for-science signals as hypothesis-to-experiment loops. The value is whether the system "
            "connects ideas to data, simulation, benchmark, lab validation, or reproducible code."
        ),
        "prerequisites": ["problem domain primer", "dataset/benchmark", "validation protocol", "baseline reproduction"],
        "steps": [
            "Identify the scientific question, data source, model role, and validation method.",
            "Reproduce a minimal baseline before changing the model or prompt.",
            "Record what would count as experimental confirmation versus commentary.",
        ],
    },
    "topic_ai_capital": {
        "mechanism": (
            "Treat market signals as catalyst chains. AI may be the visible story, while rates, tax treatment, "
            "capex, headcount, shareholder pressure, and accounting rules can be the hidden drivers."
        ),
        "prerequisites": ["rates and liquidity", "capex accounting", "headcount/cost structure", "AI infrastructure economics"],
        "steps": [
            "Map policy/rates/tax/accounting changes to company cost structure.",
            "Connect layoffs, buybacks, capex, cloud contracts, and GPU orders to stock reaction.",
            "Separate real productivity effects from financial re-pricing narratives.",
        ],
    },
    "topic_safety_runtime": {
        "mechanism": (
            "Treat transparency, interpretability, debugging, misuse, and misalignment signals as observability problems. "
            "The useful question is whether a model's intermediate states, latent variables, reasoning trajectory, and failure modes "
            "can be inspected well enough to support debugging, auditing, and alignment work."
        ),
        "prerequisites": ["model interpretability", "latent representation probing", "debugging traces", "safety evaluation"],
        "steps": [
            "Identify what internal state or trajectory the source claims can be observed.",
            "Separate variable transparency from algorithm transparency and debugging usefulness.",
            "Design probes, decoders, or trace summaries that test whether humans can inspect the latent process.",
            "Compare against a baseline model or task where intermediate reasoning is easier to observe.",
        ],
    },
    "topic_ai_infra": {
        "mechanism": (
            "Treat AI-infra signals as bottleneck changes in compute, memory, networking, inference cost, "
            "scheduler reliability, model serving, and developer workflow."
        ),
        "prerequisites": ["GPU memory hierarchy", "serving latency", "throughput/cost metrics", "deployment reliability"],
        "steps": [
            "Translate the update into measurable latency, throughput, memory, or cost metrics.",
            "Find a minimal benchmark or repo that can be reproduced locally.",
            "Map the result to model orchestration, agent runtime, or research experiments.",
        ],
    },
    "topic_agent_runtime": {
        "mechanism": (
            "Treat agent-runtime signals as reliability changes in context capture, tool permissions, state, "
            "audit trails, recovery, and human approval points."
        ),
        "prerequisites": ["tool permissions", "state persistence", "run traces", "human-in-the-loop review"],
        "steps": [
            "Map the feature to context, tools, permissions, state, recovery, audit, and report output.",
            "Choose whether it belongs in collectors, analyst lanes, renderer, WebUI, or ops automation.",
            "Write a failure test for missing sources, expired login, absent URLs, or shallow output.",
        ],
    },
    "topic_research_workflow": {
        "mechanism": (
            "Treat research-workflow signals as changes in the loop from source reading to evidence capture, "
            "analysis artifact, experiment design, implementation, and reusable knowledge. The useful question is "
            "whether the workflow makes future research more inspectable, reproducible, and easier to extend."
        ),
        "prerequisites": ["source capture", "analysis artifacts", "reproducible experiments", "knowledge-base linking"],
        "steps": [
            "Read the original source and split claims, mechanisms, evidence, and limitations.",
            "Attach source chunks to an analysis artifact before rendering any note.",
            "Compile one learning task, one reproduction task, and one extension task.",
            "Write the result back into StudyOS as a draft with evidence ids and next actions.",
        ],
    },
}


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


def _text_value(value: Any) -> str:
    if value in (None, ""):
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        primary = next(
            (
                _text_value(value.get(key))
                for key in ("step", "title", "action", "task", "claim", "summary", "text", "name")
                if _text_value(value.get(key))
            ),
            "",
        )
        detail = next(
            (
                _text_value(value.get(key))
                for key in (
                    "success_criteria",
                    "description",
                    "rationale",
                    "why",
                    "result",
                    "value",
                )
                if _text_value(value.get(key))
            ),
            "",
        )
        if primary and detail and detail != primary:
            return f"{primary}: {detail}"
        if primary or detail:
            return primary or detail
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    if isinstance(value, (list, tuple, set)):
        return _join_text_values(value, separator="; ")
    return str(value).strip()


def _join_text_values(
    values: Any,
    *,
    separator: str = "; ",
    limit: int | None = None,
) -> str:
    raw_items = list(values) if isinstance(values, (list, tuple, set)) else [values]
    if limit is not None:
        raw_items = raw_items[: max(0, limit)]
    items = [_text_value(value) for value in raw_items]
    return separator.join(item for item in items if item)


def _analysis_run_id(
    run_id: str,
    analysis_phase: str = "post_experiment",
) -> str:
    return f"analysis_{_digest(run_id, analysis_phase)}"


def _artifact_id(analysis_run_id: str, topic_id: str, lane_id: str) -> str:
    return f"artifact_{_digest(analysis_run_id, topic_id, lane_id)}"


def _round_id(analysis_run_id: str, topic_id: str, lane_id: str, round_index: int) -> str:
    return f"round_{_digest(analysis_run_id, topic_id, lane_id, round_index)}"


def _daily_context_digest(context: dict[str, Any]) -> str:
    encoded = json.dumps(
        context,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _normalized_analysis_phase(value: str | None) -> str:
    phase = str(value or "post_experiment").strip().lower()
    if phase not in ANALYSIS_PHASES:
        raise ValueError(
            f"unsupported analysis_phase {value!r}; expected one of {sorted(ANALYSIS_PHASES)}"
        )
    return phase


def _finding_id(analysis_run_id: str, topic_id: str, finding_type: str, title: str) -> str:
    return f"finding_{_digest(analysis_run_id, topic_id, finding_type, title)}"


def _forecast_id(analysis_run_id: str, topic_id: str, title: str) -> str:
    return f"forecast_{_digest(analysis_run_id, topic_id, title)}"


def _analysis_artifact_id(analysis_run_id: str, topic_id: str) -> str:
    return f"analysis_artifact_{_digest(analysis_run_id, topic_id)}"


def _upstream_research_topic_ids(
    conn: sqlite3.Connection,
    *,
    run_id: str | None,
) -> list[str]:
    if not run_id:
        return []
    row = conn.execute(
        """
        SELECT selected_topics_json
        FROM analysis_runs
        WHERE run_id = ?
          AND contract_id IN ('research-invention', 'research-expansion')
        ORDER BY COALESCE(finished_at, started_at) DESC, started_at DESC, id DESC
        LIMIT 1
        """,
        (run_id,),
    ).fetchone()
    if not row:
        return []
    try:
        values = json.loads(row["selected_topics_json"])
    except (TypeError, ValueError, json.JSONDecodeError):
        return []
    if not isinstance(values, list):
        return []
    return list(dict.fromkeys(str(value) for value in values if str(value).strip()))


def _select_topics(
    conn: sqlite3.Connection,
    *,
    limit: int,
    run_id: str | None = None,
) -> list[dict[str, Any]]:
    conn.row_factory = sqlite3.Row
    current_run_rows: list[sqlite3.Row] = []
    if run_id:
        current_run_rows = conn.execute(
            """
            SELECT
              rt.id,
              rt.title,
              COUNT(DISTINCT te.id) AS evidence_count,
              AVG(te.strength) AS avg_strength,
              COUNT(DISTINCT CASE WHEN te.layer = 'fact' THEN te.id END) AS fact_count,
              COUNT(DISTINCT CASE WHEN te.layer = 'commentary' THEN te.id END) AS commentary_count,
              COUNT(DISTINCT CASE WHEN te.privacy_level != 'public' THEN te.id END) AS private_count,
              MAX(ss.final_score) AS current_run_score
            FROM research_topics rt
            JOIN topic_evidence te ON te.topic_id = rt.id
            JOIN candidate_items ci
              ON ci.ref_type = 'normalized_event'
             AND ci.ref_id = te.ref_id
            JOIN signal_scores ss
              ON ss.candidate_id = ci.id
             AND ss.run_id = ?
            WHERE rt.status = 'active'
              AND te.evidence_type != 'source_candidate'
            GROUP BY rt.id, rt.title
            ORDER BY current_run_score DESC, avg_strength DESC, evidence_count DESC, rt.id ASC
            LIMIT ?
            """,
            (run_id, max(limit * 3, limit + 6)),
        ).fetchall()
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
        (max(limit * 3, limit + 6),),
    ).fetchall()
    ranked = [dict(row) for row in rows]
    supported_rows = conn.execute(
        """
        SELECT
          rt.id,
          rt.title,
          COUNT(DISTINCT te.id) AS evidence_count,
          AVG(te.strength) AS avg_strength,
          COUNT(DISTINCT CASE WHEN te.layer = 'fact' THEN te.id END) AS fact_count,
          COUNT(DISTINCT CASE WHEN te.layer = 'commentary' THEN te.id END) AS commentary_count,
          COUNT(DISTINCT CASE WHEN te.privacy_level != 'public' THEN te.id END) AS private_count,
          MAX(sd.updated_at) AS last_support_at
        FROM research_topics rt
        JOIN topic_evidence te ON te.topic_id = rt.id
        JOIN normalized_events supporting_event
          ON json_extract(supporting_event.normalized_json, '$.source_record_id') = te.ref_id
        JOIN source_documents sd
          ON sd.normalized_event_id = supporting_event.id
         AND sd.extraction_method != 'markdown_artifact_record_repair_alias'
        WHERE rt.status = 'active'
          AND te.evidence_type != 'source_candidate'
        GROUP BY rt.id, rt.title
        ORDER BY last_support_at DESC, avg_strength DESC, evidence_count DESC, rt.id ASC
        LIMIT ?
        """,
        (max(1, min(2, limit)),),
    ).fetchall()
    upstream_ids = _upstream_research_topic_ids(conn, run_id=run_id)
    upstream_by_id: dict[str, dict[str, Any]] = {}
    if upstream_ids:
        placeholders = ",".join("?" for _ in upstream_ids)
        upstream_rows = conn.execute(
            f"""
            SELECT
              rt.id,
              rt.title,
              COUNT(DISTINCT te.id) AS evidence_count,
              AVG(te.strength) AS avg_strength,
              COUNT(DISTINCT CASE WHEN te.layer = 'fact' THEN te.id END) AS fact_count,
              COUNT(DISTINCT CASE WHEN te.layer = 'commentary' THEN te.id END) AS commentary_count,
              COUNT(DISTINCT CASE WHEN te.privacy_level != 'public' THEN te.id END) AS private_count
            FROM research_topics rt
            JOIN topic_evidence te ON te.topic_id = rt.id
            WHERE rt.status = 'active'
              AND te.evidence_type != 'source_candidate'
              AND rt.id IN ({placeholders})
            GROUP BY rt.id, rt.title
            """,
            tuple(upstream_ids),
        ).fetchall()
        upstream_by_id = {str(row["id"]): dict(row) for row in upstream_rows}
    selected: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(topic: dict[str, Any]) -> None:
        topic_id = str(topic.get("id") or "")
        if topic_id and topic_id not in seen:
            selected.append(topic)
            seen.add(topic_id)

    # Preserve the exact event-bound cohort chosen by expansion/invention.
    for topic_id in upstream_ids:
        topic = upstream_by_id.get(topic_id)
        if topic is not None:
            add(topic)
        if len(selected) >= limit:
            return selected[:limit]

    # Daily attention follows evidence scored in this run. Historical topics
    # remain in the institute archive and can fill unused slots, but they must
    # not displace today's strongest newly observed signals.
    for row in current_run_rows:
        add(dict(row))
        if len(selected) >= limit:
            return selected[:limit]

    # Reserve a small window for targets that received newly captured supporting
    # evidence. The supporting document keeps its own identity; this only
    # prioritizes the explicitly linked target topic for another analysis pass.
    for row in supported_rows:
        add(dict(row))
        if len(selected) >= limit:
            return selected[:limit]

    # Keep explicit coverage windows. Average-strength ordering alone tends to
    # over-select one hot topic and under-select broad paper/research topics
    # whose lower average score hides many valuable source documents.
    required_topic_ids = (
        "topic_ai_capital",
        "topic_ai_infra",
        "topic_ai_research_methods",
        "topic_ai_for_science",
        "topic_formal_reasoning",
        "topic_safety_runtime",
        "topic_hosted_execution",
        "topic_agent_runtime",
        "topic_people_labs",
        "topic_policy_finance",
    )
    for required_topic_id in required_topic_ids:
        for row in ranked:
            if str(row.get("id")) == required_topic_id and int(row.get("evidence_count") or 0) > 0:
                add(row)
                break
    for row in ranked:
        add(row)
        if len(selected) >= limit:
            break
    return selected[:limit]


def _publication_document_rows(conn: sqlite3.Connection, publication_rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen_chunks: set[str] = set()
    for publication in publication_rows:
        publication_id = str(publication["id"] or "")
        publication_title = str(publication["title"] or "").strip()
        urls = [
            str(publication[key] or "").strip()
            for key in ("canonical_url", "pdf_url")
            if str(publication[key] or "").strip()
        ]
        predicates: list[str] = []
        params: list[str] = []
        if urls:
            placeholders = ",".join("?" for _ in urls)
            predicates.append(f"sd.source_url IN ({placeholders})")
            params.extend(urls)
        if publication_title:
            predicates.append("LOWER(sd.title) = LOWER(?)")
            params.append(publication_title)
        if not predicates:
            continue
        matched = conn.execute(
            f"""
            SELECT sd.id AS document_id, sd.title, sd.source_url, sd.source_type,
                   sd.privacy_scope, sd.extraction_method, sd.normalized_event_id,
                   dc.id AS chunk_id, dc.chunk_index,
                   dc.text AS chunk_text, dc.char_count, dc.raw_json AS chunk_raw_json
            FROM source_documents sd
            JOIN document_chunks dc ON dc.document_id = sd.id
            WHERE {" OR ".join(predicates)}
            ORDER BY
              CASE
                WHEN sd.source_url = ? THEN 0
                WHEN sd.source_url = ? THEN 1
                ELSE 2
              END,
              dc.chunk_index ASC
            LIMIT 80
            """,
            (*params, urls[0] if urls else "", urls[1] if len(urls) > 1 else ""),
        ).fetchall()
        for row in matched:
            chunk_id = str(row["chunk_id"] or "")
            if chunk_id and chunk_id in seen_chunks:
                continue
            if chunk_id:
                seen_chunks.add(chunk_id)
            item = dict(row)
            item["publication_id"] = publication_id
            item["publication_title"] = publication_title
            item["document_role"] = "publication_fulltext"
            rows.append(item)
    return rows


def _normalized_event_evidence_ids(signals: list[dict[str, Any]]) -> list[str]:
    return list(
        dict.fromkeys(
            str(signal.get("normalized_event_id") or "").strip()
            for signal in signals
            if str(signal.get("normalized_event_id") or "").strip()
        )
    )


def _resolve_context_evidence_ids(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    source_documents: list[dict[str, Any]],
    signals: list[dict[str, Any]],
) -> list[str]:
    """Resolve analysis references into the active dossier evidence namespace.

    A topic can be analyzed before it has a dossier. In that case normalized
    event ids remain the portable fallback. Once a dossier exists, formal
    review, experiments, and the finalizer must all reference its frozen
    document/chunk evidence ids instead of mixing two identifier namespaces.
    """

    fallback = _normalized_event_evidence_ids(signals)
    dossier_row = conn.execute(
        """
        SELECT id FROM research_dossiers
        WHERE primary_topic_id=?
        ORDER BY updated_at DESC, id ASC
        LIMIT 1
        """,
        (topic_id,),
    ).fetchone()
    if dossier_row is None or not source_documents:
        return fallback
    dossier_id = str(dossier_row[0] or "")
    document_ids = list(
        dict.fromkeys(
            str(row.get("document_id") or "").strip()
            for row in source_documents
            if str(row.get("document_id") or "").strip()
        )
    )
    chunk_ids = list(
        dict.fromkeys(
            str(row.get("chunk_id") or "").strip()
            for row in source_documents
            if str(row.get("chunk_id") or "").strip()
        )
    )
    predicates: list[str] = []
    params: list[object] = [dossier_id]
    if chunk_ids:
        predicates.append(
            "document_chunk_id IN (" + ",".join("?" for _ in chunk_ids) + ")"
        )
        params.extend(chunk_ids)
    if document_ids:
        predicates.append(
            "source_document_id IN (" + ",".join("?" for _ in document_ids) + ")"
        )
        params.extend(document_ids)
    if not predicates:
        return fallback
    rows = conn.execute(
        f"""
        SELECT evidence_id
        FROM dossier_evidence
        WHERE dossier_id=? AND ({' OR '.join(predicates)})
        ORDER BY position ASC, evidence_id ASC
        """,
        tuple(params),
    ).fetchall()
    resolved = list(
        dict.fromkeys(str(row[0] or "").strip() for row in rows if str(row[0] or "").strip())
    )
    return resolved or fallback


def _resolve_context_chunk_evidence_index(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    source_documents: list[dict[str, Any]],
) -> dict[str, dict[str, list[str]]]:
    """Map each document/chunk to its exact active-dossier evidence ids."""

    dossier_row = conn.execute(
        """
        SELECT id FROM research_dossiers
        WHERE primary_topic_id=?
        ORDER BY updated_at DESC, id ASC
        LIMIT 1
        """,
        (topic_id,),
    ).fetchone()
    if dossier_row is None or not source_documents:
        return {"by_chunk": {}, "by_document": {}}
    chunk_ids = list(
        dict.fromkeys(
            str(row.get("chunk_id") or "").strip()
            for row in source_documents
            if str(row.get("chunk_id") or "").strip()
        )
    )
    document_ids = list(
        dict.fromkeys(
            str(row.get("document_id") or "").strip()
            for row in source_documents
            if str(row.get("document_id") or "").strip()
        )
    )
    predicates: list[str] = []
    params: list[object] = [str(dossier_row[0] or "")]
    if chunk_ids:
        predicates.append(
            "document_chunk_id IN (" + ",".join("?" for _ in chunk_ids) + ")"
        )
        params.extend(chunk_ids)
    if document_ids:
        predicates.append(
            "source_document_id IN (" + ",".join("?" for _ in document_ids) + ")"
        )
        params.extend(document_ids)
    if not predicates:
        return {"by_chunk": {}, "by_document": {}}
    rows = conn.execute(
        f"""
        SELECT evidence_id, source_document_id, document_chunk_id
        FROM dossier_evidence
        WHERE dossier_id=? AND ({' OR '.join(predicates)})
        ORDER BY position ASC, evidence_id ASC
        """,
        tuple(params),
    ).fetchall()
    by_chunk: dict[str, list[str]] = {}
    by_document: dict[str, list[str]] = {}
    for row in rows:
        evidence_id = str(row["evidence_id"] or "").strip()
        chunk_id = str(row["document_chunk_id"] or "").strip()
        document_id = str(row["source_document_id"] or "").strip()
        if not evidence_id:
            continue
        if chunk_id:
            by_chunk.setdefault(chunk_id, []).append(evidence_id)
        if document_id:
            by_document.setdefault(document_id, []).append(evidence_id)
    return {
        "by_chunk": {
            key: list(dict.fromkeys(values)) for key, values in by_chunk.items()
        },
        "by_document": {
            key: list(dict.fromkeys(values)) for key, values in by_document.items()
        },
    }


def _analysis_evidence_ids(context: dict[str, Any]) -> list[str]:
    resolved = context.get("analysis_evidence_ids")
    if isinstance(resolved, list) and resolved:
        return list(dict.fromkeys(str(item) for item in resolved if str(item).strip()))
    return _normalized_event_evidence_ids(context.get("signals", []))


def _topic_context(conn: sqlite3.Connection, topic_id: str) -> dict[str, Any]:
    evidence_rows = conn.execute(
        """
        SELECT te.*, ne.normalized_json, re.url, re.title AS raw_title, s.name AS source_name,
               s.type AS source_type, s.platform AS source_platform
        FROM topic_evidence te
        LEFT JOIN normalized_events ne ON ne.id = te.ref_id AND te.evidence_type = 'normalized_event'
        LEFT JOIN raw_events re ON re.id = ne.raw_event_id
        LEFT JOIN sources s ON s.id = re.source_id
        WHERE te.topic_id = ?
          AND te.evidence_type != 'source_candidate'
        ORDER BY
          CASE
            WHEN EXISTS (
              SELECT 1
              FROM normalized_events supporting_event
              JOIN source_documents supporting_docs
                ON supporting_docs.normalized_event_id = supporting_event.id
               AND supporting_docs.extraction_method != 'markdown_artifact_record_repair_alias'
              WHERE json_extract(
                      supporting_event.normalized_json,
                      '$.source_record_id'
                    ) = te.ref_id
            ) THEN 0
            ELSE 1
          END,
          CASE
            WHEN json_extract(ne.normalized_json, '$.priority') = 'p0' THEN 0
            ELSE 1
          END,
          te.strength DESC,
          te.observed_at DESC
        LIMIT 20
        """,
        (topic_id,),
    ).fetchall()
    evidence_rows = [
        row
        for row in evidence_rows
        if not _is_internal_synthesis_reference(
            source_id=str(row["source_id"] or ""),
            source_type=str(row["source_type"] or ""),
            source_url=str(row["url"] or row["evidence_url"] or ""),
        )
    ]
    timeline_rows = conn.execute(
        """
        SELECT * FROM topic_timeline
        WHERE topic_id = ?
        ORDER BY event_date DESC, importance DESC
        LIMIT 30
        """,
        (topic_id,),
    ).fetchall()
    publication_rows = conn.execute(
        """
        SELECT DISTINCT p.*
        FROM publications p
        JOIN event_entities ee ON ee.entity_id = p.id OR ee.entity_id = p.entity_id
        JOIN topic_evidence te
          ON te.ref_id = ee.event_id
         AND te.evidence_type != 'source_candidate'
        WHERE te.topic_id = ?
        ORDER BY p.published_at DESC
        LIMIT 10
        """,
        (topic_id,),
    ).fetchall()
    edge_rows = conn.execute(
        """
        WITH topic_events AS (
          SELECT ref_id AS event_id
          FROM topic_evidence
          WHERE topic_id = ? AND evidence_type = 'normalized_event'
        ),
        topic_entities AS (
          SELECT DISTINCT entity_id
          FROM event_entities
          WHERE event_id IN (SELECT event_id FROM topic_events)
        )
        SELECT ee.*,
               fe.display_name AS from_name,
               fe.entity_type AS from_type,
               te.display_name AS to_name,
               te.entity_type AS to_type
        FROM entity_edges ee
        LEFT JOIN entities fe ON fe.id = ee.from_entity_id
        LEFT JOIN entities te ON te.id = ee.to_entity_id
        WHERE ee.evidence_event_id IN (SELECT event_id FROM topic_events)
           OR ee.from_entity_id IN (SELECT entity_id FROM topic_entities)
           OR ee.to_entity_id IN (SELECT entity_id FROM topic_entities)
        ORDER BY ee.last_seen_at DESC, ee.confidence DESC
        LIMIT 40
        """,
        (topic_id,),
    ).fetchall()
    document_rows = conn.execute(
        """
        SELECT sd.id AS document_id, sd.title, sd.source_url, sd.source_type,
               sd.privacy_scope, sd.extraction_method, sd.normalized_event_id,
               json_extract(dne.normalized_json, '$.source_record_id') AS supporting_target_event_id,
               dc.id AS chunk_id, dc.chunk_index,
               dc.text AS chunk_text, dc.char_count, dc.raw_json AS chunk_raw_json
        FROM topic_evidence te
        JOIN source_documents sd
          ON sd.normalized_event_id = te.ref_id
          OR (te.evidence_url IS NOT NULL AND sd.source_url = te.evidence_url)
        LEFT JOIN normalized_events dne ON dne.id = sd.normalized_event_id
        JOIN document_chunks dc ON dc.document_id = sd.id
        WHERE te.topic_id = ?
          AND te.evidence_type != 'source_candidate'
        ORDER BY te.strength DESC, dc.chunk_index ASC
        LIMIT 160
        """,
        (topic_id,),
    ).fetchall()
    evidence_ref_ids = [str(row["ref_id"]) for row in evidence_rows if str(row["ref_id"] or "")]
    priority_document_rows: list[sqlite3.Row] = []
    if evidence_ref_ids:
        placeholders = ",".join("?" for _ in evidence_ref_ids)
        priority_document_rows = conn.execute(
            f"""
            SELECT sd.id AS document_id, sd.title, sd.source_url, sd.source_type,
                   sd.privacy_scope, sd.extraction_method, sd.normalized_event_id,
                   json_extract(dne.normalized_json, '$.source_record_id') AS supporting_target_event_id,
                   dc.id AS chunk_id, dc.chunk_index,
                   dc.text AS chunk_text, dc.char_count, dc.raw_json AS chunk_raw_json
            FROM source_documents sd
            LEFT JOIN normalized_events dne ON dne.id = sd.normalized_event_id
            JOIN document_chunks dc ON dc.document_id = sd.id
            WHERE sd.normalized_event_id IN ({placeholders})
            ORDER BY
              CASE sd.normalized_event_id
                {" ".join(f"WHEN ? THEN {idx}" for idx, _ in enumerate(evidence_ref_ids))}
                ELSE {len(evidence_ref_ids)}
              END,
              dc.chunk_index ASC
            LIMIT 160
            """,
            (*evidence_ref_ids, *evidence_ref_ids),
        ).fetchall()
    supporting_document_rows: list[sqlite3.Row] = []
    if evidence_ref_ids:
        placeholders = ",".join("?" for _ in evidence_ref_ids)
        supporting_document_rows = conn.execute(
            f"""
            SELECT sd.id AS document_id, sd.title, sd.source_url, sd.source_type,
                   sd.privacy_scope, sd.extraction_method, sd.normalized_event_id,
                   json_extract(dne.normalized_json, '$.source_record_id') AS supporting_target_event_id,
                   dc.id AS chunk_id, dc.chunk_index,
                   dc.text AS chunk_text, dc.char_count, dc.raw_json AS chunk_raw_json
            FROM normalized_events dne
            JOIN source_documents sd ON sd.normalized_event_id = dne.id
            JOIN document_chunks dc ON dc.document_id = sd.id
            WHERE json_extract(dne.normalized_json, '$.source_record_id') IN ({placeholders})
              AND sd.extraction_method != 'markdown_artifact_record_repair_alias'
            ORDER BY sd.updated_at DESC, dc.chunk_index ASC
            LIMIT 160
            """,
            tuple(evidence_ref_ids),
        ).fetchall()
    publication_document_rows = _publication_document_rows(conn, publication_rows)
    merged_document_rows: list[dict[str, Any]] = []
    seen_chunk_ids: set[str] = set()
    rows_by_chunk_id: dict[str, dict[str, Any]] = {}
    for row in [
        *(dict(row) for row in priority_document_rows),
        *(dict(row) for row in supporting_document_rows),
        *(dict(row) for row in document_rows),
        *publication_document_rows,
    ]:
        if not _usable_source_document_row(row):
            continue
        chunk_id = str(row.get("chunk_id") or "")
        if chunk_id and chunk_id in seen_chunk_ids:
            existing = rows_by_chunk_id[chunk_id]
            for key in ("publication_id", "publication_title", "document_role"):
                if row.get(key):
                    existing[key] = row[key]
            continue
        if chunk_id:
            seen_chunk_ids.add(chunk_id)
            rows_by_chunk_id[chunk_id] = row
        merged_document_rows.append(row)
        if len(merged_document_rows) >= 220:
            break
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
                "source_type": normalized.get("source_type") or row["source_type"],
                "source_platform": normalized.get("source_platform") or normalized.get("provider") or row["source_platform"],
                "strength": row["strength"],
                "layer": row["layer"],
                "privacy_level": row["privacy_level"],
                "symbol": normalized.get("symbol"),
                "group_id": normalized.get("group_id"),
                "quote": normalized.get("quote") if isinstance(normalized.get("quote"), dict) else {},
            }
        )
    context = {
        "signals": signals,
        "timeline": [dict(row) for row in timeline_rows],
        "publications": [dict(row) for row in publication_rows],
        "edges": [dict(row) for row in edge_rows],
        "source_documents": merged_document_rows,
    }
    context["analysis_evidence_ids"] = _resolve_context_evidence_ids(
        conn,
        topic_id=topic_id,
        source_documents=merged_document_rows,
        signals=signals,
    )
    context["analysis_evidence_index"] = _resolve_context_chunk_evidence_index(
        conn,
        topic_id=topic_id,
        source_documents=merged_document_rows,
    )
    return context


def _source_chunk_quality(row: dict[str, Any]) -> dict[str, Any]:
    raw = _loads(str(row.get("chunk_raw_json") or ""))
    quality = raw.get("content_quality") if isinstance(raw.get("content_quality"), dict) else {}
    if quality:
        return quality
    text = str(row.get("chunk_text") or "")
    title = str(row.get("title") or "")
    url = str(row.get("source_url") or "")
    if _is_low_information_source_chunk(text, title=title, url=url):
        return {"status": "low_information", "reason": "boilerplate_or_too_short", "score": 0.2}
    return {"status": "usable", "reason": "legacy_ungraded_chunk", "score": 0.55}


def _is_internal_synthesis_reference(
    *,
    source_id: str = "",
    source_type: str = "",
    source_url: str = "",
) -> bool:
    # The deep-research agent is also the transport for externally hosted
    # evidence. Classify the material itself, not the worker that discovered it.
    return bool(
        source_type == "deep_research_synthesis"
        or source_url.startswith("getinfo://exploration-synthesis/")
    )


def _usable_source_document_row(row: dict[str, Any]) -> bool:
    if str(row.get("extraction_method") or "") == "markdown_artifact_record_repair_alias":
        return False
    if _is_internal_synthesis_reference(
        source_type=str(row.get("source_type") or ""),
        source_url=str(row.get("source_url") or ""),
    ):
        return False
    return str(_source_chunk_quality(row).get("status") or "") == "usable"


AI_INFRA_ASSET_ROLES = {
    "NVDA": "GPU accelerator supply and AI training/inference capex",
    "AMD": "GPU accelerator competition and inference-cost pressure",
    "TSM": "advanced-node foundry capacity behind frontier chips",
    "ASML": "lithography equipment bottleneck for leading-edge supply",
    "AVGO": "networking, custom silicon, and AI datacenter connectivity",
    "MSFT": "Azure/OpenAI distribution, enterprise AI spend, and cloud capex",
    "GOOGL": "TPU/Gemini infrastructure, search economics, and cloud capex",
    "META": "open model deployment, recommender infrastructure, and AI capex",
    "AMZN": "AWS AI infrastructure demand and Trainium/Inferentia strategy",
    "ORCL": "GPU cloud capacity, sovereign/enterprise AI contracts, and datacenter financing",
    "^SOX": "semiconductor cycle and AI hardware risk appetite",
    "^IXIC": "growth-equity risk appetite and long-duration valuation pressure",
    "^GSPC": "broad US equity risk regime",
    "BTC-USD": "crypto liquidity and risk appetite",
    "ETH-USD": "crypto liquidity, AI/agent adjacent speculation, and risk appetite",
}

FINANCE_POLICY_TERMS = {
    "rates": ("rate", "fed", "yield", "interest", "liquidity", "利率", "降息", "加息", "美联储", "流动性"),
    "tax_accounting": ("section 174", "tax", "capitalization", "accounting", "deduct", "税法", "抵税", "资本化", "会计"),
    "labor": ("layoff", "headcount", "hiring", "labor", "裁员", "招聘", "员工", "人头"),
    "capex": ("capex", "datacenter", "data center", "gpu order", "cloud contract", "power", "算力", "数据中心", "云合同", "订单"),
    "supply_chain": ("tsmc", "asml", "semiconductor", "export control", "taiwan", "china", "半导体", "出口管制", "台积电"),
    "shareholder_pressure": ("shareholder", "margin", "buyback", "guidance", "earnings", "股东", "利润率", "回购", "财报", "指引"),
}


def _finance_catalyst_chain(topic: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    signals = context.get("signals", [])
    market_signals = [
        signal
        for signal in signals
        if signal.get("source_type") in {"market_data", "market_quote", "market_dashboard"}
        or signal.get("symbol")
        or signal.get("group_id") in {"ai_equities", "semiconductors", "cloud_infra", "rates", "crypto", "us_indices"}
    ]
    text_parts = [
        str(topic.get("title") or ""),
        *(str(signal.get("title") or "") for signal in signals),
        *(str(signal.get("summary") or "") for signal in signals),
        *(str(row.get("chunk_text") or "") for row in context.get("source_documents", [])[:12]),
    ]
    text_blob = " ".join(text_parts).lower()
    policy_terms = [
        name
        for name, tokens in FINANCE_POLICY_TERMS.items()
        if any(token.lower() in text_blob for token in tokens)
    ]
    snapshots = []
    for signal in market_signals:
        quote = signal.get("quote") if isinstance(signal.get("quote"), dict) else {}
        symbol = str(signal.get("symbol") or quote.get("symbol") or "").strip()
        title = str(signal.get("title") or symbol or "market asset")
        change = quote.get("change_percent")
        price = quote.get("price")
        role = AI_INFRA_ASSET_ROLES.get(symbol, "AI-linked market or macro indicator")
        snapshot = {
            "title": title,
            "symbol": symbol,
            "group_id": signal.get("group_id"),
            "price": price,
            "change_percent": change,
            "source_url": signal.get("url"),
            "ai_infra_role": role,
            "direction": "up" if isinstance(change, (int, float)) and change > 0 else "down" if isinstance(change, (int, float)) and change < 0 else "flat_or_unknown",
        }
        snapshots.append(snapshot)
    snapshots.sort(key=lambda item: abs(float(item.get("change_percent") or 0.0)), reverse=True)
    strongest = [
        f"{item['title']}"
        + (f" ({item['change_percent']:+.2f}%)" if isinstance(item.get("change_percent"), (int, float)) else "")
        for item in snapshots[:5]
    ]
    catalyst_chain = [
        {
            "step": "macro_policy",
            "question": "利率、美元流动性、税法或会计处理是否改变了科技公司的资本成本和利润表压力？",
            "evidence_status": "detected" if any(term in policy_terms for term in ("rates", "tax_accounting")) else "needs_backfill",
        },
        {
            "step": "company_cost_structure",
            "question": "这种压力是否传导到 headcount、R&D 资本化、margin、buyback、guidance 或股东信？",
            "evidence_status": "detected" if any(term in policy_terms for term in ("labor", "shareholder_pressure")) else "needs_backfill",
        },
        {
            "step": "ai_capex_supply_chain",
            "question": "公司是否继续扩大 GPU/ASIC、数据中心、电力、网络、云合同和模型训练/推理 capex？",
            "evidence_status": "detected" if any(term in policy_terms for term in ("capex", "supply_chain")) else "needs_backfill",
        },
        {
            "step": "market_repricing",
            "question": "股票、半导体指数、云厂商、crypto 或利率市场是否同步重定价？",
            "evidence_status": "detected" if snapshots else "needs_market_snapshot",
        },
        {
            "step": "research_constraint",
            "question": "这些资金与供应链变化会如何限制或催化模型规模、推理成本、开源生态、agent 产品化和科研机会？",
            "evidence_status": "inference_only",
        },
    ]
    verification_tasks = [
        "补最近 7-30 天 earnings call / 10-Q / investor presentation 中的 capex、margin、guidance 和 AI datacenter 证据。",
        "检查同一产业链资产是否同向：GPU 设计、晶圆代工、设备、云厂商、数据中心、电力与网络芯片。",
        "查利率、美元、科技股资金流和大型股东公开信，避免把宏观重定价误写成 AI 技术催化。",
        "若出现 Section 174、R&D 资本化或裁员叙事，补税法原文、公司财报科目和 headcount 时间线。",
    ]
    risks = [
        "单日价格不能证明产业因果，只能作为发现入口。",
        "market snapshot 必须和公司公告、财报、供应链或政策证据交叉验证。",
        "AI 可能只是可见叙事，隐藏驱动可能是利率、税法、margin、股东压力或宏观流动性。",
    ]
    if snapshots:
        summary = (
            f"本 topic 已捕获 {len(snapshots)} 条 AI/market snapshot。最强变动：{'; '.join(strongest) or '暂无'}。"
            "先把它视为资金侧与算力产业链的发现入口，再用 capex、云合同、GPU 供应、利率、税法和财报证据验证因果。"
        )
        needs = ["earnings_capex_backfill", "macro_policy_backfill", "supply_chain_cross_validation"]
    elif any(token in str(topic.get("id") or "") for token in ("capital", "infra")) or any(
        token in text_blob for token in ("market", "capex", "tax", "rate", "semiconductor", "nvidia", "datacenter", "finance")
    ):
        summary = (
            "这个 topic 有 AI infra / finance 相关性，但当前缺少直接 market snapshot。"
            "下一步应补行情、财报、capex、供应链、利率和政策证据，避免把产业故事写成无证据判断。"
        )
        needs = ["market_snapshot", "earnings_capex_backfill", "macro_policy_backfill"]
    else:
        summary = (
            "当前没有直接 finance/policy 证据；只有当它连接到 capex、供应链、利率、税法、裁员、估值或云合同，才应进入 Finance Info。"
        )
        needs = ["market_context"]
    return {
        "summary": summary,
        "market_snapshots": snapshots[:12],
        "catalyst_chain": catalyst_chain,
        "policy_terms": policy_terms,
        "verification_tasks": verification_tasks,
        "risks": risks,
        "needs": needs,
    }


def _lane_payload(topic: dict[str, Any], context: dict[str, Any], lane_id: str) -> dict[str, Any]:
    signals = context["signals"]
    source_types = sorted({str(signal.get("source_type") or "unknown") for signal in signals})
    fact_count = sum(1 for signal in signals if signal.get("layer") == "fact")
    commentary_count = sum(1 for signal in signals if signal.get("layer") == "commentary")
    private_count = sum(1 for signal in signals if signal.get("privacy_level") != "public")
    paper_count = len(context["publications"])
    edge_count = len(context["edges"])
    timeline_count = len(context["timeline"])
    document_chunk_count = len(context.get("source_documents", []))
    top_titles = [str(signal.get("title") or "Untitled") for signal in signals[:5]]

    base = {
        "topic_id": topic["id"],
        "topic_title": topic["title"],
        "lane_id": lane_id,
        "evidence_ids": _analysis_evidence_ids(context),
        "evidence_count": len(signals),
        "source_types": source_types,
        "fact_count": fact_count,
        "commentary_count": commentary_count,
        "private_count": private_count,
        "paper_count": paper_count,
        "edge_count": edge_count,
        "timeline_count": timeline_count,
        "source_document_chunks": document_chunk_count,
        "top_titles": top_titles,
    }
    if lane_id == "source_coverage_agent":
        summary = (
            f"Coverage spans {len(source_types)} source types: {', '.join(source_types) or 'none'}; "
            f"{document_chunk_count} original-document chunks are available for grounded analysis."
        )
        risks = []
        if len(source_types) < 2:
            risks.append("single_source_bias")
        if commentary_count > fact_count:
            risks.append("commentary_heavy")
        if document_chunk_count == 0:
            risks.append("missing_original_document_chunks")
        return {**base, "summary": summary, "risks": risks}
    if lane_id == "paper_research_agent":
        return {**base, "summary": f"{paper_count} paper records are currently linked to this topic.", "needs": ["paper_backfill", "author_resolution"] if paper_count == 0 else ["citation_followup"]}
    if lane_id == "people_graph_agent":
        edge_examples = []
        for edge in context["edges"][:5]:
            from_name = str(edge.get("from_name") or edge.get("from_entity_id") or "")
            to_name = str(edge.get("to_name") or edge.get("to_entity_id") or "")
            edge_type = str(edge.get("edge_type") or "related_to")
            if from_name and to_name:
                edge_examples.append(f"{from_name} --{edge_type}--> {to_name}")
        if edge_examples:
            summary = f"{edge_count} graph/entity edges are attached to this topic. Key edges: {'; '.join(edge_examples[:3])}."
        else:
            summary = (
                "No canonical person edges are attached yet, but entity extraction can still provide candidate authors, "
                "papers, organizations, and projects for graph expansion."
            )
        return {
            **base,
            "summary": summary,
            "edge_examples": edge_examples,
            "needs": ["canonical_people_resolution"] if edge_count < 2 else ["centrality_tracking", "person_entity_reconciliation"],
        }
    if lane_id == "platform_product_agent":
        platform_sources = [source for source in source_types if source in {"official_docs", "developer_platform", "official_blog", "research_page"}]
        return {**base, "summary": f"Platform/product evidence types: {', '.join(platform_sources) or 'not yet visible'}.", "needs": ["official_changelog_backfill"]}
    if lane_id == "community_signal_agent":
        return {**base, "summary": f"Commentary/private signals: {commentary_count + private_count}.", "needs": ["cross_validation"] if commentary_count + private_count else []}
    if lane_id == "market_finance_agent":
        finance_chain = _finance_catalyst_chain(topic, context)
        return {
            **base,
            **finance_chain,
            "summary": finance_chain["summary"],
            "needs": finance_chain["needs"],
        }
    if lane_id == "teaching_agent":
        lens = _teaching_lens(topic, signals)
        return {
            **base,
            "summary": lens["mechanism"],
            "learning_prerequisites": lens["prerequisites"],
            "implementation_steps": lens["steps"],
            "needs": ["background_primer", "paper_walkthrough", "implementation_path"],
        }
    if lane_id == "skeptical_qa_agent":
        blockers = []
        if not signals:
            blockers.append("no_evidence")
        if all(not signal.get("url") for signal in signals):
            blockers.append("missing_source_urls")
        if document_chunk_count == 0:
            blockers.append("missing_source_document_chunks")
        if fact_count == 0:
            blockers.append("no_public_fact_evidence")
        return {
            **base,
            "summary": f"QA blockers: {_join_text_values(blockers, separator=', ') or 'none'}",
            "blockers": blockers,
        }
    if lane_id == "synthesis_forecast_agent":
        evidence_ids = list(base["evidence_ids"])
        forecast_text = (
            f"Within 90 days, {topic['title']} will receive a new official source, paper, "
            "implementation repository, or measured result that either confirms or narrows "
            "the trajectory represented by the current evidence."
        )
        forecasts = []
        if evidence_ids:
            forecasts.append(
                {
                    "title": f"{topic['title']} 90-day evidence watch",
                    "forecast_text": forecast_text,
                    "horizon": "90 days from this analysis run",
                    "trigger_conditions": [
                        "a dated official publication, paper, repository, or measured result materially extends the current evidence",
                        "an independent source reproduces or directly challenges the observed mechanism",
                    ],
                    "disconfirming_conditions": [
                        "no qualifying public follow-up appears before the 90-day horizon",
                        "a stronger official or independently reproduced result contradicts the current trajectory",
                    ],
                    "evidence_ids": evidence_ids[:3],
                    "uncertainty": "high",
                    "confidence": 0.35,
                    "generation_mode": "deterministic_watch_forecast",
                }
            )
        return {
            **base,
            "summary": trim_text(
                f"{topic['title']} has {len(signals)} evidence items and {timeline_count} timeline points. "
                "The deterministic offline synthesis records a bounded monitoring forecast only; "
                "a live high-reasoning lane must replace it in dynamic production mode.",
                700,
            ),
            "inferences": [],
            "forecasts": forecasts,
            "forecast_watchpoints": forecasts,
            "forecast_seed": {
                "watch": top_titles[:3],
                "trigger": "new official source, paper, implementation repo, or measured result confirming or narrowing the trajectory",
            },
        }
    paper_phrase = (
        f"{paper_count} linked papers"
        if paper_count
        else "paper lineage still needs backfill"
    )
    graph_phrase = (
        f"{edge_count} graph/entity edges"
        if edge_count
        else "people/lab graph expansion is still pending"
    )
    return {
        **base,
        "summary": trim_text(
            f"{topic['title']} has {len(signals)} evidence items, {timeline_count} timeline points, "
            f"{paper_phrase}, and {graph_phrase}. Top evidence: {'; '.join(top_titles[:3])}.",
            700,
        ),
        "forecast_seed": {
            "watch": top_titles[:3],
            "trigger": "new official source, paper, implementation repo, or market catalyst confirming the trajectory",
        },
    }


def _daily_context_pack(topic: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    evidence_index = (
        context.get("analysis_evidence_index")
        if isinstance(context.get("analysis_evidence_index"), dict)
        else {}
    )
    by_chunk = (
        evidence_index.get("by_chunk")
        if isinstance(evidence_index.get("by_chunk"), dict)
        else {}
    )
    by_document = (
        evidence_index.get("by_document")
        if isinstance(evidence_index.get("by_document"), dict)
        else {}
    )

    def row_evidence_ids(row: dict[str, Any]) -> list[str]:
        chunk_id = str(row.get("chunk_id") or "")
        document_id = str(row.get("document_id") or "")
        normalized_event_id = str(row.get("normalized_event_id") or "")
        resolved = by_chunk.get(chunk_id) or by_document.get(document_id) or []
        if not resolved and normalized_event_id:
            resolved = [normalized_event_id]
        return list(dict.fromkeys(str(item) for item in resolved if str(item).strip()))[:8]

    source_document_chunks = [
        {
            "document_id": row.get("document_id"),
            "chunk_id": row.get("chunk_id"),
            "title": row.get("title"),
            "source_url": row.get("source_url"),
            "chunk_index": row.get("chunk_index"),
            "text": trim_text(str(row.get("chunk_text") or ""), 1200),
            "source_type": row.get("extraction_method") or "source_document",
            "privacy_scope": row.get("privacy_scope") or "public",
            "content_quality": _source_chunk_quality(row),
            "evidence_ids": row_evidence_ids(row),
            "publication_id": row.get("publication_id"),
            "publication_title": row.get("publication_title"),
            "document_role": row.get("document_role"),
        }
        for row in context.get("source_documents", [])[:120]
    ]
    return {
        "topic": topic,
        "analysis_phase": context.get("analysis_phase") or "post_experiment",
        "signals": context.get("signals", [])[:15],
        "timeline": context.get("timeline", [])[:15],
        "publications": context.get("publications", [])[:8],
        "edges": context.get("edges", [])[:10],
        "source_document_chunks": source_document_chunks,
        "document_chunks": source_document_chunks,
        "research_actions": context.get("research_actions") or {},
        "experiment_results": context.get("experiment_results") or {},
        "research_expansion": context.get("research_expansion") or {},
        "research_invention": context.get("research_invention") or {},
    }


def _expert_lens_signal_context(topic: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    signals = context.get("signals", [])
    top_titles = [str(signal.get("title") or "") for signal in signals[:5] if signal.get("title")]
    summaries = [str(signal.get("summary") or "") for signal in signals[:5] if signal.get("summary")]
    source_types = sorted({str(signal.get("source_type") or "unknown") for signal in signals})
    first_url = next((str(signal.get("url")) for signal in signals if signal.get("url")), "")
    return {
        "topic_id": str(topic.get("id") or ""),
        "title": str(topic.get("title") or topic.get("id") or "Untitled topic"),
        "summary": trim_text(" ".join([*top_titles, *summaries]), 1800),
        "topics": [str(topic.get("id") or ""), str(topic.get("title") or ""), *source_types],
        "source_url": first_url,
        "source_evidence_ids": _analysis_evidence_ids(context),
    }


def _expert_lens_source_chunks(context: dict[str, Any]) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    for row in context.get("source_documents", []):
        text = str(row.get("chunk_text") or "").strip()
        if not text:
            continue
        chunks.append(
            {
                "chunk_id": str(row.get("chunk_id") or ""),
                "document_id": str(row.get("document_id") or ""),
                "source_url": str(row.get("source_url") or ""),
                "title": str(row.get("title") or ""),
                "text": trim_text(text, 1400),
                "source_type": str(row.get("extraction_method") or "source_document"),
                "content_quality": _source_chunk_quality(row),
                "trust_tier": "private" if str(row.get("privacy_scope") or "public") != "public" else "source_document",
            }
        )
    return chunks


def _load_depth_artifact_excerpt(result: dict[str, Any]) -> dict[str, Any]:
    state_path = result.get("state_path")
    if not state_path:
        return {}
    path = Path(str(state_path))
    if not path.exists():
        return {}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    artifact = state.get("analysis_artifact") if isinstance(state, dict) else {}
    if not isinstance(artifact, dict):
        return {}
    return {
        "research_problem_reframe": artifact.get("research_problem_reframe", {}),
        "novelty_gap_map": artifact.get("novelty_gap_map", {}),
        "invention_hypotheses": artifact.get("invention_hypotheses", [])[:5] if isinstance(artifact.get("invention_hypotheses"), list) else [],
        "experiment_blueprints": artifact.get("experiment_blueprints", [])[:5] if isinstance(artifact.get("experiment_blueprints"), list) else [],
        "method_transfer_candidates": artifact.get("method_transfer_candidates", [])[:5] if isinstance(artifact.get("method_transfer_candidates"), list) else [],
        "next_exploration_tasks": artifact.get("next_exploration_tasks", [])[:5] if isinstance(artifact.get("next_exploration_tasks"), list) else [],
    }


def _load_depth_debate_excerpt(result: dict[str, Any]) -> dict[str, Any]:
    state_path = result.get("state_path")
    if not state_path:
        return {}
    path = Path(str(state_path))
    if not path.exists():
        return {}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    debate = state.get("debate_output") if isinstance(state, dict) else {}
    if not isinstance(debate, dict):
        return {}
    fields = [
        "consensus",
        "disagreement",
        "blind_spots",
        "hat_swapping_risks",
        "combined_experiments",
        "winning_lens_contributions",
        "rejected_lens_claims",
        "critic_score",
        "next_exploration_tasks",
    ]
    excerpt: dict[str, Any] = {}
    for field in fields:
        value = debate.get(field)
        if isinstance(value, list):
            excerpt[field] = value[:8]
        elif isinstance(value, dict):
            excerpt[field] = value
        elif value not in (None, ""):
            excerpt[field] = value
    return excerpt


def _expert_document_version_id(document: dict[str, Any]) -> str:
    document_id = str(document.get("id") or document.get("document_id") or "").strip()
    text = str(document.get("text") or document.get("abstract_or_summary") or "").strip()
    if not document_id or not text:
        return ""
    content_sha = hashlib.sha256(text.encode("utf-8")).hexdigest()[:20]
    return f"{document_id}:content:{content_sha}"


def _failed_expert_lens_ids(evaluation: dict[str, Any]) -> list[str]:
    lens_ids: list[str] = []
    for dimension in evaluation.get("dimensions") or []:
        if not isinstance(dimension, dict) or dimension.get("dimension") != "expert_corpus_coverage":
            continue
        for blocker in dimension.get("blockers") or []:
            prefix = "insufficient_expert_corpus:"
            if str(blocker).startswith(prefix):
                lens_ids.append(str(blocker)[len(prefix) :])
    return list(dict.fromkeys(value for value in lens_ids if value))


def _usable_expert_document(document: dict[str, Any]) -> bool:
    return bool(
        str(document.get("id") or document.get("document_id") or "").strip()
        and str(document.get("source_url") or "").startswith(("http://", "https://"))
        and str(document.get("text") or document.get("abstract_or_summary") or "").strip()
        and str(document.get("corpus_role") or "") != "profile_discovery_seed"
        and (
            document.get("primary_source") is True
            or str(document.get("trust_tier") or "").lower()
            in {"primary", "official", "direct"}
        )
    )


def _publication_count(documents: list[dict[str, Any]], lens_id: str) -> int:
    return sum(
        1
        for document in documents
        if document.get("lens_id") == lens_id
        and str(document.get("document_type") or document.get("source_type") or "").lower()
        in {"paper", "publication"}
        and _usable_expert_document(document)
    )


def _research_query_terms(*values: object) -> set[str]:
    text = " ".join(str(value or "") for value in values).lower()
    terms = {
        token
        for token in re.findall(r"[a-z0-9][a-z0-9_.+-]{2,}", text)
        if token
        not in {
            "and",
            "for",
            "from",
            "into",
            "research",
            "signal",
            "system",
            "the",
            "this",
            "topic",
            "with",
        }
    }
    for sequence in re.findall(r"[\u4e00-\u9fff]{2,}", text):
        width = min(4, len(sequence))
        terms.update(
            sequence[index : index + width]
            for index in range(max(1, len(sequence) - width + 1))
        )
    return terms


def _retrieve_loop_closure_chunks(
    conn: sqlite3.Connection,
    *,
    signal_context: dict[str, Any],
    current_chunks: list[dict[str, Any]],
    limit: int = 6,
) -> list[dict[str, Any]]:
    """Retrieve new, relevant public evidence for a real depth-loop retry."""

    topic_id = str(signal_context.get("topic_id") or "").strip()
    terms = _research_query_terms(
        signal_context.get("title"),
        signal_context.get("summary"),
        " ".join(str(value) for value in signal_context.get("topics") or []),
    )
    if not terms:
        return []

    cursor = conn.execute(
        """
        SELECT dc.id AS chunk_id, dc.document_id, dc.chunk_index, dc.text,
               sd.source_url, sd.title, sd.source_type, sd.extraction_method,
               sd.privacy_scope,
               CASE WHEN EXISTS (
                   SELECT 1
                   FROM topic_evidence te
                   WHERE te.topic_id = ?
                     AND te.evidence_type != 'source_candidate'
                     AND (
                         te.ref_id = sd.normalized_event_id
                         OR te.evidence_url = sd.source_url
                     )
               ) THEN 1 ELSE 0 END AS topic_linked
        FROM document_chunks dc
        JOIN source_documents sd ON sd.id = dc.document_id
        WHERE sd.privacy_scope = 'public'
          AND (sd.source_url LIKE 'http://%' OR sd.source_url LIKE 'https://%')
          AND LENGTH(TRIM(dc.text)) >= 80
        ORDER BY topic_linked DESC, sd.id ASC, dc.chunk_index ASC
        LIMIT 1200
        """,
        (topic_id,),
    )
    columns = [str(item[0]) for item in cursor.description or []]
    rows = [
        dict(row) if isinstance(row, sqlite3.Row) else dict(zip(columns, row))
        for row in cursor.fetchall()
    ]
    existing_chunk_ids = {
        str(item.get("chunk_id") or item.get("id") or "")
        for item in current_chunks
        if isinstance(item, dict)
    }
    excluded_types = {
        "analysis_artifact",
        "generated",
        "private_browser",
        "report",
        "report_output",
        "social_draft",
    }

    def score(row: dict[str, Any]) -> tuple[float, int, int, str]:
        title = str(row.get("title") or "").lower()
        text = str(row.get("text") or "").lower()
        title_hits = sum(1 for term in terms if term in title)
        body_hits = sum(1 for term in terms if term in text)
        source_type = str(
            row.get("source_type") or row.get("extraction_method") or ""
        ).lower()
        trust_bonus = (
            2.0
            if any(
                marker in source_type
                for marker in ("official", "paper", "research", "publication", "fulltext")
            )
            else 0.0
        )
        return (
            float(
                title_hits * 6
                + body_hits * 1.5
                + int(row.get("topic_linked") or 0) * 8
                + trust_bonus
            ),
            title_hits,
            body_hits,
            str(row.get("chunk_id") or ""),
        )

    ranked: list[tuple[tuple[float, int, int, str], dict[str, Any]]] = []
    for row in rows:
        chunk_id = str(row.get("chunk_id") or "")
        source_type = str(
            row.get("source_type") or row.get("extraction_method") or ""
        ).lower()
        if not chunk_id or chunk_id in existing_chunk_ids or source_type in excluded_types:
            continue
        row_score = score(row)
        if row_score[1] + row_score[2] <= 0:
            continue
        ranked.append((row_score, row))
    ranked.sort(key=lambda item: item[0], reverse=True)

    selected: list[dict[str, Any]] = []
    selected_chunk_ids: set[str] = set()
    selected_documents: set[str] = set()
    for require_diversity in (True, False):
        for row_score, row in ranked:
            chunk_id = str(row.get("chunk_id") or "")
            document_id = str(row.get("document_id") or "")
            if chunk_id in selected_chunk_ids:
                continue
            if require_diversity and document_id in selected_documents:
                continue
            text = str(row.get("text") or "").strip()
            selected.append(
                {
                    "chunk_id": chunk_id,
                    "document_id": document_id,
                    "source_url": str(row.get("source_url") or ""),
                    "title": str(row.get("title") or ""),
                    "text": trim_text(text, 2200),
                    "source_type": str(
                        row.get("source_type")
                        or row.get("extraction_method")
                        or "source_document"
                    ),
                    "trust_tier": "source_document",
                    "content_quality": min(
                        1.0, 0.55 + min(len(text), 3000) / 7000
                    ),
                    "evidence_ids": [chunk_id, document_id],
                    "retrieval_score": round(float(row_score[0]), 2),
                    "topic_linked": bool(row.get("topic_linked")),
                }
            )
            selected_chunk_ids.add(chunk_id)
            selected_documents.add(document_id)
            if len(selected) >= max(1, int(limit)):
                return selected
    return selected


def _build_expert_lens_improvement_executor(
    *,
    conn: sqlite3.Connection,
    profiles: list[dict[str, Any]] | None = None,
    collect_documents: Any = None,
    expand_openalex: Any = None,
) -> Any:
    """Build a receipt-backed corpus repair used between depth-loop iterations.

    The executor is intentionally narrow: it can hydrate verified expert corpus
    evidence, but it cannot mark model work or queued tasks complete by itself.
    """

    configured_profiles = profiles if profiles is not None else load_expert_lens_profiles()
    collect_documents = collect_documents or collect_expert_corpus_documents
    expand_openalex = expand_openalex or expand_expert_corpus_with_openalex_papers

    def execute(**payload: Any) -> dict[str, Any]:
        evaluation = payload.get("evaluation") if isinstance(payload.get("evaluation"), dict) else {}
        requested_tasks = {
            str(task.get("task_id")): task
            for task in evaluation.get("next_loop_tasks") or []
            if isinstance(task, dict) and task.get("task_id")
        }
        corpus_task_id = "depth_loop_expert_corpus_coverage"
        source_task_id = "depth_loop_source_document_grounding"
        loop_task_id = "depth_loop_loop_closure"
        evidence_task_ids = [
            task_id
            for task_id in (source_task_id, loop_task_id)
            if task_id in requested_tasks
        ]
        if corpus_task_id not in requested_tasks and evidence_task_ids:
            current_documents = [
                dict(item)
                for item in payload.get("expert_corpus_documents") or []
                if isinstance(item, dict)
            ]
            current_chunks = [
                dict(item)
                for item in payload.get("source_document_chunks") or []
                if isinstance(item, dict)
            ]
            current_signatures = [
                dict(item)
                for item in payload.get("idea_signatures") or []
                if isinstance(item, dict)
            ]
            signal_context = (
                dict(payload.get("signal_context"))
                if isinstance(payload.get("signal_context"), dict)
                else {}
            )
            grounded_chunk_ids = {
                str(item.get("chunk_id") or "")
                for item in current_chunks
                if item.get("chunk_id")
                and item.get("title")
                and item.get("source_url")
                and item.get("text")
            }
            retrieval_limit = 6 if loop_task_id in evidence_task_ids else 1
            if source_task_id in evidence_task_ids:
                retrieval_limit = max(
                    retrieval_limit,
                    16 - len(grounded_chunk_ids),
                )
            retrieved_chunks = _retrieve_loop_closure_chunks(
                conn,
                signal_context=signal_context,
                current_chunks=current_chunks,
                limit=max(1, retrieval_limit),
            )
            if not retrieved_chunks:
                return {
                    "status": "blocked",
                    "completed_task_ids": [],
                    "new_evidence_ids": [],
                    "receipts": [],
                    "expert_corpus_documents": current_documents,
                    "source_document_chunks": current_chunks,
                    "idea_signatures": current_signatures,
                    "metadata": {
                        "blocked_reason": "no_new_relevant_public_evidence",
                        "provider": "sqlite_research_corpus",
                    },
                }
            new_evidence_ids = [str(item["chunk_id"]) for item in retrieved_chunks]
            iteration_id = str(payload.get("iteration_id") or "loop_closure_repair")
            receipts = [
                {
                    "receipt_id": (
                        f"{task_id}_"
                        f"{_digest(payload.get('run_id'), iteration_id, task_id, new_evidence_ids)}"
                    ),
                    "task_id": task_id,
                    "status": "validated",
                    "provider": "sqlite_research_corpus",
                    "evidence_ids": new_evidence_ids,
                    "topic_id": signal_context.get("topic_id"),
                    "query_terms": sorted(
                        _research_query_terms(
                            signal_context.get("title"),
                            signal_context.get("summary"),
                            " ".join(
                                str(value)
                                for value in signal_context.get("topics") or []
                            ),
                        )
                    )[:40],
                }
                for task_id in evidence_task_ids
            ]
            return {
                "status": "completed",
                "completed_task_ids": evidence_task_ids,
                "new_evidence_ids": new_evidence_ids,
                "receipts": receipts,
                "expert_corpus_documents": current_documents,
                "source_document_chunks": [*current_chunks, *retrieved_chunks],
                "idea_signatures": current_signatures,
                "metadata": {
                    "provider": "sqlite_research_corpus",
                    "retrieved_chunk_count": len(retrieved_chunks),
                    "retrieved_document_count": len(
                        {str(item["document_id"]) for item in retrieved_chunks}
                    ),
                    "source_grounding_target_count": (
                        16 if source_task_id in evidence_task_ids else None
                    ),
                },
            }
        if corpus_task_id not in requested_tasks:
            return {
                "status": "blocked",
                "completed_task_ids": [],
                "new_evidence_ids": [],
                "receipts": [],
                "expert_corpus_documents": payload.get("expert_corpus_documents") or [],
                "source_document_chunks": payload.get("source_document_chunks") or [],
                "idea_signatures": payload.get("idea_signatures") or [],
                "metadata": {"blocked_reason": "no_supported_improvement_task"},
            }

        current_documents = [
            dict(item)
            for item in payload.get("expert_corpus_documents") or []
            if isinstance(item, dict)
        ]
        current_signatures = [
            dict(item)
            for item in payload.get("idea_signatures") or []
            if isinstance(item, dict)
        ]
        failed_lens_ids = _failed_expert_lens_ids(evaluation)
        if not failed_lens_ids:
            failed_lens_ids = [
                str(profile.get("id"))
                for profile in configured_profiles
                if profile.get("id")
            ]
        selected_profiles = [
            dict(profile)
            for profile in configured_profiles
            if str(profile.get("id") or "") in set(failed_lens_ids)
        ]
        if not selected_profiles:
            return {
                "status": "blocked",
                "completed_task_ids": [],
                "new_evidence_ids": [],
                "receipts": [],
                "expert_corpus_documents": current_documents,
                "source_document_chunks": payload.get("source_document_chunks") or [],
                "idea_signatures": current_signatures,
                "metadata": {"blocked_reason": "failed_lens_profile_not_registered"},
            }

        existing_source_ids = {
            str(document.get("source_id"))
            for document in current_documents
            if document.get("source_id")
        }
        focused_profiles: list[dict[str, Any]] = []
        for profile in selected_profiles:
            evidence_ids = [str(value) for value in profile.get("evidence_ids") or [] if value]
            missing_ids = [value for value in evidence_ids if value not in existing_source_ids]
            focused = dict(profile)
            focused["evidence_ids"] = missing_ids or evidence_ids
            focused_profiles.append(focused)

        iteration_id = str(payload.get("iteration_id") or "expert_corpus_repair")
        artifact_dir = Path(payload.get("artifact_dir") or ".") / "expert-corpus-improvements" / iteration_id
        artifact_dir.mkdir(parents=True, exist_ok=True)
        max_sources = max(
            1,
            sum(len(profile.get("evidence_ids") or []) for profile in focused_profiles),
        )
        collection_failures: list[dict[str, Any]] = []
        try:
            collected = collect_documents(
                profiles=focused_profiles,
                artifact_dir=artifact_dir,
                max_sources=max_sources,
            )
        except Exception as exc:
            collected = {
                "status": "failed",
                "expert_corpus_documents": [],
                "expert_idea_signatures": [],
                "failures": [
                    {
                        "status": "failed_collection",
                        "error_type": exc.__class__.__name__,
                        "error": str(exc)[:300],
                    }
                ],
            }
        collection_failures.extend(
            dict(item)
            for item in collected.get("failures") or []
            if isinstance(item, dict)
        )

        merged_documents = {str(item.get("id") or item.get("document_id")): item for item in current_documents}
        for document in collected.get("expert_corpus_documents") or []:
            if isinstance(document, dict) and _usable_expert_document(document):
                merged_documents[str(document.get("id") or document.get("document_id"))] = dict(document)
        merged_signatures = {
            str(item.get("id") or item.get("signature_id")): item
            for item in current_signatures
            if item.get("id") or item.get("signature_id")
        }
        for signature in collected.get("expert_idea_signatures") or []:
            if isinstance(signature, dict) and (signature.get("id") or signature.get("signature_id")):
                merged_signatures[str(signature.get("id") or signature.get("signature_id"))] = dict(signature)

        openalex_failures: list[dict[str, Any]] = []
        if any(_publication_count(list(merged_documents.values()), lens_id) < 2 for lens_id in failed_lens_ids):
            try:
                expanded = expand_openalex(
                    {
                        "expert_corpus_documents": list(merged_documents.values()),
                        "expert_idea_signatures": list(merged_signatures.values()),
                    },
                    profiles=selected_profiles,
                    max_papers_per_lens=4,
                )
            except Exception as exc:
                expanded = {
                    "status": "failed",
                    "expert_corpus_documents": list(merged_documents.values()),
                    "expert_idea_signatures": list(merged_signatures.values()),
                    "failures": [
                        {
                            "status": "failed_openalex_fetch",
                            "error_type": exc.__class__.__name__,
                            "error": str(exc)[:300],
                        }
                    ],
                }
            openalex_failures.extend(
                dict(item)
                for item in expanded.get("failures") or []
                if isinstance(item, dict)
            )
            for document in expanded.get("expert_corpus_documents") or []:
                if not isinstance(document, dict) or not _usable_expert_document(document):
                    continue
                identity_status = (
                    document.get("metadata", {}).get("author_identity_status")
                    if isinstance(document.get("metadata"), dict)
                    else None
                )
                if str(document.get("document_type") or "") == "publication" and identity_status not in {None, "verified"}:
                    continue
                merged_documents[str(document.get("id") or document.get("document_id"))] = dict(document)
            for signature in expanded.get("expert_idea_signatures") or []:
                if isinstance(signature, dict) and (signature.get("id") or signature.get("signature_id")):
                    merged_signatures[str(signature.get("id") or signature.get("signature_id"))] = dict(signature)

        updated_documents = list(merged_documents.values())
        updated_signatures = list(merged_signatures.values())
        prior_ids = {
            str(document.get("id") or document.get("document_id"))
            for document in current_documents
            if document.get("id") or document.get("document_id")
        }
        prior_versions = {
            _expert_document_version_id(document)
            for document in current_documents
            if _expert_document_version_id(document)
        }
        new_evidence_ids: list[str] = []
        for document in updated_documents:
            document_id = str(document.get("id") or document.get("document_id") or "")
            version_id = _expert_document_version_id(document)
            if document_id and document_id not in prior_ids:
                new_evidence_ids.append(document_id)
            elif version_id and version_id not in prior_versions:
                new_evidence_ids.append(version_id)
        new_evidence_ids = list(dict.fromkeys(new_evidence_ids))
        metadata = {
            "failed_lens_ids": failed_lens_ids,
            "collection_failures": collection_failures,
            "openalex_failures": openalex_failures,
            "collected_status": collected.get("status"),
        }
        if not new_evidence_ids:
            return {
                "status": "blocked",
                "completed_task_ids": [],
                "new_evidence_ids": [],
                "receipts": [],
                "expert_corpus_documents": current_documents,
                "source_document_chunks": payload.get("source_document_chunks") or [],
                "idea_signatures": current_signatures,
                "metadata": {**metadata, "blocked_reason": "no_new_verified_corpus_evidence"},
            }

        sync_expert_corpus_seed(
            conn,
            {
                "expert_corpus_documents": updated_documents,
                "expert_idea_signatures": updated_signatures,
            },
        )
        receipt_id = f"expert_corpus_repair_{_digest(payload.get('run_id'), iteration_id, new_evidence_ids)}"
        return {
            "status": "completed",
            "completed_task_ids": [corpus_task_id],
            "new_evidence_ids": new_evidence_ids,
            "receipts": [
                {
                    "receipt_id": receipt_id,
                    "task_id": corpus_task_id,
                    "status": "validated",
                    "evidence_ids": new_evidence_ids,
                    "failed_lens_ids": failed_lens_ids,
                }
            ],
            "expert_corpus_documents": updated_documents,
            "source_document_chunks": payload.get("source_document_chunks") or [],
            "idea_signatures": updated_signatures,
            "metadata": metadata,
        }

    return execute


def _validated_topic_exploration_history(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    topic_id: str,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Project validated exploration receipts into Expert Lens loop history.

    This does not manufacture a loop pass from task status alone. Only a
    completed investigation with a completed synthesis receipt and positive
    evidence gain is admitted.
    """

    rows = conn.execute(
        """
        SELECT id, task_id, result_raw_event_id, result_normalized_event_id,
               raw_json, finished_at
        FROM exploration_runs
        WHERE run_id = ? AND topic_id = ? AND status = 'completed'
        ORDER BY finished_at DESC, id ASC
        LIMIT ?
        """,
        (run_id, topic_id, max(1, int(limit))),
    ).fetchall()
    history: list[dict[str, Any]] = []
    for row in rows:
        raw = _loads(str(row["raw_json"] or ""))
        investigation = (
            raw.get("investigation_receipt")
            if isinstance(raw.get("investigation_receipt"), dict)
            else {}
        )
        if (
            investigation.get("status") != "completed_validated"
            or int(investigation.get("completed_task_count") or 0) < 1
        ):
            continue
        synthesis_receipt = (
            investigation.get("synthesis_receipt")
            if isinstance(investigation.get("synthesis_receipt"), dict)
            else {}
        )
        if (
            synthesis_receipt.get("status") not in {"completed", "completed_validated", "pass"}
            or synthesis_receipt.get("fallback_used") is True
            or not synthesis_receipt.get("receipt_id")
        ):
            continue
        gain = (
            investigation.get("synthesis_evidence_gain")
            if isinstance(investigation.get("synthesis_evidence_gain"), dict)
            else {}
        )
        try:
            score_delta = float(gain.get("scalar") or 0.0)
        except (TypeError, ValueError):
            score_delta = 0.0
        if score_delta <= 0:
            continue
        evidence_ids = list(
            dict.fromkeys(
                str(value)
                for value in [
                    *(synthesis_receipt.get("evidence_ids") or []),
                    *(gain.get("new_supported_claim_ids") or []),
                    *(gain.get("new_contradiction_ids") or []),
                    row["result_raw_event_id"],
                    row["result_normalized_event_id"],
                ]
                if value
            )
        )
        task_id = str(row["task_id"] or "").strip()
        if not task_id or not evidence_ids:
            continue
        history.append(
            {
                "iteration_id": str(row["id"]),
                "status": "completed",
                "completed_tasks": [task_id],
                "new_evidence_ids": evidence_ids,
                "receipts": [
                    {
                        "receipt_id": str(synthesis_receipt["receipt_id"]),
                        "task_id": task_id,
                        "status": "validated",
                        "evidence_ids": evidence_ids,
                        "provider": synthesis_receipt.get("provider"),
                        "model": synthesis_receipt.get("model"),
                    }
                ],
                "score_delta": score_delta,
                "baseline_average_score": 0.0,
                "observed_average_score": score_delta,
                "metadata": {
                    "source": "validated_exploration_run",
                    "finished_at": row["finished_at"],
                    "investigation_contract_id": investigation.get("contract_id"),
                    "stop_reason": investigation.get("stop_reason"),
                },
            }
        )
    return history


def _run_topic_expert_lens_depth(
    *,
    conn: sqlite3.Connection,
    topic: dict[str, Any],
    context: dict[str, Any],
    artifact_dir: Path,
    run_id: str,
    ai_mode: str | None,
) -> dict[str, Any]:
    expert_corpus = load_expert_corpus_from_db(conn)
    profiles = load_expert_lens_profiles()
    signal_context = _expert_lens_signal_context(topic, context)
    signal_context["run_id"] = run_id
    try:
        dossier_row = conn.execute(
            """
            SELECT id FROM research_dossiers
            WHERE primary_topic_id=?
            ORDER BY updated_at DESC, id ASC
            LIMIT 1
            """,
            (str(topic.get("id") or ""),),
        ).fetchone()
    except sqlite3.OperationalError:
        dossier_row = None
    if dossier_row is not None:
        dossier_id = str(dossier_row[0])
        snapshot_row = conn.execute(
            """
            SELECT content_sha256 FROM dossier_snapshots
            WHERE dossier_id=?
            ORDER BY dossier_version DESC, created_at DESC
            LIMIT 1
            """,
            (dossier_id,),
        ).fetchone()
        signal_context["dossier_id"] = dossier_id
        signal_context["dossier_snapshot_sha256"] = (
            str(snapshot_row[0]) if snapshot_row is not None else ""
        )
    result = run_expert_lens_depth_loop(
        signal_context=signal_context,
        expert_corpus_documents=expert_corpus.get("expert_corpus_documents") or [],
        source_document_chunks=_expert_lens_source_chunks(context),
        idea_signatures=expert_corpus.get("expert_idea_signatures") or [],
        artifact_dir=artifact_dir,
        run_id=f"{run_id}_{topic['id']}_expert_lens_depth",
        mode=ai_mode or "dynamic",
        max_iterations=4,
        iteration_prefix=f"daily_expert_lens_{_digest(run_id, topic['id'])}",
        initial_loop_history=_validated_topic_exploration_history(
            conn,
            run_id=run_id,
            topic_id=str(topic["id"]),
        ),
        improvement_executor=_build_expert_lens_improvement_executor(
            conn=conn,
            profiles=profiles,
        ),
    )
    return {
        "status": result.get("status"),
        "iteration_id": result.get("iteration_id"),
        "overall_score": result.get("overall_score"),
        "average_score": result.get("average_score"),
        "state_path": result.get("state_path"),
        "evaluation_path": result.get("evaluation_path"),
        "loop_history": result.get("loop_history", []),
        "artifact_excerpt": _load_depth_artifact_excerpt(result),
        "cross_lens_debate": _load_depth_debate_excerpt(result),
        "expert_corpus_source": expert_corpus.get("expert_corpus_source"),
        "expert_corpus_document_count": expert_corpus.get("expert_corpus_document_count"),
        "expert_idea_signature_count": expert_corpus.get("expert_idea_signature_count"),
    }


def _daily_lane_contract(lane_id: str) -> dict[str, Any]:
    common = {
        "topic_id": "topic id",
        "topic_title": "topic title",
        "lane_id": lane_id,
        "summary": "grounded analysis",
        "evidence_ids": ["exact evidence ids used by this lane"],
    }
    if lane_id == "source_coverage_agent":
        return {**common, "risks": ["single_source_bias"], "missing_sources": ["source family"]}
    if lane_id == "paper_research_agent":
        return {**common, "paper_walkthrough": {"abstract": "claim", "method": "method", "evaluation": "metric"}, "needs": ["citation_followup"]}
    if lane_id == "people_graph_agent":
        return {**common, "people": [], "labs": [], "edges_to_resolve": [], "needs": []}
    if lane_id == "platform_product_agent":
        return {**common, "platform_implications": [], "workflow_implications": [], "needs": []}
    if lane_id == "community_signal_agent":
        return {**common, "commentary_signals": [], "cross_validation_needed": []}
    if lane_id == "market_finance_agent":
        return {**common, "market_chain": [], "policy_or_finance_links": [], "needs": []}
    if lane_id == "teaching_agent":
        return {**common, "learning_prerequisites": [], "implementation_steps": [], "unknowns_to_teach": []}
    if lane_id == "skeptical_qa_agent":
        return {
            **common,
            "blockers": [
                {
                    "code": "stable_snake_case blocker code",
                    "scope": "artifact_wide | claim_local",
                    "status": "active_artifact_blocker | active_claim_restriction",
                    "issue": "specific unsupported claim or missing evidence",
                    "evidence_ids": ["exact evidence ids implicated by the issue"],
                    "resolution_stage": "pre_experiment | post_experiment | source_backfill",
                }
            ],
            "unsupported_claims": [],
            "allowed_claim_layers": [],
        }
    if lane_id == "synthesis_forecast_agent":
        return {
            **common,
            "forecast_seed": {"watch": [], "trigger": ""},
            "inferences": [],
            "forecasts": [
                {
                    "title": "short forecast label",
                    "forecast_text": "specific future claim",
                    "horizon": "bounded time window",
                    "trigger_conditions": ["observable confirming event"],
                    "disconfirming_conditions": ["observable falsifying event"],
                    "evidence_ids": ["exact evidence id from the context pack"],
                    "uncertainty": "low | medium | high",
                    "confidence": 0.5,
                }
            ],
            "forecast_watchpoints": [],
        }
    return common


def _forecast_text_list(value: Any) -> list[str]:
    if isinstance(value, (list, tuple)):
        return [
            str(item).strip()
            for item in value
            if not isinstance(item, (dict, list, tuple)) and str(item).strip()
        ]
    text = str(value or "").strip()
    return [text] if text else []


def _normalized_falsifiable_forecasts(
    synthesis: dict[str, Any],
    *,
    known_evidence_ids: list[str],
) -> list[dict[str, Any]]:
    known = {str(item).strip() for item in known_evidence_ids if str(item).strip()}
    candidates: list[dict[str, Any]] = []
    for key in ("forecasts", "forecast_watchpoints"):
        value = synthesis.get(key)
        if not isinstance(value, list):
            continue
        candidates.extend(item for item in value if isinstance(item, dict))

    forecasts: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in candidates:
        forecast_text = str(
            item.get("forecast_text")
            or item.get("forecast")
            or item.get("text")
            or item.get("claim")
            or ""
        ).strip()
        horizon = str(item.get("horizon") or "").strip()
        triggers = _forecast_text_list(
            item.get("trigger_conditions") or item.get("triggers")
        )
        disconfirming = _forecast_text_list(
            item.get("disconfirming_conditions")
            or item.get("falsifier")
            or item.get("falsification")
        )
        cited = [
            evidence_id
            for evidence_id in _forecast_text_list(item.get("evidence_ids"))
            if evidence_id in known
        ]
        uncertainty = str(item.get("uncertainty") or "").strip().lower()
        try:
            confidence = float(item["confidence"])
        except (KeyError, TypeError, ValueError):
            continue
        if (
            not forecast_text
            or not horizon
            or not triggers
            or not disconfirming
            or not cited
            or uncertainty not in {"low", "medium", "high"}
        ):
            continue
        fingerprint = (forecast_text.casefold(), horizon.casefold())
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        forecasts.append(
            {
                "forecast_text": forecast_text,
                "horizon": horizon,
                "trigger_conditions": list(dict.fromkeys(triggers)),
                "disconfirming_conditions": list(dict.fromkeys(disconfirming)),
                "evidence_ids": list(dict.fromkeys(cited)),
                "uncertainty": uncertainty,
                "confidence": max(0.0, min(1.0, confidence)),
                "title": str(item.get("title") or "").strip(),
            }
        )
    return forecasts


def _daily_lane_task(lane_id: str, analysis_phase: str) -> str:
    tasks = {
        "source_coverage_agent": "Audit source coverage and identify missing evidence before synthesis.",
        "paper_research_agent": "Explain linked papers deeply: abstract, method, evaluation, lineage, and reproduction implications.",
        "people_graph_agent": "Analyze people, labs, organizations, coauthors, mentions, and unresolved graph edges.",
        "platform_product_agent": "Analyze model/platform/runtime/product implications for research and developer workflow.",
        "community_signal_agent": "Separate community commentary from facts and identify what needs public cross-validation.",
        "market_finance_agent": "Analyze finance, market, policy, tax, infra, capex, and AI industry linkages.",
        "teaching_agent": "Predict what the user may not know and turn it into concrete learning and implementation steps.",
        "skeptical_qa_agent": "Act as a skeptical QA reviewer. Block unsupported claims and separate fact/commentary/inference/forecast.",
        "synthesis_forecast_agent": (
            "Synthesize the evidence into grounded judgment and falsifiable forecasts. "
            "Every forecast must declare a bounded horizon, observable confirming triggers, "
            "observable disconfirming conditions, exact evidence_ids from the context pack, "
            "uncertainty, and numeric confidence. Omit a forecast rather than inventing any field."
        ),
    }
    analysis_phase = _normalized_analysis_phase(analysis_phase)
    phase_instruction = (
        "This is the pre-experiment planning review. Preserve missing sources, missing document "
        "grounding, and unsupported factual claims as artifact-wide blockers. Treat only "
        "experiment-bound completeness, external-result-URL, generalization, and quantitative "
        "efficacy limits as claim-local restrictions that must be resolved after experiments."
        if analysis_phase == "pre_experiment"
        else (
            "This is the post-experiment final review. Inspect research_actions and "
            "experiment_results directly. Distinguish an artifact-wide publication blocker "
            "from a claim-local research limit. A traceable ranked evidence selection may support "
            "a bounded report while preserving non-exhaustiveness as a claim restriction. An "
            "immutable local/private result receipt is inspectable evidence for this private research "
            "system even when it has no public URL. Commentary or private evidence may support clearly "
            "labelled commentary, inference, hypothesis, or forecast, but never a public fact. Do not "
            "clear generalization or quantitative-efficacy limits unless measured results resolve them, "
            "and keep research_actions_not_executed artifact-wide until executed action receipts exist."
        )
    )
    return (
        f"{tasks.get(lane_id, 'Analyze this topic using only the evidence pack.')} "
        f"{phase_instruction} "
        + (
            "Return each blocker as a structured object with code, scope, status, issue, evidence_ids, and "
            "resolution_stage. For experiment-bound limits use these exact codes when applicable: "
            "completeness_limited_by_selection, external_url_requirement_not_met_by_internal_receipts, "
            "generalization_not_established, quantitative_efficacy_not_established, "
            "experiment_results_not_available, research_actions_not_executed. "
            "Treat shared_context.evidence_inventory.selected_count and "
            "shared_context.evidence_inventory.total_count as the authoritative inventory accounting; "
            "never infer omitted inventory from the primary-context chunk count. When selected_count equals "
            "total_count and omitted_chunk_count is zero, do not claim selection omission; describe source-family "
            "concentration or document-detail limits instead when supported. Never emit "
            "semantic_score_below_threshold or any evaluator score as an epistemic blocker. Ground statements "
            "about research_actions and experiment_results in those shared-context objects or say only that no "
            "execution output was supplied; do not attribute internal registry counts to source-paper evidence."
            if lane_id == "skeptical_qa_agent"
            else ""
        )
    )


def _daily_lane_evidence_pack(
    *,
    topic: dict[str, Any],
    context: dict[str, Any],
    lane_id: str,
    fallback: dict[str, Any],
) -> dict[str, Any]:
    analysis_phase = _normalized_analysis_phase(
        str(context.get("analysis_phase") or "post_experiment")
    )
    output_contract = _daily_lane_contract(lane_id)
    return {
        "fallback": fallback,
        **_daily_context_pack(topic, context),
        "execution_signature": {
            "schema_version": 2,
            "source": "daily_heavy",
            "lane_id": lane_id,
            "analysis_phase": analysis_phase,
            "analysis_context_sha256": _daily_context_digest(context),
            "output_contract_sha256": _digest(output_contract, size=64),
        },
    }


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
    analysis_phase = _normalized_analysis_phase(
        str(context.get("analysis_phase") or "post_experiment")
    )
    payload = run_quality_checked_ai_agent(
        agent_id=lane_id,
        task=_daily_lane_task(lane_id, analysis_phase),
        evidence_pack=_daily_lane_evidence_pack(
            topic=topic,
            context=context,
            lane_id=lane_id,
            fallback=fallback,
        ),
        output_contract=_daily_lane_contract(lane_id),
        artifact_dir=artifact_dir,
        run_id=run_id,
        mode=ai_mode,
        fallback=fallback,
        timeout=120,
        max_attempts=3,
        min_total_text_chars=420 if lane_id in {"source_coverage_agent", "community_signal_agent", "skeptical_qa_agent"} else 650,
        semantic_review=lane_id in SEMANTIC_REVIEW_LANES,
        allow_dispatch=False,
    )
    payload.setdefault("topic_id", topic["id"])
    payload.setdefault("topic_title", topic["title"])
    payload["lane_id"] = lane_id
    return payload


def _teaching_lens(topic: dict[str, Any], signals: list[dict[str, Any]]) -> dict[str, Any]:
    topic_text = f"{topic.get('id', '')} {topic.get('title', '')}".lower()
    signal_text = " ".join(str(signal.get("title") or "") + " " + str(signal.get("summary") or "") for signal in signals).lower()
    combined = f"{topic_text} {signal_text}"
    for topic_id, lens in TOPIC_TEACHING_LENSES.items():
        key = topic_id.replace("topic_", "").replace("_", " ")
        meaningful_parts = [part for part in key.split() if part not in {"ai", "for"}]
        if topic_id in combined or any(part in combined for part in meaningful_parts):
            return dict(lens)
    return {
        "mechanism": (
            "Treat this signal as a research object: first recover the original claim, then reconstruct "
            "the background, mechanism, evidence quality, people graph, implementation path, and open questions."
        ),
        "prerequisites": ["original source reading", "topic background", "related papers/projects", "evaluation criteria"],
        "steps": [
            "Open the original source and extract the claim, method, evidence, and limitation.",
            "Backfill 30 days of related signals and 90 days of lineage for the same topic.",
            "Turn unknown concepts into learning notes and runnable follow-up tasks.",
        ],
    }


def _quality_scores(
    context: dict[str, Any],
    lane_payloads: dict[str, dict[str, Any]],
    expansion: dict[str, Any] | None = None,
    invention: dict[str, Any] | None = None,
    expert_lens_depth: dict[str, Any] | None = None,
    require_expert_lens_depth: bool = False,
) -> dict[str, float]:
    signals = context["signals"]
    source_documents = context.get("source_documents", [])
    source_types = {str(signal.get("source_type") or "unknown") for signal in signals}
    source_urls = [str(signal.get("url") or "") for signal in signals]
    fact_count = sum(1 for signal in signals if signal.get("layer") == "fact")
    commentary_count = sum(1 for signal in signals if signal.get("layer") == "commentary")
    paper_count = len(context["publications"])
    edge_count = len(context["edges"])
    has_market = any(source in {"market_data", "market_quote", "market_dashboard"} for source in source_types)
    teaching = lane_payloads.get("teaching_agent", {})
    synthesis = lane_payloads.get("synthesis_forecast_agent", {})
    falsifiable_forecasts = _normalized_falsifiable_forecasts(
        synthesis,
        known_evidence_ids=_analysis_evidence_ids(context),
    )
    expansion = expansion or {}
    has_insight_mining = bool(
        expansion.get("latent_connections")
        or expansion.get("hypotheses")
        or expansion.get("opportunity_vectors")
        or expansion.get("next_exploration_tasks")
    )
    invention = invention or {}
    blueprints = invention.get("experiment_blueprints", [])
    hypotheses = invention.get("invention_hypotheses", [])
    transfers = invention.get("method_transfer_candidates", [])
    failure_modes = invention.get("failure_modes", [])
    personal_fit = invention.get("personal_research_fit", {})
    expert_depth_score = 0.7
    if expert_lens_depth:
        expert_depth_score = max(0.0, min(1.0, float(expert_lens_depth.get("overall_score") or 0.0) / 10.0))
    elif require_expert_lens_depth:
        expert_depth_score = 0.0
    return {
        "source_grounding": 1.0 if any(source_urls) else 0.0,
        "document_grounding": min(1.0, 0.7 + len(source_documents) * 0.03) if source_documents else 0.0,
        "mechanism_depth": 0.82 if teaching.get("summary") else 0.45,
        "background_teaching_value": 0.86 if teaching.get("learning_prerequisites") else 0.45,
        "graph_linkage": min(1.0, 0.45 + edge_count * 0.12 + len(source_types) * 0.08),
        "cross_domain_connection": 0.82 if has_market or len(source_types) >= 3 else 0.58,
        "implementation_usefulness": 0.86 if teaching.get("implementation_steps") else 0.42,
        "uncertainty_handling": 0.88 if lane_payloads.get("skeptical_qa_agent") is not None else 0.4,
        "forecast_specificity": 0.9 if falsifiable_forecasts else 0.0,
        "fact_commentary_separation": 0.9 if fact_count or commentary_count else 0.5,
        "paper_walkthrough": 0.84 if paper_count else 0.55,
        "insight_mining": 0.86 if has_insight_mining else 0.55,
        "innovation_potential": min(1.0, 0.45 + len(hypotheses) * 0.12 + len(blueprints) * 0.07),
        "experiment_specificity": min(1.0, 0.35 + len([item for item in blueprints if item.get("evaluation_metric")]) * 0.18),
        "personal_research_fit": 0.9 if personal_fit.get("why_it_matters_for_user") else 0.45,
        "method_transfer_quality": min(1.0, 0.4 + len(transfers) * 0.12),
        "falsifiability": min(1.0, 0.4 + len(failure_modes) * 0.15 + len([item for item in blueprints if item.get("falsification_criteria")]) * 0.08),
        "expert_lens_depth": expert_depth_score,
    }


def _analysis_quality(
    context: dict[str, Any],
    lane_payloads: dict[str, dict[str, Any]],
    expansion: dict[str, Any] | None = None,
    invention: dict[str, Any] | None = None,
    expert_lens_depth: dict[str, Any] | None = None,
    require_expert_lens_depth: bool = False,
    analysis_phase: str = "post_experiment",
) -> dict[str, Any]:
    analysis_phase = _normalized_analysis_phase(analysis_phase)
    scores = _quality_scores(
        context,
        lane_payloads,
        expansion,
        invention,
        expert_lens_depth=expert_lens_depth,
        require_expert_lens_depth=require_expert_lens_depth,
    )
    weights = {
        "source_grounding": 0.12,
        "document_grounding": 0.06,
        "mechanism_depth": 0.1,
        "background_teaching_value": 0.08,
        "graph_linkage": 0.07,
        "cross_domain_connection": 0.06,
        "implementation_usefulness": 0.1,
        "uncertainty_handling": 0.08,
        "forecast_specificity": 0.05,
        "fact_commentary_separation": 0.04,
        "paper_walkthrough": 0.05,
        "insight_mining": 0.07,
        "innovation_potential": 0.1,
        "experiment_specificity": 0.09,
        "personal_research_fit": 0.06,
        "method_transfer_quality": 0.06,
        "falsifiability": 0.06,
        "expert_lens_depth": 0.12,
    }
    total = sum(scores[key] * weights[key] for key in weights) / sum(weights.values())
    blockers, claim_restrictions = _analysis_blocker_partition(
        context,
        lane_payloads.get("skeptical_qa_agent", {}).get("blockers", []),
        analysis_phase=analysis_phase,
    )
    if analysis_phase == "pre_experiment":
        deferred_codes: list[str] = []
        for code in blockers:
            if code == "completeness_limited_by_selection" and (
                scores["source_grounding"] >= 0.5
                and scores["document_grounding"] >= 0.5
            ):
                deferred_codes.append(code)
            elif code == "external_url_requirement_not_met_by_internal_receipts" and (
                scores["source_grounding"] >= 0.5
                and scores["document_grounding"] >= 0.5
            ):
                deferred_codes.append(code)
            elif code in {
                "generalization_not_established",
                "quantitative_efficacy_not_established",
                "experiment_results_not_available",
            } and (
                scores["experiment_specificity"] >= 0.6
                and scores["falsifiability"] >= 0.6
            ):
                deferred_codes.append(code)
            elif code == "research_actions_not_executed" and (
                scores["implementation_usefulness"] >= 0.6
                and scores["experiment_specificity"] >= 0.6
            ):
                deferred_codes.append(code)
        if deferred_codes:
            evidence_ids = _analysis_evidence_ids(context)[:10]
            claim_restrictions.extend(
                {
                    "code": code,
                    "status": "active_claim_restriction",
                    "scope": "claim_local",
                    "resolution_stage": "post_experiment",
                    "issue": PRE_EXPERIMENT_EPISTEMIC_LIMITS[code],
                    "evidence_ids": evidence_ids,
                }
                for code in deferred_codes
            )
            blockers = [code for code in blockers if code not in set(deferred_codes)]
    if scores["source_grounding"] < 0.5:
        blockers.append("missing_source_urls")
    if scores["document_grounding"] < 0.5:
        blockers.append("missing_source_document_chunks")
    if scores["innovation_potential"] < 0.6:
        blockers.append("missing_research_invention_hypotheses")
    if scores["experiment_specificity"] < 0.6:
        blockers.append("missing_experiment_blueprints")
    if scores["forecast_specificity"] < 0.65:
        blockers.append("missing_falsifiable_forecast")
    if analysis_phase == "post_experiment" and not (
        _has_auditable_measured_research_outcome(context)
        or _has_auditable_blocked_domain_closure(context)
    ):
        blockers.append("missing_topic_bound_experiment_closure")
    if require_expert_lens_depth and scores["expert_lens_depth"] < 0.95:
        blockers.append("expert_lens_depth_below_9_5")
    return {
        "rubric_version": ANALYSIS_RUBRIC_VERSION,
        "analysis_phase": analysis_phase,
        "scores": scores,
        "weighted_score": round(total, 4),
        "status": "pass" if total >= 0.7 and not blockers else "backlog",
        "blockers": sorted(set(blockers)),
        "claim_restrictions": claim_restrictions,
        "threshold": 0.7,
        "expert_lens_depth": expert_lens_depth or {},
        "expert_lens_depth_required": require_expert_lens_depth,
    }


def _canonical_qa_blocker_code(value: str) -> str:
    raw = value.strip()
    normalized = re.sub(r"[\s-]+", "_", raw.casefold())
    if normalized in PRE_EXPERIMENT_EPISTEMIC_LIMITS:
        return normalized
    if "completeness" in normalized and any(
        marker in normalized for marker in ("selected", "omitted", "inventory")
    ):
        return "completeness_limited_by_selection"
    if (
        "external_result_url" in normalized
        or "external_result-url" in raw.casefold()
        or ("result_url" in normalized and "unresolved" in normalized)
    ):
        return "external_url_requirement_not_met_by_internal_receipts"
    if "generalization" in normalized:
        return "generalization_not_established"
    if "quantitative" in normalized and "efficacy" in normalized:
        return "quantitative_efficacy_not_established"
    if (
        "experiment_execution" in normalized
        or "no_experiment_results" in normalized
        or ("experiment_results" in normalized and "total=0" in normalized)
    ):
        return "experiment_results_not_available"
    if (
        "research_action" in normalized
        and any(marker in normalized for marker in ("receipt", "zero", "no_research_actions", "not_executed"))
    ):
        return "research_actions_not_executed"
    return raw


def _quality_blocker_partition(value: Any) -> tuple[list[str], list[dict[str, Any]]]:
    """Separate artifact-wide blockers from explicitly claim-local restrictions."""

    items = value if isinstance(value, list) else [value]
    codes: list[str] = []
    claim_restrictions: list[dict[str, Any]] = []
    for item in items:
        if isinstance(item, str):
            code = _canonical_qa_blocker_code(item)
        elif isinstance(item, dict):
            status = str(item.get("status") or "").strip().lower()
            scope = str(item.get("scope") or item.get("restriction_scope") or "").strip().lower()
            if status in {
                "active_claim_local",
                "claim_local",
                "claim_restriction",
                "active_claim_restriction",
            } or scope in {"claim", "claim_local", "claim_restriction"}:
                claim_restrictions.append(dict(item))
                continue
            code = ""
            for key in ("code", "blocker", "id", "reason"):
                candidate = item.get(key)
                if isinstance(candidate, str) and candidate.strip():
                    code = _canonical_qa_blocker_code(candidate)
                    break
            if not code:
                code = f"structured_qa_blocker:{_digest(item)}"
        else:
            code = str(item).strip() if item is not None else ""
        if code:
            codes.append(code)
    return sorted(set(codes)), claim_restrictions


def _has_inspectable_private_receipt(context: dict[str, Any]) -> bool:
    experiment_results = context.get("experiment_results")
    if not isinstance(experiment_results, dict):
        return False
    records = experiment_results.get("records")
    if not isinstance(records, list):
        return False
    receipt_fields = {
        "artifact_path",
        "artifact_uri",
        "decision_uri",
        "proposal_uri",
        "receipt_path",
        "result_path",
        "result_uri",
    }
    return any(
        isinstance(record, dict)
        and any(str(record.get(field) or "").strip() for field in receipt_fields)
        for record in records
    )


def _has_auditable_blocked_domain_closure(context: dict[str, Any]) -> bool:
    experiment_results = context.get("experiment_results")
    if not isinstance(experiment_results, dict):
        return False
    records = experiment_results.get("records")
    if not isinstance(records, list):
        return False
    receipt_fields = {
        "artifact_path",
        "artifact_uri",
        "decision_uri",
        "proposal_uri",
        "receipt_path",
        "result_path",
        "result_uri",
    }
    for record in records:
        if not isinstance(record, dict):
            continue
        if str(record.get("measurement_class") or "") != "blueprint_validation":
            continue
        if not str(record.get("topic_id") or "").strip():
            continue
        status_text = " ".join(
            str(record.get(field) or "").strip().lower()
            for field in ("run_status", "evaluation_status", "decision_status")
        )
        if "blocked" not in status_text:
            continue
        evidence_ids = record.get("evidence_ids")
        if not isinstance(evidence_ids, list) or not any(str(item).strip() for item in evidence_ids):
            continue
        if any(str(record.get(field) or "").strip() for field in receipt_fields):
            return True
    return False


def _has_auditable_measured_research_outcome(context: dict[str, Any]) -> bool:
    experiment_results = context.get("experiment_results")
    if not isinstance(experiment_results, dict):
        return False
    records = experiment_results.get("records")
    if not isinstance(records, list):
        return False
    receipt_fields = {
        "artifact_path",
        "artifact_uri",
        "decision_uri",
        "proposal_uri",
        "receipt_path",
        "result_path",
        "result_uri",
    }
    accepted_evaluation_statuses = {
        "pass",
        "passed",
        "completed",
        "completed_validated",
    }
    accepted_run_statuses = {
        "measured",
        "executed_passed",
        "completed",
        "completed_validated",
    }
    falsified_evaluation_statuses = {"fail", "failed", "rejected"}
    falsified_run_statuses = {
        "measured",
        "executed_failed",
        "completed",
        "completed_validated",
    }
    for record in records:
        if not isinstance(record, dict):
            continue
        if str(record.get("measurement_class") or "") != "research_outcome":
            continue
        if not str(record.get("topic_id") or "").strip():
            continue
        evaluation_status = str(record.get("evaluation_status") or "").strip().lower()
        run_status = str(record.get("run_status") or "").strip().lower()
        passed_measurement = (
            evaluation_status in accepted_evaluation_statuses
            and run_status in accepted_run_statuses
        )
        metric = record.get("metric")
        measured_falsification = (
            evaluation_status in falsified_evaluation_statuses
            and run_status in falsified_run_statuses
            and isinstance(metric, dict)
            and all(
                isinstance(metric.get(field), (int, float))
                and not isinstance(metric.get(field), bool)
                and math.isfinite(float(metric[field]))
                for field in ("baseline_score", "candidate_score", "delta")
            )
            and metric.get("passed_threshold") is False
            and bool(str(record.get("decision_type") or "").strip())
            and str(record.get("decision_status") or "").strip().lower()
            in {"recorded", "proposal", "completed", "completed_validated"}
        )
        if not (passed_measurement or measured_falsification):
            continue
        evidence_ids = record.get("evidence_ids")
        if not isinstance(evidence_ids, list) or not any(
            str(item).strip() for item in evidence_ids
        ):
            continue
        if any(str(record.get(field) or "").strip() for field in receipt_fields):
            return True
    return False


def _has_auditable_research_action_closure(context: dict[str, Any]) -> bool:
    research_actions = context.get("research_actions")
    if not isinstance(research_actions, dict):
        return False
    counts = research_actions.get("counts")
    if not isinstance(counts, dict) or int(counts.get("active") or 0) != 0:
        return False
    action_groups = (
        ("completed_actions", "artifact_paths"),
        ("delegated_actions", "artifact_paths"),
        ("blocked_actions", "blockers"),
    )
    for group_name, closure_field in action_groups:
        actions = research_actions.get(group_name)
        if not isinstance(actions, list):
            continue
        for action in actions:
            if not isinstance(action, dict):
                continue
            evidence_ids = action.get("evidence_ids")
            closure_values = action.get(closure_field)
            if (
                isinstance(evidence_ids, list)
                and any(str(item).strip() for item in evidence_ids)
                and isinstance(closure_values, list)
                and any(str(item).strip() for item in closure_values)
            ):
                return True
    return False


def _can_scope_post_experiment_limit(
    *,
    code: str,
    context: dict[str, Any],
) -> bool:
    if code not in SCOPABLE_POST_EXPERIMENT_LIMITS:
        return False
    if code == "completeness_limited_by_selection":
        return bool(context.get("signals")) and bool(context.get("source_documents"))
    if code in {
        "external_url_requirement_not_met_by_internal_receipts",
        "experiment_receipts_not_fully_inspectable",
    }:
        return _has_inspectable_private_receipt(context)
    if code == "experiment_results_not_available":
        return _has_auditable_blocked_domain_closure(context)
    if code == "no_public_fact_evidence":
        return bool(context.get("signals"))
    if code == "research_actions_not_executed":
        return _has_auditable_research_action_closure(context)
    return False


def _analysis_blocker_partition(
    context: dict[str, Any],
    value: Any,
    *,
    analysis_phase: str,
) -> tuple[list[str], list[dict[str, Any]]]:
    """Apply report-level semantics without weakening unstructured critic blockers.

    Only structured post-experiment findings can be downgraded to claim restrictions.
    A bare string remains an artifact-wide blocker because it carries no auditable scope.
    """

    items = value if isinstance(value, list) else [value]
    blockers: list[str] = []
    claim_restrictions: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            item_blockers, item_restrictions = _quality_blocker_partition([item])
            blockers.extend(item_blockers)
            claim_restrictions.extend(item_restrictions)
            continue

        item_blockers, item_restrictions = _quality_blocker_partition([item])
        if item_restrictions:
            claim_restrictions.extend(item_restrictions)
            continue
        code = item_blockers[0] if item_blockers else ""
        if (
            analysis_phase == "post_experiment"
            and code
            and _can_scope_post_experiment_limit(code=code, context=context)
        ):
            claim_restrictions.append(
                {
                    **item,
                    "code": code,
                    "scope": "claim_local",
                    "status": "active_claim_restriction",
                }
            )
            continue
        blockers.extend(item_blockers)
    return sorted(set(blockers)), claim_restrictions


def _quality_blocker_codes(value: Any) -> list[str]:
    """Return stable artifact-wide blocker codes."""

    return _quality_blocker_partition(value)[0]


def _missing_document_quality(context: dict[str, Any]) -> dict[str, Any]:
    signals = context.get("signals", [])
    source_urls = [str(signal.get("url") or "") for signal in signals]
    return {
        "rubric_version": ANALYSIS_RUBRIC_VERSION,
        "scores": {
            "source_grounding": 1.0 if any(source_urls) else 0.0,
            "document_grounding": 0.0,
            "mechanism_depth": 0.0,
            "background_teaching_value": 0.0,
            "graph_linkage": 0.0,
            "cross_domain_connection": 0.0,
            "implementation_usefulness": 0.0,
            "uncertainty_handling": 1.0,
            "forecast_specificity": 0.0,
            "fact_commentary_separation": 0.5,
            "paper_walkthrough": 0.0,
            "insight_mining": 0.0,
            "innovation_potential": 0.0,
            "experiment_specificity": 0.0,
            "personal_research_fit": 0.0,
            "method_transfer_quality": 0.0,
            "falsifiability": 0.0,
            "expert_lens_depth": 0.0,
        },
        "weighted_score": 0.0,
        "status": "blocked_missing_documents",
        "blockers": ["missing_source_document_chunks"],
        "threshold": 0.7,
    }


def _build_missing_document_artifact(
    *,
    topic: dict[str, Any],
    context: dict[str, Any],
    quality: dict[str, Any],
) -> dict[str, Any]:
    signals = context.get("signals", [])
    source_event_ids = _analysis_evidence_ids(context)
    return {
        "artifact_type": "analysis_gate_blocker",
        "topic_id": topic["id"],
        "topic_title": topic["title"],
        "blocker": "missing_source_document_chunks",
        "source_evidence_ids": source_event_ids,
        "source_links": _source_links(signals),
        "source_document_context": {
            "chunk_count": 0,
            "chunks": [],
        },
        "question_tree": [
            {
                "id": "source_document_grounding",
                "question": "Which original-document chunks ground this analysis?",
                "answer_seed": "Blocked: document_grounding did not produce source document chunks for this topic.",
            }
        ],
        "research_context": {
            "summary": "Blocked before deep analysis because original source document chunks are missing.",
            "evidence_count": len(signals),
            "source_types": sorted({str(signal.get("source_type") or "unknown") for signal in signals}),
        },
        "qa_findings": {
            "summary": "Daily-heavy analysis did not run specialist lanes for this topic.",
            "blockers": quality["blockers"],
            "rubric": quality,
        },
        "render_hints": {
            "daily_card_style": "watchlist_gate_blocker",
            "hide_dashboard_metadata": True,
            "next_step": "Run document_grounding.ensure after collectors save markdown/fulltext artifacts.",
        },
    }


def _source_links(signals: list[dict[str, Any]]) -> list[dict[str, str]]:
    links: list[dict[str, str]] = []
    seen: set[str] = set()
    for signal in signals:
        url = str(signal.get("url") or "")
        if not url or url in seen:
            continue
        seen.add(url)
        links.append(
            {
                "title": str(signal.get("title") or url),
                "url": url,
                "source_name": str(signal.get("source_name") or ""),
                "source_type": str(signal.get("source_type") or ""),
                "layer": str(signal.get("layer") or "fact"),
                "privacy_level": str(signal.get("privacy_level") or "public"),
            }
        )
    return links


def _clean_chunk_text(text: str) -> str:
    lines: list[str] = []
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("http://") or line.startswith("https://"):
            continue
        if line.startswith("#"):
            line = line.lstrip("#").strip()
        if line and line not in lines:
            lines.append(line)
    return trim_text(" ".join(lines), 2400)


def _claim_sentences(text: str, *, limit: int = 5) -> list[str]:
    clean = _clean_chunk_text(text)
    pieces = re.split(r"(?<=[.!?。！？])\s+", clean)
    claims: list[str] = []
    for piece in pieces:
        candidate = piece.strip()
        if len(candidate) < 45:
            continue
        if candidate.lower().startswith(("cookie", "privacy", "subscribe", "sign up")):
            continue
        claims.append(trim_text(candidate, 260))
        if len(claims) >= limit:
            break
    if not claims and clean:
        claims.append(trim_text(clean, 320))
    return claims


def _source_document_reading(context: dict[str, Any]) -> dict[str, Any]:
    documents: list[dict[str, Any]] = []
    seen_docs: set[str] = set()
    key_claims: list[str] = []
    excerpts: list[dict[str, str]] = []
    usable_chunk_count = 0
    skipped_low_information = 0
    for row in context.get("source_documents", []):
        document_id = str(row.get("document_id") or "")
        text = str(row.get("chunk_text") or "")
        if not text:
            continue
        title = str(row.get("title") or "Untitled source")
        url = str(row.get("source_url") or "")
        if str(_source_chunk_quality(row).get("status") or "") != "usable" or _is_low_information_source_chunk(text, title=title, url=url):
            skipped_low_information += 1
            continue
        usable_chunk_count += 1
        if document_id and document_id not in seen_docs:
            seen_docs.add(document_id)
            documents.append({"document_id": document_id, "title": title, "source_url": url})
        claims = _claim_sentences(text, limit=3)
        for claim in claims:
            if claim not in key_claims:
                key_claims.append(claim)
        excerpts.append(
            {
                "document_id": document_id,
                "chunk_id": str(row.get("chunk_id") or ""),
                "title": title,
                "source_url": url,
                "excerpt": trim_text(_clean_chunk_text(text), 700),
            }
        )
        if len(key_claims) >= 8 and len(excerpts) >= 5:
            break
    content_digest = ""
    if key_claims:
        source_titles = "; ".join(dict.fromkeys(item["title"] for item in documents[:3] if item.get("title")))
        content_digest = (
            f"原文层读取到的主要内容来自 {source_titles or 'source documents'}："
            + "；".join(key_claims[:4])
        )
    return {
        "document_count": len(documents),
        "chunk_count": usable_chunk_count,
        "skipped_low_information_chunks": skipped_low_information,
        "primary_sources": documents[:6],
        "key_claims": key_claims[:8],
        "evidence_excerpts": excerpts[:6],
        "content_digest": trim_text(content_digest, 1600),
    }


def _is_low_information_source_chunk(text: str, *, title: str = "", url: str = "") -> bool:
    clean = _clean_chunk_text(text)
    lowered = clean.lower()
    if len(clean.strip()) < 120:
        return True
    boilerplate_markers = (
        "readme",
        "getting started",
        "quickstart",
        "installation",
        "install",
        "usage",
        "license",
        "contributing",
        "目录",
        "table of contents",
        "homepage",
        "index page",
    )
    substantive_markers = (
        "abstract",
        "method",
        "approach",
        "architecture",
        "algorithm",
        "experiment",
        "evaluation",
        "benchmark",
        "dataset",
        "baseline",
        "metric",
        "ablation",
        "result",
        "limitation",
        "paper",
        "research",
        "model",
        "training",
        "inference",
        "agent",
        "policy",
        "proof",
        "hypothesis",
        "实验",
        "方法",
        "评估",
        "数据集",
        "基准",
        "论文",
        "模型",
        "机制",
    )
    has_boilerplate = any(marker in lowered for marker in boilerplate_markers)
    has_substantive = any(marker in lowered for marker in substantive_markers)
    if has_boilerplate and len([marker for marker in substantive_markers if marker in lowered]) < 2:
        return True
    line_count = len([line for line in clean.splitlines() if line.strip()])
    if ("目录" in lowered or "table of contents" in lowered) and line_count >= 6 and len(clean) < 900 and not has_substantive:
        return True
    return False


def _publication_chunks(context: dict[str, Any], publication: dict[str, Any], *, limit: int = 10) -> list[dict[str, Any]]:
    publication_id = str(publication.get("id") or "")
    publication_title = str(publication.get("title") or "").strip().lower()
    urls = {
        str(publication.get("canonical_url") or "").strip(),
        str(publication.get("pdf_url") or "").strip(),
    }
    urls.discard("")
    chunks: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in context.get("source_documents", []):
        chunk_id = str(row.get("chunk_id") or "")
        if chunk_id and chunk_id in seen:
            continue
        row_publication_id = str(row.get("publication_id") or "")
        row_url = str(row.get("source_url") or "").strip()
        row_title = str(row.get("title") or "").strip().lower()
        row_publication_title = str(row.get("publication_title") or "").strip().lower()
        matched = (
            (publication_id and row_publication_id == publication_id)
            or (row_url and row_url in urls)
            or (publication_title and publication_title in {row_title, row_publication_title})
        )
        if not matched:
            continue
        text = str(row.get("chunk_text") or "").strip()
        if len(text) < 40:
            continue
        if chunk_id:
            seen.add(chunk_id)
        chunks.append(row)
        if len(chunks) >= limit:
            break
    return chunks


def _paper_reproduction_hints_from_chunks(chunks: list[dict[str, Any]]) -> dict[str, Any]:
    text = "\n".join(str(chunk.get("chunk_text") or "") for chunk in chunks)
    clean = _clean_chunk_text(text)
    lower = clean.lower()
    datasets: list[str] = []
    metrics: list[str] = []
    baselines: list[str] = []
    for token in ("dataset", "benchmark", "corpus", "environment", "tasks", "proof suite"):
        if token in lower:
            datasets.append(token)
    for token in ("accuracy", "f1", "pass@k", "success rate", "violation rate", "false positive", "false block", "latency", "cost"):
        if token in lower:
            metrics.append(token)
    for token in ("baseline", "ablation", "control", "access control", "rule-based", "prompt-only", "oracle"):
        if token in lower:
            baselines.append(token)
    if not datasets:
        datasets.append("extract the paper's task/data description from the attached chunks")
    if not metrics:
        metrics.append("define one primary metric from the paper plus one robustness/failure-mode metric")
    if not baselines:
        baselines.append(
            "not identified in the attached chunks; retrieve the paper's Experimental Setup, Baselines, "
            "and Ablation sections before compiling an experiment"
        )
    return {
        "dataset_or_fixture": datasets[:4],
        "baselines": baselines[:4],
        "metrics": metrics[:5],
        "minimal_experiment": trim_text(
            "Use the attached paper chunks to rebuild the smallest claim loop: identify inputs, intervention/method, "
            "baseline, expected output, and a failure case; then run one ablation that removes the central mechanism.",
            500,
        ),
    }


def _paper_walkthrough_from_publication(
    publication: dict[str, Any],
    *,
    context: dict[str, Any],
    teaching: dict[str, Any],
) -> dict[str, Any]:
    chunks = _publication_chunks(context, publication, limit=8)
    chunk_claims: list[str] = []
    chunk_payloads: list[dict[str, Any]] = []
    for chunk in chunks:
        text = str(chunk.get("chunk_text") or "")
        for claim in _claim_sentences(text, limit=2):
            if claim not in chunk_claims:
                chunk_claims.append(claim)
        chunk_payloads.append(
            {
                "document_id": str(chunk.get("document_id") or ""),
                "chunk_id": str(chunk.get("chunk_id") or ""),
                "source_url": str(chunk.get("source_url") or ""),
                "chunk_index": int(chunk.get("chunk_index") or 0),
                "excerpt": trim_text(_clean_chunk_text(text), 800),
            }
        )
    reproduction_hints = _paper_reproduction_hints_from_chunks(chunks) if chunks else {}
    return {
        "title": str(publication.get("title") or ""),
        "url": str(publication.get("canonical_url") or publication.get("pdf_url") or ""),
        "venue": str(publication.get("venue") or ""),
        "published_at": str(publication.get("published_at") or ""),
        "reading_plan": (
            "Read the attached paper chunks before rendering: extract the research question, mechanism, "
            "experimental object, failure modes, and what can be reproduced or extended."
            if chunks
            else "Read abstract for claim, method, validation, limits; then map method to inputs, intermediate states, verifier/loss, and outputs."
        ),
        "prerequisites": teaching.get("learning_prerequisites") or teaching.get("prerequisites") or [],
        "source_document_chunk_count": len(chunks),
        "source_document_chunks": chunk_payloads,
        "chunk_grounded_claims": chunk_claims[:6],
        "chunk_grounded_mechanism": trim_text("；".join(chunk_claims[:4]), 1000),
        "reproduction_hints": reproduction_hints,
        "needs": (
            ["paper_lineage", "code_or_benchmark_lookup", "reproduction_plan_from_fulltext"]
            if chunks
            else ["paper_fulltext_backfill", "paper_lineage", "code_or_benchmark_lookup"]
        ),
    }


def _record_chunks(signal: dict[str, Any], context: dict[str, Any]) -> list[dict[str, Any]]:
    event_id = str(signal.get("normalized_event_id") or "")
    url = str(signal.get("url") or "").strip()
    title_raw = str(signal.get("title") or "").strip()
    title = title_raw.lower()
    matched: list[dict[str, Any]] = []
    for row in context.get("source_documents", []):
        row_event_id = str(row.get("normalized_event_id") or "")
        supporting_target_event_id = str(row.get("supporting_target_event_id") or "")
        row_url = str(row.get("source_url") or "").strip()
        row_title = str(row.get("title") or "").strip().lower()
        chunk_text = re.sub(r"\s+", " ", str(row.get("chunk_text") or "")).strip()
        denoised = re.sub(r"https?://\S+", " ", chunk_text, flags=re.I)
        denoised = re.sub(r"^#+\s*", " ", denoised)
        if title_raw:
            denoised = re.sub(re.escape(title_raw), " ", denoised, flags=re.I)
        denoised = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff]+", " ", denoised).strip()
        if len(denoised) < 40:
            continue
        if event_id and (row_event_id == event_id or supporting_target_event_id == event_id):
            matched.append(row)
        elif url and row_url == url:
            matched.append(row)
        elif title and row_title and title == row_title:
            matched.append(row)
    return matched[:8]


def _record_source_reading(signal: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    local_context = {**context, "source_documents": _record_chunks(signal, context)}
    reading = _source_document_reading(local_context)
    if reading["key_claims"]:
        return reading
    summary = str(signal.get("summary") or "").strip()
    if summary:
        return {
            "document_count": 0,
            "chunk_count": 0,
            "primary_sources": [],
            "key_claims": [trim_text(summary, 320)],
            "evidence_excerpts": [],
            "content_digest": trim_text(summary, 600),
        }
    return reading


def _record_domain_profile(signal: dict[str, Any], reading: dict[str, Any]) -> dict[str, Any]:
    source_type = str(signal.get("source_type") or "").lower()
    source_url = str(signal.get("url") or signal.get("source_url") or "").lower()
    text = " ".join(
        [
            str(signal.get("title") or ""),
            str(signal.get("summary") or ""),
            " ".join(str(claim) for claim in reading.get("key_claims", [])),
        ]
    ).lower()
    if any(
        token in text
        for token in (
            "gaussian splatting",
            "4d panoptic",
            "occupancy tracking",
            "spatiotemporal scene",
            "robot",
            "robotics",
            "egocentric video",
            "spatial intelligence",
            "world model",
            "3d occupancy",
            "scene structure",
        )
    ):
        return {
            "domain": "spatial intelligence and robotics world models",
            "research_question": "Can the method convert dynamic visual scenes into temporally consistent, instance-level world state that a robot can plan with?",
            "mechanism": (
                "Read this as a world-model/robotics representation problem. The core mechanism is not generic reasoning; "
                "it is whether a compact scene representation preserves geometry, identity, time association, uncertainty, "
                "and action-relevant occupancy well enough for downstream robot decisions."
            ),
            "dataset": "short dynamic-scene clips with 3D/4D occupancy, instance identities, and robot-relevant occlusion cases",
            "metric": "temporal association accuracy, occupancy IoU, instance consistency, occlusion recovery, downstream planning error",
            "experiment_title": "4D scene-state representation smoke test",
            "learning_prerequisites": ["3D Gaussian Splatting", "panoptic segmentation", "occupancy prediction", "multi-object tracking", "robot perception"],
            "transfer_targets": ["robotics perception", "spatial intelligence", "world model evaluation", "embodied AI planning"],
        }
    if any(token in text for token in ("diffusion language model", "dlm", "iterative denoising", "parallel refinement")):
        return {
            "domain": "diffusion language modeling",
            "research_question": "Can non-autoregressive denoising improve text generation tradeoffs in latency, controllability, or global consistency?",
            "mechanism": (
                "Treat this as an alternative sequence-generation operator: instead of committing token by token, the model "
                "iteratively refines a whole sequence. The research question is where global editing and parallel refinement "
                "beat autoregressive decoding, and where they fail on coherence, calibration, or inference cost."
            ),
            "dataset": "small text-generation benchmark with latency, coherence, editability, and long-range consistency slices",
            "metric": "quality-latency frontier, global consistency, controllability, calibration, and failure localization",
            "experiment_title": "Diffusion-vs-autoregressive decoding ablation",
            "learning_prerequisites": ["diffusion models", "language model decoding", "sequence denoising", "evaluation protocols"],
            "transfer_targets": ["code editing", "document rewriting", "parallel decoding", "agent planning traces"],
        }
    if any(token in text for token in ("style-captioned text-to-speech", "text-to-speech", "tts", "cross-attention attribution", "capspeech", "voice characteristics", "acoustic output")):
        return {
            "domain": "controllable speech generation interpretability",
            "research_question": "Can token-level attribution reveal which words control prosody, voice style, and acoustic output in style-captioned TTS?",
            "mechanism": (
                "Read this as an interpretability-and-control problem for generative audio. The core mechanism is mapping "
                "language tokens to acoustic changes, prosody, and voice style through cross-attention heatmaps, then testing "
                "whether those attributions predict controllability failures or enable better prompt/style editing."
            ),
            "dataset": "style-captioned TTS prompts with paired audio, style labels, token attributions, and failure cases",
            "metric": "token-attribution faithfulness, style-control accuracy, prosody error localization, and edit success rate",
            "experiment_title": "TTS token-attribution controllability smoke test",
            "learning_prerequisites": ["text-to-speech", "diffusion speech models", "cross-attention attribution", "prosody/style evaluation"],
            "transfer_targets": ["audio generation control", "prompt interpretability", "multimodal debugging", "speech UI personalization"],
        }
    if any(token in text for token in ("mixture-of-experts", "moe", "calibration", "distribution shift", "predictive uncertainty")):
        return {
            "domain": "calibrated mixture-of-experts under distribution shift",
            "research_question": "When does calibrating individual experts improve MoE uncertainty under distribution shift, and when does routing amplify miscalibration?",
            "mechanism": (
                "The mechanism is a calibration-routing interaction: each expert may be locally calibrated, but the gate can "
                "change expert selection under shifted data, so uncertainty quality depends on expert calibration, router "
                "confidence, and how errors concentrate across subpopulations."
            ),
            "dataset": "classification or prediction benchmark with source/target distribution slices, expert assignments, and uncertainty labels",
            "metric": "expected calibration error, subgroup calibration, shifted accuracy, router entropy, and selective prediction risk",
            "experiment_title": "MoE calibration under shift ablation",
            "learning_prerequisites": ["calibration", "mixture-of-experts", "distribution shift", "uncertainty estimation", "selective prediction"],
            "transfer_targets": ["model routing", "medical AI reliability", "financial risk models", "agent model selection"],
        }
    if any(token in text for token in ("biomedical metadata", "ontology", "clinical tabular", "epistemic blind spot", "attribution divergence")):
        return {
            "domain": "biomedical AI evidence standardization",
            "research_question": "Can ontology-constrained agents make biomedical metadata or clinical model uncertainty auditable enough for reuse?",
            "mechanism": (
                "The mechanism is a constrained extraction-and-verification loop: raw biomedical fields are mapped to ontology "
                "terms, ambiguous cases are surfaced, and uncertainty is measured through disagreement or attribution divergence."
            ),
            "dataset": "small biomedical metadata or clinical tabular fixture with ontology labels and ambiguous cases",
            "metric": "ontology mapping accuracy, abstention quality, uncertainty calibration, expert correction cost",
            "experiment_title": "Ontology-constrained extraction and uncertainty smoke test",
            "learning_prerequisites": ["biomedical ontologies", "information extraction", "calibration", "human-in-the-loop validation"],
            "transfer_targets": ["research data curation", "clinical decision support", "dataset documentation", "lab knowledge bases"],
        }
    if any(
        token in text
        for token in (
            "ai as a scientific collaborator",
            "ai for science",
            "scientific collaborator",
            "scientific discovery",
            "research productivity",
            "plan experiments",
            "advanced topics in the sciences",
        )
    ):
        return {
            "domain": "AI-accelerated scientific research workflow",
            "research_question": "Can AI reliably compress literature reading, code/debug loops, data analysis, and experiment planning into a measurable scientific productivity gain?",
            "mechanism": (
                "Read this as a science-workflow system claim: the model is valuable only if it turns source reading, "
                "hypothesis generation, code/debugging, data analysis, and experiment planning into auditable research artifacts "
                "with measurable time, quality, and discovery improvements."
            ),
            "dataset": "small scientist-workflow benchmark with literature synthesis, code/debug task, data-analysis task, and experiment-plan review",
            "metric": "research task time saved, error rate, citation/source grounding, experiment-plan quality, and expert review score",
            "experiment_title": "AI scientific-collaboration workflow benchmark",
            "learning_prerequisites": ["scientific workflow design", "literature review methods", "experiment planning", "source-grounded AI evaluation"],
            "transfer_targets": ["personal research OS", "paper walkthroughs", "StudyOS learning loops", "lab automation", "research productivity measurement"],
        }
    if any(token in text for token in ("recommendation", "user interest", "tokenizing distributed user", "generative recommendation")):
        return {
            "domain": "personalized recommendation memory",
            "research_question": "Can distributed user-interest context be tokenized into a stable memory representation that improves generative recommendation without collapsing privacy or freshness?",
            "mechanism": (
                "This is a memory-representation problem: the system must compress user interests into tokens or structures "
                "that remain queryable, updateable, privacy-scoped, and useful for downstream generation."
            ),
            "dataset": "small user-interest timeline with sessions, documents, explicit feedback, and recommendation tasks",
            "metric": "recommendation quality, freshness, privacy leakage, update cost, and explanation fidelity",
            "experiment_title": "User-interest memory tokenization smoke test",
            "learning_prerequisites": ["recommendation systems", "user modeling", "retrieval memory", "privacy-scoped personalization"],
            "transfer_targets": ["StudyOS memory", "personal research taste model", "private feed ranking", "learning path generation"],
        }
    if any(token in text for token in ("multi-agent deliberation", "hidden anchors", "opinion dynamics", "degroot", "friedkin")):
        return {
            "domain": "multi-agent deliberation dynamics",
            "research_question": "When do multi-agent debates improve reasoning, and when do hidden anchors or herd effects make them confidently wrong?",
            "mechanism": (
                "Model multi-agent reasoning as a trajectory with social influence, private beliefs, anchoring, and revision. "
                "The useful experiment is not more agents, but measuring when debate changes answers for the right reason."
            ),
            "dataset": "reasoning tasks with known answers, seeded anchors, independent baselines, debate rounds, and vote/debate controls",
            "metric": "accuracy gain over independent sampling, anchor sensitivity, diversity retention, and calibration",
            "experiment_title": "Debate-vs-vote anchor sensitivity ablation",
            "learning_prerequisites": ["multi-agent LLMs", "opinion dynamics", "self-consistency", "calibration", "evaluation design"],
            "transfer_targets": ["expert lens debate", "AI critic loops", "research synthesis", "agent orchestration"],
        }
    if any(token in text for token in ("defi", "credit risk", "risk supervision", "graph time-series", "regulator", "false alarms")):
        return {
            "domain": "agentic financial risk supervision",
            "research_question": "Can an agent supervise fast-moving financial networks without over-reading weak evidence or triggering false alarms?",
            "mechanism": (
                "The mechanism is structured evidence routing: forecasts, graph state, policy constraints, and LLM reasoning "
                "must be separated so the agent cannot turn noisy signals into high-stakes interventions without verification."
            ),
            "dataset": "DeFi or market-risk event stream with graph exposures, forecast targets, regulator-style alerts, and false-alarm labels",
            "metric": "false alarm rate, missed-risk rate, forecast calibration, evidence traceability, and intervention cost",
            "experiment_title": "Forecast-grounded risk-agent supervision smoke test",
            "learning_prerequisites": ["graph time series", "DeFi risk", "forecast calibration", "policy-constrained agents"],
            "transfer_targets": ["finance monitoring", "on-chain risk analysis", "agent governance", "market catalyst detection"],
        }
    if any(token in text for token in ("transparency", "interpretability", "misalignment", "misuse", "debugging", "safety")):
        return {
            "domain": "safety and interpretability runtime",
            "research_question": "Can latent or diffusion-style reasoning expose intermediate states well enough for debugging, auditing, and alignment?",
            "mechanism": TOPIC_TEACHING_LENSES["topic_safety_runtime"]["mechanism"],
            "dataset": "small reasoning/debugging task suite with inspectable intermediate states",
            "metric": "state interpretability, trajectory faithfulness, debugging success, failure localization",
            "experiment_title": "Latent-state observability smoke test",
            "learning_prerequisites": ["model interpretability", "latent representation probing", "debugging traces", "safety evaluation"],
            "transfer_targets": ["model debugging", "alignment evaluations", "agent trace auditing", "interpretability dashboards"],
        }
    finance_source = source_type in {"market_data", "market_quote", "market_dashboard", "finance_policy"} or "finance.yahoo.com" in source_url
    finance_text = any(
        token in text
        for token in (
            "stock",
            "quote source",
            "market time",
            "capex",
            "earnings",
            "valuation",
            "shareholder",
            "rates",
            "section 174",
            "tax treatment",
            "buyback",
            "guidance",
        )
    )
    if finance_source or finance_text:
        return {
            "domain": "AI finance and infrastructure",
            "research_question": "Does this market move reveal a durable AI infrastructure constraint or only a short-term repricing?",
            "mechanism": TOPIC_TEACHING_LENSES["topic_ai_capital"]["mechanism"],
            "dataset": "AI-linked ticker, capex, earnings-call, supply-chain, and rates watchlist",
            "metric": "cross-source catalyst confirmation and subsequent capex/order signal",
            "experiment_title": "AI-infra catalyst chain check",
            "learning_prerequisites": ["earnings call reading", "capex cycle", "semiconductor supply chain", "rates and valuation"],
            "transfer_targets": ["AI infrastructure investing", "capex forecasting", "supply-chain monitoring", "cloud budget planning"],
        }
    if any(token in text for token in ("agent", "workflow", "runtime", "tool", "artifact", "codex")):
        return {
            "domain": "agent runtime",
            "research_question": "Can this workflow/runtime change reduce failure, recovery cost, or artifact loss in long-running AI work?",
            "mechanism": TOPIC_TEACHING_LENSES["topic_agent_runtime"]["mechanism"],
            "dataset": "fixture suite of long-running agent tasks with inspectable artifacts",
            "metric": "task recovery rate, artifact reuse, error detection, human correction cost",
            "experiment_title": "Agent workflow recovery smoke test",
            "learning_prerequisites": ["agent harness", "artifact logging", "tool-use traces", "workflow evals"],
            "transfer_targets": ["research notebooks", "software agents", "lab automation", "personal knowledge systems"],
        }
    if any(
        token in text
        for token in (
            "developer",
            "gemini",
            "antigravity",
            "production-ready application",
            "cloud agent",
            "model routing",
            "api",
            "prompt to a production",
        )
    ):
        return {
            "domain": "developer platform and agent runtime",
            "research_question": "Can this platform/runtime update turn model capability into reliable build, deployment, and evaluation loops?",
            "mechanism": TOPIC_TEACHING_LENSES["topic_agent_runtime"]["mechanism"],
            "dataset": "developer workflow tasks with model routing, tool use, artifact output, and recovery traces",
            "metric": "task completion rate, latency/cost, artifact quality, recovery success, and human correction cost",
            "experiment_title": "Developer-agent workflow routing smoke test",
            "learning_prerequisites": ["agent harness", "model routing", "developer workflow evals", "artifact inspection"],
            "transfer_targets": ["personal research OS", "coding agents", "workflow automation", "AI developer platforms"],
        }
    if any(token in text for token in ("proof", "formal", "theorem", "lemma", "lean", "isabelle")) or (
        "reasoning" in text and any(token in text for token in ("math", "mathematical", "proof", "theorem", "formal"))
    ):
        return {
            "domain": "formal reasoning",
            "research_question": "Can proof-search systems turn learned mathematical tools into verifiable lemma plans for unseen problems?",
            "mechanism": TOPIC_TEACHING_LENSES["topic_formal_reasoning"]["mechanism"],
            "dataset": "mini theorem/problem set with human-checkable lemma graphs",
            "metric": "verified proof steps, counterexample rate, lemma reuse quality",
            "experiment_title": "Proof-plan verification smoke test",
            "learning_prerequisites": ["formal problem definition", "lemma graph", "proof assistant basics", "self-verification"],
            "transfer_targets": ["optimization", "code generation", "algorithm design", "financial model verification"],
        }
    return {
        "domain": "record-grounded research program",
        "research_question": "Can this signal become a testable research or build program rather than a one-off note?",
        "mechanism": TOPIC_TEACHING_LENSES["topic_research_workflow"]["mechanism"],
        "dataset": "small public fixture matching the original claim",
        "metric": "reproducibility, falsifiability, transfer value, learning value",
        "experiment_title": "Evidence-to-experiment smoke test",
        "learning_prerequisites": ["source reading", "claim extraction", "baseline design", "evaluation metric"],
        "transfer_targets": ["paper reproduction", "benchmark design", "tool building", "learning path"],
    }


def _record_followup_query(title: str, profile: dict[str, Any]) -> str:
    domain = str(profile.get("domain") or "").lower()
    clean_title = trim_text(title, 180)
    if "finance" in domain or "infrastructure" in domain:
        return (
            f"{clean_title} AI infrastructure catalyst earnings capex orders supply chain rates valuation policy"
        )
    if "safety" in domain or "interpretability" in domain:
        return (
            f"{clean_title} interpretability transparency evaluation code authors related papers failure cases"
        )
    if "formal" in domain:
        return (
            f"{clean_title} theorem proof formal reasoning paper code authors benchmark related work"
        )
    if "agent" in domain or "runtime" in domain:
        return (
            f"{clean_title} agent workflow runtime changelog adoption benchmark implementation failure cases"
        )
    return f"{clean_title} source context authors project papers code implementation commentary"


def _record_next_build_tasks(title: str, profile: dict[str, Any]) -> list[dict[str, Any]]:
    domain = str(profile.get("domain") or "record-grounded research program")
    dataset = str(profile.get("dataset") or "small fixture")
    metric = str(profile.get("metric") or "quality metric")
    experiment = str(profile.get("experiment_title") or "record-specific smoke test")
    short_title = trim_text(title, 80)
    return [
        {
            "task_type": "build_fixture",
            "title": f"为「{short_title}」建立 {domain} 的最小证据集",
            "details": f"把原文 claim 拆成输入、预期输出、失败案例和人工判分表；第一版数据使用：{dataset}。",
            "implementation": (
                f"从本条记录的 source chunks 抽取 5-20 个可独立验证的 claim，使用 {dataset} "
                "保存输入、期望输出、失败样例、证据 chunk id 和人工判分。"
            ),
            "validation": "运行 fixture schema 校验，并确认每个 claim 都能回溯到一个 source chunk。",
            "acceptance_criteria": "至少 5 个有效样例、1 个反例、0 个无来源 claim；任一条件不满足即失败。",
            "expected_artifact": "一个带证据绑定和反例的 fixture 数据文件及其校验结果。",
            "status": "candidate",
        },
        {
            "task_type": "implement_baseline",
            "title": f"做一个能被击败的 {domain} baseline",
            "details": "baseline 必须简单但可测：不用复杂 agent，先用人工规则、普通检索、单轮模型或朴素分类器，逼迫新机制证明自己确实改进。",
            "implementation": (
                "实现一个不使用复杂 agent 的最小 baseline，固定输入、随机种子、检索预算和模型配置，"
                "对 fixture 逐条输出预测、证据和耗时。"
            ),
            "validation": f"在同一 fixture 上计算 {metric}，并保存逐样例结果和失败类别。",
            "acceptance_criteria": "baseline 可重复运行两次且结果一致；缺少逐样例证据或指标即失败。",
            "expected_artifact": "可执行 baseline、锁定配置、逐样例结果和基准指标文件。",
            "status": "candidate",
        },
        {
            "task_type": "run_ablation",
            "title": experiment,
            "details": f"至少跑 baseline、机制版本和一个去掉关键组件的 ablation；记录 {metric}，并保留一个失败样例。",
            "implementation": (
                "在完全相同的数据、预算和随机种子下运行 baseline、完整机制以及至少一个移除关键组件的 "
                "ablation，并保留原始输出。"
            ),
            "validation": f"比较三组的 {metric}、方差和失败样例，检查提升是否来自目标组件而非预算变化。",
            "acceptance_criteria": (
                "完整机制相对 baseline 有可测提升，且移除关键组件后提升下降；否则否证当前机制假设。"
            ),
            "expected_artifact": "实验运行目录、指标表、ablation 对照、失败样例和 keep/revert 结论。",
            "status": "candidate",
        },
    ]


def _record_latent_connections(title: str, profile: dict[str, Any]) -> list[dict[str, Any]]:
    domain = str(profile.get("domain") or "record-grounded research program")
    targets = [str(item) for item in profile.get("transfer_targets", []) if str(item)]
    first_target = targets[0] if targets else "adjacent research workflows"
    return [
        {
            "connection": f"「{title}」把 {domain} 和 {first_target} 连在一起：如果评价变量可复用，就能把这条信息从阅读材料转成可迁移的方法模式。",
            "layer": "inference",
        },
        {
            "connection": "这条记录应成为 knowledge graph 里的方法节点：连接原文片段、作者/机构、方法模式、benchmark、实验结果和下一轮探索任务。",
            "layer": "inference",
        },
    ]


def _record_opportunity_vectors(title: str, profile: dict[str, Any]) -> list[dict[str, Any]]:
    domain = str(profile.get("domain") or "record-grounded research program")
    metric = str(profile.get("metric") or "a falsifiable metric")
    return [
        {
            "opportunity": f"把「{trim_text(title, 90)}」压缩成一个 1 天 smoke test，而不是只写成阅读笔记。",
            "why_now": f"这条来源已经给出可测机制面：{domain}；第一轮就用 {metric} 判断它是否值得继续投入。",
        },
        {
            "opportunity": f"从 {domain} 抽出一个可复用 method pattern，并迁移到 GetInformation / StudyOS 的一个真实任务。",
            "why_now": "系统已经能同时保存 source chunks、analysis artifact、experiment blueprint 和后续报告质量，适合形成闭环。",
        },
    ]


def _record_hypotheses(title: str, profile: dict[str, Any], event_id: str) -> list[dict[str, Any]]:
    metric = str(profile.get("metric") or "the first metric")
    return [
        {
            "title": f"「{title}」的核心机制必须改善一个可测失败模式",
            "layer": "inference",
            "confidence": 0.6,
            "evidence_ids": [event_id],
            "test": f"运行 smoke test，比较 baseline / 机制版本 / ablation 在 {metric} 上的差异。",
        }
    ]


def _record_implementation_architecture(profile: dict[str, Any]) -> dict[str, Any]:
    domain = str(profile.get("domain") or "record domain")
    dataset = str(profile.get("dataset") or "small public fixture")
    metric = str(profile.get("metric") or "record-specific metric")
    return {
        "build_path": [
            f"把 {domain} 写成明确 I/O：输入是什么、输出是什么、允许调用哪些工具、失败样例长什么样。",
            f"准备最小数据切片：{dataset}。",
            "实现三个版本：baseline、机制版本、去掉关键组件的 ablation。",
            f"用这些指标评估：{metric}。",
            "把 source chunks、配置、输出、指标、失败样例和结论写入 experiment artifact，方便后续 keep/revert/proposal。",
        ],
        "components": ["fixture dataset", "baseline runner", "mechanism runner", "ablation runner", "metric evaluator", "failure-case logger"],
    }


def _record_personal_fit(profile: dict[str, Any]) -> dict[str, Any]:
    domain = str(profile.get("domain") or "record-grounded research program")
    prereqs = [str(item) for item in profile.get("learning_prerequisites", [])[:5]]
    first_prereq = prereqs[0] if prereqs else "source-grounded evaluation"
    return {
        "why_it_matters_for_user": (
            f"这条信息对你的私人研究系统有用：它可以先沉淀为 {domain} 的一个小实验，"
            f"再把实验结果写回 StudyOS，形成“原文证据 -> 方法模式 -> 学习任务 -> 下一轮实验”的闭环。"
            f"第一步先补齐 {first_prereq}。"
        ),
        "study_path": prereqs,
    }


def _record_reader_brief(title: str, profile: dict[str, Any], reading: dict[str, Any]) -> dict[str, Any]:
    domain = str(profile.get("domain") or "record-grounded research program")
    research_question = str(profile.get("research_question") or "").strip()
    dataset = str(profile.get("dataset") or "record-specific source chunks")
    metric = str(profile.get("metric") or "record-specific success metric")
    mechanism = str(profile.get("mechanism") or "").strip()
    claims = [str(item).strip() for item in reading.get("key_claims", []) if str(item).strip()]
    claim_text = "；".join(claims[:3])
    background = (
        f"原文里真正值得抓住的不是标题，而是这些可被复查的内容：{claim_text}。"
        if claim_text
        else "当前原文证据还不够厚，第一步要补正文、作者说明、代码或论文摘要，再决定是否进入深挖。"
    )
    return {
        "language": "zh-CN",
        "core_judgment": (
            f"这条信息应当作为 `{domain}` 的研究入口，而不是新闻摘要。它的价值在于能否从原文证据中抽出"
            f"可验证机制、可迁移方法和可执行实验；如果做不到，就只能留在 Watchlist。"
        ),
        "event_background": background,
        "mechanism_walkthrough": (
            mechanism
            or f"机制层需要把 `{title}` 拆成输入、处理过程、输出、失败样例和评价指标，再判断它是否真的改变 `{domain}` 的工作流。"
        ),
        "research_opportunity": (
            f"可转化的研究问题是：{research_question}"
            if research_question
            else f"可转化的研究问题是：这条信息是否能在 `{domain}` 中形成一个可证伪、可复现、可迁移的小方法？"
        ),
        "experiment_path": (
            f"第一步实验不要做大系统，先用 `{dataset}` 构造 baseline、机制版本和 ablation，"
            f"用 `{metric}` 判断它是否值得继续扩展。"
        ),
        "personal_action_path": (
            "把它写入你的私人研究队列时，应直接产出三个东西：一份概念学习卡、一份最小复现实验、"
            "一份下一轮搜索任务；等实验结果回来后再决定 keep / revert / proposal。"
        ),
        "uncertainty_watchpoints": [
            "原文是否提供足够细节支撑机制判断。",
            "是否有代码、数据、benchmark、负例或独立复现。",
            "该方法是否只在特定任务分布上有效，还是能迁移到你的模型编排和研究系统。",
        ],
    }


def _record_insights(context: dict[str, Any]) -> dict[str, Any]:
    insights: dict[str, Any] = {}
    for signal in context.get("signals", [])[:20]:
        event_id = str(signal.get("normalized_event_id") or "")
        if not event_id:
            continue
        reading = _record_source_reading(signal, context)
        profile = _record_domain_profile(signal, reading)
        title = str(signal.get("title") or "Untitled signal")
        domain = str(profile.get("domain") or "record-grounded research program")
        metric = str(profile.get("metric") or "record-specific metric")
        dataset = str(profile.get("dataset") or "small public fixture")
        insights[event_id] = {
            "normalized_event_id": event_id,
            "title": title,
            "source_url": str(signal.get("url") or ""),
            "_generation": {
                "source": "deterministic_record_insight_fallback",
                "status": "candidate_only",
                "reason": "Generated by deterministic daily-heavy fallback; requires live AI critic/refinement before formal report promotion.",
            },
            "domain_profile": profile,
            "reader_brief": _record_reader_brief(title, profile, reading),
            "source_document_reading": reading,
            "mechanism_explanation": profile["mechanism"],
            "research_problem_reframe": {
                "domain": profile["domain"],
                "research_question": profile["research_question"],
                "why_this_is_research": (
                    "这条记录必须从自己的 source chunks 出发：先拆原文 claim、机制、证据和失败条件，"
                    "再决定它能否变成可复现任务，不能借用相邻 topic 的研究问题。"
                ),
            },
            "novelty_gap_map": {
                "gaps": [
                    f"还缺一个围绕 {domain} 的最小可复现实验，不能只停在 topic 级综述。",
                    f"还不知道它能否迁移到相邻任务；必须先用 {dataset} 或同构小数据集测试边界。",
                    "当前证据可能缺少负例、baseline、ablation、失败模式和独立复现。",
                ],
                "ignored_variables": ["baseline strength", "data/task distribution", "failure-case coverage", "measurement quality"],
            },
            "method_transfer_candidates": [
                {
                    "source_domain": profile["domain"],
                    "target_domain": target,
                    "how_to_try": f"把原文机制迁移成一个 {target} 小任务：固定输入/输出，跑 baseline、机制版本和一个失败样例。",
                    "first_metric": profile["metric"],
                }
                for target in profile.get("transfer_targets", [])[:4]
            ],
            "invention_hypotheses": [
                {
                    "title": f"「{title}」的真正机会可能在评价方法，而不是 headline 本身",
                    "claim": f"如果 {metric} 能暴露 baseline 和机制版本的稳定差异，这条信息就能升级为可研究方法；否则只保留为观察线索。",
                    "layer": "inference",
                    "confidence": 0.58,
                    "evidence_ids": [event_id],
                },
                {
                    "title": f"「{title}」的迁移性取决于可观察性和失败定位",
                    "claim": "迁移实验应先压力测试 observability、verifier quality、failure localization；如果看不见失败机制，就不能贸然扩展到更大系统。",
                    "layer": "inference",
                    "confidence": 0.54,
                    "evidence_ids": [event_id],
                },
            ],
            "experiment_blueprints": [
                {
                    "tier": "smoke_test",
                    "title": f"{profile['experiment_title']} for {title}",
                    "dataset": profile["dataset"],
                    "evaluation_metric": profile["metric"],
                    "minimal_experiment": (
                        f"从原文 claim 构造 {dataset}；跑 baseline、机制版本和一个 ablation；记录 {metric}，并保留至少一个失败样例。"
                    ),
                    "falsification_criteria": "如果机制版本不能稳定超过 baseline，或无法解释失败样例，就不要升级为研究路线，只保留在 Watchlist。",
                }
            ],
            "failure_modes": [
                {
                    "mode": "topic_contamination",
                    "description": "A topic-level artifact may borrow the wrong research question from neighboring evidence.",
                },
                {
                    "mode": "headline_without_measurement",
                    "description": "The record may sound important while lacking a measurable baseline, metric, or failure case.",
                },
            ],
            "latent_connections": _record_latent_connections(title, profile),
            "hypotheses": _record_hypotheses(title, profile, event_id),
            "opportunity_vectors": _record_opportunity_vectors(title, profile),
            "implementation_architecture": _record_implementation_architecture(profile),
            "personal_research_fit": _record_personal_fit(profile),
            "next_build_tasks": _record_next_build_tasks(title, profile),
            "next_exploration_tasks": [
                {
                    "task_type": "record_specific_deepening",
                    "query": _record_followup_query(title, profile),
                    "rationale": "先补这条记录自己的官方来源、代码、作者、负例和复现证据，再允许 topic-level synthesis 介入。",
                    "status": "candidate",
                }
            ],
        }
    return insights


def _ai_mode_allows_record_refinement(ai_mode: str | None) -> bool:
    requested = str(ai_mode or "").strip().lower()
    return requested in {
        "dynamic",
        "auto",
        "cpa",
        "cpa_chatgpt",
        "chatgpt_api",
        "openai_compatible",
        "openai",
        "api",
        "codex",
        "codex_high",
        "chatgpt_high",
        "vertex",
        "vertex_gemini",
        "vertex_ai_gemini",
        "gemini",
        "gemini_vertex",
        "gemini_api",
        "google_generative_ai",
        "generative_language",
    }


def _record_insight_contract() -> dict[str, Any]:
    return {
        "required_fields": [
            "record_insight_contract_version",
            "source_provenance",
            "evidence_quotes",
            "source_figures",
            "people_institution_lineage",
            "field_map",
            "reader_brief",
            "mechanism_explanation",
            "research_problem_reframe",
            "novelty_gap_map",
            "method_transfer_candidates",
            "invention_hypotheses",
            "experiment_blueprints",
            "implementation_architecture",
            "personal_research_fit",
            "failure_modes",
            "next_build_tasks",
            "next_exploration_tasks",
        ],
        "properties": {
            "record_insight_contract_version": 2,
            "source_provenance": {
                "publisher": "person, lab, company, venue, or institution that issued the source",
                "issuing_organization": "official organization or lab, if different from publisher",
                "artifact_type": "report | paper | blog | announcement | post | dataset | code",
                "title": "canonical source title",
                "published_at": "publication date from the source, or unresolved",
                "primary_source_url": "canonical first-party source URL",
                "source_status": "verified_primary | verified_secondary | unresolved",
                "evidence_ids": ["source document or chunk ids"],
            },
            "evidence_quotes": [
                {
                    "quote": "short verbatim excerpt; keep cumulative quotation within the source copyright limit",
                    "source_url": "canonical URL",
                    "locator": "page, section, paragraph, timestamp, or figure number",
                    "supports": "the exact factual statement supported by this excerpt",
                    "evidence_ids": ["source document or chunk ids"],
                }
            ],
            "source_figures": {
                "status": "available | not_available | needs_capture",
                "items": [
                    {
                        "title": "figure or table title",
                        "asset_url": "original image URL or captured local asset path",
                        "source_url": "canonical source URL with page/figure anchor when possible",
                        "locator": "page, figure, table, or section",
                        "caption": "what the figure establishes and what it does not establish",
                        "evidence_ids": ["source document or chunk ids"],
                    }
                ],
                "reason": "why no source figure is available when items is empty",
            },
            "people_institution_lineage": {
                "entities": [
                    {
                        "entity_id": "stable local id",
                        "name": "person, institution, lab, paper, project, or dataset",
                        "entity_type": "person | institution | lab | paper | project | dataset",
                        "role_in_event": "evidence-grounded role in this exact event",
                        "official_url": "first-party profile, paper, or project URL; empty only when explicitly unresolved",
                        "identity_status": "verified_official | unresolved_official_url",
                        "resolution_query": "bounded profile lookup query when identity_status is unresolved_official_url",
                        "evidence_ids": ["source document or chunk ids"],
                    }
                ],
                "relations": [
                    {
                        "source_entity": "entity_id",
                        "target_entity": "entity_id",
                        "relation_type": "authored | published_by | affiliated_with | extends | evaluates | collaborates_with",
                        "claim": "carefully bounded relationship claim",
                        "evidence_ids": ["source document or chunk ids"],
                        "confidence": 0.0,
                    }
                ],
                "unresolved_relations": ["relationships that still need primary-source verification"],
            },
            "field_map": {
                "field_question": "where this event sits in the broader research field",
                "nodes": [
                    {
                        "node_id": "stable node id",
                        "label": "field, method, benchmark, paper, lab, or open problem",
                        "node_type": "field | method | benchmark | paper | lab | open_problem",
                        "evidence_ids": ["source document or chunk ids"],
                    }
                ],
                "edges": [
                    {
                        "source": "node_id",
                        "target": "node_id",
                        "relation": "extends | contrasts_with | evaluates | enables | leaves_open",
                        "evidence_ids": ["source document or chunk ids"],
                    }
                ],
                "frontier_gaps": ["evidence-grounded open questions or missing comparisons"],
            },
            "reader_brief": {
                "language": "zh-CN",
                "core_judgment": "Chinese reader-facing thesis for this exact record, not a metadata summary",
                "event_background": "Chinese explanation of what happened and what original evidence says",
                "mechanism_walkthrough": "Chinese mechanism/technical walkthrough with enough detail to learn from",
                "research_opportunity": "Chinese explanation of what new research question or opportunity this creates",
                "experiment_path": "Chinese concrete first experiment/reproduction path",
                "personal_action_path": "Chinese concrete learning/build/research steps for the user",
                "uncertainty_watchpoints": ["Chinese uncertainties and follow-up checks"],
            },
            "mechanism_explanation": "record-specific mechanism, not topic-generic summary",
            "research_problem_reframe": {
                "domain": "research domain",
                "research_question": "falsifiable research question for this exact record",
                "why_this_is_research": "why this is an invention/research opportunity",
            },
            "novelty_gap_map": {
                "gaps": ["concrete gaps in current evidence/method"],
                "ignored_variables": ["variables likely omitted by the source"],
                "unresolved_questions": ["questions that need follow-up evidence"],
            },
            "method_transfer_candidates": [
                {
                    "source_domain": "domain",
                    "target_domain": "transfer target",
                    "how_to_try": "specific transfer experiment",
                    "first_metric": "measurement",
                }
            ],
            "invention_hypotheses": [
                {
                    "hypothesis_id": "stable local hypothesis id referenced by experiment blueprints",
                    "title": "hypothesis title",
                    "claim": "testable claim",
                    "layer": "inference",
                    "confidence": 0.0,
                    "evidence_ids": ["normalized event ids"],
                }
            ],
            "experiment_blueprints": [
                {
                    "experiment_id": "stable local experiment id",
                    "target_hypothesis_ids": ["declared invention_hypotheses hypothesis_id values"],
                    "research_question_alignment": "how this experiment directly tests the accepted research question",
                    "tier": "smoke_test | reproduction | extension",
                    "title": "specific experiment",
                    "dataset": "data/fixture",
                    "evaluation_metric": "metric",
                    "minimal_experiment": "what to run first",
                    "falsification_criteria": "what would disprove it",
                }
            ],
            "implementation_architecture": {
                "build_path": ["concrete implementation steps"],
                "components": ["data/model/code/evaluation components"],
            },
            "personal_research_fit": {
                "why_it_matters_for_user": "how this exact record should change the user's research, learning, or build path",
                "study_path": ["concepts or papers to learn next"],
            },
            "failure_modes": [{"mode": "failure mode", "description": "how it fails"}],
            "next_build_tasks": [
                {
                    "task_type": "experiment_blueprint | reproduction | system_build",
                    "title": "concrete build task",
                    "implementation": "the first runnable implementation step, including data/code/model components",
                    "validation": "the command, metric, or comparison that proves whether the task worked",
                    "acceptance_criteria": "a measurable pass condition and a falsifying failure condition",
                    "expected_artifact": "the concrete file, dataset, benchmark result, experiment run, or patch produced",
                    "status": "candidate",
                }
            ],
            "next_exploration_tasks": [
                {
                    "task_type": "record_specific_deepening",
                    "query": "next query",
                    "rationale": "why this evidence is needed",
                    "status": "candidate",
                }
            ],
        },
    }


def _record_insight_batch_contract() -> dict[str, Any]:
    item = _record_insight_contract()
    return {
        "required_fields": ["record_insights"],
        "properties": {
            "record_insights": [
                {
                    "normalized_event_id": "one exact allowed normalized_event_id",
                    **dict(item.get("properties") or {}),
                }
            ]
        },
    }


def _merge_record_insight(fallback: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    merged = dict(fallback)
    for key in (
        "record_insight_contract_version",
        "source_provenance",
        "evidence_quotes",
        "source_figures",
        "people_institution_lineage",
        "field_map",
        "reader_brief",
        "mechanism_explanation",
        "research_problem_reframe",
        "novelty_gap_map",
        "method_transfer_candidates",
        "invention_hypotheses",
        "experiment_blueprints",
        "implementation_architecture",
        "personal_research_fit",
        "finance_policy_links",
        "failure_modes",
        "next_build_tasks",
        "next_exploration_tasks",
    ):
        value = candidate.get(key)
        if value not in (None, "", [], {}):
            if _candidate_value_drifted(fallback, value):
                continue
            merged[key] = value
    if candidate.get("_ai"):
        merged["_ai"] = candidate["_ai"]
    if candidate.get("_quality"):
        merged["_quality"] = candidate["_quality"]
    ai_status = str((candidate.get("_ai") or {}).get("status") or "")
    quality_status = str((candidate.get("_quality") or {}).get("status") or "")
    semantic_status = str((candidate.get("_quality") or {}).get("semantic_status") or "")
    if ai_status == "pass" and quality_status == "pass" and semantic_status in {"pass", "pass_after_dispatch", ""}:
        merged["_generation"] = {
            "source": "live_ai_record_refinement",
            "status": "pass",
            "critic_status": semantic_status or "not_recorded",
        }
    elif candidate.get("_ai") or candidate.get("_quality"):
        merged["_generation"] = {
            "source": "deterministic_record_insight_fallback",
            "status": "needs_repair",
            "reason": "AI refinement or semantic critic did not pass; keep deterministic fallback out of formal report.",
        }
    return merged


def _candidate_value_drifted(fallback: dict[str, Any], value: Any) -> bool:
    profile = fallback.get("domain_profile") if isinstance(fallback.get("domain_profile"), dict) else {}
    domain = str(profile.get("domain") or "").lower()
    try:
        text = json.dumps(value, ensure_ascii=False).lower()
    except TypeError:
        text = str(value).lower()
    formal_tokens = (
        "proof-search",
        "proof search",
        "proof plan",
        "proof-plan",
        "proof plans",
        "theorem",
        "lemma",
        "proof assistant",
        "verified proof",
        "formal-reasoning",
        "formal reasoning",
    )
    if "agent" in domain or "developer platform" in domain:
        return any(token in text for token in formal_tokens)
    if "finance" in domain or "infrastructure" in domain:
        return any(token in text for token in formal_tokens)
    if "safety" in domain or "interpretability" in domain:
        return any(token in text for token in ("market move", "capex catalyst chain", "proof-plan verification"))
    return False


def _record_insight_generation_summary(insights: dict[str, Any], *, ai_mode: str | None) -> dict[str, Any]:
    total = len(insights)
    ai_status_counts: dict[str, int] = {}
    refined_count = 0
    for insight in insights.values():
        if not isinstance(insight, dict):
            continue
        ai = insight.get("_ai") if isinstance(insight.get("_ai"), dict) else {}
        status = str(ai.get("status") or "deterministic_fallback")
        ai_status_counts[status] = ai_status_counts.get(status, 0) + 1
        if status == "pass":
            refined_count += 1
    return {
        "ai_mode": str(ai_mode or "off"),
        "total": total,
        "ai_refinement_enabled": _ai_mode_allows_record_refinement(ai_mode),
        "refined_count": refined_count,
        "fallback_count": max(0, total - refined_count),
        "ai_status_counts": ai_status_counts,
    }


def _record_refinement_priority(signal: dict[str, Any], fallback: dict[str, Any]) -> float:
    reading = fallback.get("source_document_reading") if isinstance(fallback.get("source_document_reading"), dict) else {}
    text_parts: list[str] = []
    for key in ("content_digest", "key_claims"):
        value = reading.get(key)
        if isinstance(value, list):
            text_parts.extend(str(item) for item in value)
        elif value:
            text_parts.append(str(value))
    text_len = len(" ".join(text_parts))
    source_type = str(signal.get("source_type") or signal.get("source_platform") or "").lower()
    title = str(signal.get("title") or "")
    priority = float(text_len)
    if source_type in {"market_data", "market_quote", "market_dashboard"} or title.upper() in {"NVIDIA", "AMD", "TSMC", "ASML", "META", "AMAZON", "MICROSOFT"}:
        priority -= 600.0
    if any(token in source_type for token in ("paper", "blog", "research", "personal", "zhihu", "official")):
        priority += 250.0
    if text_len < 280:
        priority -= 400.0
    return priority


def _compact_record_fallback_for_ai(fallback: dict[str, Any]) -> dict[str, Any]:
    reading = fallback.get("source_document_reading") if isinstance(fallback.get("source_document_reading"), dict) else {}
    profile = fallback.get("domain_profile") if isinstance(fallback.get("domain_profile"), dict) else {}
    reader = fallback.get("reader_brief") if isinstance(fallback.get("reader_brief"), dict) else {}
    return {
        "record_insight_contract_version": 2,
        "normalized_event_id": fallback.get("normalized_event_id"),
        "title": fallback.get("title"),
        "source_url": fallback.get("source_url"),
        "domain_profile": {
            key: profile.get(key)
            for key in ("domain", "research_question", "dataset", "metric", "experiment_title", "transfer_targets")
            if profile.get(key) not in (None, "", [], {})
        },
        "source_document_reading": {
            "chunk_count": reading.get("chunk_count"),
            "key_claims": list(reading.get("key_claims") or [])[:5]
            if isinstance(reading.get("key_claims"), list)
            else [],
            "content_digest": trim_text(str(reading.get("content_digest") or ""), 900),
        },
        "reader_brief_seed": {
            key: trim_text(str(reader.get(key) or ""), 500)
            for key in ("core_judgment", "event_background", "mechanism_walkthrough", "research_opportunity")
            if reader.get(key)
        },
    }


def _compact_signal_for_ai(signal: dict[str, Any]) -> dict[str, Any]:
    quote = signal.get("quote") if isinstance(signal.get("quote"), dict) else {}
    compact = {
        "normalized_event_id": signal.get("normalized_event_id"),
        "title": trim_text(str(signal.get("title") or ""), 240),
        "url": signal.get("url"),
        "source_name": signal.get("source_name"),
        "source_type": signal.get("source_type"),
        "source_platform": signal.get("source_platform"),
        "published_at": signal.get("published_at") or signal.get("observed_at"),
        "author_name": signal.get("author_name") or signal.get("author"),
        "organization_name": signal.get("organization_name") or signal.get("publisher"),
        "layer": signal.get("layer"),
        "privacy_level": signal.get("privacy_level"),
        "summary": trim_text(str(signal.get("summary") or ""), 900),
        "symbol": signal.get("symbol"),
        "group_id": signal.get("group_id"),
    }
    if quote:
        compact["quote"] = {
            key: quote.get(key)
            for key in ("symbol", "price", "change_percent", "currency", "market_time", "source")
            if quote.get(key) not in (None, "", [], {})
        }
    return {key: value for key, value in compact.items() if value not in (None, "", [], {})}


def _record_source_chunks_for_ai(signal: dict[str, Any], context: dict[str, Any]) -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    normalized_event_id = str(signal.get("normalized_event_id") or "")
    max_chunks = _env_int(
        "GETINFO_DAILY_HEAVY_RECORD_AI_MAX_CHUNKS",
        default=8,
        minimum=1,
    )
    chunk_chars = _env_int(
        "GETINFO_DAILY_HEAVY_RECORD_AI_CHUNK_CHARS",
        default=2400,
        minimum=850,
    )
    for row in _record_chunks(signal, context):
        text = _clean_chunk_text(str(row.get("chunk_text") or ""))
        if not text:
            continue
        if str(_source_chunk_quality(row).get("status") or "") != "usable":
            continue
        raw_evidence_ids = row.get("evidence_ids")
        if isinstance(raw_evidence_ids, (list, tuple, set)):
            evidence_ids = [str(item) for item in raw_evidence_ids if str(item)]
        elif raw_evidence_ids:
            evidence_ids = [str(raw_evidence_ids)]
        else:
            evidence_ids = [normalized_event_id]
        chunks.append(
            {
                "chunk_id": str(row.get("chunk_id") or ""),
                "document_id": str(row.get("document_id") or ""),
                "title": trim_text(str(row.get("title") or ""), 180),
                "source_url": str(row.get("source_url") or ""),
                "chunk_index": int(row.get("chunk_index") or 0),
                "normalized_event_id": normalized_event_id,
                "evidence_ids": evidence_ids,
                "text": trim_text(text, chunk_chars),
            }
        )
        if len(chunks) >= max_chunks:
            break
    return chunks


def _record_batch_candidates(
    payload: dict[str, Any],
    *,
    selected_ids: list[str],
) -> dict[str, dict[str, Any]]:
    candidates: dict[str, dict[str, Any]] = {}
    raw = payload.get("record_insights")
    if isinstance(raw, list):
        items = [item for item in raw if isinstance(item, dict)]
    elif isinstance(raw, dict):
        items = []
        for key, value in raw.items():
            if not isinstance(value, dict):
                continue
            items.append({"normalized_event_id": str(value.get("normalized_event_id") or key), **value})
    else:
        items = []

    # Preserve compatibility with the original one-record contract while callers
    # migrate to the bounded batch shape.
    if len(selected_ids) == 1 and any(
        key in payload
        for key in (
            "reader_brief",
            "mechanism_explanation",
            "research_problem_reframe",
            "experiment_blueprints",
        )
    ):
        items = [{"normalized_event_id": selected_ids[0], **payload}]

    allowed = set(selected_ids)
    for item in items:
        event_id = str(item.get("normalized_event_id") or "")
        if event_id not in allowed or event_id in candidates:
            continue
        candidate = dict(item)
        referenced_record_ids = _explicit_evidence_references(candidate) & allowed
        if referenced_record_ids - {event_id}:
            continue
        for metadata_key in ("_ai", "_quality"):
            if metadata_key not in candidate and isinstance(payload.get(metadata_key), dict):
                candidate[metadata_key] = payload[metadata_key]
        candidates[event_id] = candidate
    return candidates


def _refine_record_insights_with_ai(
    *,
    topic: dict[str, Any],
    context: dict[str, Any],
    insights: dict[str, Any],
    artifact_dir: Path,
    run_id: str,
    ai_mode: str | None,
    max_records: int = 6,
) -> dict[str, Any]:
    effective_ai_mode = _daily_heavy_record_ai_mode(ai_mode)
    if not _ai_mode_allows_record_refinement(effective_ai_mode):
        return insights
    max_records = _env_int("GETINFO_DAILY_HEAVY_RECORD_AI_MAX_RECORDS", default=max_records, minimum=0)
    if max_records <= 0:
        return insights
    record_timeout = _env_float("GETINFO_DAILY_HEAVY_RECORD_AI_TIMEOUT", default=600.0, minimum=30.0)
    record_attempts = _env_int("GETINFO_DAILY_HEAVY_RECORD_AI_MAX_ATTEMPTS", default=3, minimum=1)
    refined = dict(insights)
    signals_by_id = {
        str(signal.get("normalized_event_id")): signal
        for signal in context.get("signals", [])
        if signal.get("normalized_event_id")
    }
    candidates = [
        (event_id, fallback)
        for event_id, fallback in insights.items()
        if isinstance(fallback, dict)
    ]
    candidates.sort(
        key=lambda item: _record_refinement_priority(signals_by_id.get(item[0], {}), item[1]),
        reverse=True,
    )
    max_batch_records = _env_int(
        "GETINFO_DAILY_HEAVY_RECORD_AI_MAX_CANDIDATES",
        default=max_records,
        minimum=1,
    )
    selected = candidates[: min(max_records, max_batch_records)]
    if not selected:
        return refined
    batch_size = _env_int(
        "GETINFO_DAILY_HEAVY_RECORD_AI_BATCH_SIZE",
        default=2,
        minimum=1,
    )
    batches = [selected[index : index + batch_size] for index in range(0, len(selected), batch_size)]
    for batch_index, batch in enumerate(batches, start=1):
        batch_records: list[dict[str, Any]] = []
        for event_id, fallback in batch:
            signal = signals_by_id.get(event_id, {})
            source_chunks = _record_source_chunks_for_ai(signal, context)
            batch_records.append(
                {
                    "record": _compact_signal_for_ai(signal),
                    "fallback_record_insight": _compact_record_fallback_for_ai(fallback),
                    "source_chunks": source_chunks,
                    "allowed_scope": f"normalized_event_id={event_id}; use only this record's source_chunks",
                }
            )

        selected_ids = [event_id for event_id, _fallback in batch]
        batch_fallback = {
            "record_insights": [
                _compact_record_fallback_for_ai(fallback)
                for _event_id, fallback in batch
            ]
        }
        payload = run_quality_checked_ai_agent(
            agent_id="record_research_invention_agent",
            task=(
                "Deepen every supplied record into its own publication-quality private research dossier in one bounded batch. "
                "Return exactly one record_insights item for every allowed normalized_event_id. Keep records isolated: "
                "use only that item's source_chunks and never borrow a mechanism, claim, or experiment from a neighboring record. "
                "For each item, first establish who published it, the issuing institution or lab, the publication date, artifact "
                "type, and canonical first-party URL. Then write a Chinese reader_brief that teaches what the source says, why "
                "it matters, what research opportunity it creates, and exactly how to experiment with it. Include short locator-"
                "bound source quotes, source figures or an explicit needs_capture state, and an evidence-bound graph of people, "
                "institutions, labs, papers, projects, datasets, and research-field relations. Never infer an affiliation or paper "
                "lineage from name proximity. Include an issuing organization only when the record chunks explicitly support it. "
                "Omit an entity rather than inventing an official URL when even its identity is unsupported. When the chunks support "
                "the entity but not a first-party profile URL, keep official_url empty, set identity_status to "
                "unresolved_official_url, and provide a bounded resolution_query; placeholder, search-result, and example URLs are invalid. "
                "Never create a self-relation: source_entity and target_entity must identify different nodes. Put uncertain edges in "
                "unresolved_relations instead of asserting them. Distinguish source fact, external corroboration, inference, and "
                "unresolved relation in separate fields rather than blending them into one claim. "
                "Include concrete mechanisms, hypotheses, experiment blueprints, transfer paths, failure modes, and next exploration "
                "tasks. Give every hypothesis a stable hypothesis_id. Give every experiment a stable experiment_id, bind it through "
                "target_hypothesis_ids, and explain research_question_alignment. Do not emit a hypothesis unless at least one "
                "experiment_blueprint names its hypothesis_id in target_hypothesis_ids. Every next_build_task must already be backlog-ready: "
                "include its first runnable implementation step, validation command or metric, measurable acceptance criteria, and "
                "expected artifact. Preserve useful depth rather than compressing the dossier into a summary. A title-only "
                "recommendation is invalid."
            ),
            evidence_pack={
                "topic": {"id": topic.get("id"), "title": topic.get("title")},
                "allowed_record_ids": selected_ids,
                "records": batch_records,
                "batch_rules": {
                    "record_insight_contract_version": 2,
                    "batch_index": batch_index,
                    "batch_count": len(batches),
                    "required_output_count": len(selected_ids),
                    "exact_id_match_required": True,
                    "cross_record_evidence_use_forbidden": True,
                },
                "non_goals": [
                    "do not write a final report",
                    "do not claim unsupported facts",
                    "do not merge records into one topic summary",
                    "do not reuse topic-level formal reasoning if a record concerns another domain",
                ],
            },
            output_contract=_record_insight_batch_contract(),
            artifact_dir=artifact_dir,
            run_id=run_id,
            mode=effective_ai_mode,
            fallback=batch_fallback,
            timeout=record_timeout,
            max_attempts=record_attempts,
            min_total_text_chars=max(700, 650 * len(selected_ids)),
        )
        batch_candidates = _record_batch_candidates(payload, selected_ids=selected_ids)
        for event_id, fallback in batch:
            candidate = batch_candidates.get(event_id)
            if candidate is None:
                candidate = {
                    "_ai": {
                        "status": "fallback",
                        "error_type": "missing_record_in_batch_output",
                    },
                    "_quality": {
                        "status": "fail",
                        "semantic_status": "missing_record_in_batch_output",
                    },
                }
            refined[event_id] = _merge_record_insight(fallback, candidate)

        ai_status = str((payload.get("_ai") or {}).get("status") or "")
        if ai_status and ai_status != "pass":
            circuit_open_candidate = {
                "_ai": {
                    "status": "fallback",
                    "error_type": "upstream_record_batch_circuit_open",
                },
                "_quality": {
                    "status": "fail",
                    "semantic_status": "not_run",
                },
            }
            for event_id, fallback in selected[batch_index * batch_size :]:
                refined[event_id] = _merge_record_insight(fallback, circuit_open_candidate)
            break
    return refined


def _research_expansion_context(conn: sqlite3.Connection, *, run_id: str, topic_id: str) -> dict[str, Any]:
    rows = conn.execute(
        """
        SELECT ar.lane_id, ar.raw_json
        FROM analysis_rounds ar
        JOIN analysis_runs runs ON runs.id = ar.analysis_run_id
        WHERE runs.run_id = ?
          AND runs.contract_id = 'research-expansion'
          AND ar.topic_id = ?
          AND ar.lane_id IN (
            'lab_strategy_agent',
            'paper_lineage_agent',
            'reproduction_planner_agent',
            'insight_mining_agent',
            'exploration_planner_agent'
          )
        ORDER BY ar.created_at DESC
        """,
        (run_id, topic_id),
    ).fetchall()
    lane_payloads: dict[str, dict[str, Any]] = {}
    for row in rows:
        payload = _loads(row["raw_json"])
        if payload:
            lane_payloads[str(row["lane_id"])] = payload

    hypothesis_rows = conn.execute(
        """
        SELECT hypothesis_json
        FROM research_hypotheses
        WHERE topic_id = ?
        ORDER BY confidence DESC, updated_at DESC
        LIMIT 8
        """,
        (topic_id,),
    ).fetchall()
    task_rows = conn.execute(
        """
        SELECT task_json
        FROM exploration_tasks
        WHERE topic_id = ?
        ORDER BY
          CASE priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 ELSE 2 END,
          updated_at DESC
        LIMIT 12
        """,
        (topic_id,),
    ).fetchall()

    lab_strategy = lane_payloads.get("lab_strategy_agent", {})
    paper_lineage = lane_payloads.get("paper_lineage_agent", {})
    reproduction_plan = lane_payloads.get("reproduction_planner_agent", {})
    insight = lane_payloads.get("insight_mining_agent", {})
    planner = lane_payloads.get("exploration_planner_agent", {})

    persisted_hypotheses = [_loads(row["hypothesis_json"]) for row in hypothesis_rows]
    persisted_tasks = [
        payload
        for row in task_rows
        if (payload := _loads(row["task_json"])).get("generated_by")
        == "research_expansion.mine"
    ]
    return {
        "lab_strategy": lab_strategy,
        "paper_lineage": paper_lineage,
        "reproduction_plan": reproduction_plan,
        "latent_connections": insight.get("latent_connections", []),
        "hypotheses": persisted_hypotheses or insight.get("hypotheses", []),
        "contradictions": insight.get("contradictions", []),
        "opportunity_vectors": insight.get("opportunity_vectors", []),
        "next_exploration_tasks": persisted_tasks or planner.get("tasks", []),
    }


def _research_invention_context(conn: sqlite3.Connection, *, topic_id: str) -> dict[str, Any]:
    idea_row = conn.execute(
        """
        SELECT id, idea_json
        FROM research_ideas
        WHERE topic_id = ?
        ORDER BY innovation_score DESC, updated_at DESC
        LIMIT 1
        """,
        (topic_id,),
    ).fetchone()
    blueprint_rows = conn.execute(
        """
        SELECT blueprint_json
        FROM experiment_blueprints
        WHERE topic_id = ?
        ORDER BY
          CASE tier WHEN 'smoke_test' THEN 0 WHEN 'reproduction' THEN 1 WHEN 'extension' THEN 2 ELSE 3 END,
          updated_at DESC
        LIMIT 8
        """,
        (topic_id,),
    ).fetchall()
    pattern_rows = conn.execute(
        """
        SELECT pattern_json
        FROM method_patterns
        WHERE topic_id = ?
        ORDER BY updated_at DESC
        LIMIT 6
        """,
        (topic_id,),
    ).fetchall()
    if not idea_row:
        return {}
    idea = _loads(idea_row["idea_json"])
    blueprints = [_loads(row["blueprint_json"]) for row in blueprint_rows]
    patterns = [_loads(row["pattern_json"]) for row in pattern_rows]
    return {
        "research_idea_id": idea_row["id"],
        "research_problem_reframe": idea.get("research_problem_reframe", {}),
        "novelty_gap_map": idea.get("novelty_gap_map", {}),
        "method_transfer_candidates": idea.get("method_transfer_candidates", []),
        "invention_hypotheses": idea.get("invention_hypotheses", []),
        "experiment_blueprints": blueprints or idea.get("experiment_blueprints", []),
        "implementation_architecture": idea.get("implementation_architecture", {}),
        "personal_research_fit": idea.get("personal_research_fit", {}),
        "failure_modes": idea.get("failure_modes", []),
        "next_build_tasks": idea.get("next_build_tasks", []),
        "method_patterns": patterns or idea.get("method_patterns", []),
    }


def _default_research_expansion(topic: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    topic_title = str(topic["title"])
    source_event_ids = _analysis_evidence_ids(context)
    paper_titles = [str(publication.get("title") or "") for publication in context["publications"][:5]]
    publication_chunks = [
        chunk
        for publication in context["publications"][:3]
        for chunk in _publication_chunks(context, publication, limit=4)
    ]
    chunk_claims: list[str] = []
    for chunk in publication_chunks:
        for claim in _claim_sentences(str(chunk.get("chunk_text") or ""), limit=2):
            if claim not in chunk_claims:
                chunk_claims.append(claim)
    chunk_reproduction = _paper_reproduction_hints_from_chunks(publication_chunks) if publication_chunks else {}
    return {
        "lab_strategy": {
            "summary": (
                f"{topic_title} needs lab-strategy expansion before strong conclusions: official/lab sources, "
                "papers, talks, jobs, and repos should be checked."
            ),
            "labs": [],
            "paper_titles": paper_titles,
            "evidence_priority": [
                "official/lab/researcher sources",
                "papers/code",
                "researcher commentary",
                "media/community commentary",
            ],
        },
        "paper_lineage": {
            "lineage_summary": (
                (
                    f"{topic_title} has paper full-text chunks that should be traced into prior work, benchmarks, and follow-up code. "
                    f"Chunk evidence starts from: {'; '.join(chunk_claims[:3])}."
                )
                if chunk_claims
                else (
                    f"{topic_title} needs prior-work and follow-up mapping. Current linked papers: "
                    f"{'; '.join(paper_titles) or 'none'}."
                )
            ),
            "prior_work": [],
            "related_work": [],
            "follow_up_candidates": [],
            "source_document_chunks": [
                {
                    "document_id": str(chunk.get("document_id") or ""),
                    "chunk_id": str(chunk.get("chunk_id") or ""),
                    "source_url": str(chunk.get("source_url") or ""),
                    "excerpt": trim_text(_clean_chunk_text(str(chunk.get("chunk_text") or "")), 500),
                }
                for chunk in publication_chunks[:8]
            ],
        },
        "reproduction_plan": {
            "target": topic_title,
            "dataset": "; ".join(chunk_reproduction.get("dataset_or_fixture", []))
            if chunk_reproduction
            else "Identify the dataset, benchmark, or smallest public fixture matching the claim.",
            "code_availability": "Check official repo, author GitHub, project page, Papers with Code, and Hugging Face.",
            "compute_estimate": "Start with a laptop-scale smoke test; escalate only after baseline reproduction is clear.",
            "minimal_experiment": chunk_reproduction.get("minimal_experiment")
            if chunk_reproduction
            else "Reproduce one baseline, one central ablation, and one failure case.",
            "evaluation_metric": "; ".join(chunk_reproduction.get("metrics", []))
            if chunk_reproduction
            else "Use the original primary metric plus one robustness or failure-mode metric.",
            "baseline": "; ".join(chunk_reproduction.get("baselines", [])) if chunk_reproduction else "",
            "blocked_reason": (
                "Paper chunks are present; next step is lineage/code/benchmark backfill, not fulltext backfill."
                if chunk_reproduction
                else "Research expansion stage has not yet produced a dedicated reproduction plan."
            ),
        },
        "latent_connections": [
            {
                "connection": f"{topic_title} may connect source evidence, paper lineage, people graph, and implementation opportunity.",
                "layer": "inference",
                "evidence_ids": source_event_ids[:8],
                "uncertainty": "medium",
            }
        ],
        "hypotheses": [
            {
                "title": f"{topic_title}: evidence-to-experiment trajectory needs validation",
                "claim": (
                    f"{topic_title} is worth tracking only if follow-up sources reveal a repeatable method, code path, "
                    "benchmark, adoption signal, or failed counterexample."
                ),
                "test": (
                    "Within the next 30-90 days, backfill new papers, code, lab updates, researcher commentary, and "
                    "implementation attempts; promote only if at least two independent evidence types converge."
                ),
                "falsification": "Downgrade if follow-up evidence stays at headline/commentary level or cannot produce a minimal experiment.",
                "layer": "inference",
                "confidence": 0.5,
                "evidence_ids": source_event_ids[:8],
            }
        ],
        "contradictions": [
            {
                "claim": "The signal may be important.",
                "counterpoint": "The system still needs repeated official, paper, code, or adoption evidence.",
                "evidence_ids": source_event_ids[:8],
            }
        ],
        "opportunity_vectors": [
            {
                "opportunity": f"Create a focused deep-dive notebook for {topic_title}.",
                "why_now": "Current evidence is enough to justify exploration, not enough to close the conclusion.",
            }
        ],
        "next_exploration_tasks": [
            {
                "task_type": "research_expansion_backfill",
                "query": f"{topic_title} papers labs code benchmark talks jobs",
                "status": "candidate",
                "rationale": "Backfill lab strategy, paper lineage, and reproduction evidence.",
            }
        ],
    }


def _merge_chunk_grounded_expansion(
    topic: dict[str, Any],
    context: dict[str, Any],
    expansion: dict[str, Any] | None,
) -> dict[str, Any]:
    default = _default_research_expansion(topic, context)
    if not expansion:
        return default
    merged = dict(expansion)

    default_lineage = default.get("paper_lineage") if isinstance(default.get("paper_lineage"), dict) else {}
    lineage = dict(merged.get("paper_lineage") or {})
    if default_lineage.get("source_document_chunks") and not lineage.get("source_document_chunks"):
        lineage["source_document_chunks"] = default_lineage["source_document_chunks"]
    if default_lineage.get("source_document_chunks") and default_lineage.get("lineage_summary"):
        lineage_summary = str(lineage.get("lineage_summary") or "")
        if not lineage_summary or "needs prior-work" in lineage_summary or "needs prior-work" in str(default_lineage.get("lineage_summary") or ""):
            lineage["lineage_summary"] = default_lineage["lineage_summary"]
    if lineage:
        merged["paper_lineage"] = lineage

    default_repro = default.get("reproduction_plan") if isinstance(default.get("reproduction_plan"), dict) else {}
    repro = dict(merged.get("reproduction_plan") or {})
    if str(default_repro.get("blocked_reason") or "").startswith("Paper chunks are present"):
        for key in ("dataset", "minimal_experiment", "evaluation_metric", "baseline", "blocked_reason"):
            current = str(repro.get(key) or "")
            if default_repro.get(key) and (
                not current
                or current.startswith("Identify the dataset")
                or current.startswith("Use the original primary metric")
                or current.startswith("Research expansion stage")
            ):
                repro[key] = default_repro[key]
    if repro:
        merged["reproduction_plan"] = repro
    return merged


def _build_analysis_artifact(
    *,
    topic: dict[str, Any],
    context: dict[str, Any],
    lane_payloads: dict[str, dict[str, Any]],
    quality: dict[str, Any],
    artifact_dir: Path,
    run_id: str,
    ai_mode: str | None,
    expansion: dict[str, Any] | None = None,
    invention: dict[str, Any] | None = None,
    expert_lens_depth: dict[str, Any] | None = None,
    research_actions: dict[str, Any] | None = None,
    experiment_results: dict[str, Any] | None = None,
) -> dict[str, Any]:
    signals = context["signals"]
    teaching = lane_payloads.get("teaching_agent", {})
    synthesis = lane_payloads.get("synthesis_forecast_agent", {})
    paper_lane = lane_payloads.get("paper_research_agent", {})
    people_lane = lane_payloads.get("people_graph_agent", {})
    market_lane = lane_payloads.get("market_finance_agent", {})
    qa = lane_payloads.get("skeptical_qa_agent", {})
    expansion = _merge_chunk_grounded_expansion(topic, context, expansion)
    corporate_lab_strategy = build_corporate_lab_strategy(context, topic=topic)
    invention = invention or {}
    expert_lens_debate = (
        expert_lens_depth.get("cross_lens_debate", {})
        if isinstance(expert_lens_depth, dict)
        else {}
    )
    source_reading = _source_document_reading(context)
    experiment_results = experiment_results or {}
    record_insights = _refine_record_insights_with_ai(
        topic=topic,
        context=context,
        insights=_record_insights(context),
        artifact_dir=artifact_dir,
        run_id=run_id,
        ai_mode=ai_mode,
    )
    record_insight_generation = _record_insight_generation_summary(
        record_insights,
        ai_mode=_daily_heavy_record_ai_mode(ai_mode),
    )
    top_titles = [str(signal.get("title") or "Untitled") for signal in signals[:5]]
    source_event_ids = _analysis_evidence_ids(context)
    forecasts = _normalized_falsifiable_forecasts(
        synthesis,
        known_evidence_ids=source_event_ids,
    )
    known_evidence_ids = set(source_event_ids)

    def bound_evidence_ids(value: Any) -> list[str]:
        return sorted(
            evidence_id
            for evidence_id in _explicit_evidence_references(value)
            if evidence_id in known_evidence_ids
        )

    packed_chunks = _daily_context_pack(topic, context)["source_document_chunks"]
    source_document_chunks = [
        {
            "document_id": str(chunk.get("document_id") or ""),
            "chunk_id": str(chunk.get("chunk_id") or ""),
            "title": str(chunk.get("title") or ""),
            "source_url": str(chunk.get("source_url") or ""),
            "chunk_index": int(chunk.get("chunk_index") or 0),
            "excerpt": trim_text(str(chunk.get("text") or ""), 900),
            "source_type": str(chunk.get("source_type") or ""),
            "privacy_scope": str(chunk.get("privacy_scope") or "public"),
            "content_quality": chunk.get("content_quality") or {},
            "evidence_ids": [
                evidence_id
                for evidence_id in chunk.get("evidence_ids") or []
                if evidence_id in known_evidence_ids
            ],
            "publication_id": str(chunk.get("publication_id") or ""),
            "publication_title": str(chunk.get("publication_title") or ""),
            "document_role": str(chunk.get("document_role") or ""),
        }
        for chunk in packed_chunks
    ]

    source_chunk_evidence_ids = list(
        dict.fromkeys(
            evidence_id
            for chunk in source_document_chunks
            for evidence_id in chunk["evidence_ids"]
        )
    )
    source_question_evidence_ids = source_chunk_evidence_ids or source_event_ids

    def question(
        *,
        question_id: str,
        prompt: str,
        answer_seed: str,
        evidence_ids: list[str],
    ) -> dict[str, Any]:
        bounded_ids = list(
            dict.fromkeys(
                evidence_id
                for evidence_id in evidence_ids
                if evidence_id in known_evidence_ids
            )
        )
        item: dict[str, Any] = {
            "id": question_id,
            "question": prompt,
            "answer_seed": answer_seed,
            "evidence_ids": bounded_ids,
        }
        matching_chunks = [
            {
                "document_id": chunk["document_id"],
                "chunk_id": chunk["chunk_id"],
            }
            for chunk in source_document_chunks
            if set(chunk["evidence_ids"]).intersection(bounded_ids)
        ]
        if matching_chunks:
            item["source_document_context"] = {"chunks": matching_chunks}
        return item

    teaching_evidence_ids = bound_evidence_ids(teaching)
    people_evidence_ids = bound_evidence_ids(people_lane)
    experiment_evidence_ids = bound_evidence_ids(experiment_results)
    forecast_evidence_ids = bound_evidence_ids(forecasts)
    return {
        "artifact_type": "analysis_artifact",
        "rubric_version": ANALYSIS_RUBRIC_VERSION,
        "topic_id": topic["id"],
        "topic_title": topic["title"],
        "source_evidence_ids": source_event_ids,
        "source_document_context": {
            "chunk_count": len(context.get("source_documents", [])),
            "chunks": source_document_chunks,
        },
        "source_document_reading": source_reading,
        "record_insights": record_insights,
        "record_insight_generation": record_insight_generation,
        "source_links": _source_links(signals),
        "question_tree": [
            question(
                question_id="what_happened",
                prompt="What happened, and what is the original evidence?",
                answer_seed=source_reading.get("content_digest") or "; ".join(top_titles[:3]),
                evidence_ids=source_question_evidence_ids,
            ),
            question(
                question_id="source_document_grounding",
                prompt="Which original-document chunks ground this analysis?",
                answer_seed="; ".join(chunk["title"] for chunk in source_document_chunks[:3]),
                evidence_ids=source_question_evidence_ids,
            ),
            question(
                question_id="background_primer",
                prompt="What background must be taught before this signal is useful?",
                answer_seed=str(teaching.get("summary") or ""),
                evidence_ids=teaching_evidence_ids,
            ),
            question(
                question_id="mechanism",
                prompt="What mechanism, architecture, proof/search process, or market chain explains the signal?",
                answer_seed=str(teaching.get("summary") or ""),
                evidence_ids=teaching_evidence_ids,
            ),
            question(
                question_id="people_labs_graph",
                prompt="Which people, labs, organizations, projects, or papers are connected?",
                answer_seed=str(people_lane.get("summary") or ""),
                evidence_ids=people_evidence_ids,
            ),
            question(
                question_id="implementation_path",
                prompt="What should be learned, reproduced, tested, or built next?",
                answer_seed=_join_text_values(
                    teaching.get("implementation_steps", []),
                    separator=" / ",
                    limit=3,
                ),
                evidence_ids=teaching_evidence_ids,
            ),
            question(
                question_id="experiment_results",
                prompt="What did this run actually measure, and what remains only a blueprint or implementation check?",
                answer_seed=json.dumps(
                    experiment_results.get("counts", {}),
                    ensure_ascii=False,
                ),
                evidence_ids=experiment_evidence_ids,
            ),
            question(
                question_id="forecast_watchpoints",
                prompt="What future trigger would confirm or falsify this trajectory?",
                answer_seed=json.dumps(forecasts, ensure_ascii=False),
                evidence_ids=forecast_evidence_ids,
            ),
        ],
        "research_context": {
            "summary": source_reading.get("content_digest") or synthesis.get("summary") or "",
            "evidence_count": len(signals),
            "source_types": sorted({str(signal.get("source_type") or "unknown") for signal in signals}),
            "timeline_points": context["timeline"][:12],
            "source_document_chunks": source_document_chunks[:24],
            "privacy_counts": {
                "private": sum(1 for signal in signals if signal.get("privacy_level") != "public"),
                "commentary": sum(1 for signal in signals if signal.get("layer") == "commentary"),
            },
        },
        "mechanism_explanation": _join_text_values(
            [
                source_reading.get("content_digest"),
                teaching.get("summary"),
            ],
            separator="\n\n",
        ),
        "paper_walkthroughs": [
            _paper_walkthrough_from_publication(publication, context=context, teaching=teaching)
            for publication in context["publications"]
        ],
        "people_graph_notes": {
            "summary": people_lane.get("summary") or "",
            "edge_count": len(context["edges"]),
            "edges": context["edges"][:12],
            "edge_examples": people_lane.get("edge_examples", []),
            "next_resolution_work": people_lane.get("needs", []),
        },
        "finance_policy_links": {
            "summary": market_lane.get("summary") or "",
            "market_snapshots": market_lane.get("market_snapshots", []),
            "catalyst_chain": market_lane.get("catalyst_chain", []),
            "policy_terms": market_lane.get("policy_terms", []),
            "verification_tasks": market_lane.get("verification_tasks", []),
            "risks": market_lane.get("risks", []),
            "analysis_path": [
                "rates/tax/accounting/policy",
                "company cost structure and capex",
                "headcount, data centers, GPU/cloud contracts",
                "stock or crypto market reaction",
                "AI research and infrastructure implication",
            ],
        },
        "lab_strategy": {
            **(expansion.get("lab_strategy", {}) if isinstance(expansion.get("lab_strategy"), dict) else {}),
            "lab_strategy_card": corporate_lab_strategy["lab_strategy_card"],
            "cross_lab_movement_map": corporate_lab_strategy["cross_lab_movement_map"],
            "resource_allocation_signal": corporate_lab_strategy["resource_allocation_signal"],
            "developer_pain_points": corporate_lab_strategy["developer_pain_points"],
        },
        "lab_strategy_card": corporate_lab_strategy["lab_strategy_card"],
        "cross_lab_movement_map": corporate_lab_strategy["cross_lab_movement_map"],
        "resource_allocation_signal": corporate_lab_strategy["resource_allocation_signal"],
        "developer_pain_points": corporate_lab_strategy["developer_pain_points"],
        "paper_lineage": expansion.get("paper_lineage", {}),
        "reproduction_plan": expansion.get("reproduction_plan", {}),
        "latent_connections": expansion.get("latent_connections", []),
        "hypotheses": expansion.get("hypotheses", []),
        "contradictions": expansion.get("contradictions", []),
        "opportunity_vectors": expansion.get("opportunity_vectors", []),
        "next_exploration_tasks": expansion.get("next_exploration_tasks", []),
        "research_idea_id": invention.get("research_idea_id"),
        "research_problem_reframe": invention.get("research_problem_reframe", {}),
        "novelty_gap_map": invention.get("novelty_gap_map", {}),
        "method_transfer_candidates": invention.get("method_transfer_candidates", []),
        "invention_hypotheses": invention.get("invention_hypotheses", []),
        "experiment_blueprints": invention.get("experiment_blueprints", []),
        "implementation_architecture": invention.get("implementation_architecture", {}),
        "personal_research_fit": invention.get("personal_research_fit", {}),
        "failure_modes": invention.get("failure_modes", []),
        "next_build_tasks": invention.get("next_build_tasks", []),
        "method_patterns": invention.get("method_patterns", []),
        "research_actions": research_actions or {},
        "experiment_results": experiment_results,
        "expert_lens_depth": expert_lens_depth or {},
        "expert_lens_debate": expert_lens_debate,
        "implementation_steps": teaching.get("implementation_steps") or teaching.get("steps") or [],
        "learning_prerequisites": teaching.get("learning_prerequisites") or teaching.get("prerequisites") or [],
        "inferences": [
            {
                "type": "inference",
                "text": synthesis.get("summary") or "",
                "confidence": 0.72 if quality["status"] == "pass" else 0.48,
            }
        ],
        "forecasts": forecasts,
        "qa_findings": {
            "summary": qa.get("summary") or "",
            "blockers": quality.get("blockers", []),
            "claim_restrictions": quality.get("claim_restrictions", []),
            "rubric": quality,
        },
        "render_hints": {
            "daily_card_style": "research_report_card",
            "hide_dashboard_metadata": True,
            "preferred_sections": [
                "core_judgment",
                "event_and_background",
                "mechanism",
                "people_labs_graph",
                "lab_strategy",
                "paper_lineage",
                "reproduction_plan",
                "research_problem_reframe",
                "novelty_gap_map",
                "method_transfer_candidates",
                "invention_hypotheses",
                "experiment_blueprints",
                "implementation_architecture",
                "personal_research_fit",
                "insight_mining",
                "implementation_path",
                "next_exploration_tasks",
                "open_questions",
                "source_links",
                "expert_lens_depth",
            ],
        },
    }


def _write_json_artifact(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    analysis_run_id: str,
    topic_id: str,
    lane_id: str,
    payload: dict[str, Any],
) -> str:
    lane_dir = artifact_dir / "analysis" / analysis_run_id
    lane_dir.mkdir(parents=True, exist_ok=True)
    path = lane_dir / f"{topic_id}.{lane_id}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    artifact_id = _artifact_id(analysis_run_id, topic_id, lane_id)
    now = utc_now()
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type,
           size_bytes, created_at, raw_json)
        VALUES (?, ?, NULL, 'analysis_lane_json', ?, NULL, 'application/json', ?, ?, ?)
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


def _write_daily_lane_attempt_artifact(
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
    attempted_at = utc_now()
    payload_json = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    attempt_digest = hashlib.sha256(
        "\n".join(
            (analysis_run_id, topic_id, lane_id, attempted_at, payload_json)
        ).encode("utf-8")
    ).hexdigest()[:20]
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
        "schema_version": "daily-heavy-attempt-v1",
        "stage": "daily_heavy",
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
    artifact_id = f"daily_heavy_attempt_{attempt_digest}"
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type,
           size_bytes, created_at, raw_json)
        VALUES (?, ?, NULL, 'analysis_lane_attempt_json', ?, ?, 'application/json', ?, ?, ?)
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
                    "stage": "daily_heavy",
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


def _persist_daily_lane_round(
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
    artifact_id = _write_json_artifact(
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
            _round_id(analysis_run_id, topic_id, lane_id, 1),
            analysis_run_id,
            topic_id,
            lane_id,
            status,
            artifact_id,
            str(payload.get("summary") or ""),
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
            utc_now(),
        ),
    )
    return artifact_id


_EXPLICIT_EVIDENCE_SCALAR_KEYS = {
    "artifact_id",
    "chunk_id",
    "document_id",
    "evidence_chunk_id",
    "evidence_id",
    "normalized_event_id",
    "raw_event_id",
    "source_evidence_id",
    "source_event_id",
}
_EXPLICIT_EVIDENCE_LIST_KEYS = {
    "artifact_ids",
    "chunk_ids",
    "document_ids",
    "evidence_chunk_ids",
    "evidence_ids",
    "input_refs",
    "normalized_event_ids",
    "raw_event_ids",
    "source_evidence_ids",
    "source_event_ids",
}


def _explicit_evidence_references(value: Any) -> set[str]:
    """Collect only fields that explicitly claim an evidence binding.

    Generic ``id`` fields are intentionally excluded: hypotheses, experiments,
    tasks, and claims have local identifiers that are not source evidence.
    """

    references: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            normalized_key = str(key).strip().lower()
            if normalized_key in _EXPLICIT_EVIDENCE_SCALAR_KEYS and item not in (None, ""):
                references.add(str(item))
            elif normalized_key in _EXPLICIT_EVIDENCE_LIST_KEYS and isinstance(item, list):
                references.update(
                    str(part)
                    for part in item
                    if isinstance(part, (str, int, float)) and str(part).strip()
                )
            if isinstance(item, (dict, list)):
                references.update(_explicit_evidence_references(item))
    elif isinstance(value, list):
        for item in value:
            references.update(_explicit_evidence_references(item))
    return references


def _recover_accepted_daily_lane_receipt(
    *,
    artifact_dir: Path,
    run_id: str,
    topic: dict[str, Any],
    context: dict[str, Any],
    lane_id: str,
    context_digest: str,
    ai_mode: str | None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]] | None:
    """Recover a prior accepted output only when its evidence is still current."""

    topic_id = str(topic.get("id") or "")
    analysis_phase = _normalized_analysis_phase(
        str(context.get("analysis_phase") or "post_experiment")
    )
    evidence_pack = _daily_lane_evidence_pack(
        topic=topic,
        context=context,
        lane_id=lane_id,
        fallback=_lane_payload(topic, context, lane_id),
    )
    current_shared_context = build_agent_shared_context(
        agent_id=lane_id,
        task=_daily_lane_task(lane_id, analysis_phase),
        run_id=run_id,
        evidence_pack=evidence_pack,
        output_contract=_daily_lane_contract(lane_id),
    )
    current_evidence_ids = _explicit_evidence_references(evidence_pack)
    current_privacy_scope = str(current_shared_context.get("privacy_scope") or "restricted")
    require_live_ai = str(ai_mode or "").strip().lower() not in {
        "",
        "0",
        "false",
        "no",
        "off",
        "none",
    }
    require_semantic_review = (
        str(ai_mode or "").strip().lower() == "dynamic"
        and lane_id in SEMANTIC_REVIEW_LANES
    )

    for receipt in load_accepted_primary_agent_receipts(
        artifact_dir,
        agent_id=lane_id,
        run_id=run_id,
        topic_id=topic_id,
    ):
        if str(receipt.get("context_id") or "") != str(
            current_shared_context.get("context_id") or ""
        ):
            continue
        if str(receipt.get("privacy_scope") or "restricted") != current_privacy_scope:
            continue
        output = receipt.get("output")
        if not isinstance(output, dict):
            continue
        payload = json.loads(json.dumps(output, ensure_ascii=False, sort_keys=True))
        if str(payload.get("topic_id") or "") != topic_id:
            continue
        if str(payload.get("lane_id") or "") != lane_id:
            continue
        cited_evidence_ids = _explicit_evidence_references(payload)
        if not cited_evidence_ids or not cited_evidence_ids.issubset(current_evidence_ids):
            continue
        payload["_context_digest"] = context_digest
        acceptance = classify_formal_agent_output(
            payload,
            require_live_ai=require_live_ai,
            require_semantic_review=require_semantic_review,
        )
        if not acceptance["accepted"]:
            continue
        payload["_recovery"] = {
            "kind": "accepted_primary_agent_receipt",
            "context_id": str(receipt.get("context_id") or ""),
            "completed_at": str(receipt.get("completed_at") or ""),
            "receipt_path": str(receipt.get("receipt_path") or ""),
            "revalidated_at": utc_now(),
            "evidence_reference_count": len(cited_evidence_ids),
            "current_evidence_count": len(current_evidence_ids),
            "analysis_phase": analysis_phase,
        }
        return payload, acceptance, receipt
    return None


def _insert_finding(
    conn: sqlite3.Connection,
    *,
    analysis_run_id: str,
    topic_id: str,
    finding_type: str,
    title: str,
    body: str,
    confidence: float,
    source_event_ids: list[str],
    raw: dict[str, Any],
) -> None:
    conn.execute(
        """
        INSERT INTO analysis_findings
          (id, analysis_run_id, topic_id, finding_type, title, body, confidence,
           source_event_ids_json, raw_json, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          body=excluded.body,
          confidence=excluded.confidence,
          source_event_ids_json=excluded.source_event_ids_json,
          raw_json=excluded.raw_json
        """,
        (
            _finding_id(analysis_run_id, topic_id, finding_type, title),
            analysis_run_id,
            topic_id,
            finding_type,
            title,
            body,
            confidence,
            json.dumps(source_event_ids, ensure_ascii=False),
            json.dumps(raw, ensure_ascii=False, sort_keys=True),
            utc_now(),
        ),
    )


def _insert_forecast(
    conn: sqlite3.Connection,
    *,
    analysis_run_id: str,
    topic_id: str,
    title: str,
    forecast_text: str,
    triggers: list[str],
    confidence: float,
) -> None:
    now = utc_now()
    conn.execute(
        """
        INSERT INTO forecast_items
          (id, analysis_run_id, topic_id, title, forecast_text, trigger_conditions_json,
           horizon, confidence, status, raw_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, '30-90d', ?, 'watching', ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          forecast_text=excluded.forecast_text,
          trigger_conditions_json=excluded.trigger_conditions_json,
          confidence=excluded.confidence,
          raw_json=excluded.raw_json,
          updated_at=excluded.updated_at
        """,
        (
            _forecast_id(analysis_run_id, topic_id, title),
            analysis_run_id,
            topic_id,
            title,
            forecast_text,
            json.dumps(triggers, ensure_ascii=False),
            confidence,
            json.dumps({"source": "daily_heavy_analysis"}, ensure_ascii=False),
            now,
            now,
        ),
    )


def _write_analysis_artifact(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    analysis_run_id: str,
    topic_id: str,
    artifact: dict[str, Any],
    quality: dict[str, Any],
) -> str:
    out_dir = artifact_dir / "analysis" / analysis_run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{topic_id}.analysis-artifact.json"
    text = json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True)
    path.write_text(text, encoding="utf-8")
    artifact_id = _analysis_artifact_id(analysis_run_id, topic_id)
    now = utc_now()
    source_event_ids = [str(event_id) for event_id in artifact.get("source_evidence_ids", []) if str(event_id)]
    conn.execute(
        """
        INSERT INTO analysis_artifacts
          (id, analysis_run_id, run_id, topic_id, status, artifact_json, quality_json,
           source_event_ids_json, artifact_path, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(analysis_run_id, topic_id) DO UPDATE SET
          status=excluded.status,
          artifact_json=excluded.artifact_json,
          quality_json=excluded.quality_json,
          source_event_ids_json=excluded.source_event_ids_json,
          artifact_path=excluded.artifact_path,
          updated_at=excluded.updated_at
        """,
        (
            artifact_id,
            analysis_run_id,
            run_id,
            topic_id,
            str(quality.get("status") or "backlog"),
            text,
            json.dumps(quality, ensure_ascii=False, sort_keys=True),
            json.dumps(source_event_ids, ensure_ascii=False),
            str(path),
            now,
            now,
        ),
    )
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type,
           size_bytes, created_at, raw_json)
        VALUES (?, ?, NULL, 'analysis_artifact_json', ?, NULL, 'application/json', ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          uri=excluded.uri,
          size_bytes=excluded.size_bytes,
          created_at=excluded.created_at,
          raw_json=excluded.raw_json
        """,
        (
            f"file_{artifact_id}",
            run_id,
            str(path),
            path.stat().st_size,
            now,
            json.dumps({"topic_id": topic_id, "analysis_artifact_id": artifact_id}, ensure_ascii=False, sort_keys=True),
        ),
    )
    return artifact_id


def _exploration_task_id(topic_id: str, task_type: str, query: str) -> str:
    return f"exploration_task_{_digest(topic_id, task_type, query)}"


def _as_task_items(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _task_query(task: dict[str, Any]) -> str:
    for key in ("query", "task", "title", "objective"):
        value = trim_text(str(task.get(key) or ""), 400)
        if value:
            return value
    return ""


def _task_type(task: dict[str, Any], *, default: str) -> str:
    value = str(task.get("task_type") or "").strip()
    if value:
        return value[:120]
    return default


def _quality_gap_public_source_records(artifact: dict[str, Any]) -> list[dict[str, str]]:
    source_context = (
        artifact.get("source_document_context")
        if isinstance(artifact.get("source_document_context"), dict)
        else {}
    )
    candidates = (
        source_context.get("chunks")
        if isinstance(source_context.get("chunks"), list)
        else []
    )
    records: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for item in candidates:
        if not isinstance(item, dict):
            continue
        privacy_scope = str(
            item.get("privacy_scope")
            or item.get("privacy_level")
            or "public"
        ).strip()
        if "private" in privacy_scope.lower():
            continue
        title = trim_text(
            str(item.get("title") or item.get("publication_title") or ""),
            240,
        )
        url = trim_text(str(item.get("source_url") or ""), 800)
        if url and not re.match(r"^https?://", url, flags=re.I):
            url = ""
        if not title and not url:
            continue
        key = (title.casefold(), url.casefold())
        if key in seen:
            continue
        seen.add(key)
        records.append(
            {
                "chunk_id": str(item.get("chunk_id") or ""),
                "document_id": str(item.get("document_id") or ""),
                "title": title,
                "url": url,
                "source_type": str(item.get("source_type") or "web_document"),
                "privacy_scope": privacy_scope or "public",
            }
        )
        if len(records) >= 8:
            break
    return records


def _quality_gap_search_anchor(records: list[dict[str, str]]) -> str:
    parts: list[str] = []
    for record in records:
        url = str(record.get("url") or "")
        title = str(record.get("title") or "")
        if url and url not in parts:
            parts.append(url)
        if title and title.casefold() not in {part.casefold() for part in parts}:
            parts.append(title)
        if len(parts) >= 6:
            break
    return trim_text(" ".join(parts), 320)


def _quality_gap_tasks(artifact: dict[str, Any]) -> list[dict[str, Any]]:
    quality = artifact.get("qa_findings", {}).get("rubric")
    if not isinstance(quality, dict):
        quality = artifact.get("_quality") if isinstance(artifact.get("_quality"), dict) else {}
    scores = quality.get("scores") if isinstance(quality.get("scores"), dict) else {}
    blockers = {str(item) for item in quality.get("blockers", []) if str(item)} if isinstance(quality.get("blockers"), list) else set()
    topic_title = str(artifact.get("topic_title") or artifact.get("topic_id") or "topic")
    topic_id = str(artifact.get("topic_id") or "")
    topic_text = f"{topic_id} {topic_title}".lower()
    source_links = [
        str(item.get("url") or "")
        for item in artifact.get("source_links", [])
        if isinstance(item, dict) and str(item.get("url") or "")
    ]
    source_context = artifact.get("source_document_context") if isinstance(artifact.get("source_document_context"), dict) else {}
    chunk_count = int(source_context.get("chunk_count") or 0)
    people = artifact.get("people_graph_notes") if isinstance(artifact.get("people_graph_notes"), dict) else {}
    finance = artifact.get("finance_policy_links") if isinstance(artifact.get("finance_policy_links"), dict) else {}
    finance_chain = [item for item in finance.get("catalyst_chain", []) if isinstance(item, dict)]
    finance_needs_backfill = any(str(item.get("evidence_status") or "").startswith("needs") for item in finance_chain)
    research_context = artifact.get("research_context") if isinstance(artifact.get("research_context"), dict) else {}
    source_types = {str(item) for item in research_context.get("source_types", []) if str(item)} if isinstance(research_context.get("source_types"), list) else set()
    finance_relevant = bool(finance.get("market_snapshots")) or bool(source_types & {"market_data", "market_quote", "market_dashboard"}) or any(
        token in topic_text
        for token in (
            "capital",
            "finance",
            "market",
            "infra",
            "infrastructure",
            "semiconductor",
            "crypto",
            "compute",
            "capex",
        )
    )
    paper_relevant = not (
        "capital" in topic_text
        and not any(token in topic_text for token in ("infra", "infrastructure", "compute", "research"))
    )
    public_source_records = _quality_gap_public_source_records(artifact)
    search_anchor = _quality_gap_search_anchor(public_source_records)

    def anchored_query(query: str) -> str:
        return trim_text(" ".join(part for part in (search_anchor, query) if part), 600)

    def task(
        task_type: str,
        query: str,
        rationale: str,
        *,
        priority: str = "p1",
        required_evidence: list[str] | None = None,
        success_criteria: list[str] | None = None,
        provider_hints: list[str] | None = None,
    ) -> dict[str, Any]:
        return {
            "task_type": task_type,
            "query": anchored_query(query),
            "rationale": trim_text(rationale, 1000),
            "priority": priority,
            "status": "candidate",
            "privacy_scope": "public",
            "topic_id": topic_id,
            "topic_title": topic_title,
            "provider_hints": list(provider_hints or []),
            "source_records": public_source_records,
            "required_evidence": required_evidence or [],
            "success_criteria": success_criteria or [
                "collect or retrieve source evidence",
                "write source_documents/document_chunks where applicable",
                "rerun topic backfill and daily-heavy analysis",
            ],
        }

    tasks: list[dict[str, Any]] = []
    if chunk_count == 0 or "missing_source_document_chunks" in blockers or float(scores.get("document_grounding") or 0.0) < 0.6:
        url_part = " ".join(source_links[:3])
        tasks.append(
            task(
                "source_document_backfill",
                f"{topic_title} original full text source document chunks {url_part}".strip(),
                "Daily-heavy could not ground the analysis in original document chunks; fetch readable source text or snapshots before another formal report.",
                priority="p0",
                required_evidence=["source_documents", "document_chunks"],
                success_criteria=[
                    "at least one source_document and document_chunk attached to the topic evidence",
                    "source links preserved",
                    "formal report reads chunks before rendering",
                ],
            )
        )
    if paper_relevant and (not artifact.get("paper_walkthroughs") or float(scores.get("paper_walkthrough") or 0.0) < 0.75):
        tasks.append(
            task(
                "paper_lineage_backfill",
                f"{topic_title} related papers arXiv OpenAlex Semantic Scholar code citations prior work",
                "The topic needs paper lineage, author/lab resolution, related work, code links, and follow-up candidates instead of a headline-only explanation.",
                required_evidence=["papers", "citations", "author/lab links", "code repositories"],
                provider_hints=["arxiv_api", "openalex", "github_repos", "brave_web"],
            )
        )
    if int(people.get("edge_count") or 0) < 2 or float(scores.get("graph_linkage") or 0.0) < 0.7:
        tasks.append(
            task(
                "people_graph_backfill",
                f"{topic_title} authors labs organizations GitHub maintainers X mentions coauthors affiliations",
                "People/labs graph is too sparse for research-intelligence synthesis; resolve candidate authors, labs, projects, affiliations, and relationship edges.",
                required_evidence=["people", "person_channels", "entity_edges", "person_edges"],
                provider_hints=["brave_web", "github_repos", "arxiv_api", "openalex", "hn_algolia"],
            )
        )
    if finance_relevant and (finance_needs_backfill or float(scores.get("cross_domain_connection") or 0.0) < 0.65):
        tasks.append(
            task(
                "finance_policy_backfill",
                f"{topic_title} earnings capex guidance rates tax Section 174 layoffs shareholder supply chain AI infrastructure",
                "The finance/policy layer needs independent evidence for the catalyst chain instead of treating market snapshots as causality.",
                required_evidence=["earnings/capex evidence", "macro rates/tax evidence", "supply-chain evidence"],
                success_criteria=[
                    "separate market movement from causal catalyst",
                    "collect at least one finance/policy source beyond quote snapshots",
                    "update finance_policy_links.catalyst_chain evidence statuses",
                ],
            )
        )
    if "missing_research_invention_hypotheses" in blockers or float(scores.get("innovation_potential") or 0.0) < 0.75:
        tasks.append(
            task(
                "research_invention_repair",
                f"{topic_title} research problem novelty gap invention hypotheses method transfer",
                "The artifact needs concrete research questions, novelty gaps, transferable methods, and falsifiable hypotheses.",
                priority="p0",
                required_evidence=["research_problem_reframe", "novelty_gap_map", "invention_hypotheses"],
            )
        )
    if "missing_experiment_blueprints" in blockers or float(scores.get("experiment_specificity") or 0.0) < 0.75:
        tasks.append(
            task(
                "experiment_blueprint_repair",
                f"{topic_title} smoke test reproduction extension ablation benchmark metric falsification",
                "The artifact needs executable experiment blueprints, not just suggestions; produce smoke-test, reproduction, and extension plans.",
                priority="p0",
                required_evidence=["dataset", "baseline", "metric", "compute estimate", "falsification criteria"],
            )
        )
    if float(scores.get("method_transfer_quality") or 0.0) < 0.7:
        tasks.append(
            task(
                "method_transfer_repair",
                f"{topic_title} transfer method to personal research OS model evaluation agent workflow finance modeling",
                "The report should explain how the method transfers into concrete projects or research directions instead of staying descriptive.",
                required_evidence=["method pattern", "target domain", "first metric"],
            )
        )
    if float(scores.get("forecast_specificity") or 0.0) < 0.65:
        tasks.append(
            task(
                "forecast_watchpoint_repair",
                f"{topic_title} forecast triggers watchpoints falsification next evidence",
                "The artifact needs specific future triggers and falsification conditions so the system can keep watching the topic.",
                required_evidence=["trigger conditions", "watch horizon", "falsification signal"],
            )
        )
    return tasks


def _persist_generated_exploration_backlog(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    topic_id: str,
    analysis_run_id: str,
    analysis_artifact_id: str,
    artifact: dict[str, Any],
) -> int:
    def reject_duplicate_record_tasks() -> None:
        rows = conn.execute(
            """
            SELECT id, topic_id, task_type, query, task_json, created_at
            FROM exploration_tasks
            WHERE task_type = 'record_specific_deepening'
              AND json_extract(task_json, '$.source_record_id') IS NOT NULL
              AND status NOT IN ('completed', 'running')
            ORDER BY task_type, query, json_extract(task_json, '$.source_record_id'), created_at ASC, id ASC
            """
        ).fetchall()
        seen_keys: set[tuple[str, str, str]] = set()
        now_for_cleanup = utc_now()
        for row in rows:
            try:
                payload = json.loads(row["task_json"] or "{}")
            except json.JSONDecodeError:
                payload = {}
            source_record_id = str(payload.get("source_record_id") or "")
            if not source_record_id:
                continue
            key = (str(row["task_type"]), str(row["query"]), source_record_id)
            if key not in seen_keys:
                seen_keys.add(key)
                continue
            conn.execute(
                """
                UPDATE exploration_tasks
                SET status = 'rejected',
                    rationale = ?,
                    updated_at = ?
                WHERE id = ?
                  AND status NOT IN ('completed', 'running')
                """,
                (
                    "Rejected by daily-heavy record-task dedupe: the same source record already has this follow-up task.",
                    now_for_cleanup,
                    row["id"],
                ),
            )

    reject_duplicate_record_tasks()
    quality_gap_tasks = _quality_gap_tasks(artifact)
    task_sources = [
        (
            "analysis_artifact",
            _as_task_items(artifact.get("next_exploration_tasks")),
            "analysis_followup",
            "daily_heavy_analysis_artifact",
            {},
        ),
        (
            "analysis_quality_gap",
            quality_gap_tasks,
            "analysis_quality_gap_repair",
            "daily_heavy_quality_gap",
            {},
        ),
    ]
    record_insights = artifact.get("record_insights")
    if isinstance(record_insights, dict):
        for event_id, insight in record_insights.items():
            if not isinstance(insight, dict):
                continue
            normalized_event_id = str(insight.get("normalized_event_id") or event_id or "").strip()
            tasks = _as_task_items(insight.get("next_exploration_tasks"))
            if not normalized_event_id or not tasks:
                continue
            reframe = insight.get("research_problem_reframe")
            extra = {
                "source_record_id": normalized_event_id,
                "source_record_title": trim_text(str(insight.get("title") or ""), 300),
                "source_record_url": trim_text(str(insight.get("source_url") or ""), 800),
            }
            if isinstance(reframe, dict):
                extra["source_record_research_question"] = trim_text(str(reframe.get("research_question") or ""), 500)
            task_sources.append(
                (
                    f"record_insight:{normalized_event_id}",
                    tasks,
                    "record_specific_deepening",
                    "daily_heavy_record_insight",
                    extra,
                )
            )
    expert_lens_depth = artifact.get("expert_lens_depth")
    if isinstance(expert_lens_depth, dict):
        excerpt = expert_lens_depth.get("artifact_excerpt")
        debate = expert_lens_depth.get("cross_lens_debate")
        if isinstance(excerpt, dict):
            task_sources.append(
                (
                    "expert_lens_artifact_excerpt",
                    _as_task_items(excerpt.get("next_exploration_tasks")),
                    "expert_lens_followup",
                    "daily_heavy_analysis_artifact",
                    {},
                )
            )
        if isinstance(debate, dict):
            task_sources.append(
                (
                    "expert_lens_debate",
                    _as_task_items(debate.get("next_exploration_tasks")),
                    "expert_lens_followup",
                    "daily_heavy_analysis_artifact",
                    {},
                )
            )
    debate = artifact.get("expert_lens_debate")
    if isinstance(debate, dict):
        task_sources.append(
            (
                "expert_lens_debate",
                _as_task_items(debate.get("next_exploration_tasks")),
                "expert_lens_followup",
                "daily_heavy_analysis_artifact",
                {},
            )
        )

    now = utc_now()
    count = 0
    seen: set[tuple[str, str]] = set()
    current_quality_gap_keys = {
        (_task_type(task, default="analysis_quality_gap_repair"), _task_query(task))
        for task in quality_gap_tasks
        if _task_query(task)
    }
    stale_rows = conn.execute(
        """
        SELECT task_type, query
        FROM exploration_tasks
        WHERE topic_id = ?
          AND json_extract(task_json, '$.generated_by') = 'daily_heavy_quality_gap'
          AND status NOT IN ('completed', 'running')
        """,
        (topic_id,),
    ).fetchall()
    for stale in stale_rows:
        stale_key = (str(stale["task_type"]), str(stale["query"]))
        if stale_key in current_quality_gap_keys:
            continue
        conn.execute(
            """
            UPDATE exploration_tasks
            SET status = 'rejected',
                rationale = ?,
                updated_at = ?
            WHERE topic_id = ?
              AND task_type = ?
              AND query = ?
              AND json_extract(task_json, '$.generated_by') = 'daily_heavy_quality_gap'
              AND status NOT IN ('completed', 'running')
            """,
            (
                "Rejected by daily-heavy quality-gap sync: the current analysis artifact no longer requires this repair task.",
                now,
                topic_id,
                stale_key[0],
                stale_key[1],
            ),
        )
    for source, tasks, default_task_type, generated_by, source_extra in task_sources:
        for task in tasks:
            query = _task_query(task)
            if not query:
                continue
            task_type = _task_type(task, default=default_task_type)
            key = (task_type, query)
            if key in seen:
                continue
            seen.add(key)
            privacy_scope = str(task.get("privacy_scope") or "public")
            payload = {
                **task,
                **source_extra,
                "task_type": task_type,
                "query": query,
                "status": "candidate",
                "privacy_scope": privacy_scope,
                "generated_by": generated_by,
                "origin_run_id": run_id,
                "source": source,
                "source_analysis_run_id": analysis_run_id,
                "source_analysis_artifact_id": analysis_artifact_id,
            }
            rationale = trim_text(str(task.get("rationale") or task.get("why") or "Follow up unresolved analysis/debate evidence gaps."), 1000)
            if task_type == "record_specific_deepening" and source_extra.get("source_record_id"):
                existing = conn.execute(
                    """
                    SELECT id
                    FROM exploration_tasks
                    WHERE task_type = ?
                      AND query = ?
                      AND json_extract(task_json, '$.source_record_id') = ?
                      AND status NOT IN ('completed', 'running', 'rejected')
                    LIMIT 1
                    """,
                    (task_type, query, str(source_extra["source_record_id"])),
                ).fetchone()
                if existing is not None:
                    continue
            conn.execute(
                """
                INSERT INTO exploration_tasks
                  (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
                   query, rationale, task_json, created_at, updated_at)
                VALUES (?, ?, NULL, ?, 'candidate', ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
                  status=CASE
                    WHEN exploration_tasks.status IN ('completed', 'running') THEN exploration_tasks.status
                    ELSE 'candidate'
                  END,
                  priority=excluded.priority,
                  privacy_scope=excluded.privacy_scope,
                  rationale=excluded.rationale,
                  task_json=excluded.task_json,
                  updated_at=excluded.updated_at
                """,
                (
                    _exploration_task_id(topic_id, task_type, query),
                    topic_id,
                    task_type,
                    str(task.get("priority") or ("p0" if generated_by == "daily_heavy_record_insight" else "p1")),
                    privacy_scope,
                    query,
                    rationale,
                    json.dumps(payload, ensure_ascii=False, sort_keys=True),
                    now,
                    now,
                ),
            )
            count += 1
    reject_duplicate_record_tasks()
    return count


def run_daily_heavy_analysis(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    top_clusters: int = 5,
    lanes: tuple[str, ...] = LANES,
    ai_mode: str | None = None,
    topic_ids: tuple[str, ...] | None = None,
    analysis_phase: str = "post_experiment",
) -> dict[str, Any]:
    conn.row_factory = sqlite3.Row
    analysis_phase = _normalized_analysis_phase(analysis_phase)
    trace_path = artifact_dir / "daily-heavy.jsonl"
    if topic_ids is not None and not tuple(
        str(item).strip() for item in topic_ids if str(item).strip()
    ):
        result = {
            "status": "blocked_missing_topic_scope",
            "run_id": run_id,
            "analysis_run_id": None,
            "analysis_phase": analysis_phase,
            "topic_count": 0,
            "selected_topic_ids": [],
            "round_count": 0,
            "resumed_round_count": 0,
            "recovered_round_count": 0,
            "analysis_artifact_count": 0,
            "diagnostic_artifact_count": 0,
            "blocked_topic_count": 0,
            "accepted_round_count": 0,
            "blocked_round_count": 0,
            "failed_quality_round_count": 0,
            "expert_lens_depth_count": 0,
            "expert_lens_depth_pass_count": 0,
            "expert_lens_depth_required": False,
            "generated_exploration_task_count": 0,
            "finding_count": 0,
            "forecast_count": 0,
            "lane_ids": list(lanes),
        }
        append_jsonl(
            trace_path,
            {
                "event": "daily_heavy.blocked_missing_topic_scope",
                **result,
                "at": utc_now(),
            },
        )
        return result
    topics = (
        select_active_topics_by_ids(conn, topic_ids)
        if topic_ids is not None
        else _select_topics(conn, limit=top_clusters, run_id=run_id)
    )
    analysis_run_id = _analysis_run_id(run_id, analysis_phase)
    now = utc_now()
    conn.execute(
        """
        INSERT INTO analysis_runs
          (id, run_id, contract_id, status, selected_topics_json, started_at, finished_at, raw_json)
        VALUES (?, ?, 'daily-heavy-intelligence', 'running', ?, ?, NULL, ?)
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
            json.dumps(
                {
                    "lane_ids": list(lanes),
                    "top_clusters": top_clusters,
                    "analysis_phase": analysis_phase,
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
        ),
    )
    conn.commit()

    round_count = 0
    resumed_round_count = 0
    recovered_round_count = 0
    finding_count = 0
    forecast_count = 0
    analysis_artifact_count = 0
    diagnostic_artifact_count = 0
    blocked_topic_count = 0
    accepted_round_count = 0
    blocked_round_count = 0
    failed_quality_round_count = 0
    expert_lens_depth_count = 0
    expert_lens_depth_pass_count = 0
    generated_exploration_task_count = 0
    lane_ai_mode = _daily_heavy_lane_ai_mode(ai_mode)
    require_expert_lens_depth = (
        str(ai_mode or "").strip().lower() == "dynamic"
        and _env_bool("GETINFO_ENABLE_DAILY_EXPERT_LENS_DEPTH", default=True)
    )
    for topic in topics:
        context = _topic_context(conn, str(topic["id"]))
        research_actions = research_action_context_for_topic(
            conn,
            topic_id=str(topic["id"]),
        )
        experiment_results = experiment_result_context_for_topic(
            conn,
            run_id=run_id,
            topic_id=str(topic["id"]),
        )
        context["analysis_phase"] = analysis_phase
        context["research_actions"] = research_actions
        context["experiment_results"] = experiment_results
        expansion = _research_expansion_context(conn, run_id=run_id, topic_id=str(topic["id"]))
        if not any(expansion.values()):
            expansion = _default_research_expansion(topic, context)
        invention = _research_invention_context(conn, topic_id=str(topic["id"]))
        context["research_expansion"] = expansion
        context["research_invention"] = invention
        context_digest = _daily_context_digest(context)
        source_event_ids = _analysis_evidence_ids(context)
        if not context.get("source_documents"):
            quality = _missing_document_quality(context)
            blocked_artifact = _build_missing_document_artifact(topic=topic, context=context, quality=quality)
            artifact_id = _write_analysis_artifact(
                conn,
                run_id=run_id,
                artifact_dir=artifact_dir,
                analysis_run_id=analysis_run_id,
                topic_id=str(topic["id"]),
                artifact=blocked_artifact,
                quality=quality,
            )
            generated_exploration_task_count += _persist_generated_exploration_backlog(
                conn,
                run_id=run_id,
                topic_id=str(topic["id"]),
                analysis_run_id=analysis_run_id,
                analysis_artifact_id=artifact_id,
                artifact=blocked_artifact,
            )
            _insert_finding(
                conn,
                analysis_run_id=analysis_run_id,
                topic_id=str(topic["id"]),
                finding_type="blocked",
                title=f"{topic['title']} blocked before deep analysis",
                body="Original source document chunks are required before specialist lanes can run.",
                confidence=0.95,
                source_event_ids=source_event_ids[:10],
                raw={"blocker": "missing_source_document_chunks"},
            )
            finding_count += 1
            diagnostic_artifact_count += 1
            blocked_topic_count += 1
            conn.commit()
            continue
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
                (analysis_run_id, str(topic["id"])),
            ).fetchall()
        }
        for lane_id in lanes:
            persisted = persisted_rounds.get(lane_id)
            if persisted is not None:
                persisted_payload = _loads(str(persisted["raw_json"] or ""))
                persisted_acceptance = classify_formal_agent_output(
                    persisted_payload,
                    require_live_ai=str(lane_ai_mode or "").strip().lower()
                    not in {"", "0", "false", "no", "off", "none"},
                    require_semantic_review=(
                        str(lane_ai_mode or "").strip().lower() == "dynamic"
                        and lane_id in SEMANTIC_REVIEW_LANES
                    ),
                )
                checkpoint_matches = (
                    str(persisted_payload.get("_context_digest") or "") == context_digest
                )
                if checkpoint_matches and persisted_acceptance["accepted"]:
                    prior_status = str(persisted["status"] or "")
                    if prior_status != "completed":
                        conn.execute(
                            """
                            UPDATE analysis_rounds SET status='completed'
                            WHERE analysis_run_id=? AND topic_id=? AND lane_id=? AND round_index=1
                            """,
                            (analysis_run_id, str(topic["id"]), lane_id),
                        )
                        conn.commit()
                    lane_payloads[lane_id] = persisted_payload
                    lane_acceptance[lane_id] = persisted_acceptance
                    round_count += 1
                    resumed_round_count += 1
                    accepted_round_count += 1
                    append_jsonl(
                        trace_path,
                        {
                            "event": "daily_heavy.lane_resumed",
                            "topic_id": str(topic["id"]),
                            "lane_id": lane_id,
                            "prior_status": prior_status,
                            "reclassified": prior_status != "completed",
                            "context_digest": context_digest,
                            "at": utc_now(),
                        },
                    )
                    continue
                append_jsonl(
                    trace_path,
                    {
                        "event": "daily_heavy.lane_checkpoint_invalidated",
                        "topic_id": str(topic["id"]),
                        "lane_id": lane_id,
                        "reason": (
                            "context_digest_changed"
                            if not checkpoint_matches
                            else "formal_acceptance_changed"
                        ),
                        "stored_context_digest": str(
                            persisted_payload.get("_context_digest") or ""
                        ),
                        "current_context_digest": context_digest,
                        "blockers": persisted_acceptance.get("blockers", []),
                        "at": utc_now(),
                    },
                )
            recovered = _recover_accepted_daily_lane_receipt(
                artifact_dir=artifact_dir,
                run_id=run_id,
                topic=topic,
                context=context,
                lane_id=lane_id,
                context_digest=context_digest,
                ai_mode=lane_ai_mode,
            )
            if recovered is not None:
                payload, acceptance, receipt = recovered
                lane_payloads[lane_id] = payload
                lane_acceptance[lane_id] = acceptance
                artifact_id = _persist_daily_lane_round(
                    conn,
                    run_id=run_id,
                    artifact_dir=artifact_dir,
                    analysis_run_id=analysis_run_id,
                    topic_id=str(topic["id"]),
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
                        "event": "daily_heavy.lane_recovered",
                        "topic_id": str(topic["id"]),
                        "lane_id": lane_id,
                        "status": acceptance["status"],
                        "artifact_id": artifact_id,
                        "receipt_context_id": str(receipt.get("context_id") or ""),
                        "receipt_completed_at": str(receipt.get("completed_at") or ""),
                        "evidence_reference_count": payload.get("_recovery", {}).get(
                            "evidence_reference_count"
                        ),
                        "context_digest": context_digest,
                        "at": utc_now(),
                    },
                )
                conn.commit()
                continue
            fallback_payload = _lane_payload(topic, context, lane_id)
            payload = _ai_lane_payload(
                topic=topic,
                context=context,
                lane_id=lane_id,
                fallback=fallback_payload,
                artifact_dir=artifact_dir,
                run_id=run_id,
                ai_mode=lane_ai_mode,
            )
            payload["_context_digest"] = context_digest
            lane_payloads[lane_id] = payload
            acceptance = classify_formal_agent_output(
                payload,
                require_live_ai=str(lane_ai_mode or "").strip().lower() not in {"", "0", "false", "no", "off", "none"},
                require_semantic_review=(
                    str(lane_ai_mode or "").strip().lower() == "dynamic"
                    and lane_id in SEMANTIC_REVIEW_LANES
                ),
            )
            lane_acceptance[lane_id] = acceptance
            preserve_last_known_good = bool(
                persisted is not None
                and str(persisted["status"] or "") == "completed"
                and not acceptance["accepted"]
            )
            attempt_artifact: dict[str, str] | None = None
            if preserve_last_known_good:
                attempt_artifact = _write_daily_lane_attempt_artifact(
                    conn,
                    run_id=run_id,
                    artifact_dir=artifact_dir,
                    analysis_run_id=analysis_run_id,
                    topic_id=str(topic["id"]),
                    lane_id=lane_id,
                    payload=payload,
                    acceptance=acceptance,
                    preserved_artifact_id=str(persisted["artifact_id"] or ""),
                )
            else:
                _persist_daily_lane_round(
                    conn,
                    run_id=run_id,
                    artifact_dir=artifact_dir,
                    analysis_run_id=analysis_run_id,
                    topic_id=str(topic["id"]),
                    lane_id=lane_id,
                    payload=payload,
                    status=acceptance["status"],
                )
            append_jsonl(
                trace_path,
                {
                    "event": "daily_heavy.lane_finished",
                    "topic_id": str(topic["id"]),
                    "lane_id": lane_id,
                    "status": acceptance["status"],
                    "blockers": acceptance.get("blockers", []),
                    "preserved_last_known_good": preserve_last_known_good,
                    "attempt_artifact_uri": (
                        attempt_artifact.get("uri") if attempt_artifact is not None else None
                    ),
                    "context_digest": context_digest,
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
            conn.commit()

        if "teaching_agent" not in lane_payloads:
            lane_payloads["teaching_agent"] = _lane_payload(topic, context, "teaching_agent")
        synthesis = lane_payloads.get("synthesis_forecast_agent") or _lane_payload(topic, context, "synthesis_forecast_agent")
        qa = lane_payloads.get("skeptical_qa_agent") or _lane_payload(topic, context, "skeptical_qa_agent")
        expert_lens_depth: dict[str, Any] | None = None
        if require_expert_lens_depth:
            try:
                expert_lens_depth = _run_topic_expert_lens_depth(
                    conn=conn,
                    topic=topic,
                    context=context,
                    artifact_dir=artifact_dir,
                    run_id=run_id,
                    ai_mode=ai_mode,
                )
            except Exception as exc:  # pragma: no cover - production trace safeguard
                expert_lens_depth = {
                    "status": "error",
                    "overall_score": 0.0,
                    "error_type": exc.__class__.__name__,
                    "error": str(exc)[:500],
                }
            expert_lens_depth_count += 1
            if expert_lens_depth.get("status") == "pass" and float(expert_lens_depth.get("overall_score") or 0.0) >= 9.5:
                expert_lens_depth_pass_count += 1
        quality = _analysis_quality(
            context,
            lane_payloads,
            expansion,
            invention,
            expert_lens_depth=expert_lens_depth,
            require_expert_lens_depth=require_expert_lens_depth,
            analysis_phase=analysis_phase,
        )
        required_lane_ids = set(lanes) | {"skeptical_qa_agent", "synthesis_forecast_agent"}
        lane_gate_blockers: list[str] = []
        for required_lane_id in sorted(required_lane_ids):
            acceptance = lane_acceptance.get(required_lane_id)
            if not acceptance or not acceptance.get("accepted"):
                lane_gate_blockers.append(f"required_ai_lane_not_accepted:{required_lane_id}")
                if acceptance:
                    lane_gate_blockers.extend(
                        f"{required_lane_id}:{blocker}" for blocker in acceptance.get("blockers") or []
                    )
        if lane_gate_blockers:
            quality = {
                **quality,
                "status": "backlog",
                "weighted_score": min(0.49, float(quality.get("weighted_score") or 0.0)),
                "blockers": _quality_blocker_codes(
                    [*list(quality.get("blockers") or []), *lane_gate_blockers]
                ),
                "ai_lane_acceptance": lane_acceptance,
            }
        analysis_artifact = _build_analysis_artifact(
            topic=topic,
            context=context,
            lane_payloads=lane_payloads,
            quality=quality,
            artifact_dir=artifact_dir,
            run_id=run_id,
            ai_mode=ai_mode,
            expansion=expansion,
            invention=invention,
            expert_lens_depth=expert_lens_depth,
            research_actions=research_actions,
            experiment_results=experiment_results,
        )
        artifact_id = _write_analysis_artifact(
            conn,
            run_id=run_id,
            artifact_dir=artifact_dir,
            analysis_run_id=analysis_run_id,
            topic_id=str(topic["id"]),
            artifact=analysis_artifact,
            quality=quality,
        )
        generated_exploration_task_count += _persist_generated_exploration_backlog(
            conn,
            run_id=run_id,
            topic_id=str(topic["id"]),
            analysis_run_id=analysis_run_id,
            analysis_artifact_id=artifact_id,
            artifact=analysis_artifact,
        )
        if quality["status"] == "pass":
            analysis_artifact_count += 1
        else:
            diagnostic_artifact_count += 1
            blocked_topic_count += 1
        if quality["status"] == "pass":
            _insert_finding(
                conn,
                analysis_run_id=analysis_run_id,
                topic_id=str(topic["id"]),
                finding_type="inference",
                title=f"{topic['title']} synthesis",
                body=str(synthesis.get("summary") or ""),
                confidence=0.72 if not qa.get("blockers") else 0.48,
                source_event_ids=source_event_ids[:10],
                raw={"synthesis": synthesis, "qa": qa},
            )
            finding_count += 1
        else:
            _insert_finding(
                conn,
                analysis_run_id=analysis_run_id,
                topic_id=str(topic["id"]),
                finding_type="blocked",
                title=f"{topic['title']} blocked by AI research quality gate",
                body="One or more required AI lanes did not complete or pass semantic review; the diagnostic artifact remains in backlog.",
                confidence=0.98,
                source_event_ids=source_event_ids[:10],
                raw={"quality": quality, "lane_acceptance": lane_acceptance},
            )
            finding_count += 1
        _insert_finding(
            conn,
            analysis_run_id=analysis_run_id,
            topic_id=str(topic["id"]),
            finding_type="commentary" if int(topic.get("commentary_count") or 0) else "fact",
            title=f"{topic['title']} evidence balance",
            body=(
                f"Evidence balance: {topic.get('fact_count', 0)} fact items, "
                f"{topic.get('commentary_count', 0)} commentary items, "
                f"{topic.get('private_count', 0)} private-personalized items."
            ),
            confidence=0.8,
            source_event_ids=source_event_ids[:10],
            raw={"topic": topic},
        )
        finding_count += 1
        if quality["status"] == "pass":
            _insert_forecast(
                conn,
                analysis_run_id=analysis_run_id,
                topic_id=str(topic["id"]),
                title=f"{topic['title']}: validate evidence-to-experiment chain",
                forecast_text=(
                    f"For {topic['title']}, require at least two independent evidence families and one minimal experiment "
                    "before promoting it from watchpoint to active research direction."
                ),
                triggers=[
                    "new official source",
                    "new paper or benchmark",
                    "implementation repo adoption",
                    "repeated high-trust people graph signal",
                ],
                confidence=0.62,
            )
            forecast_count += 1
        conn.commit()

    run_status = (
        "completed"
        if blocked_topic_count == 0 and analysis_artifact_count == len(topics)
        else "blocked_model_unavailable"
        if analysis_artifact_count == 0 and blocked_round_count
        else "partial_quality_failure"
    )
    conn.execute(
        "UPDATE analysis_runs SET status = ?, finished_at = ? WHERE id = ?",
        (run_status, utc_now(), analysis_run_id),
    )
    conn.commit()
    return {
        "status": "pass" if run_status == "completed" else run_status,
        "analysis_run_id": analysis_run_id,
        "analysis_phase": analysis_phase,
        "topic_count": len(topics),
        "round_count": round_count,
        "resumed_round_count": resumed_round_count,
        "recovered_round_count": recovered_round_count,
        "analysis_artifact_count": analysis_artifact_count,
        "diagnostic_artifact_count": diagnostic_artifact_count,
        "topic_artifact_count": analysis_artifact_count + diagnostic_artifact_count,
        "blocked_topic_count": blocked_topic_count,
        "accepted_round_count": accepted_round_count,
        "blocked_round_count": blocked_round_count,
        "failed_quality_round_count": failed_quality_round_count,
        "expert_lens_depth_count": expert_lens_depth_count,
        "expert_lens_depth_pass_count": expert_lens_depth_pass_count,
        "expert_lens_depth_required": require_expert_lens_depth,
        "generated_exploration_task_count": generated_exploration_task_count,
        "finding_count": finding_count,
        "forecast_count": forecast_count,
        "lane_ids": list(lanes),
    }
