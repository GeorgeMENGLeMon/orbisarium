from __future__ import annotations

import copy
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.collectors.common import trim_text
from getinfo.intelligence.ai_agents import run_quality_checked_ai_agent
from getinfo.intelligence.agent_quality_loop import classify_formal_agent_output
from getinfo.intelligence.topics import select_active_topics_by_ids
from getinfo.utils import append_jsonl, utc_now, write_json

RESEARCH_INVENTION_LANES = (
    "research_problem_reframer_agent",
    "novelty_gap_miner_agent",
    "method_transfer_agent",
    "experiment_designer_agent",
    "implementation_architect_agent",
    "scientific_skeptic_agent",
    "personal_research_advisor_agent",
)

CORE_RESEARCH_INVENTION_LANES = (
    "research_problem_reframer_agent",
    "novelty_gap_miner_agent",
    "method_transfer_agent",
    "experiment_designer_agent",
    "implementation_architect_agent",
)

OPTIONAL_RESEARCH_INVENTION_LANES = (
    "scientific_skeptic_agent",
    "personal_research_advisor_agent",
)
SEMANTIC_REVIEW_LANES = {"scientific_skeptic_agent"}
RESEARCH_INVENTION_SYNTHESIS_AGENT = "research_invention_synthesizer_agent"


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


def _analysis_run_id(run_id: str) -> str:
    return f"research_invention_{_digest(run_id)}"


def _lane_context_digest(
    context: dict[str, Any],
    accepted_prior_outputs: dict[str, dict[str, Any]],
) -> str:
    encoded = json.dumps(
        {
            "context": context,
            "accepted_prior_outputs": accepted_prior_outputs,
        },
        ensure_ascii=False,
        sort_keys=True,
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _round_id(analysis_run_id: str, topic_id: str, lane_id: str) -> str:
    return f"research_invention_round_{_digest(analysis_run_id, topic_id, lane_id)}"


def _artifact_id(analysis_run_id: str, topic_id: str, lane_id: str) -> str:
    return f"research_invention_artifact_{_digest(analysis_run_id, topic_id, lane_id)}"


def _idea_id(topic_id: str, title: str) -> str:
    return f"research_idea_{_digest(topic_id, title)}"


def _blueprint_id(topic_id: str, tier: str, title: str) -> str:
    return f"experiment_blueprint_{_digest(topic_id, tier, title)}"


def _pattern_id(topic_id: str, name: str) -> str:
    return f"method_pattern_{_digest(topic_id, name)}"


def _edge_id(idea_id: str, to_ref_type: str, to_ref_id: str, edge_type: str) -> str:
    return f"idea_edge_{_digest(idea_id, to_ref_type, to_ref_id, edge_type)}"


def _task_id(topic_id: str, task_type: str, query: str) -> str:
    return f"research_invention_task_{_digest(topic_id, task_type, query)}"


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
          AND contract_id IN ('research-expansion', 'daily-heavy-intelligence')
        ORDER BY COALESCE(finished_at, started_at) DESC, started_at DESC, id DESC
        LIMIT 1
        """,
        (run_id,),
    ).fetchone()
    if not row:
        return []
    try:
        raw_ids = json.loads(row["selected_topics_json"])
    except (TypeError, ValueError, json.JSONDecodeError):
        return []
    if not isinstance(raw_ids, list):
        return []
    return list(dict.fromkeys(str(item) for item in raw_ids if str(item).strip()))


def _select_topics(
    conn: sqlite3.Connection,
    *,
    limit: int,
    run_id: str | None = None,
) -> list[dict[str, Any]]:
    conn.row_factory = sqlite3.Row
    ranked_rows = conn.execute(
        """
        SELECT
          rt.id,
          rt.title,
          COUNT(te.id) AS evidence_count,
          AVG(te.strength) AS avg_strength,
          SUM(CASE WHEN te.layer = 'fact' THEN 1 ELSE 0 END) AS fact_count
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
    ranked = [dict(row) for row in ranked_rows]
    upstream_ids = _upstream_research_topic_ids(conn, run_id=run_id)
    upstream_by_id: dict[str, dict[str, Any]] = {}
    if upstream_ids:
        placeholders = ", ".join("?" for _ in upstream_ids)
        upstream_rows = conn.execute(
            f"""
            SELECT
              rt.id,
              rt.title,
              COUNT(te.id) AS evidence_count,
              AVG(te.strength) AS avg_strength,
              SUM(CASE WHEN te.layer = 'fact' THEN 1 ELSE 0 END) AS fact_count
            FROM research_topics rt
            JOIN topic_evidence te ON te.topic_id = rt.id
            WHERE rt.status = 'active'
              AND te.evidence_type != 'source_candidate'
              AND rt.id IN ({placeholders})
            GROUP BY rt.id, rt.title
            """,
            upstream_ids,
        ).fetchall()
        upstream_by_id = {str(row["id"]): dict(row) for row in upstream_rows}

    selected: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(topic: dict[str, Any] | None) -> None:
        if not topic:
            return
        topic_id = str(topic.get("id") or "")
        if not topic_id or topic_id in seen or len(selected) >= limit:
            return
        selected.append(topic)
        seen.add(topic_id)

    # Continue the exact event-bound cohort chosen by the latest upstream
    # expansion or daily-heavy pass before spending budget on global topics.
    for topic_id in upstream_ids:
        add(upstream_by_id.get(topic_id))
    for topic in ranked:
        add(topic)
    return selected[:limit]


def _topic_context(conn: sqlite3.Connection, topic_id: str, run_id: str) -> dict[str, Any]:
    evidence_rows = conn.execute(
        """
        SELECT te.*, ne.normalized_json, re.url, re.title AS raw_title,
               s.name AS source_name, s.type AS source_type, s.platform AS source_platform
        FROM topic_evidence te
        LEFT JOIN normalized_events ne ON ne.id = te.ref_id AND te.evidence_type = 'normalized_event'
        LEFT JOIN raw_events re ON re.id = ne.raw_event_id
        LEFT JOIN sources s ON s.id = re.source_id
        WHERE te.topic_id = ?
          AND te.evidence_type != 'source_candidate'
        ORDER BY te.strength DESC, te.observed_at DESC
        LIMIT 30
        """,
        (topic_id,),
    ).fetchall()
    expansion_rows = conn.execute(
        """
        SELECT ar.lane_id, ar.raw_json
        FROM analysis_rounds ar
        JOIN analysis_runs runs ON runs.id = ar.analysis_run_id
        WHERE runs.run_id = ?
          AND runs.contract_id = 'research-expansion'
          AND ar.topic_id = ?
        ORDER BY ar.created_at DESC
        """,
        (run_id, topic_id),
    ).fetchall()
    publication_rows = conn.execute(
        """
        SELECT DISTINCT p.*
        FROM publications p
        LEFT JOIN event_entities ee ON ee.entity_id = p.id OR ee.entity_id = p.entity_id
        LEFT JOIN topic_evidence te ON te.ref_id = ee.event_id
        WHERE te.topic_id = ?
           OR LOWER(p.title) LIKE '%' || LOWER((SELECT title FROM research_topics WHERE id = ?)) || '%'
        ORDER BY p.published_at DESC, p.id ASC
        LIMIT 10
        """,
        (topic_id, topic_id),
    ).fetchall()
    document_rows = conn.execute(
        """
        SELECT sd.id AS document_id, sd.title, sd.source_url, dc.id AS chunk_id,
               dc.chunk_index, dc.text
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
        ORDER BY sd.id ASC, dc.chunk_index ASC
        LIMIT 24
        """,
        (topic_id, topic_id),
    ).fetchall()
    edge_rows = conn.execute(
        """
        SELECT *
        FROM entity_edges
        WHERE evidence_event_id IN (
          SELECT ref_id FROM topic_evidence WHERE topic_id = ? AND evidence_type = 'normalized_event'
        )
        ORDER BY last_seen_at DESC
        LIMIT 20
        """,
        (topic_id,),
    ).fetchall()
    signals = []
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
            }
        )
    expansion = {str(row["lane_id"]): _loads(row["raw_json"]) for row in expansion_rows}
    return {
        "signals": signals,
        "expansion": expansion,
        "publications": [dict(row) for row in publication_rows],
        "documents": [dict(row) for row in document_rows],
        "edges": [dict(row) for row in edge_rows],
    }


def _topic_text(topic: dict[str, Any], context: dict[str, Any]) -> str:
    signal_text = " ".join(
        f"{signal.get('title') or ''} {signal.get('summary') or ''}" for signal in context.get("signals", [])[:8]
    )
    doc_text = " ".join(str(row.get("text") or "") for row in context.get("documents", [])[:4])
    return f"{topic.get('id', '')} {topic.get('title', '')} {signal_text} {doc_text}".lower()


def _domain_profile(topic: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    text = _topic_text(topic, context)
    if any(token in text for token in ("transparency", "interpretability", "misalignment", "misuse", "debugging", "safety")):
        return {
            "domain": "safety and interpretability runtime",
            "research_question": "How can latent or diffusion-style reasoning systems expose intermediate states well enough for debugging, auditing, and alignment?",
            "method_pattern": "latent_state_observability_loop",
            "transfer_targets": ["model debugging", "alignment evaluations", "agent trace auditing", "interpretability dashboards"],
            "metric": "state interpretability, trajectory faithfulness, debugging success, failure localization",
            "dataset": "small reasoning/debugging task suite with inspectable intermediate states",
        }
    if any(token in text for token in ("proof", "formal", "theorem", "lemma", "lean", "isabelle")) or (
        "reasoning" in text and any(token in text for token in ("math", "mathematical", "proof", "theorem", "formal"))
    ):
        return {
            "domain": "formal reasoning",
            "research_question": "How can proof-search systems generalize from learned mathematical tools into verifiable lemma plans for unseen problems?",
            "method_pattern": "search_generate_verify_loop",
            "transfer_targets": ["optimization", "code generation", "algorithm design", "financial model verification"],
            "metric": "verified proof steps, counterexample rate, lemma reuse quality",
            "dataset": "mini theorem/problem set with human-checkable lemma graphs",
        }
    if any(token in text for token in ("world model", "spatial", "3d", "robot", "simulation")):
        return {
            "domain": "world models",
            "research_question": "How can visual world models move from passive generation into controllable simulation and policy-relevant state prediction?",
            "method_pattern": "simulation_prediction_control_loop",
            "transfer_targets": ["robotics", "interactive 3D agents", "scientific simulation", "video-to-policy evaluation"],
            "metric": "state consistency, controllability, planning success, counterfactual stability",
            "dataset": "small interactive scene or video-to-state benchmark",
        }
    if any(token in text for token in ("agent", "workflow", "artifact", "harness", "tool")):
        return {
            "domain": "agent runtime",
            "research_question": "How can agent workflow artifacts become a reproducibility layer for long-running AI research and engineering tasks?",
            "method_pattern": "artifact_centered_agent_loop",
            "transfer_targets": ["research notebooks", "software agents", "lab automation", "personal knowledge systems"],
            "metric": "task recovery rate, artifact reuse, error detection, human correction cost",
            "dataset": "fixture suite of long-running agent tasks with inspectable artifacts",
        }
    return {
        "domain": "research workflow",
        "research_question": f"How can {topic['title']} be reframed as a testable research program rather than a one-off signal?",
        "method_pattern": "evidence_to_experiment_loop",
        "transfer_targets": ["paper reproduction", "benchmark design", "tool building", "learning path"],
        "metric": "reproducibility, falsifiability, transfer value, learning value",
        "dataset": "small public fixture matching the original claim",
    }


def _source_event_ids(context: dict[str, Any]) -> list[str]:
    return [
        str(signal["normalized_event_id"])
        for signal in context.get("signals", [])
        if signal.get("normalized_event_id")
    ]


def _fallback_invention(topic: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    profile = _domain_profile(topic, context)
    title = str(topic["title"])
    evidence_ids = _source_event_ids(context)
    research_problem_reframe = {
        "domain": profile["domain"],
        "research_question": profile["research_question"],
        "why_this_is_research": (
            "The signal compresses a mechanism, a set of prior methods, and an unresolved evaluation problem. "
            "The useful move is to turn it into a falsifiable experiment and a reusable method pattern."
        ),
        "not_a_news_summary": "Do not stop at what happened; extract the missing mechanism, transfer path, and testable claim.",
    }
    novelty_gap_map = {
        "gaps": [
            "The central claim needs a minimal reproducible task rather than narrative acceptance.",
            "The method's transfer boundary is unclear: where does it stop generalizing?",
            "Current evidence may hide negative results, failed prompts, or omitted baselines.",
        ],
        "ignored_variables": ["verification quality", "data distribution", "baseline strength", "failure-case coverage"],
        "unresolved_questions": [
            "Which component creates the apparent capability: search, verifier, data, reward, tool use, or prompt structure?",
            "What observation would falsify the research direction quickly?",
        ],
    }
    transfers = [
        {
            "method": profile["method_pattern"],
            "source_domain": profile["domain"],
            "target_domain": target,
            "how_to_try": f"Translate the {profile['domain']} loop into a small {target} task with explicit verifier and failure cases.",
            "first_metric": profile["metric"],
        }
        for target in profile["transfer_targets"]
    ]
    hypotheses = [
        {
            "title": f"{title}: verifier quality may matter more than raw generation strength",
            "claim": "The research value may come from search plus verification, not single-pass model output.",
            "layer": "inference",
            "confidence": 0.62,
            "evidence_ids": evidence_ids[:8],
            "predicted_observation": "A smaller model with a stronger verifier/search loop narrows the gap on constrained tasks.",
            "disconfirming_evidence": "No improvement appears when verifier/search budget changes while generation stays fixed.",
        },
        {
            "title": f"{title}: method transfer can reveal the real abstraction",
            "claim": "If the mechanism is real, it should transfer to at least one adjacent domain with a comparable verifier.",
            "layer": "inference",
            "confidence": 0.58,
            "evidence_ids": evidence_ids[:8],
            "predicted_observation": "The same loop improves an adjacent optimization/code/math/benchmark task.",
            "disconfirming_evidence": "The method only works on the original task family or memorized examples.",
        },
        {
            "title": f"{title}: failure cases may be more valuable than headline successes",
            "claim": "The fastest research opportunity is to map the boundary conditions where the approach breaks.",
            "layer": "inference",
            "confidence": 0.66,
            "evidence_ids": evidence_ids[:8],
            "predicted_observation": "Failure clusters reveal missing representations, verifier blind spots, or data gaps.",
            "disconfirming_evidence": "Failure modes are random and do not map to controllable components.",
        },
    ]
    blueprints = [
        {
            "tier": "smoke_test",
            "experiment_type": "minimal_validation",
            "title": f"1-day smoke test for {title}",
            "research_question": profile["research_question"],
            "dataset": profile["dataset"],
            "code_plan": "Create a small fixture runner, baseline prompt/model call, verifier script, and result table.",
            "compute_estimate": "Laptop-scale or one low-cost API batch; no GPU required for the first pass.",
            "evaluation_metric": profile["metric"],
            "falsification_criteria": "If the loop cannot beat a direct baseline on the toy fixture, do not escalate.",
            "steps": [
                "Define 10-30 small tasks with known answers or human-checkable outputs.",
                "Run direct baseline, search+verify variant, and one ablation without verifier.",
                "Record success, verifier disagreement, and failure clusters.",
            ],
        },
        {
            "tier": "reproduction",
            "experiment_type": "one_week_reproduction",
            "title": f"1-week reproduction and ablation for {title}",
            "research_question": profile["research_question"],
            "dataset": profile["dataset"],
            "code_plan": "Find official code or recreate the core loop with explicit config, logging, and ablations.",
            "compute_estimate": "API batch or single local GPU only after smoke test passes.",
            "evaluation_metric": profile["metric"],
            "falsification_criteria": "If gains disappear under stronger baselines or blind verification, mark the idea weak.",
            "steps": [
                "Reproduce the central claim on a small public subset.",
                "Ablate search budget, verifier quality, prompt decomposition, and data filtering.",
                "Write a reproducibility note with exact failures and boundary conditions.",
            ],
        },
        {
            "tier": "extension",
            "experiment_type": "one_to_two_month_project",
            "title": f"Research extension project for {title}",
            "research_question": profile["research_question"],
            "dataset": profile["dataset"],
            "code_plan": "Build a reusable benchmark harness and compare at least two method variants across adjacent domains.",
            "compute_estimate": "Escalate to larger runs only after reproduction has a stable baseline and failure taxonomy.",
            "evaluation_metric": profile["metric"],
            "falsification_criteria": "If transfer fails across adjacent domains, narrow the claim and publish the boundary map.",
            "steps": [
                "Design a benchmark split that includes easy, hard, and adversarial cases.",
                "Compare the original method, a simpler baseline, and one novel transfer variant.",
                "Package code, result tables, and a StudyOS research note for future paper/project use.",
            ],
        },
    ]
    implementation_architecture = {
        "build_path": [
            "Define a fixture dataset and schema.",
            "Implement baseline runner and search/verify runner.",
            "Add artifact logging for prompts, outputs, verifier decisions, metrics, and failures.",
            "Create an Obsidian/StudyOS note that links claim, evidence, experiment, and result.",
        ],
        "components": ["dataset loader", "model caller", "search/decomposition loop", "verifier", "metric reporter", "artifact writer"],
        "interfaces": ["input task JSONL", "candidate solution JSONL", "verification report JSON", "experiment markdown note"],
    }
    personal_fit = {
        "why_it_matters_for_user": (
            "This can become a concrete personal research loop: read the frontier signal, convert it into a benchmarkable "
            "question, reproduce the smallest claim, then extend it into a project or paper seed."
        ),
        "study_path": ["background primer", "paper walkthrough", "fixture implementation", "ablation", "research note"],
        "project_seed": f"Build a small {profile['domain']} experiment harness and connect it to GetInformation's experiment backlog.",
    }
    failure_modes = [
        {"mode": "headline_mirage", "test": "Compare against stronger baselines and blind verification."},
        {"mode": "non_transferable_method", "test": "Run the same abstraction on at least one adjacent domain."},
        {"mode": "hidden_data_or_prompt_dependency", "test": "Change data slice and prompt decomposition separately."},
    ]
    next_build_tasks = [
        {"task_type": "build_fixture", "title": f"Create fixture dataset for {title}", "status": "candidate"},
        {"task_type": "implement_baseline", "title": f"Implement baseline runner for {title}", "status": "candidate"},
        {"task_type": "run_ablation", "title": f"Run verifier/search ablation for {title}", "status": "candidate"},
    ]
    next_exploration_tasks = [
        {
            "task_type": "research_invention_gap_backfill",
            "query": f"{title} {profile['domain']} related papers code benchmark negative results source evidence",
            "priority": "p0",
            "status": "candidate",
            "rationale": "Backfill independent papers, code, benchmarks, and negative results before treating the invention hypothesis as stable.",
            "required_evidence": [
                "original source document chunks",
                "related papers or prior work",
                "available code/reproduction attempts",
                "negative results, critiques, or baseline comparisons",
            ],
            "success_criteria": [
                "collect at least two independent public evidence families",
                "identify one concrete baseline or reproduction route",
                "record at least one limitation or failure case",
            ],
        },
        {
            "task_type": "hypothesis_falsification_search",
            "query": f"{profile['research_question']} failure cases negative results ablation baseline",
            "priority": "p0",
            "status": "candidate",
            "rationale": "Search for evidence that can disprove or narrow the strongest generated research hypothesis.",
            "required_evidence": [
                "failure cases",
                "ablation or baseline evidence",
                "alternative explanation for the reported capability",
            ],
            "success_criteria": [
                "state one observation that would falsify the hypothesis",
                "find or propose one cheap falsification experiment",
            ],
        },
        {
            "task_type": "experiment_evidence_backfill",
            "query": f"{profile['method_pattern']} implementation code dataset benchmark reproduction",
            "priority": "p1",
            "status": "candidate",
            "rationale": "Recover enough implementation evidence to turn the blueprint into a runnable experiment backlog item.",
            "required_evidence": [
                "dataset or fixture candidate",
                "code path or minimal implementation plan",
                "evaluation metric and baseline",
            ],
            "success_criteria": [
                "produce a runnable smoke-test plan",
                "attach dataset, metric, code plan, and compute estimate",
            ],
        },
    ]
    return {
        "topic_id": topic["id"],
        "topic_title": title,
        "research_problem_reframe": research_problem_reframe,
        "novelty_gap_map": novelty_gap_map,
        "method_transfer_candidates": transfers,
        "invention_hypotheses": hypotheses,
        "experiment_blueprints": blueprints,
        "implementation_architecture": implementation_architecture,
        "personal_research_fit": personal_fit,
        "failure_modes": failure_modes,
        "next_build_tasks": next_build_tasks,
        "next_exploration_tasks": next_exploration_tasks,
        "method_patterns": [
            {
                "name": profile["method_pattern"],
                "pattern_type": "research_method_loop",
                "reusable_in": profile["transfer_targets"],
                "description": f"A reusable {profile['domain']} method pattern extracted from {title}.",
            }
        ],
        "innovation_score": 0.82 if evidence_ids else 0.62,
        "evidence_ids": evidence_ids,
    }


def _lane_payload(topic: dict[str, Any], context: dict[str, Any], lane_id: str, invention: dict[str, Any]) -> dict[str, Any]:
    base = {"topic_id": topic["id"], "topic_title": topic["title"], "lane_id": lane_id}
    if lane_id == "research_problem_reframer_agent":
        return {**base, "summary": "Reframed the signal as a testable research problem.", **invention["research_problem_reframe"]}
    if lane_id == "novelty_gap_miner_agent":
        return {**base, "summary": "Mined novelty gaps and ignored variables.", **invention["novelty_gap_map"]}
    if lane_id == "method_transfer_agent":
        return {
            **base,
            "summary": "Generated method-transfer candidates.",
            "method_transfer_candidates": invention["method_transfer_candidates"],
            "method_patterns": invention["method_patterns"],
        }
    if lane_id == "experiment_designer_agent":
        return {
            **base,
            "summary": "Designed falsifiable hypotheses plus smoke, reproduction, and extension experiments.",
            "invention_hypotheses": invention["invention_hypotheses"],
            "experiment_blueprints": invention["experiment_blueprints"],
        }
    if lane_id == "implementation_architect_agent":
        return {**base, "summary": "Compiled implementation architecture.", **invention["implementation_architecture"]}
    if lane_id == "scientific_skeptic_agent":
        return {**base, "summary": "Reviewed falsifiability and failure modes.", "failure_modes": invention["failure_modes"]}
    if lane_id == "personal_research_advisor_agent":
        return {**base, "summary": "Mapped the idea to personal research and learning fit.", **invention["personal_research_fit"]}
    raise ValueError(f"unknown research invention lane: {lane_id}")


def _domain_execution_spec_contract() -> dict[str, Any]:
    return {
        "status": "ready | blocked",
        "blocker": "precise missing data, method, code, or validation requirement when blocked",
        "hypothesis_statement": "topic-specific falsifiable sub-hypothesis",
        "confidence": 0.5,
        "evidence_ids": ["exact evidence id from the pack"],
        "dataset": {
            "name": "frozen topic-specific dataset name",
            "provenance_kind": "observed | curated | captured | recorded",
            "license_id": "source-scoped license or use restriction",
            "split_definition": "fixed evaluation split",
            "sampling_method": "pre-execution deterministic sampling rule",
            "generation_provenance": "how each case derives from stored evidence",
            "cases": [
                {
                    "workload_id": "stable unique case id",
                    "evidence_id": "exact evidence id from the pack",
                    "evidence_anchor": "exact substring present in the stored evidence chunk",
                    "annotation": {"target": "source-grounded expected value or condition"},
                }
            ],
        },
        "metric": {
            "name": "topic_specific_metric_name",
            "direction": "higher_is_better | lower_is_better | equal_to_baseline",
            "unit": "metric unit",
            "aggregation": "mean | median | min | max",
            "baseline_value": 0.0,
            "tolerance": 0.0,
            "minimum_samples": 2,
            "uncertainty_method": "normal_95 | normal | range | none",
            "confidence_level": 0.95,
            "promotion_threshold": 0.0,
            "role": "promotion | correctness | guardrail",
        },
        "baseline_program": "complete safe Python stdlib program or empty when blocked",
        "candidate_program": "complete safe Python stdlib program or empty when blocked",
        "falsification_criteria": "rule naming the metric and numeric rejection threshold",
    }


def _lane_contract(lane_id: str) -> dict[str, Any]:
    common = {"topic_id": "topic id", "topic_title": "topic title", "lane_id": lane_id, "summary": "grounded invention analysis"}
    if lane_id == "research_problem_reframer_agent":
        return {**common, "research_question": "testable question", "why_this_is_research": "reason"}
    if lane_id == "novelty_gap_miner_agent":
        return {**common, "gaps": [], "ignored_variables": [], "unresolved_questions": []}
    if lane_id == "method_transfer_agent":
        return {
            **common,
            "method_transfer_candidates": [
                {
                    "method": "named method or reusable research pattern",
                    "source_domain": "domain where the method is established",
                    "target_domain": "specific domain or system receiving the transfer",
                    "mechanism": "what invariant mechanism is preserved across domains",
                    "how_to_try": "bounded, executable transfer experiment with concrete controls",
                    "validation": "dataset, baseline, metric, and acceptance threshold",
                    "falsification_criteria": "observation that rejects the transfer claim",
                }
            ],
            "method_patterns": [
                {
                    "name": "stable pattern name",
                    "pattern_type": "research method family",
                    "reusable_in": ["specific adjacent domain"],
                    "boundary_conditions": ["condition under which transfer should fail"],
                }
            ],
        }
    if lane_id == "experiment_designer_agent":
        return {
            **common,
            "invention_hypotheses": [
                {
                    "id": "h1",
                    "title": "bounded hypothesis title",
                    "claim": "falsifiable claim",
                    "layer": "inference",
                    "confidence": 0.5,
                    "evidence_ids": ["exact evidence IDs from the pack"],
                    "predicted_observation": "what should be observed if the claim holds",
                    "disconfirming_evidence": "what observation rejects the claim",
                }
            ],
            "experiment_blueprints": [
                {
                    "experiment_id": "e1",
                    "tier": "smoke_test | reproduction | extension",
                    "title": "bounded experiment title",
                    "target_hypothesis_ids": ["h1"],
                    "research_question_alignment": "how this experiment directly tests the accepted research question",
                    "dataset": "exact dataset, fixture, workload, or source artifact",
                    "baseline": "fixed comparison baseline",
                    "code_plan": "first runnable implementation step",
                    "evaluation_metric": "measurable outcome",
                    "compute_estimate": "hardware, time, and cost estimate",
                    "falsification_criteria": "threshold that rejects the hypothesis",
                    "steps": ["ordered executable step"],
                    "expected_artifacts": ["inspectable result artifact"],
                    "domain_execution_spec": _domain_execution_spec_contract(),
                }
            ],
        }
    if lane_id == "implementation_architect_agent":
        return {**common, "build_path": [], "components": [], "interfaces": []}
    if lane_id == "scientific_skeptic_agent":
        return {**common, "failure_modes": [], "falsifiability_review": "review"}
    if lane_id == "personal_research_advisor_agent":
        return {**common, "why_it_matters_for_user": "fit", "study_path": [], "project_seed": "seed"}
    return common


def _context_pack(
    topic: dict[str, Any],
    context: dict[str, Any],
    invention: dict[str, Any],
    *,
    accepted_prior_outputs: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "topic": topic,
        "signals": context.get("signals", [])[:12],
        "expansion": context.get("expansion", {}),
        "publications": context.get("publications", [])[:8],
        "edges": context.get("edges", [])[:10],
        "source_document_chunks": [
            {
                "document_id": row.get("document_id"),
                "title": row.get("title"),
                "source_url": row.get("source_url"),
                "chunk_index": row.get("chunk_index"),
                "text": trim_text(str(row.get("text") or ""), 1200),
            }
            for row in context.get("documents", [])[:10]
        ],
        "deterministic_invention": invention,
        "accepted_prior_outputs": accepted_prior_outputs or {},
    }


def _ai_lane_payload(
    *,
    topic: dict[str, Any],
    context: dict[str, Any],
    lane_id: str,
    fallback: dict[str, Any],
    invention: dict[str, Any],
    accepted_prior_outputs: dict[str, dict[str, Any]] | None = None,
    artifact_dir: Path,
    run_id: str,
    ai_mode: str | None,
) -> dict[str, Any]:
    task = {
        "research_problem_reframer_agent": "Reframe this signal into a concrete, falsifiable research problem. Do not summarize news.",
        "novelty_gap_miner_agent": "Find novelty gaps, ignored variables, missing baselines, and unresolved scientific questions.",
        "method_transfer_agent": "Find cross-domain method-transfer opportunities and how to test them.",
        "experiment_designer_agent": (
            "First state separately falsifiable invention hypotheses. Give every hypothesis a short local id. "
            "Every hypothesis must include a title, "
            "testable claim, exact evidence_ids from the pack, confidence or uncertainty layer, predicted "
            "observation, and disconfirming evidence. Then design 1-day, 1-week, and 1-2 month experiments. "
            "Give every experiment a local experiment_id, target_hypothesis_ids, and an explicit explanation "
            "of how it answers the accepted research question. Every experiment must name the exact "
            "dataset/fixture/workload, fixed baseline, first runnable code "
            "step, metric, compute estimate, falsification threshold, ordered steps, and inspectable artifacts."
            " For each smoke_test, also return domain_execution_spec. Mark it ready only when the exact stored "
            "evidence supports at least two frozen cases, a topic-specific metric, distinct stdlib-only Python "
            "baseline/candidate programs, and an executable falsification threshold. Each case must quote an "
            "exact evidence_anchor substring and exact evidence_id from the pack. Programs must read sys.argv[1], "
            "write metrics JSON to sys.argv[2], require no network or secrets, and emit the declared metric. "
            "Otherwise set status=blocked with a precise evidence/code/data blocker; never substitute the "
            "generic evidence-integrity canary."
        ),
        "implementation_architect_agent": "Turn the research idea into an implementation architecture with components and interfaces.",
        "scientific_skeptic_agent": "Audit whether the idea is innovative, testable, and falsifiable rather than template prose.",
        "personal_research_advisor_agent": "Map the idea to the user's research, learning, StudyOS, and project backlog.",
    }[lane_id]
    task = (
        f"{task} Build on the accepted prior lane outputs in order; preserve their research question, "
        "named hypotheses, and evidence boundaries unless you explicitly identify and repair a contradiction."
    )
    payload = run_quality_checked_ai_agent(
        agent_id=lane_id,
        task=task,
        evidence_pack={
            "fallback": fallback,
            **_context_pack(
                topic,
                context,
                invention,
                accepted_prior_outputs=accepted_prior_outputs,
            ),
        },
        output_contract=_lane_contract(lane_id),
        artifact_dir=artifact_dir,
        run_id=run_id,
        mode=ai_mode,
        fallback=fallback,
        timeout=120,
        max_attempts=3,
        min_total_text_chars=750,
        semantic_review=lane_id in SEMANTIC_REVIEW_LANES,
        allow_dispatch=False,
    )
    payload.setdefault("topic_id", topic["id"])
    payload.setdefault("topic_title", topic["title"])
    payload["lane_id"] = lane_id
    return payload


def _synthesis_contract() -> dict[str, Any]:
    return {
        "topic_id": "topic id",
        "topic_title": "topic title",
        "summary": "coherent research-invention synthesis",
        "research_problem_reframe": {
            "research_question": "one concrete falsifiable question",
            "why_this_is_research": "why this question matters scientifically",
        },
        "novelty_gap_map": {
            "gaps": ["specific unsolved gap"],
            "ignored_variables": ["specific confounder or ignored variable"],
            "unresolved_questions": ["bounded unresolved question"],
        },
        "method_transfer_candidates": [
            {
                "method": "method",
                "target_domain": "target domain",
                "how_to_try": "concrete transfer experiment",
            }
        ],
        "invention_hypotheses": [
            {
                "id": "h1",
                "title": "hypothesis title",
                "claim": "falsifiable claim",
                "layer": "inference",
                "confidence": 0.5,
                "evidence_ids": ["exact evidence id"],
                "predicted_observation": "predicted observation",
                "disconfirming_evidence": "observation that rejects the claim",
            }
        ],
        "experiment_blueprints": [
            {
                "experiment_id": "e1",
                "tier": "smoke_test | reproduction | extension",
                "title": "experiment title",
                "target_hypothesis_ids": ["h1"],
                "research_question_alignment": "how this experiment directly answers the research question",
                "dataset": "exact data, fixture, or workload",
                "baseline": "fixed comparison baseline",
                "code_plan": "first runnable implementation step",
                "evaluation_metric": "measurable outcome",
                "compute_estimate": "hardware, time, and cost estimate",
                "falsification_criteria": "threshold that rejects the hypothesis",
                "steps": ["ordered executable step"],
                "expected_artifacts": ["inspectable result artifact"],
                "domain_execution_spec": _domain_execution_spec_contract(),
            }
        ],
        "implementation_architecture": {
            "build_path": ["ordered build step"],
            "components": ["component"],
            "interfaces": ["interface"],
            "supports_experiment_ids": ["e1"],
        },
        "personal_research_fit": {
            "why_it_matters_for_user": "specific fit",
            "study_path": ["prerequisite"],
            "project_seed": "concrete project seed",
        },
        "failure_modes": [{"mode": "failure mode", "test": "how to expose it"}],
        "method_patterns": [],
        "coherence_review": {
            "status": "pass | blocked",
            "alignment_summary": "why question, hypotheses, experiments, and architecture form one chain",
            "unresolved_mismatches": [],
        },
    }


def _synthesis_lane_views(
    accepted_lane_outputs: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Keep lane provenance without duplicating the merged invention payload."""

    views: dict[str, dict[str, Any]] = {}
    for lane_id, payload in accepted_lane_outputs.items():
        view: dict[str, Any] = {
            "lane_id": lane_id,
            "summary": trim_text(str(payload.get("summary") or ""), 4000),
        }
        if lane_id == "research_problem_reframer_agent":
            question = trim_text(str(payload.get("research_question") or ""), 2000)
            if question:
                view["research_question"] = question
        elif lane_id == "experiment_designer_agent":
            relation_outline: list[dict[str, Any]] = []
            for raw in payload.get("experiment_blueprints") or []:
                if not isinstance(raw, dict):
                    continue
                relation_outline.append(
                    {
                        "experiment_id": str(raw.get("experiment_id") or raw.get("id") or ""),
                        "target_hypothesis_ids": [
                            str(item)
                            for item in raw.get("target_hypothesis_ids") or []
                            if str(item).strip()
                        ],
                        "title": trim_text(str(raw.get("title") or ""), 500),
                    }
                )
            view["relation_outline"] = relation_outline[:12]
        elif lane_id == "scientific_skeptic_agent":
            review = trim_text(str(payload.get("falsifiability_review") or ""), 6000)
            if review:
                view["falsifiability_review"] = review
        views[lane_id] = view
    return views


def _ai_synthesis_payload(
    *,
    topic: dict[str, Any],
    context: dict[str, Any],
    accepted_lane_outputs: dict[str, dict[str, Any]],
    candidate_invention: dict[str, Any],
    artifact_dir: Path,
    run_id: str,
    ai_mode: str | None,
) -> dict[str, Any]:
    task = (
        "Reconcile the accepted research-invention lanes into one internally coherent research program. "
        "Do not concatenate lane prose. Preserve evidence boundaries, choose one primary research question, "
        "give every hypothesis a local id, bind every experiment to one or more hypothesis ids, explain how "
        "each experiment answers the primary question, and bind the implementation architecture to experiment "
        "ids. Preserve each smoke test's domain_execution_spec only when its cases are exact evidence-bound "
        "records and its baseline, candidate, metric, and executable falsification rule test the same named "
        "hypothesis. Mark the spec blocked when source code, data, labels, or method details are missing; never "
        "replace a domain test with the generic evidence-integrity canary. Reject or repair any experiment that "
        "tests a different problem. A blocked domain_execution_spec does not by itself make the research program "
        "incoherent: use pass_with_caveats when the question, hypotheses, and experiments form one falsifiable "
        "chain but execution still needs source code, data, labels, or method details. Return status=blocked in "
        "coherence_review only when the evidence cannot support that conceptual chain at all. Missing source "
        "artifacts already represented by blocked domain_execution_spec fields are follow-up exploration work, "
        "not synthesis-acceptance blockers; reserve semantic blockers for internal incoherence, unsupported "
        "claims, or broken hypothesis-to-experiment links."
    )
    return run_quality_checked_ai_agent(
        agent_id=RESEARCH_INVENTION_SYNTHESIS_AGENT,
        task=task,
        evidence_pack=_context_pack(
            topic,
            context,
            candidate_invention,
            accepted_prior_outputs=_synthesis_lane_views(accepted_lane_outputs),
        ),
        output_contract=_synthesis_contract(),
        artifact_dir=artifact_dir,
        run_id=run_id,
        mode=ai_mode,
        fallback=candidate_invention,
        timeout=180,
        max_attempts=3,
        min_total_text_chars=1800,
        semantic_review=True,
        allow_dispatch=False,
    )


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
    path = out_dir / f"{topic_id}.{lane_id}.research-invention.json"
    write_json(path, payload)
    artifact_id = _artifact_id(analysis_run_id, topic_id, lane_id)
    now = utc_now()
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type,
           size_bytes, created_at, raw_json)
        VALUES (?, ?, NULL, 'research_invention_lane_json', ?, NULL, 'application/json', ?, ?, ?)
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


def _merge_lane_outputs(base: dict[str, Any], lane_payloads: dict[str, dict[str, Any]]) -> dict[str, Any]:
    merged = dict(base)
    for lane_id, payload in lane_payloads.items():
        if lane_id == "research_problem_reframer_agent":
            merged["research_problem_reframe"] = {
                **merged.get("research_problem_reframe", {}),
                **{key: value for key, value in payload.items() if key in {"domain", "research_question", "why_this_is_research", "not_a_news_summary"}},
            }
        elif lane_id == "novelty_gap_miner_agent":
            merged["novelty_gap_map"] = {
                **merged.get("novelty_gap_map", {}),
                **{key: value for key, value in payload.items() if key in {"gaps", "ignored_variables", "unresolved_questions"}},
            }
        elif lane_id == "method_transfer_agent" and payload.get("method_transfer_candidates"):
            merged["method_transfer_candidates"] = payload["method_transfer_candidates"]
            if payload.get("method_patterns"):
                merged["method_patterns"] = payload["method_patterns"]
        elif lane_id == "experiment_designer_agent" and payload.get("experiment_blueprints"):
            merged["experiment_blueprints"] = payload["experiment_blueprints"]
            if payload.get("invention_hypotheses"):
                merged["invention_hypotheses"] = payload["invention_hypotheses"]
        elif lane_id == "implementation_architect_agent":
            merged["implementation_architecture"] = {
                **merged.get("implementation_architecture", {}),
                **{key: value for key, value in payload.items() if key in {"build_path", "components", "interfaces"}},
            }
        elif lane_id == "scientific_skeptic_agent" and payload.get("failure_modes"):
            merged["failure_modes"] = payload["failure_modes"]
        elif lane_id == "personal_research_advisor_agent":
            merged["personal_research_fit"] = {
                **merged.get("personal_research_fit", {}),
                **{key: value for key, value in payload.items() if key in {"why_it_matters_for_user", "study_path", "project_seed"}},
            }
    return merged


def _normalize_invention_relations(
    topic_id: str,
    invention: dict[str, Any],
) -> dict[str, Any]:
    """Replace model-local relation ids with deterministic cross-run ids."""

    normalized = copy.deepcopy(invention)
    hypothesis_aliases: dict[str, str] = {}
    hypotheses: list[dict[str, Any]] = []
    for index, raw in enumerate(normalized.get("invention_hypotheses") or [], start=1):
        if not isinstance(raw, dict):
            continue
        item = dict(raw)
        local_id = str(item.get("id") or item.get("hypothesis_id") or f"h{index}").strip()
        title = str(item.get("title") or item.get("name") or "").strip()
        claim = str(item.get("claim") or item.get("testable_claim") or item.get("hypothesis") or "").strip()
        stable_id = f"research_hypothesis_{_digest(topic_id, title, claim)}"
        hypothesis_aliases[local_id] = stable_id
        hypothesis_aliases[stable_id] = stable_id
        item["source_hypothesis_id"] = local_id
        item["id"] = stable_id
        hypotheses.append(item)
    normalized["invention_hypotheses"] = hypotheses

    experiment_aliases: dict[str, str] = {}
    blueprints: list[dict[str, Any]] = []
    for index, raw in enumerate(normalized.get("experiment_blueprints") or [], start=1):
        if not isinstance(raw, dict):
            continue
        item = dict(raw)
        local_id = str(item.get("experiment_id") or item.get("id") or f"e{index}").strip()
        tier = str(item.get("tier") or "candidate").strip()
        title = str(item.get("title") or item.get("name") or "").strip()
        stable_id = f"research_experiment_{_digest(topic_id, tier, title)}"
        experiment_aliases[local_id] = stable_id
        experiment_aliases[stable_id] = stable_id
        raw_targets = item.get("target_hypothesis_ids")
        if not isinstance(raw_targets, list):
            raw_targets = []
        item["source_experiment_id"] = local_id
        item["id"] = stable_id
        item["target_hypothesis_ids"] = [
            hypothesis_aliases.get(str(target).strip(), str(target).strip())
            for target in raw_targets
            if str(target).strip()
        ]
        if not isinstance(item.get("domain_execution_spec"), dict):
            item["domain_execution_spec"] = {
                "status": "blocked",
                "blocker": "domain_execution_spec_not_generated",
                "hypothesis_statement": "",
                "evidence_ids": [],
                "dataset": {},
                "metric": {},
                "baseline_program": "",
                "candidate_program": "",
                "falsification_criteria": str(
                    item.get("falsification_criteria") or ""
                ),
            }
        blueprints.append(item)
    normalized["experiment_blueprints"] = blueprints

    architecture = normalized.get("implementation_architecture")
    if isinstance(architecture, dict):
        architecture = dict(architecture)
        raw_experiment_ids = architecture.get("supports_experiment_ids")
        if not isinstance(raw_experiment_ids, list):
            raw_experiment_ids = []
        architecture["supports_experiment_ids"] = [
            experiment_aliases.get(str(item).strip(), str(item).strip())
            for item in raw_experiment_ids
            if str(item).strip()
        ]
        normalized["implementation_architecture"] = architecture

    experiments_by_hypothesis: dict[str, list[str]] = {
        str(item["id"]): [] for item in hypotheses
    }
    for blueprint in blueprints:
        experiment_id = str(blueprint["id"])
        for hypothesis_id in blueprint.get("target_hypothesis_ids") or []:
            if hypothesis_id in experiments_by_hypothesis:
                experiments_by_hypothesis[hypothesis_id].append(experiment_id)
    normalized["hypothesis_to_experiment_map"] = [
        {
            "hypothesis_id": hypothesis_id,
            "experiment_ids": experiment_ids,
        }
        for hypothesis_id, experiment_ids in experiments_by_hypothesis.items()
    ]
    return normalized


def _live_ai_required(ai_mode: str | None) -> bool:
    return str(ai_mode or "").strip().lower() not in {"", "0", "false", "no", "off", "none"}


def _empty_formal_invention(topic: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    return {
        "topic_id": topic["id"],
        "topic_title": topic["title"],
        "research_problem_reframe": {},
        "novelty_gap_map": {},
        "method_transfer_candidates": [],
        "invention_hypotheses": [],
        "experiment_blueprints": [],
        "implementation_architecture": {},
        "personal_research_fit": {},
        "failure_modes": [],
        "next_build_tasks": [],
        "next_exploration_tasks": [],
        "method_patterns": [],
        "innovation_score": 0.0,
        "evidence_ids": _source_event_ids(context),
    }


def _compile_next_build_tasks(invention: dict[str, Any]) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    for index, blueprint in enumerate(invention.get("experiment_blueprints", []), start=1):
        if not isinstance(blueprint, dict):
            continue
        tasks.append(
            {
                "task_type": "compile_experiment_blueprint",
                "title": str(blueprint.get("title") or f"Experiment blueprint {index}"),
                "tier": str(blueprint.get("tier") or "candidate"),
                "status": "candidate",
                "source": "accepted_experiment_designer_agent",
            }
        )
    architecture = invention.get("implementation_architecture")
    if isinstance(architecture, dict) and architecture.get("build_path"):
        tasks.append(
            {
                "task_type": "implement_research_architecture",
                "title": f"Implement architecture for {invention.get('topic_title') or invention.get('topic_id')}",
                "status": "candidate",
                "source": "accepted_implementation_architect_agent",
            }
        )
    return tasks


def _candidate_content_blockers(
    invention: dict[str, Any],
    *,
    require_coherence: bool = True,
) -> list[str]:
    blockers: list[str] = []
    reframe = invention.get("research_problem_reframe")
    if not isinstance(reframe, dict) or not reframe.get("research_question"):
        blockers.append("missing_research_question")
    gaps = invention.get("novelty_gap_map")
    if not isinstance(gaps, dict) or not gaps.get("gaps"):
        blockers.append("missing_novelty_gaps")
    if not invention.get("method_transfer_candidates"):
        blockers.append("missing_method_transfer_candidates")
    if not invention.get("invention_hypotheses"):
        blockers.append("missing_invention_hypotheses")
    if not invention.get("experiment_blueprints"):
        blockers.append("missing_experiment_blueprints")
    architecture = invention.get("implementation_architecture")
    if not isinstance(architecture, dict) or not architecture.get("build_path"):
        blockers.append("missing_implementation_build_path")
    if not require_coherence:
        return blockers

    hypotheses = [
        item
        for item in invention.get("invention_hypotheses") or []
        if isinstance(item, dict)
    ]
    hypothesis_ids = {
        str(item.get("id") or "").strip()
        for item in hypotheses
        if str(item.get("id") or "").strip()
    }
    blueprints = [
        item
        for item in invention.get("experiment_blueprints") or []
        if isinstance(item, dict)
    ]
    experiment_ids = {
        str(item.get("id") or "").strip()
        for item in blueprints
        if str(item.get("id") or "").strip()
    }
    linked_hypotheses: set[str] = set()
    for blueprint in blueprints:
        targets = [
            str(item).strip()
            for item in blueprint.get("target_hypothesis_ids") or []
            if str(item).strip()
        ]
        if not targets:
            blockers.append("experiment_missing_target_hypothesis")
        for target in targets:
            if target not in hypothesis_ids:
                blockers.append(f"unknown_target_hypothesis_id:{target}")
            else:
                linked_hypotheses.add(target)
        if not str(blueprint.get("research_question_alignment") or "").strip():
            blockers.append("experiment_missing_research_question_alignment")
    for hypothesis_id in hypothesis_ids - linked_hypotheses:
        blockers.append(f"hypothesis_without_experiment:{hypothesis_id}")

    if isinstance(architecture, dict):
        architecture_experiments = [
            str(item).strip()
            for item in architecture.get("supports_experiment_ids") or []
            if str(item).strip()
        ]
        if not architecture_experiments:
            blockers.append("implementation_missing_experiment_links")
        for experiment_id in architecture_experiments:
            if experiment_id not in experiment_ids:
                blockers.append(f"unknown_architecture_experiment_id:{experiment_id}")

    coherence = invention.get("coherence_review")
    if not isinstance(coherence, dict):
        blockers.append("missing_coherence_review")
    else:
        if str(coherence.get("status") or "").strip().lower() not in {"pass", "pass_with_caveats"}:
            blockers.append("coherence_review_not_passed")
        if not str(coherence.get("alignment_summary") or "").strip():
            blockers.append("missing_coherence_alignment_summary")
    return blockers


def _assemble_formal_invention(
    *,
    topic: dict[str, Any],
    context: dict[str, Any],
    lane_payloads: dict[str, dict[str, Any]],
    lane_acceptance: dict[str, dict[str, Any]],
) -> tuple[dict[str, Any], list[str]]:
    accepted_payloads = {
        lane_id: payload
        for lane_id, payload in lane_payloads.items()
        if lane_acceptance.get(lane_id, {}).get("accepted")
    }
    invention = _merge_lane_outputs(_empty_formal_invention(topic, context), accepted_payloads)
    accepted_lanes = sorted(accepted_payloads)
    missing_core_lanes = [lane for lane in CORE_RESEARCH_INVENTION_LANES if lane not in accepted_payloads]
    missing_optional_lanes = [lane for lane in OPTIONAL_RESEARCH_INVENTION_LANES if lane not in accepted_payloads]
    content_blockers = _candidate_content_blockers(
        invention,
        require_coherence=False,
    )
    completeness = len(accepted_lanes) / max(1, len(RESEARCH_INVENTION_LANES))
    invention["innovation_score"] = round(0.55 + 0.4 * completeness, 4)
    invention["next_build_tasks"] = _compile_next_build_tasks(invention)
    invention["_formal_readiness"] = {
        "status": (
            "candidate_blocked"
            if missing_core_lanes or content_blockers
            else "candidate_partial_review"
            if missing_optional_lanes
            else "candidate_ready_for_formal_review"
        ),
        "accepted_lanes": accepted_lanes,
        "missing_core_lanes": missing_core_lanes,
        "missing_optional_lanes": missing_optional_lanes,
        "content_blockers": content_blockers,
        "lane_statuses": {
            lane_id: {
                "status": item.get("status"),
                "blockers": item.get("blockers", []),
            }
            for lane_id, item in lane_acceptance.items()
        },
    }
    blockers = [f"required_core_lane_not_accepted:{lane}" for lane in missing_core_lanes]
    blockers.extend(content_blockers)
    return invention, blockers


def _persist_research_idea(conn: sqlite3.Connection, *, run_id: str, topic_id: str, invention: dict[str, Any]) -> str:
    now = utc_now()
    reframe = invention.get("research_problem_reframe", {})
    title = trim_text(str(reframe.get("research_question") or invention.get("topic_title") or "Research idea"), 260)
    idea_id = _idea_id(topic_id, title)
    conn.execute(
        """
        INSERT INTO research_ideas
          (id, topic_id, run_id, title, status, innovation_score, evidence_ids_json,
           idea_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, 'candidate', ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, title) DO UPDATE SET
          run_id=excluded.run_id,
          innovation_score=excluded.innovation_score,
          evidence_ids_json=excluded.evidence_ids_json,
          idea_json=excluded.idea_json,
          updated_at=excluded.updated_at
        """,
        (
            idea_id,
            topic_id,
            run_id,
            title,
            float(invention.get("innovation_score") or 0),
            json.dumps(invention.get("evidence_ids", []), ensure_ascii=False),
            json.dumps(invention, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    for evidence_id in invention.get("evidence_ids", [])[:12]:
        conn.execute(
            """
            INSERT INTO idea_edges
              (id, from_idea_id, to_ref_type, to_ref_id, edge_type, confidence,
               evidence_ids_json, raw_json, created_at, updated_at)
            VALUES (?, ?, 'normalized_event', ?, 'grounded_by', 0.8, ?, ?, ?, ?)
            ON CONFLICT(from_idea_id, to_ref_type, to_ref_id, edge_type) DO UPDATE SET
              confidence=excluded.confidence,
              evidence_ids_json=excluded.evidence_ids_json,
              raw_json=excluded.raw_json,
              updated_at=excluded.updated_at
            """,
            (
                _edge_id(idea_id, "normalized_event", str(evidence_id), "grounded_by"),
                idea_id,
                str(evidence_id),
                json.dumps([str(evidence_id)], ensure_ascii=False),
                json.dumps({"source": "research_invention"}, ensure_ascii=False),
                now,
                now,
            ),
        )
    return idea_id


def _persist_hypotheses(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    idea_id: str,
    hypotheses: list[dict[str, Any]],
    evidence_ids: list[str],
) -> int:
    now = utc_now()
    governed_evidence_ids = list(
        dict.fromkeys(str(item) for item in evidence_ids if str(item).strip())
    )
    governed_evidence_set = set(governed_evidence_ids)
    count = 0
    for raw_hypothesis in hypotheses:
        hypothesis = dict(raw_hypothesis)
        claim = str(
            hypothesis.get("claim")
            or hypothesis.get("testable_claim")
            or hypothesis.get("hypothesis")
            or ""
        ).strip()
        title = trim_text(
            str(hypothesis.get("title") or hypothesis.get("name") or claim),
            260,
        )
        if not title or not claim or not governed_evidence_ids:
            continue
        candidate_id = str(hypothesis.get("id") or "").strip()
        if not candidate_id.startswith("research_hypothesis_"):
            candidate_id = f"research_hypothesis_{_digest(topic_id, title, claim)}"
        existing = conn.execute(
            "SELECT id FROM research_hypotheses WHERE topic_id=? AND title=?",
            (topic_id, title),
        ).fetchone()
        hypothesis_id = str(existing[0]) if existing is not None else candidate_id
        item_evidence_ids = [
            str(item)
            for item in hypothesis.get("evidence_ids") or []
            if str(item) in governed_evidence_set
        ]
        item_evidence_ids = list(dict.fromkeys(item_evidence_ids)) or governed_evidence_ids
        try:
            confidence = float(hypothesis.get("confidence") or 0.0)
        except (TypeError, ValueError):
            confidence = 0.0
        confidence = max(0.0, min(1.0, confidence))
        hypothesis.update(
            {
                "id": hypothesis_id,
                "title": title,
                "claim": claim,
                "evidence_ids": item_evidence_ids,
            }
        )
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
                str(hypothesis.get("status") or "candidate"),
                confidence,
                json.dumps(item_evidence_ids, ensure_ascii=False),
                json.dumps(hypothesis, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        conn.execute(
            """
            INSERT INTO idea_edges
              (id, from_idea_id, to_ref_type, to_ref_id, edge_type, confidence,
               evidence_ids_json, raw_json, created_at, updated_at)
            VALUES (?, ?, 'research_hypothesis', ?, 'proposes', ?, ?, ?, ?, ?)
            ON CONFLICT(from_idea_id, to_ref_type, to_ref_id, edge_type) DO UPDATE SET
              confidence=excluded.confidence,
              evidence_ids_json=excluded.evidence_ids_json,
              raw_json=excluded.raw_json,
              updated_at=excluded.updated_at
            """,
            (
                _edge_id(idea_id, "research_hypothesis", hypothesis_id, "proposes"),
                idea_id,
                hypothesis_id,
                confidence,
                json.dumps(item_evidence_ids, ensure_ascii=False),
                json.dumps({"source": "research_invention"}, ensure_ascii=False),
                now,
                now,
            ),
        )
        count += 1
    return count


def _persist_blueprints(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    idea_id: str,
    blueprints: list[dict[str, Any]],
    evidence_ids: list[str],
) -> int:
    now = utc_now()
    count = 0
    governed_evidence_ids = list(
        dict.fromkeys(str(item) for item in evidence_ids if str(item).strip())
    )
    for blueprint in blueprints:
        blueprint = {**blueprint, "evidence_ids": governed_evidence_ids}
        tier = str(blueprint.get("tier") or "smoke_test")
        title = trim_text(str(blueprint.get("title") or f"{tier} experiment"), 260)
        if not title:
            continue
        conn.execute(
            """
            INSERT INTO experiment_blueprints
              (id, topic_id, research_idea_id, tier, experiment_type, title, status,
               dataset, code_plan, compute_estimate, evaluation_metric, falsification_criteria,
               blueprint_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(topic_id, tier, title) DO UPDATE SET
              research_idea_id=excluded.research_idea_id,
              experiment_type=excluded.experiment_type,
              status=excluded.status,
              dataset=excluded.dataset,
              code_plan=excluded.code_plan,
              compute_estimate=excluded.compute_estimate,
              evaluation_metric=excluded.evaluation_metric,
              falsification_criteria=excluded.falsification_criteria,
              blueprint_json=excluded.blueprint_json,
              updated_at=excluded.updated_at
            """,
            (
                _blueprint_id(topic_id, tier, title),
                topic_id,
                idea_id,
                tier,
                str(blueprint.get("experiment_type") or "research_experiment"),
                title,
                str(blueprint.get("status") or "candidate"),
                str(blueprint.get("dataset") or ""),
                str(blueprint.get("code_plan") or ""),
                str(blueprint.get("compute_estimate") or ""),
                str(blueprint.get("evaluation_metric") or ""),
                str(blueprint.get("falsification_criteria") or ""),
                json.dumps(blueprint, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        count += 1
    return count


def _persist_method_patterns(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    patterns: list[dict[str, Any] | str],
) -> int:
    now = utc_now()
    count = 0
    for raw_pattern in patterns:
        if isinstance(raw_pattern, str):
            pattern = {
                "name": raw_pattern,
                "description": raw_pattern,
                "pattern_type": "research_method_loop",
            }
        elif isinstance(raw_pattern, dict):
            pattern = dict(raw_pattern)
        else:
            continue
        name = trim_text(
            str(
                pattern.get("name")
                or pattern.get("title")
                or pattern.get("description")
                or ""
            ),
            180,
        )
        if not name:
            continue
        pattern["name"] = name
        conn.execute(
            """
            INSERT INTO method_patterns
              (id, name, topic_id, status, pattern_type, reusable_in_json,
               pattern_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(name, topic_id) DO UPDATE SET
              status=excluded.status,
              pattern_type=excluded.pattern_type,
              reusable_in_json=excluded.reusable_in_json,
              pattern_json=excluded.pattern_json,
              updated_at=excluded.updated_at
            """,
            (
                _pattern_id(topic_id, name),
                name,
                topic_id,
                str(pattern.get("status") or "candidate"),
                str(pattern.get("pattern_type") or "research_method_loop"),
                json.dumps(pattern.get("reusable_in", []), ensure_ascii=False),
                json.dumps(pattern, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        count += 1
    return count


def _context_privacy_scope(context: dict[str, Any]) -> str:
    if any(str(signal.get("privacy_level") or "public") != "public" for signal in context.get("signals", [])):
        return "private_local"
    return "public"


def _standard_output_routes() -> list[str]:
    return [
        "exploration.execute",
        "document_grounding.ensure",
        "topic.assign_backfill",
        "research_invention.mine",
        "daily_heavy.analyze",
        "report.generate",
    ]


def _coerce_task_dict(raw: Any) -> dict[str, Any] | None:
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str) and raw.strip():
        return {"query": raw.strip(), "rationale": "Follow-up task requested by research invention output."}
    return None


def _invention_exploration_tasks(
    *,
    topic: dict[str, Any],
    context: dict[str, Any],
    invention: dict[str, Any],
) -> list[dict[str, Any]]:
    topic_id = str(topic["id"])
    topic_title = str(topic["title"])
    evidence_ids = [str(item) for item in invention.get("evidence_ids", []) if item]
    privacy_scope = _context_privacy_scope(context)
    output_routes = _standard_output_routes()
    tasks: list[dict[str, Any]] = []

    def add_task(
        *,
        task_type: str,
        query: str,
        rationale: str,
        priority: str = "p1",
        status: str = "candidate",
        required_evidence: list[str] | None = None,
        success_criteria: list[str] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        query = trim_text(str(query or ""), 400)
        if not task_type or not query:
            return
        tasks.append(
            {
                "generated_by": "research_invention",
                "source": f"research_invention:{topic_id}",
                "topic_id": topic_id,
                "topic_title": topic_title,
                "task_type": task_type,
                "query": query,
                "rationale": trim_text(rationale, 900),
                "priority": priority,
                "status": status,
                "privacy_scope": privacy_scope,
                "evidence_ids": evidence_ids[:12],
                "required_evidence": required_evidence
                or [
                    "source document chunks",
                    "independent corroborating source",
                    "failure case or limitation",
                ],
                "success_criteria": success_criteria
                or [
                    "return new evidence ids",
                    "update topic timeline or graph",
                    "state whether the research idea should be strengthened, narrowed, or rejected",
                ],
                "output_routes": output_routes,
                **(extra or {}),
            }
        )

    if not context.get("documents"):
        add_task(
            task_type="source_document_backfill",
            query=f"{topic_title} original article paper blog source text chunks",
            rationale="Research invention ran without matching source document chunks; collect original text before final private-report synthesis.",
            priority="p0",
            required_evidence=["original article/paper/blog text", "document chunks linked to normalized event", "canonical source URL"],
            success_criteria=[
                "create source_documents and document_chunks for the topic",
                "link chunks to the originating normalized event or evidence URL",
            ],
        )

    for raw in invention.get("next_exploration_tasks", [])[:6]:
        task = _coerce_task_dict(raw)
        if not task:
            continue
        add_task(
            task_type=str(task.get("task_type") or "research_invention_followup"),
            query=str(task.get("query") or task.get("task") or task.get("title") or ""),
            rationale=str(task.get("rationale") or task.get("why") or "Close a follow-up evidence gap generated by research invention."),
            priority=str(task.get("priority") or "p1"),
            status=str(task.get("status") or "candidate"),
            required_evidence=[str(item) for item in task.get("required_evidence", []) if item]
            if isinstance(task.get("required_evidence"), list)
            else None,
            success_criteria=[str(item) for item in task.get("success_criteria", []) if item]
            if isinstance(task.get("success_criteria"), list)
            else None,
            extra={
                key: value
                for key, value in task.items()
                if key
                not in {
                    "task_type",
                    "query",
                    "task",
                    "title",
                    "rationale",
                    "why",
                    "priority",
                    "status",
                    "required_evidence",
                    "success_criteria",
                }
            },
        )

    gap_map = invention.get("novelty_gap_map", {}) if isinstance(invention.get("novelty_gap_map"), dict) else {}
    for gap in [item for item in gap_map.get("gaps", []) if item][:2]:
        add_task(
            task_type="research_invention_gap_backfill",
            query=f"{topic_title} {gap} evidence baseline critique negative result",
            rationale=f"Backfill evidence around the invention gap: {gap}",
            priority="p0",
            extra={"gap": gap},
            required_evidence=["prior work", "baseline comparison", "critique or negative result", "implementation/reproduction route"],
            success_criteria=[
                "decide whether the gap is real, already solved, or too vague",
                "attach at least one paper/code/source document if available",
            ],
        )
    for question in [item for item in gap_map.get("unresolved_questions", []) if item][:2]:
        add_task(
            task_type="research_question_probe",
            query=f"{topic_title} {question} paper code benchmark ablation",
            rationale=f"Convert unresolved question into a targeted search task: {question}",
            priority="p1",
            extra={"research_question": question},
            required_evidence=["paper or technical source", "benchmark or metric", "ablation/failure evidence"],
            success_criteria=["produce a narrower research question", "identify a cheap test or missing dataset"],
        )

    for hypothesis in [item for item in invention.get("invention_hypotheses", []) if isinstance(item, dict)][:3]:
        title = str(hypothesis.get("title") or hypothesis.get("claim") or topic_title)
        disconfirming = str(hypothesis.get("disconfirming_evidence") or "failure cases negative results ablation baseline")
        add_task(
            task_type="hypothesis_falsification_search",
            query=f"{title} {disconfirming}",
            rationale="Search specifically for evidence that would falsify or narrow a generated invention hypothesis.",
            priority="p0",
            extra={
                "hypothesis": hypothesis,
                "claim_type": str(hypothesis.get("layer") or "inference"),
                "uncertainty": 1 - float(hypothesis.get("confidence") or 0.5)
                if isinstance(hypothesis.get("confidence"), int | float)
                else None,
            },
            required_evidence=["negative result", "stronger baseline", "ablation", "alternative causal explanation"],
            success_criteria=[
                "return a falsification path or evidence that the claim survives initial checks",
                "record whether to promote, narrow, or reject the hypothesis",
            ],
        )

    seen: set[tuple[str, str]] = set()
    deduped: list[dict[str, Any]] = []
    for task in tasks:
        key = (str(task.get("task_type") or ""), str(task.get("query") or ""))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(task)
    return deduped


def _persist_exploration_tasks(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    tasks: list[dict[str, Any]],
) -> int:
    now = utc_now()
    count = 0
    for task in tasks:
        task_type = str(task.get("task_type") or "")
        query = trim_text(str(task.get("query") or ""), 400)
        if not task_type or not query:
            continue
        payload = {**task, "status": str(task.get("status") or "candidate")}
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


def run_research_invention(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    top_clusters: int = 5,
    lanes: tuple[str, ...] = RESEARCH_INVENTION_LANES,
    ai_mode: str | None = None,
    topic_ids: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    conn.row_factory = sqlite3.Row
    trace_path = artifact_dir / "research-invention.jsonl"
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
            "accepted_round_count": 0,
            "blocked_round_count": 0,
            "failed_quality_round_count": 0,
            "accepted_topic_count": 0,
            "partial_topic_count": 0,
            "fully_accepted_topic_count": 0,
            "research_idea_count": 0,
            "research_hypothesis_count": 0,
            "experiment_blueprint_count": 0,
            "method_pattern_count": 0,
            "exploration_task_count": 0,
        }
        append_jsonl(
            trace_path,
            {
                "event": "research_invention.blocked_missing_topic_scope",
                **result,
                "at": utc_now(),
            },
        )
        write_json(artifact_dir / "research-invention.json", result)
        return result
    topics = (
        select_active_topics_by_ids(conn, topic_ids)
        if topic_ids is not None
        else _select_topics(conn, limit=top_clusters, run_id=run_id)
    )
    analysis_run_id = _analysis_run_id(run_id)
    now = utc_now()
    conn.execute(
        """
        INSERT INTO analysis_runs
          (id, run_id, contract_id, status, selected_topics_json, started_at, finished_at, raw_json)
        VALUES (?, ?, 'research-invention', 'running', ?, ?, NULL, ?)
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
    conn.commit()
    round_count = 0
    resumed_round_count = 0
    accepted_round_count = 0
    blocked_round_count = 0
    failed_quality_round_count = 0
    accepted_topic_count = 0
    idea_count = 0
    hypothesis_count = 0
    blueprint_count = 0
    pattern_count = 0
    exploration_task_count = 0
    partial_topic_count = 0
    fully_accepted_topic_count = 0
    for topic in topics:
        context = _topic_context(conn, str(topic["id"]), run_id)
        invention = _fallback_invention(topic, context)
        lane_payloads: dict[str, dict[str, Any]] = {}
        lane_acceptance: dict[str, dict[str, Any]] = {}
        persisted_rounds = {
            str(row["lane_id"]): row
            for row in conn.execute(
                """
                SELECT lane_id, status, raw_json
                FROM analysis_rounds
                WHERE analysis_run_id = ? AND topic_id = ? AND round_index = 1
                """,
                (analysis_run_id, str(topic["id"])),
            ).fetchall()
        }
        for lane_id in lanes:
            accepted_prior_outputs = {
                prior_lane_id: prior_payload
                for prior_lane_id, prior_payload in lane_payloads.items()
                if lane_acceptance.get(prior_lane_id, {}).get("accepted")
            }
            context_digest = _lane_context_digest(context, accepted_prior_outputs)
            persisted = persisted_rounds.get(lane_id)
            if persisted is not None:
                persisted_payload = _loads(str(persisted["raw_json"] or ""))
                persisted_acceptance = classify_formal_agent_output(
                    persisted_payload,
                    require_live_ai=str(ai_mode or "").strip().lower()
                    not in {"", "0", "false", "no", "off", "none"},
                    require_semantic_review=(
                        str(ai_mode or "").strip().lower() == "dynamic"
                        and lane_id in SEMANTIC_REVIEW_LANES
                    ),
                )
                checkpoint_matches = (
                    str(persisted_payload.get("_context_digest") or "")
                    == context_digest
                )
                if checkpoint_matches and persisted_acceptance["accepted"]:
                    lane_payloads[lane_id] = persisted_payload
                    lane_acceptance[lane_id] = persisted_acceptance
                    round_count += 1
                    resumed_round_count += 1
                    accepted_round_count += 1
                    append_jsonl(
                        trace_path,
                        {
                            "event": "research_invention.lane_resumed",
                            "topic_id": topic["id"],
                            "lane_id": lane_id,
                            "status": "completed",
                            "context_digest": context_digest,
                            "at": utc_now(),
                        },
                    )
                    continue
                append_jsonl(
                    trace_path,
                    {
                        "event": "research_invention.lane_checkpoint_invalidated",
                        "topic_id": topic["id"],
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
            fallback = _lane_payload(topic, context, lane_id, invention)
            payload = _ai_lane_payload(
                topic=topic,
                context=context,
                lane_id=lane_id,
                fallback=fallback,
                invention=invention,
                accepted_prior_outputs=accepted_prior_outputs,
                artifact_dir=artifact_dir,
                run_id=run_id,
                ai_mode=ai_mode,
            )
            payload["_context_digest"] = context_digest
            lane_payloads[lane_id] = payload
            acceptance = classify_formal_agent_output(
                payload,
                require_live_ai=str(ai_mode or "").strip().lower() not in {"", "0", "false", "no", "off", "none"},
                require_semantic_review=(
                    str(ai_mode or "").strip().lower() == "dynamic"
                    and lane_id in SEMANTIC_REVIEW_LANES
                ),
            )
            lane_acceptance[lane_id] = acceptance
            artifact_id = _write_lane_artifact(
                conn,
                run_id=run_id,
                artifact_dir=artifact_dir,
                analysis_run_id=analysis_run_id,
                topic_id=str(topic["id"]),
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
                    _round_id(analysis_run_id, str(topic["id"]), lane_id),
                    analysis_run_id,
                    topic["id"],
                    lane_id,
                    acceptance["status"],
                    artifact_id,
                    str(payload.get("summary") or ""),
                    json.dumps(payload, ensure_ascii=False, sort_keys=True),
                    utc_now(),
                ),
            )
            round_count += 1
            if acceptance["accepted"]:
                accepted_round_count += 1
            elif acceptance["status"] == "blocked_model_unavailable":
                blocked_round_count += 1
            else:
                failed_quality_round_count += 1
            conn.commit()
        all_lanes_accepted = all(item.get("accepted") for item in lane_acceptance.values())
        candidate_blockers: list[str] = []
        synthesis_required = (
            _live_ai_required(ai_mode)
            and all_lanes_accepted
            and set(RESEARCH_INVENTION_LANES).issubset(set(lanes))
        )
        synthesis_accepted = not synthesis_required
        if _live_ai_required(ai_mode):
            invention, candidate_blockers = _assemble_formal_invention(
                topic=topic,
                context=context,
                lane_payloads=lane_payloads,
                lane_acceptance=lane_acceptance,
            )
            if synthesis_required and not candidate_blockers:
                accepted_lane_outputs = {
                    lane_id: lane_payloads[lane_id]
                    for lane_id in lanes
                    if lane_acceptance.get(lane_id, {}).get("accepted")
                }
                synthesis_digest = _lane_context_digest(
                    context,
                    accepted_lane_outputs,
                )
                synthesis_payload: dict[str, Any] | None = None
                synthesis_acceptance: dict[str, Any] | None = None
                persisted_synthesis = persisted_rounds.get(
                    RESEARCH_INVENTION_SYNTHESIS_AGENT
                )
                if persisted_synthesis is not None:
                    candidate_payload = _loads(
                        str(persisted_synthesis["raw_json"] or "")
                    )
                    candidate_acceptance = classify_formal_agent_output(
                        candidate_payload,
                        require_live_ai=True,
                        require_semantic_review=True,
                    )
                    if (
                        str(candidate_payload.get("_context_digest") or "")
                        == synthesis_digest
                        and candidate_acceptance["accepted"]
                    ):
                        synthesis_payload = candidate_payload
                        synthesis_acceptance = candidate_acceptance
                        round_count += 1
                        resumed_round_count += 1
                        accepted_round_count += 1
                        append_jsonl(
                            trace_path,
                            {
                                "event": "research_invention.synthesis_resumed",
                                "topic_id": topic["id"],
                                "lane_id": RESEARCH_INVENTION_SYNTHESIS_AGENT,
                                "context_digest": synthesis_digest,
                                "at": utc_now(),
                            },
                        )
                if synthesis_payload is None:
                    synthesis_payload = _ai_synthesis_payload(
                        topic=topic,
                        context=context,
                        accepted_lane_outputs=accepted_lane_outputs,
                        candidate_invention=invention,
                        artifact_dir=artifact_dir,
                        run_id=run_id,
                        ai_mode=ai_mode,
                    )
                    synthesis_payload["_context_digest"] = synthesis_digest
                    synthesis_acceptance = classify_formal_agent_output(
                        synthesis_payload,
                        require_live_ai=True,
                        require_semantic_review=True,
                    )
                    synthesis_artifact_id = _write_lane_artifact(
                        conn,
                        run_id=run_id,
                        artifact_dir=artifact_dir,
                        analysis_run_id=analysis_run_id,
                        topic_id=str(topic["id"]),
                        lane_id=RESEARCH_INVENTION_SYNTHESIS_AGENT,
                        payload=synthesis_payload,
                    )
                    conn.execute(
                        """
                        INSERT INTO analysis_rounds
                          (id, analysis_run_id, topic_id, lane_id, round_index, status,
                           artifact_id, summary, raw_json, created_at)
                        VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?)
                        ON CONFLICT(analysis_run_id, topic_id, lane_id, round_index) DO UPDATE SET
                          status=excluded.status,
                          artifact_id=excluded.artifact_id,
                          summary=excluded.summary,
                          raw_json=excluded.raw_json
                        """,
                        (
                            _round_id(
                                analysis_run_id,
                                str(topic["id"]),
                                RESEARCH_INVENTION_SYNTHESIS_AGENT,
                            ),
                            analysis_run_id,
                            topic["id"],
                            RESEARCH_INVENTION_SYNTHESIS_AGENT,
                            synthesis_acceptance["status"],
                            synthesis_artifact_id,
                            str(synthesis_payload.get("summary") or ""),
                            json.dumps(
                                synthesis_payload,
                                ensure_ascii=False,
                                sort_keys=True,
                            ),
                            utc_now(),
                        ),
                    )
                    round_count += 1
                    if synthesis_acceptance["accepted"]:
                        accepted_round_count += 1
                    elif (
                        synthesis_acceptance["status"]
                        == "blocked_model_unavailable"
                    ):
                        blocked_round_count += 1
                    else:
                        failed_quality_round_count += 1
                    conn.commit()

                assert synthesis_acceptance is not None
                synthesis_accepted = bool(synthesis_acceptance["accepted"])
                if synthesis_accepted:
                    evidence_ids = list(invention.get("evidence_ids") or [])
                    innovation_score = float(
                        invention.get("innovation_score") or 0.0
                    )
                    invention = _normalize_invention_relations(
                        str(topic["id"]),
                        synthesis_payload,
                    )
                    invention["topic_id"] = topic["id"]
                    invention["topic_title"] = topic["title"]
                    invention["evidence_ids"] = evidence_ids
                    invention["innovation_score"] = max(
                        innovation_score,
                        float(invention.get("innovation_score") or 0.0),
                    )
                    invention["next_build_tasks"] = _compile_next_build_tasks(
                        invention
                    )
                    candidate_blockers = _candidate_content_blockers(invention)
                    invention["_formal_readiness"] = {
                        "status": (
                            "candidate_blocked"
                            if candidate_blockers
                            else "candidate_ready_for_formal_review"
                        ),
                        "accepted_lanes": sorted(
                            [*accepted_lane_outputs, RESEARCH_INVENTION_SYNTHESIS_AGENT]
                        ),
                        "missing_core_lanes": [],
                        "missing_optional_lanes": [],
                        "content_blockers": candidate_blockers,
                        "synthesis": {
                            "status": synthesis_acceptance["status"],
                            "semantic_status": synthesis_acceptance.get(
                                "semantic_status"
                            ),
                        },
                        "lane_statuses": {
                            lane_id: {
                                "status": item.get("status"),
                                "blockers": item.get("blockers", []),
                            }
                            for lane_id, item in {
                                **lane_acceptance,
                                RESEARCH_INVENTION_SYNTHESIS_AGENT: synthesis_acceptance,
                            }.items()
                        },
                    }
                else:
                    candidate_blockers = [
                        "research_invention_synthesis_not_accepted",
                        *[
                            str(item)
                            for item in synthesis_acceptance.get("blockers") or []
                        ],
                    ]
        elif all_lanes_accepted:
            invention = _merge_lane_outputs(invention, lane_payloads)
            invention["_formal_readiness"] = {
                "status": "deterministic_scaffold",
                "accepted_lanes": sorted(lane_payloads),
                "missing_core_lanes": [],
                "missing_optional_lanes": [],
                "content_blockers": [],
                "lane_statuses": {
                    lane_id: {
                        "status": item.get("status"),
                        "blockers": item.get("blockers", []),
                    }
                    for lane_id, item in lane_acceptance.items()
                },
            }

        if candidate_blockers or (not _live_ai_required(ai_mode) and not all_lanes_accepted):
            append_jsonl(
                trace_path,
                {
                    "event": "research_invention.topic_blocked",
                    "topic_id": topic["id"],
                    "candidate_blockers": candidate_blockers,
                    "lane_statuses": {
                        lane_id: {
                            "status": item["status"],
                            "blockers": item["blockers"],
                        }
                        for lane_id, item in lane_acceptance.items()
                    },
                    "at": utc_now(),
                },
            )
            continue
        idea_id = _persist_research_idea(conn, run_id=run_id, topic_id=str(topic["id"]), invention=invention)
        idea_count += 1
        hypothesis_count += _persist_hypotheses(
            conn,
            topic_id=str(topic["id"]),
            idea_id=idea_id,
            hypotheses=[
                item
                for item in invention.get("invention_hypotheses", [])
                if isinstance(item, dict)
            ],
            evidence_ids=[
                str(item)
                for item in invention.get("evidence_ids", [])
                if str(item).strip()
            ],
        )
        blueprint_count += _persist_blueprints(
            conn,
            topic_id=str(topic["id"]),
            idea_id=idea_id,
            blueprints=[item for item in invention.get("experiment_blueprints", []) if isinstance(item, dict)],
            evidence_ids=[
                str(item)
                for item in invention.get("evidence_ids", [])
                if str(item).strip()
            ],
        )
        pattern_count += _persist_method_patterns(
            conn,
            topic_id=str(topic["id"]),
            patterns=[
                item
                for item in invention.get("method_patterns", [])
                if isinstance(item, (dict, str))
            ],
        )
        exploration_tasks = _invention_exploration_tasks(topic=topic, context=context, invention=invention)
        exploration_task_count += _persist_exploration_tasks(
            conn,
            topic_id=str(topic["id"]),
            tasks=exploration_tasks,
        )
        accepted_topic_count += 1
        if all_lanes_accepted and synthesis_accepted:
            fully_accepted_topic_count += 1
        else:
            partial_topic_count += 1
        append_jsonl(
            trace_path,
            {
                "event": "research_invention.topic_completed",
                "topic_id": topic["id"],
                "research_idea_id": idea_id,
                "experiment_blueprints": len(invention.get("experiment_blueprints", [])),
                "exploration_tasks": len(exploration_tasks),
                "formal_readiness": invention.get("_formal_readiness", {}),
                "at": utc_now(),
            },
        )
        conn.commit()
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
        "run_id": run_id,
        "analysis_run_id": analysis_run_id,
        "round_count": round_count,
        "resumed_round_count": resumed_round_count,
        "accepted_round_count": accepted_round_count,
        "blocked_round_count": blocked_round_count,
        "failed_quality_round_count": failed_quality_round_count,
        "accepted_topic_count": accepted_topic_count,
        "partial_topic_count": partial_topic_count,
        "fully_accepted_topic_count": fully_accepted_topic_count,
        "research_idea_count": idea_count,
        "research_hypothesis_count": hypothesis_count,
        "experiment_blueprint_count": blueprint_count,
        "method_pattern_count": pattern_count,
        "exploration_task_count": exploration_task_count,
    }
    append_jsonl(trace_path, {"event": "research_invention.completed", **result, "at": utc_now()})
    write_json(artifact_dir / "research-invention.json", result)
    return result
