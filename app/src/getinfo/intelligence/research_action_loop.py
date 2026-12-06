from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Callable

from getinfo.intelligence.ai_agents import run_quality_checked_ai_agent
from getinfo.utils import append_jsonl, utc_now, write_json


Planner = Callable[..., dict[str, Any]]
Worker = Callable[..., dict[str, Any]]

ACTION_KINDS = {
    "investigate_evidence",
    "trace_paper_lineage",
    "expand_people_graph",
    "transfer_method",
    "build_prototype",
    "run_experiment",
    "build_learning_module",
    "monitor_forecast",
    "adopt_system_method",
}

DELEGATED_ACTION_KINDS = {"investigate_evidence", "run_experiment"}
MIN_OUTPUT_CONFIDENCE = 0.65

ACTION_DEFAULTS: dict[str, dict[str, Any]] = {
    "investigate_evidence": {
        "execution_mode": "delegate_exploration",
        "expected_artifact_types": ["evidence_investigation_brief"],
        "success_criteria": ["Create a bounded search task with a falsifiable evidence target."],
        "worker_agent_id": "research_do_source_worker",
    },
    "trace_paper_lineage": {
        "execution_mode": "ai_research",
        "expected_artifact_types": ["paper_lineage_map"],
        "success_criteria": ["Identify prior work, missing lineage links, and a concrete verification route."],
        "worker_agent_id": "research_do_paper_worker",
    },
    "expand_people_graph": {
        "execution_mode": "ai_research",
        "expected_artifact_types": ["people_graph_expansion"],
        "success_criteria": ["Produce evidence-scoped people, lab, and relationship candidates without asserting unverified facts."],
        "worker_agent_id": "research_do_graph_worker",
    },
    "transfer_method": {
        "execution_mode": "ai_research",
        "expected_artifact_types": ["method_transfer_blueprint"],
        "success_criteria": ["Explain the transferable mechanism, target domain, test, failure mode, and falsifier."],
        "worker_agent_id": "research_do_invention_worker",
    },
    "build_prototype": {
        "execution_mode": "proposal_only",
        "expected_artifact_types": ["prototype_build_blueprint"],
        "success_criteria": ["Specify interfaces, smallest runnable slice, validation command, and stop condition."],
        "worker_agent_id": "research_do_build_worker",
    },
    "run_experiment": {
        "execution_mode": "delegate_experiment",
        "expected_artifact_types": ["experiment_delegation_receipt"],
        "success_criteria": ["Queue a bounded experiment with a locked baseline, metric, and falsification rule."],
        "worker_agent_id": "research_do_invention_worker",
    },
    "build_learning_module": {
        "execution_mode": "ai_research",
        "expected_artifact_types": ["learning_module"],
        "success_criteria": ["Turn the idea into prerequisites, explanations, exercises, and a project checkpoint."],
        "worker_agent_id": "research_do_learning_worker",
    },
    "monitor_forecast": {
        "execution_mode": "ai_research",
        "expected_artifact_types": ["forecast_ledger_entry"],
        "success_criteria": ["Define a dated horizon, observable triggers, falsifiers, and the next review condition."],
        "worker_agent_id": "research_do_forecast_worker",
    },
    "adopt_system_method": {
        "execution_mode": "proposal_only",
        "expected_artifact_types": ["method_adoption_blueprint"],
        "success_criteria": ["Propose one bounded system mutation with a locked metric and keep/revert gate."],
        "worker_agent_id": "research_do_build_worker",
    },
}


def _digest(*parts: object, size: int = 20) -> str:
    text = "\n".join("" if part is None else str(part) for part in parts)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:size]


def _loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return default
    return value


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_dicts(value: Any) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _as_strings(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _short(value: Any, limit: int = 500) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _artifact_slug(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9._-]+", "-", value).strip("-_").lower()
    return slug[:80] or "artifact"


def _topic_evidence_ids(conn: sqlite3.Connection, topic_id: str) -> list[str]:
    rows = conn.execute(
        """
        SELECT ref_id
        FROM topic_evidence
        WHERE topic_id = ?
        ORDER BY strength DESC, observed_at DESC, ref_id ASC
        LIMIT 80
        """,
        (topic_id,),
    ).fetchall()
    return [str(row[0]) for row in rows if row[0]]


def _research_context_pack(conn: sqlite3.Connection, *, topic: dict[str, Any]) -> dict[str, Any]:
    topic_id = str(topic["id"])
    evidence_rows = conn.execute(
        """
        SELECT te.ref_id, te.evidence_type, te.source_id, te.evidence_url, te.strength,
               te.layer, te.privacy_level, te.observed_at,
               ne.canonical_url, ne.normalized_json,
               re.title AS raw_title, re.url AS raw_url
        FROM topic_evidence te
        LEFT JOIN normalized_events ne ON ne.id=te.ref_id
        LEFT JOIN raw_events re ON re.id=ne.raw_event_id OR re.id=te.ref_id
        WHERE te.topic_id=?
        ORDER BY te.strength DESC, te.observed_at DESC, te.ref_id ASC
        LIMIT 80
        """,
        (topic_id,),
    ).fetchall()
    evidence: list[dict[str, Any]] = []
    for row in evidence_rows:
        normalized = _as_dict(_loads(row["normalized_json"], {}))
        evidence.append(
            {
                "id": row["ref_id"],
                "evidence_type": row["evidence_type"],
                "source_id": row["source_id"],
                "source_url": row["canonical_url"] or row["evidence_url"] or row["raw_url"],
                "title": normalized.get("title") or row["raw_title"],
                "summary": normalized.get("summary"),
                "strength": row["strength"],
                "layer": row["layer"],
                "privacy_level": row["privacy_level"],
                "observed_at": row["observed_at"],
            }
        )

    chunk_rows = conn.execute(
        """
        SELECT DISTINCT dc.id, dc.document_id, dc.chunk_index, dc.text, dc.content_hash,
               sd.title, sd.source_url, sd.source_type, sd.privacy_scope,
               sd.license_status, sd.extraction_method
        FROM document_chunks dc
        JOIN source_documents sd ON sd.id=dc.document_id
        WHERE sd.normalized_event_id IN (
                SELECT ref_id FROM topic_evidence WHERE topic_id=?
              )
           OR sd.raw_event_id IN (
                SELECT ref_id FROM topic_evidence WHERE topic_id=?
              )
           OR sd.source_url IN (
                SELECT evidence_url FROM topic_evidence WHERE topic_id=? AND evidence_url IS NOT NULL
              )
        ORDER BY dc.document_id ASC, dc.chunk_index ASC
        LIMIT 24
        """,
        (topic_id, topic_id, topic_id),
    ).fetchall()
    document_chunks = [dict(row) for row in chunk_rows]

    idea_row = conn.execute(
        """
        SELECT id, title, innovation_score, evidence_ids_json, idea_json, updated_at
        FROM research_ideas
        WHERE topic_id=?
        ORDER BY innovation_score DESC, updated_at DESC, id ASC
        LIMIT 1
        """,
        (topic_id,),
    ).fetchone()
    research_idea = _as_dict(_loads(idea_row["idea_json"], {})) if idea_row else {}
    if idea_row:
        research_idea = {
            **research_idea,
            "id": idea_row["id"],
            "title": idea_row["title"],
            "innovation_score": idea_row["innovation_score"],
            "updated_at": idea_row["updated_at"],
        }

    hypotheses = [
        {
            **_as_dict(_loads(row["hypothesis_json"], {})),
            "id": row["id"],
            "title": row["title"],
            "layer": row["layer"],
            "status": row["status"],
            "confidence": row["confidence"],
            "evidence_ids": _as_strings(_loads(row["evidence_ids_json"], [])),
        }
        for row in conn.execute(
            """
            SELECT id, title, layer, status, confidence, evidence_ids_json, hypothesis_json
            FROM research_hypotheses
            WHERE topic_id=?
            ORDER BY confidence DESC, updated_at DESC, id ASC
            LIMIT 16
            """,
            (topic_id,),
        ).fetchall()
    ]
    method_patterns = [
        {
            **_as_dict(_loads(row["pattern_json"], {})),
            "id": row["id"],
            "name": row["name"],
            "pattern_type": row["pattern_type"],
            "status": row["status"],
        }
        for row in conn.execute(
            """
            SELECT id, name, pattern_type, status, pattern_json
            FROM method_patterns
            WHERE topic_id=?
            ORDER BY updated_at DESC, id ASC
            LIMIT 12
            """,
            (topic_id,),
        ).fetchall()
    ]
    context_id = f"research_action_context_{_digest(topic_id, [item['id'] for item in evidence], [item['id'] for item in document_chunks], research_idea.get('id'))}"
    return {
        "context_id": context_id,
        "topic": topic,
        "evidence": evidence,
        "document_chunks": document_chunks,
        "research_idea": research_idea,
        "hypotheses": hypotheses,
        "method_patterns": method_patterns,
        "rules": {
            "fact_layers": ["fact", "commentary", "inference", "forecast", "private_prior"],
            "use_original_chunks_before_summary": True,
            "do_not_attribute_generated_claims_to_source_people": True,
            "new_actions_require_central_validation": True,
        },
    }


def _candidate(
    *,
    topic_id: str,
    idea_id: str,
    action_kind: str,
    objective: str,
    evidence_ids: list[str],
    parameters: dict[str, Any] | None = None,
    target_ref_type: str | None = None,
    target_ref_id: str | None = None,
    priority: str = "p1",
) -> dict[str, Any]:
    defaults = ACTION_DEFAULTS[action_kind]
    identity = target_ref_id or _digest(action_kind, objective, parameters or {})
    candidate_id = f"research_action_candidate_{_digest(topic_id, idea_id, action_kind, identity)}"
    return {
        "candidate_id": candidate_id,
        "action_kind": action_kind,
        "objective": _short(objective, 800),
        "evidence_ids": list(dict.fromkeys(evidence_ids)),
        "priority": priority,
        "risk_level": "low" if action_kind not in {"build_prototype", "adopt_system_method"} else "medium",
        "execution_mode": defaults["execution_mode"],
        "worker_agent_id": defaults["worker_agent_id"],
        "success_criteria": list(defaults["success_criteria"]),
        "expected_artifact_types": list(defaults["expected_artifact_types"]),
        "target_ref_type": target_ref_type or "research_action_candidate",
        "target_ref_id": target_ref_id or candidate_id,
        "parameters": parameters or {},
        "parent_action_id": None,
        "depth": 0,
    }


def compile_research_action_candidates(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
) -> list[dict[str, Any]]:
    """Compile a research-invention artifact into a broad, executable action portfolio."""

    conn.row_factory = sqlite3.Row
    row = conn.execute(
        """
        SELECT id, evidence_ids_json, idea_json
        FROM research_ideas
        WHERE topic_id = ?
        ORDER BY innovation_score DESC, updated_at DESC, id ASC
        LIMIT 1
        """,
        (topic_id,),
    ).fetchone()
    if row is None:
        return []

    idea_id = str(row["id"])
    idea = _as_dict(_loads(row["idea_json"], {}))
    evidence_ids = _as_strings(_loads(row["evidence_ids_json"], [])) or _as_strings(idea.get("evidence_ids"))
    evidence_ids = evidence_ids or _topic_evidence_ids(conn, topic_id)
    if not evidence_ids:
        return []

    candidates: list[dict[str, Any]] = []
    exploration_tasks = _as_dicts(idea.get("next_exploration_tasks"))
    for task in exploration_tasks[:3]:
        query = str(task.get("query") or task.get("title") or task.get("objective") or "").strip()
        if query:
            candidates.append(
                _candidate(
                    topic_id=topic_id,
                    idea_id=idea_id,
                    action_kind="investigate_evidence",
                    objective=str(task.get("rationale") or f"Investigate: {query}"),
                    evidence_ids=evidence_ids,
                    parameters={"query": query, "task_type": task.get("task_type") or "research_gap_search"},
                )
            )

    lineage = _as_dict(idea.get("paper_lineage"))
    if lineage:
        candidates.append(
            _candidate(
                topic_id=topic_id,
                idea_id=idea_id,
                action_kind="trace_paper_lineage",
                objective="Verify the method lineage, missing ancestors, follow-up work, code, benchmarks, and citation gaps.",
                evidence_ids=evidence_ids,
                parameters={"paper_lineage": lineage},
            )
        )

    graph_notes = _as_dict(idea.get("people_graph_notes")) or _as_dict(idea.get("lab_strategy"))
    if graph_notes:
        candidates.append(
            _candidate(
                topic_id=topic_id,
                idea_id=idea_id,
                action_kind="expand_people_graph",
                objective="Resolve the people, lab, affiliation, coauthor, and method-adoption relationships implied by this idea.",
                evidence_ids=evidence_ids,
                parameters={"graph_notes": graph_notes},
            )
        )

    for transfer in _as_dicts(idea.get("method_transfer_candidates"))[:3]:
        method = str(transfer.get("method") or transfer.get("source_method") or "the source method")
        target = str(transfer.get("target_domain") or transfer.get("target") or "a new domain")
        candidates.append(
            _candidate(
                topic_id=topic_id,
                idea_id=idea_id,
                action_kind="transfer_method",
                objective=f"Transfer {method} into {target}, then state a measurable test and falsifier.",
                evidence_ids=evidence_ids,
                parameters={"method_transfer": transfer},
            )
        )

    architecture = _as_dict(idea.get("implementation_architecture"))
    build_tasks = _as_dicts(idea.get("next_build_tasks"))
    if architecture or build_tasks:
        build = build_tasks[0] if build_tasks else {}
        candidates.append(
            _candidate(
                topic_id=topic_id,
                idea_id=idea_id,
                action_kind="build_prototype",
                objective=str(build.get("title") or "Design the smallest runnable prototype that tests this research idea."),
                evidence_ids=evidence_ids,
                parameters={"implementation_architecture": architecture, "build_task": build},
            )
        )

    blueprint_rows = conn.execute(
        """
        SELECT id, title, status, blueprint_json
        FROM experiment_blueprints
        WHERE topic_id = ? AND (research_idea_id = ? OR research_idea_id IS NULL)
        ORDER BY CASE tier WHEN 'smoke_test' THEN 0 WHEN 'reproduction' THEN 1 ELSE 2 END,
                 updated_at DESC, id ASC
        LIMIT 3
        """,
        (topic_id, idea_id),
    ).fetchall()
    if blueprint_rows:
        for blueprint in blueprint_rows:
            candidates.append(
                _candidate(
                    topic_id=topic_id,
                    idea_id=idea_id,
                    action_kind="run_experiment",
                    objective=f"Queue and execute the bounded experiment: {blueprint['title']}",
                    evidence_ids=evidence_ids,
                    parameters={"blueprint": _as_dict(_loads(blueprint["blueprint_json"], {}))},
                    target_ref_type="experiment_blueprint",
                    target_ref_id=str(blueprint["id"]),
                    priority="p0",
                )
            )
    else:
        for index, blueprint in enumerate(_as_dicts(idea.get("experiment_blueprints"))[:3]):
            title = str(blueprint.get("title") or blueprint.get("experiment_type") or f"experiment-{index + 1}")
            candidates.append(
                _candidate(
                    topic_id=topic_id,
                    idea_id=idea_id,
                    action_kind="run_experiment",
                    objective=f"Compile and queue the bounded experiment: {title}",
                    evidence_ids=evidence_ids,
                    parameters={"blueprint": blueprint},
                    priority="p0",
                )
            )

    research_fit = _as_dict(idea.get("personal_research_fit"))
    if research_fit:
        candidates.append(
            _candidate(
                topic_id=topic_id,
                idea_id=idea_id,
                action_kind="build_learning_module",
                objective="Turn this method into a learn-build-reflect module connected to the user's active research.",
                evidence_ids=evidence_ids,
                parameters={"personal_research_fit": research_fit},
            )
        )

    forecasts = _as_dicts(idea.get("forecast_watchpoints")) or _as_dicts(idea.get("forecasts"))
    for forecast in forecasts[:2]:
        statement = str(forecast.get("statement") or forecast.get("forecast") or forecast.get("title") or "")
        if statement:
            candidates.append(
                _candidate(
                    topic_id=topic_id,
                    idea_id=idea_id,
                    action_kind="monitor_forecast",
                    objective=f"Turn this claim into an observable prediction ledger: {statement}",
                    evidence_ids=evidence_ids,
                    parameters={"forecast": forecast},
                )
            )

    patterns = _as_dicts(idea.get("method_patterns"))
    for pattern in patterns[:2]:
        name = str(pattern.get("name") or pattern.get("pattern_type") or "research method")
        candidates.append(
            _candidate(
                topic_id=topic_id,
                idea_id=idea_id,
                action_kind="adopt_system_method",
                objective=f"Evaluate whether {name} should become a measured GetInformation operating primitive.",
                evidence_ids=evidence_ids,
                parameters={"method_pattern": pattern},
            )
        )

    unique: dict[str, dict[str, Any]] = {}
    for item in candidates:
        unique[item["candidate_id"]] = item
    return list(unique.values())


def _planner_contract() -> dict[str, Any]:
    return {
        "portfolio_thesis": "Why these actions jointly advance the research rather than merely summarize it.",
        "selected_candidate_ids": ["candidate id"],
        "priority_overrides": {},
        "additional_actions": [],
        "stop_conditions": ["measurable stopping condition"],
    }


def _worker_contract() -> dict[str, Any]:
    return {
        "action_id": "action id",
        "execution_summary": "what was actually produced and why it advances the topic",
        "outputs": [
            {
                "artifact_type": "one allowed artifact type",
                "title": "artifact title",
                "content": {},
                "evidence_ids": ["known evidence id"],
                "confidence": 0.8,
            }
        ],
        "new_questions": ["question exposed by the work"],
        "next_actions": [],
        "uncertainties": ["remaining uncertainty"],
        "stop_or_continue": "stop",
        "evidence_ids": ["known evidence id"],
    }


def _default_planner(
    *,
    topic: dict[str, Any],
    candidates: list[dict[str, Any]],
    context: dict[str, Any],
    run_id: str,
    artifact_dir: Path,
    ai_mode: str | None,
) -> dict[str, Any]:
    fallback = {
        "portfolio_thesis": "AI planner unavailable; no research action is allowed to claim completion.",
        "selected_candidate_ids": [item["candidate_id"] for item in candidates],
        "priority_overrides": {},
        "additional_actions": [],
        "stop_conditions": ["restore a high-reasoning AI provider"],
    }
    return run_quality_checked_ai_agent(
        agent_id="research_do_orchestrator_agent",
        task=(
            "Act as the central Do Agent for a private research institute. Select a coherent portfolio across "
            "evidence investigation, paper lineage, people graph, method transfer, prototype, experiment, learning, "
            "forecasting, and system-method adoption. Experiments are not the default or sole endpoint. Preserve known "
            "evidence ids, prefer actions that create new research objects, and set explicit stop conditions. Do not "
            "execute actions and do not invent candidate ids."
        ),
        evidence_pack={"shared_research_context": context, "action_candidates": candidates},
        output_contract=_planner_contract(),
        artifact_dir=artifact_dir / "research-actions" / "ai",
        run_id=run_id,
        mode=ai_mode,
        fallback=fallback,
        timeout=300,
        max_attempts=3,
        min_total_text_chars=650,
    )


def _default_worker(
    *,
    action: dict[str, Any],
    topic: dict[str, Any],
    context: dict[str, Any],
    run_id: str,
    artifact_dir: Path,
    ai_mode: str | None,
) -> dict[str, Any]:
    fallback = {
        "action_id": action["id"],
        "execution_summary": "AI worker unavailable; this action remains blocked.",
        "outputs": [],
        "new_questions": [],
        "next_actions": [],
        "uncertainties": ["high-reasoning provider unavailable"],
        "stop_or_continue": "stop",
        "evidence_ids": action["evidence_ids"],
    }
    return run_quality_checked_ai_agent(
        agent_id=str(action["worker_agent_id"]),
        task=(
            f"Execute the bounded research action `{action['action_kind']}`. Objective: {action['objective']} "
            "Produce the required research object, not a recommendation list or news summary. Explain the mechanism, "
            "materialize implementation details, preserve evidence ids, state uncertainties, and propose a next action "
            "only when the result exposes a concrete new branch. Do not modify production code or active configuration."
        ),
        evidence_pack={"shared_research_context": context, "research_action": action},
        output_contract=_worker_contract(),
        artifact_dir=artifact_dir / "research-actions" / "ai",
        run_id=run_id,
        mode=ai_mode,
        fallback=fallback,
        timeout=300,
        max_attempts=3,
        min_total_text_chars=700,
    )


def _ai_passed(payload: dict[str, Any]) -> bool:
    ai = _as_dict(payload.get("_ai"))
    quality = _as_dict(payload.get("_quality"))
    return (
        str(ai.get("status") or "") == "pass"
        and not bool(ai.get("fallback_used"))
        and str(quality.get("status") or "") == "pass"
    )


def _action_id(cycle_id: str, candidate: dict[str, Any]) -> str:
    return f"research_action_{_digest(cycle_id, candidate['candidate_id'])}"


def _persist_action(
    conn: sqlite3.Connection,
    *,
    cycle_id: str,
    topic_id: str,
    candidate: dict[str, Any],
    status: str,
    outcome: dict[str, Any] | None = None,
) -> dict[str, Any]:
    now = utc_now()
    action = {**candidate, "id": _action_id(cycle_id, candidate), "status": status}
    if outcome:
        action["outcome"] = outcome
    conn.execute(
        """
        INSERT INTO research_action_items
          (id, cycle_id, topic_id, action_type, status, priority, target_ref_type,
           target_ref_id, action_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(cycle_id, topic_id, action_type, target_ref_type, target_ref_id) DO UPDATE SET
          status=excluded.status,
          priority=excluded.priority,
          action_json=excluded.action_json,
          updated_at=excluded.updated_at
        """,
        (
            action["id"],
            cycle_id,
            topic_id,
            action["action_kind"],
            status,
            action.get("priority") or "p1",
            action.get("target_ref_type") or "research_action_candidate",
            action.get("target_ref_id") or action["candidate_id"],
            json.dumps(action, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    return action


def _write_action_artifact(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    action: dict[str, Any],
    artifact_type: str,
    title: str,
    content: Any,
    evidence_ids: list[str],
    confidence: float,
) -> str:
    out_dir = artifact_dir / "research-actions"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{_artifact_slug(action['id'])}.{_artifact_slug(artifact_type)}.json"
    payload = {
        "schemaVersion": 1,
        "run_id": run_id,
        "topic_id": action["topic_id"],
        "action_id": action["id"],
        "action_kind": action["action_kind"],
        "artifact_type": artifact_type,
        "title": title,
        "content": content,
        "evidence_ids": evidence_ids,
        "confidence": confidence,
        "created_at": utc_now(),
    }
    write_json(path, payload)
    artifact_id = f"artifact_research_action_{_digest(run_id, action['id'], artifact_type)}"
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type,
           size_bytes, created_at, raw_json)
        VALUES (?, ?, NULL, ?, ?, ?, 'application/json', ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          uri=excluded.uri,
          content_sha256=excluded.content_sha256,
          size_bytes=excluded.size_bytes,
          created_at=excluded.created_at,
          raw_json=excluded.raw_json
        """,
        (
            artifact_id,
            run_id,
            f"research_action_{artifact_type}",
            str(path),
            hashlib.sha256(path.read_bytes()).hexdigest(),
            path.stat().st_size,
            utc_now(),
            json.dumps(
                {"topic_id": action["topic_id"], "action_id": action["id"], "evidence_ids": evidence_ids},
                ensure_ascii=False,
                sort_keys=True,
            ),
        ),
    )
    return str(path)


def _delegate_exploration(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    action: dict[str, Any],
) -> dict[str, Any]:
    params = _as_dict(action.get("parameters"))
    query = str(params.get("query") or action["objective"]).strip()
    task_type = str(params.get("task_type") or "research_action_investigation")
    task_id = f"task_{_digest(action['topic_id'], task_type, query)}"
    now = utc_now()
    task_json = {
        "generated_by": "research_action_loop",
        "research_action_id": action["id"],
        "evidence_ids": action["evidence_ids"],
        "success_criteria": action["success_criteria"],
    }
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
           query, rationale, task_json, created_at, updated_at)
        VALUES (?, ?, NULL, ?, 'queued', ?, 'public', ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
          status=CASE WHEN exploration_tasks.status IN ('completed', 'running')
                      THEN exploration_tasks.status ELSE 'queued' END,
          priority=excluded.priority,
          rationale=excluded.rationale,
          task_json=excluded.task_json,
          updated_at=excluded.updated_at
        """,
        (
            task_id,
            action["topic_id"],
            task_type,
            action.get("priority") or "p1",
            query[:800],
            action["objective"][:1000],
            json.dumps(task_json, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    path = _write_action_artifact(
        conn,
        run_id=run_id,
        artifact_dir=artifact_dir,
        action=action,
        artifact_type="exploration_task_receipt",
        title=f"Exploration task delegated: {query}",
        content={"task_id": task_id, "query": query, "status": "queued"},
        evidence_ids=action["evidence_ids"],
        confidence=1.0,
    )
    return {"task_id": task_id, "artifact_paths": [path]}


def _delegate_experiment(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    action: dict[str, Any],
) -> dict[str, Any]:
    blueprint_id = str(action.get("target_ref_id") or "")
    if action.get("target_ref_type") == "experiment_blueprint" and blueprint_id:
        conn.execute(
            """
            UPDATE experiment_blueprints
            SET status=CASE WHEN status IN ('completed', 'running') THEN status ELSE 'queued' END,
                updated_at=?
            WHERE id=?
            """,
            (utc_now(), blueprint_id),
        )
    path = _write_action_artifact(
        conn,
        run_id=run_id,
        artifact_dir=artifact_dir,
        action=action,
        artifact_type="experiment_delegation_receipt",
        title=f"Experiment delegated: {action['objective']}",
        content={"experiment_blueprint_id": blueprint_id, "status": "queued"},
        evidence_ids=action["evidence_ids"],
        confidence=1.0,
    )
    return {"experiment_blueprint_id": blueprint_id, "artifact_paths": [path]}


def _record_forecast(conn: sqlite3.Connection, *, run_id: str, action: dict[str, Any]) -> None:
    forecast = _as_dict(_as_dict(action.get("parameters")).get("forecast"))
    if not forecast:
        return
    statement = str(forecast.get("statement") or forecast.get("forecast") or action["objective"])
    forecast_id = f"forecast_{_digest(action['topic_id'], statement)}"
    triggers = forecast.get("triggers") or forecast.get("trigger_conditions") or []
    now = utc_now()
    conn.execute(
        """
        INSERT INTO forecast_items
          (id, analysis_run_id, topic_id, title, forecast_text, trigger_conditions_json,
           horizon, confidence, status, raw_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'watching', ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          forecast_text=excluded.forecast_text,
          trigger_conditions_json=excluded.trigger_conditions_json,
          confidence=excluded.confidence,
          raw_json=excluded.raw_json,
          updated_at=excluded.updated_at
        """,
        (
            forecast_id,
            run_id,
            action["topic_id"],
            _short(statement, 260),
            statement,
            json.dumps(triggers, ensure_ascii=False),
            str(forecast.get("horizon") or "30-90 days"),
            float(forecast.get("confidence") or 0.5),
            json.dumps({"source": "research_action_loop", "action_id": action["id"]}, ensure_ascii=False),
            now,
            now,
        ),
    )


def _record_method_adoption(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    action: dict[str, Any],
    artifact_paths: list[str],
) -> None:
    pattern = _as_dict(_as_dict(action.get("parameters")).get("method_pattern"))
    name = str(pattern.get("name") or pattern.get("pattern_type") or action["objective"])
    metric_id = f"research_method_adoption:{_digest(name)}"
    now = utc_now()
    task_id = f"autoresearch_task_method_{_digest(action['topic_id'], name)}"
    task_json = {
        "schemaVersion": 1,
        "source": "research_action_loop",
        "research_action_id": action["id"],
        "method_pattern": pattern,
        "proposal_artifacts": artifact_paths,
        "guardrails": [
            "proposal_first",
            "lock_baseline_and_metric",
            "one_bounded_mutation_per_candidate",
            "keep_or_revert_from_measured_evidence",
            "no_deploy_without_human_approval",
        ],
    }
    conn.execute(
        """
        INSERT INTO recommended_autoresearch_tasks
          (id, run_id, domain, objective, status, metric_id, baseline_id,
           mutation_type, risk_level, expected_value, estimated_cost,
           required_acceptance_json, task_json, created_at, updated_at)
        VALUES (?, ?, 'system_method_adoption', ?, 'candidate', ?, NULL,
                'research_method_adoption', 'medium', 0.75, 'bounded_canary', ?, ?, ?, ?)
        ON CONFLICT(domain, metric_id, objective) DO UPDATE SET
          run_id=excluded.run_id,
          status=CASE WHEN recommended_autoresearch_tasks.status IN ('completed', 'running')
                      THEN recommended_autoresearch_tasks.status ELSE 'candidate' END,
          task_json=excluded.task_json,
          updated_at=excluded.updated_at
        """,
        (
            task_id,
            run_id,
            action["objective"],
            metric_id,
            json.dumps(action["success_criteria"], ensure_ascii=False),
            json.dumps(task_json, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )


def _validated_worker_outputs(action: dict[str, Any], payload: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    blockers: list[str] = []
    if not _ai_passed(payload):
        return [], ["worker_model_or_semantic_quality_unavailable"]
    if str(payload.get("action_id") or "") != action["id"]:
        blockers.append("worker_action_id_mismatch")
    allowed_evidence = set(action["evidence_ids"])
    payload_evidence = set(_as_strings(payload.get("evidence_ids")))
    if not payload_evidence or not payload_evidence <= allowed_evidence:
        blockers.append("worker_evidence_scope_violation")
    expected_types = set(action["expected_artifact_types"])
    outputs = _as_dicts(payload.get("outputs"))
    valid: list[dict[str, Any]] = []
    for output in outputs:
        artifact_type = str(output.get("artifact_type") or "")
        evidence_ids = _as_strings(output.get("evidence_ids"))
        confidence = float(output.get("confidence") or 0)
        content = output.get("content")
        content_size = len(json.dumps(content, ensure_ascii=False)) if content is not None else 0
        if artifact_type not in expected_types:
            blockers.append(f"unexpected_artifact_type:{artifact_type or 'missing'}")
            continue
        if not evidence_ids or not set(evidence_ids) <= allowed_evidence:
            blockers.append(f"artifact_evidence_scope_violation:{artifact_type}")
            continue
        if confidence < MIN_OUTPUT_CONFIDENCE:
            blockers.append(f"artifact_confidence_too_low:{artifact_type}")
            continue
        if content_size < 80:
            blockers.append(f"artifact_content_too_shallow:{artifact_type}")
            continue
        valid.append(output)
    if expected_types and not expected_types <= {str(item.get("artifact_type")) for item in valid}:
        blockers.append("required_artifact_missing")
    return valid, list(dict.fromkeys(blockers))


def _normalize_child_action(
    *,
    topic_id: str,
    parent: dict[str, Any],
    raw: dict[str, Any],
    known_evidence_ids: set[str],
) -> tuple[dict[str, Any] | None, str | None]:
    kind = str(raw.get("action_kind") or "")
    if kind not in ACTION_KINDS:
        return None, "unknown_action_kind"
    objective = str(raw.get("objective") or "").strip()
    if len(objective) < 20:
        return None, "missing_objective"
    evidence_ids = _as_strings(raw.get("evidence_ids"))
    if not evidence_ids or not set(evidence_ids) <= known_evidence_ids:
        return None, "evidence_scope_violation"
    defaults = ACTION_DEFAULTS[kind]
    parameters = _as_dict(raw.get("parameters"))
    candidate_id = f"research_action_candidate_{_digest(parent['id'], kind, objective, parameters)}"
    child = {
        "candidate_id": candidate_id,
        "action_kind": kind,
        "objective": _short(objective, 800),
        "evidence_ids": evidence_ids,
        "priority": str(raw.get("priority") or parent.get("priority") or "p1"),
        "risk_level": str(raw.get("risk_level") or defaults.get("risk_level") or "low"),
        "execution_mode": str(raw.get("execution_mode") or defaults["execution_mode"]),
        "worker_agent_id": defaults["worker_agent_id"],
        "success_criteria": _as_strings(raw.get("success_criteria")) or list(defaults["success_criteria"]),
        "expected_artifact_types": _as_strings(raw.get("expected_artifact_types")) or list(defaults["expected_artifact_types"]),
        "target_ref_type": "research_action_candidate",
        "target_ref_id": candidate_id,
        "parameters": parameters,
        "parent_action_id": parent["id"],
        "depth": int(parent.get("depth") or 0) + 1,
        "topic_id": topic_id,
    }
    if child["execution_mode"] != defaults["execution_mode"]:
        return None, "execution_mode_override_not_allowed"
    return child, None


def _topic_rows(conn: sqlite3.Connection, *, limit: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT rt.id, rt.title, rt.priority, rt.raw_json
        FROM research_topics rt
        WHERE rt.status='active'
          AND EXISTS (SELECT 1 FROM research_ideas ri WHERE ri.topic_id=rt.id)
        ORDER BY CASE rt.priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 ELSE 2 END,
                 rt.updated_at DESC, rt.id ASC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [dict(row) for row in rows]


def _carryover_candidates(conn: sqlite3.Connection, *, topic_id: str, limit: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT id, action_json
        FROM research_action_items
        WHERE topic_id=? AND status='queued_next_cycle'
        ORDER BY CASE priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 ELSE 2 END,
                 updated_at ASC, id ASC
        LIMIT ?
        """,
        (topic_id, limit),
    ).fetchall()
    candidates: list[dict[str, Any]] = []
    for row in rows:
        payload = _as_dict(_loads(row["action_json"], {}))
        kind = str(payload.get("action_kind") or "")
        candidate_id = str(payload.get("candidate_id") or "")
        evidence_ids = _as_strings(payload.get("evidence_ids"))
        if kind not in ACTION_KINDS or not candidate_id or not evidence_ids:
            continue
        payload.pop("id", None)
        payload.pop("status", None)
        payload.pop("outcome", None)
        payload["carried_from_action_id"] = str(row["id"])
        candidates.append(payload)
    return candidates


def research_action_context_for_topic(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    limit: int = 80,
) -> dict[str, Any]:
    """Return the latest materialized Do Agent state for downstream analysis and rendering."""

    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT id, cycle_id, action_type, status, priority, action_json, updated_at
        FROM research_action_items
        WHERE topic_id=?
        ORDER BY updated_at DESC, id DESC
        LIMIT ?
        """,
        (topic_id, max(1, limit)),
    ).fetchall()
    latest_by_candidate: dict[str, dict[str, Any]] = {}
    for row in rows:
        payload = _as_dict(_loads(row["action_json"], {}))
        candidate_id = str(payload.get("candidate_id") or row["id"])
        if candidate_id in latest_by_candidate:
            continue
        outcome = _as_dict(payload.get("outcome"))
        latest_by_candidate[candidate_id] = {
            "action_id": str(row["id"]),
            "cycle_id": str(row["cycle_id"]),
            "candidate_id": candidate_id,
            "action_kind": str(payload.get("action_kind") or row["action_type"]),
            "title": str(payload.get("title") or payload.get("objective") or row["action_type"]),
            "objective": str(payload.get("objective") or ""),
            "status": str(row["status"]),
            "priority": str(row["priority"] or payload.get("priority") or "p1"),
            "depth": int(payload.get("depth") or 0),
            "parent_action_id": str(payload.get("parent_action_id") or ""),
            "evidence_ids": _as_strings(payload.get("evidence_ids")),
            "success_criteria": _as_strings(payload.get("success_criteria")),
            "execution_summary": str(outcome.get("execution_summary") or ""),
            "artifact_paths": _as_strings(outcome.get("artifact_paths")),
            "new_questions": _as_strings(outcome.get("new_questions")),
            "uncertainties": _as_strings(outcome.get("uncertainties")),
            "blockers": _as_strings(outcome.get("blockers")),
            "updated_at": str(row["updated_at"]),
        }

    actions = list(latest_by_candidate.values())
    completed = [item for item in actions if item["status"] == "completed_validated"]
    delegated = [item for item in actions if item["status"] == "delegated"]
    active = [
        item
        for item in actions
        if item["status"] in {"running", "queued_next_cycle", "resumed"}
    ]
    blocked = [item for item in actions if item["status"].startswith("blocked")]
    return {
        "schemaVersion": 1,
        "topic_id": topic_id,
        "completed_actions": completed,
        "delegated_actions": delegated,
        "active_actions": active,
        "blocked_actions": blocked,
        "counts": {
            "completed": len(completed),
            "delegated": len(delegated),
            "active": len(active),
            "blocked": len(blocked),
        },
    }


def _resolve_cycle_id(conn: sqlite3.Connection, *, run_id: str) -> str:
    row = conn.execute(
        """
        SELECT id
        FROM research_institute_cycles
        WHERE run_id=?
        ORDER BY updated_at DESC, id ASC
        LIMIT 1
        """,
        (run_id,),
    ).fetchone()
    return str(row["id"]) if row is not None else run_id


def _record_loop_summary_artifact(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    cycle_id: str,
    path: Path,
    result: dict[str, Any],
) -> None:
    artifact_id = f"artifact_research_action_loop_{_digest(run_id, cycle_id)}"
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type,
           size_bytes, created_at, raw_json)
        VALUES (?, ?, NULL, 'research_action_loop_json', ?, ?, 'application/json', ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          uri=excluded.uri,
          content_sha256=excluded.content_sha256,
          size_bytes=excluded.size_bytes,
          created_at=excluded.created_at,
          raw_json=excluded.raw_json
        """,
        (
            artifact_id,
            run_id,
            str(path),
            hashlib.sha256(path.read_bytes()).hexdigest(),
            path.stat().st_size,
            utc_now(),
            json.dumps(
                {
                    "cycle_id": cycle_id,
                    "status": result["status"],
                    "completed_action_count": result["completed_action_count"],
                    "delegated_action_count": result["delegated_action_count"],
                    "deferred_action_count": result["deferred_action_count"],
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
        ),
    )
    cycle = conn.execute(
        "SELECT action_summary_json FROM research_institute_cycles WHERE id=?",
        (cycle_id,),
    ).fetchone()
    if cycle is not None:
        summary = _as_dict(_loads(cycle["action_summary_json"], {}))
        summary["do_agent"] = {
            key: result[key]
            for key in (
                "status",
                "planned_action_count",
                "completed_action_count",
                "delegated_action_count",
                "blocked_action_count",
                "deferred_action_count",
                "resumed_action_count",
                "recursive_action_count",
                "new_artifact_count",
            )
        }
        conn.execute(
            "UPDATE research_institute_cycles SET action_summary_json=?, updated_at=? WHERE id=?",
            (json.dumps(summary, ensure_ascii=False, sort_keys=True), utc_now(), cycle_id),
        )


def run_research_action_loop(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    topic_limit: int = 5,
    action_limit: int = 20,
    max_rounds: int = 2,
    ai_mode: str | None = "dynamic",
    planner: Planner | None = None,
    worker: Worker | None = None,
) -> dict[str, Any]:
    """Execute a bounded recursive Do Agent loop over invention-derived research actions."""

    conn.row_factory = sqlite3.Row
    artifact_dir = Path(artifact_dir)
    artifact_dir.mkdir(parents=True, exist_ok=True)
    trace_path = artifact_dir / "research-action-loop.jsonl"
    cycle_id = _resolve_cycle_id(conn, run_id=run_id)
    planner_fn = planner or _default_planner
    worker_fn = worker or _default_worker
    topics = _topic_rows(conn, limit=max(1, topic_limit))

    result: dict[str, Any] = {
        "schemaVersion": 1,
        "status": "pass",
        "run_id": run_id,
        "cycle_id": cycle_id,
        "topic_count": len(topics),
        "planned_action_count": 0,
        "completed_action_count": 0,
        "delegated_action_count": 0,
        "blocked_action_count": 0,
        "new_artifact_count": 0,
        "recursive_action_count": 0,
        "rejected_recursive_action_count": 0,
        "deferred_action_count": 0,
        "resumed_action_count": 0,
        "round_count": 0,
        "topics": [],
    }

    for topic in topics:
        topic_id = str(topic["id"])
        context = _research_context_pack(conn, topic=topic)
        carryover = _carryover_candidates(conn, topic_id=topic_id, limit=action_limit)
        compiled = compile_research_action_candidates(conn, topic_id=topic_id)
        candidate_index: dict[str, dict[str, Any]] = {}
        for item in [*carryover, *compiled]:
            # A carried action contains resume provenance that a newly compiled copy does not.
            candidate_index.setdefault(item["candidate_id"], item)
        # The orchestrator must see the full portfolio. action_limit constrains execution,
        # not the set of options from which the portfolio is chosen.
        candidates = list(candidate_index.values())
        if not candidates:
            continue
        known_evidence_ids = set(_topic_evidence_ids(conn, topic_id))
        for candidate in candidates:
            known_evidence_ids.update(candidate["evidence_ids"])
        planner_payload = planner_fn(
            topic=topic,
            candidates=candidates,
            context=context,
            run_id=run_id,
            artifact_dir=artifact_dir,
            ai_mode=ai_mode,
        )
        if not _ai_passed(planner_payload):
            blocked_candidates = candidates[:action_limit]
            for candidate in blocked_candidates:
                candidate["topic_id"] = topic_id
                _persist_action(
                    conn,
                    cycle_id=cycle_id,
                    topic_id=topic_id,
                    candidate=candidate,
                    status="blocked_model_unavailable",
                    outcome={"reason": "planner_model_or_semantic_quality_unavailable"},
                )
            result["planned_action_count"] += len(blocked_candidates)
            result["blocked_action_count"] += len(blocked_candidates)
            result["status"] = "blocked_model_unavailable"
            append_jsonl(
                trace_path,
                {"event": "research_actions.planner_blocked", "topic_id": topic_id, "at": utc_now()},
            )
            continue

        by_id = {item["candidate_id"]: item for item in candidates}
        selected_ids = _as_strings(planner_payload.get("selected_candidate_ids"))
        selected: list[dict[str, Any]] = [by_id[item_id] for item_id in selected_ids if item_id in by_id]
        for raw in _as_dicts(planner_payload.get("additional_actions")):
            seed_parent = {**candidates[0], "id": f"planner_{topic_id}"}
            child, rejection = _normalize_child_action(
                topic_id=topic_id,
                parent=seed_parent,
                raw=raw,
                known_evidence_ids=known_evidence_ids,
            )
            if child:
                selected.append(child)
            elif rejection:
                result["rejected_recursive_action_count"] += 1
        selected = selected[:action_limit]
        result["planned_action_count"] += len(selected)
        priority_overrides = _as_dict(planner_payload.get("priority_overrides"))
        for candidate in selected:
            candidate["topic_id"] = topic_id
            override = priority_overrides.get(candidate["candidate_id"])
            if override in {"p0", "p1", "p2"}:
                candidate["priority"] = override
            carried_from = str(candidate.get("carried_from_action_id") or "")
            if carried_from:
                conn.execute(
                    "UPDATE research_action_items SET status='resumed', updated_at=? WHERE id=?",
                    (utc_now(), carried_from),
                )
                result["resumed_action_count"] += 1

        pending = selected
        deferred: list[dict[str, Any]] = []
        seen_candidates = {item["candidate_id"] for item in selected}
        topic_action_budget_used = len(selected)
        topic_rounds = 0
        topic_summary = {
            "topic_id": topic_id,
            "topic_title": topic["title"],
            "portfolio_thesis": planner_payload.get("portfolio_thesis"),
            "stop_conditions": planner_payload.get("stop_conditions") or [],
            "actions": [],
        }

        while pending and topic_rounds < max(1, max_rounds):
            topic_rounds += 1
            result["round_count"] = max(result["round_count"], topic_rounds)
            current, pending = pending, []
            for candidate in current:
                action = _persist_action(
                    conn,
                    cycle_id=cycle_id,
                    topic_id=topic_id,
                    candidate=candidate,
                    status="running",
                )
                append_jsonl(
                    trace_path,
                    {
                        "event": "research_actions.started",
                        "topic_id": topic_id,
                        "action_id": action["id"],
                        "action_kind": action["action_kind"],
                        "round": topic_rounds,
                        "at": utc_now(),
                    },
                )
                if action["action_kind"] == "investigate_evidence":
                    outcome = _delegate_exploration(
                        conn, run_id=run_id, artifact_dir=artifact_dir, action=action
                    )
                    _persist_action(
                        conn,
                        cycle_id=cycle_id,
                        topic_id=topic_id,
                        candidate=candidate,
                        status="delegated",
                        outcome=outcome,
                    )
                    result["delegated_action_count"] += 1
                    result["new_artifact_count"] += len(outcome["artifact_paths"])
                    topic_summary["actions"].append({"action_id": action["id"], "status": "delegated"})
                    continue
                if action["action_kind"] == "run_experiment":
                    outcome = _delegate_experiment(
                        conn, run_id=run_id, artifact_dir=artifact_dir, action=action
                    )
                    _persist_action(
                        conn,
                        cycle_id=cycle_id,
                        topic_id=topic_id,
                        candidate=candidate,
                        status="delegated",
                        outcome=outcome,
                    )
                    result["delegated_action_count"] += 1
                    result["new_artifact_count"] += len(outcome["artifact_paths"])
                    topic_summary["actions"].append({"action_id": action["id"], "status": "delegated"})
                    continue

                worker_payload = worker_fn(
                    action=action,
                    topic=topic,
                    context=context,
                    run_id=run_id,
                    artifact_dir=artifact_dir,
                    ai_mode=ai_mode,
                )
                outputs, blockers = _validated_worker_outputs(action, worker_payload)
                if blockers:
                    _persist_action(
                        conn,
                        cycle_id=cycle_id,
                        topic_id=topic_id,
                        candidate=candidate,
                        status="blocked_quality_gate",
                        outcome={"blockers": blockers},
                    )
                    result["blocked_action_count"] += 1
                    topic_summary["actions"].append(
                        {"action_id": action["id"], "status": "blocked_quality_gate", "blockers": blockers}
                    )
                    continue

                artifact_paths: list[str] = []
                for output in outputs:
                    artifact_paths.append(
                        _write_action_artifact(
                            conn,
                            run_id=run_id,
                            artifact_dir=artifact_dir,
                            action=action,
                            artifact_type=str(output["artifact_type"]),
                            title=str(output.get("title") or action["objective"]),
                            content=output.get("content"),
                            evidence_ids=_as_strings(output.get("evidence_ids")),
                            confidence=float(output.get("confidence") or 0),
                        )
                    )
                if action["action_kind"] == "monitor_forecast":
                    _record_forecast(conn, run_id=run_id, action=action)
                if action["action_kind"] == "adopt_system_method":
                    _record_method_adoption(
                        conn, run_id=run_id, action=action, artifact_paths=artifact_paths
                    )
                outcome = {
                    "execution_summary": worker_payload.get("execution_summary"),
                    "artifact_paths": artifact_paths,
                    "new_questions": worker_payload.get("new_questions") or [],
                    "uncertainties": worker_payload.get("uncertainties") or [],
                }
                _persist_action(
                    conn,
                    cycle_id=cycle_id,
                    topic_id=topic_id,
                    candidate=candidate,
                    status="completed_validated",
                    outcome=outcome,
                )
                result["completed_action_count"] += 1
                result["new_artifact_count"] += len(artifact_paths)
                topic_summary["actions"].append(
                    {"action_id": action["id"], "status": "completed_validated", "artifacts": artifact_paths}
                )

                if str(worker_payload.get("stop_or_continue") or "stop") == "continue":
                    for raw_child in _as_dicts(worker_payload.get("next_actions")):
                        child, rejection = _normalize_child_action(
                            topic_id=topic_id,
                            parent=action,
                            raw=raw_child,
                            known_evidence_ids=known_evidence_ids,
                        )
                        if rejection:
                            result["rejected_recursive_action_count"] += 1
                            append_jsonl(
                                trace_path,
                                {
                                    "event": "research_actions.child_rejected",
                                    "topic_id": topic_id,
                                    "parent_action_id": action["id"],
                                    "reason": rejection,
                                    "at": utc_now(),
                                },
                            )
                            continue
                        if child and child["candidate_id"] not in seen_candidates:
                            seen_candidates.add(child["candidate_id"])
                            result["recursive_action_count"] += 1
                            if topic_action_budget_used >= action_limit:
                                deferred.append(child)
                                continue
                            pending.append(child)
                            topic_action_budget_used += 1

            append_jsonl(
                trace_path,
                {
                    "event": "research_actions.round_completed",
                    "topic_id": topic_id,
                    "round": topic_rounds,
                    "next_action_count": len(pending),
                    "at": utc_now(),
                },
            )
        deferred_by_id = {
            candidate["candidate_id"]: candidate for candidate in [*pending, *deferred]
        }
        for candidate in deferred_by_id.values():
            _persist_action(
                conn,
                cycle_id=cycle_id,
                topic_id=topic_id,
                candidate=candidate,
                status="queued_next_cycle",
                outcome={"reason": "round_budget_exhausted", "resume_required": True},
            )
            result["deferred_action_count"] += 1
            topic_summary["actions"].append(
                {"action_id": _action_id(cycle_id, candidate), "status": "queued_next_cycle"}
            )
        result["topics"].append(topic_summary)

    if not topics:
        result["status"] = "no_topics"
    elif result["status"] == "pass" and result["blocked_action_count"] > 0:
        result["status"] = "partial"
    result["finished_at"] = utc_now()
    result_path = artifact_dir / "research-action-loop.json"
    result["artifact_path"] = str(result_path)
    result["new_artifact_count"] += 1
    write_json(result_path, result)
    _record_loop_summary_artifact(
        conn,
        run_id=run_id,
        cycle_id=cycle_id,
        path=result_path,
        result=result,
    )
    append_jsonl(trace_path, {"event": "research_actions.completed", **{k: v for k, v in result.items() if k != "topics"}, "at": utc_now()})
    conn.commit()
    return result
