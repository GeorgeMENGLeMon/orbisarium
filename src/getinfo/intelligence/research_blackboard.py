from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.utils import append_jsonl, write_json, utc_now


def _digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:size]


def _loads(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def _rows(conn: sqlite3.Connection, sql: str, params: tuple[object, ...] = ()) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute(sql, params).fetchall()]


def _counts_by_status(rows: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        status = str(row.get("status") or "unknown")
        counts[status] = counts.get(status, 0) + 1
    return counts


def _topic_source_coverage(conn: sqlite3.Connection, topic_id: str) -> dict[str, Any]:
    rows = _rows(
        conn,
        """
        SELECT
          COALESCE(s.id, te.source_id, 'unknown') AS source_id,
          COALESCE(s.type, 'unknown') AS source_type,
          COALESCE(s.platform, 'unknown') AS platform,
          te.layer
        FROM topic_evidence te
        LEFT JOIN sources s ON s.id = te.source_id
        WHERE te.topic_id = ?
          AND te.evidence_type != 'source_candidate'
        """,
        (topic_id,),
    )
    source_ids = {str(row["source_id"]) for row in rows if row.get("source_id")}
    source_types = {str(row["source_type"]) for row in rows if row.get("source_type")}
    platforms = {str(row["platform"]) for row in rows if row.get("platform")}
    commentary_count = sum(1 for row in rows if row.get("layer") in {"commentary", "private_prior"})
    gaps: list[str] = []
    if len(source_ids) < 3:
        gaps.append("too_few_distinct_sources")
    if len(source_types) < 2:
        gaps.append("too_few_source_types")
    if len(platforms) < 2:
        gaps.append("too_few_platforms")
    if rows and commentary_count / max(1, len(rows)) > 0.5:
        gaps.append("overweight_commentary_or_private_context")
    return {
        "distinct_source_count": len(source_ids),
        "distinct_source_type_count": len(source_types),
        "distinct_platform_count": len(platforms),
        "source_types": sorted(source_types),
        "platforms": sorted(platforms),
        "gaps": gaps,
    }


def _topic_document_summary(conn: sqlite3.Connection, topic_id: str) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT
          COUNT(DISTINCT sd.id) AS document_count,
          COUNT(dc.id) AS chunk_count
        FROM topic_evidence te
        LEFT JOIN source_documents sd
          ON sd.normalized_event_id = te.ref_id
          OR (te.evidence_url IS NOT NULL AND sd.source_url = te.evidence_url)
        LEFT JOIN document_chunks dc ON dc.document_id = sd.id
        WHERE te.topic_id = ?
          AND te.evidence_type != 'source_candidate'
        """,
        (topic_id,),
    ).fetchone()
    return {
        "document_count": int(row["document_count"] or 0) if row else 0,
        "chunk_count": int(row["chunk_count"] or 0) if row else 0,
    }


def _topic_item(conn: sqlite3.Connection, topic: dict[str, Any]) -> dict[str, Any]:
    topic_id = str(topic["id"])
    hypotheses = _rows(
        conn,
        """
        SELECT id, title, layer, status, confidence, evidence_ids_json, hypothesis_json, updated_at
        FROM research_hypotheses
        WHERE topic_id = ?
        ORDER BY confidence DESC, updated_at DESC
        LIMIT 5
        """,
        (topic_id,),
    )
    ideas = _rows(
        conn,
        """
        SELECT id, title, status, innovation_score, updated_at
        FROM research_ideas
        WHERE topic_id = ?
        ORDER BY innovation_score DESC, updated_at DESC
        LIMIT 5
        """,
        (topic_id,),
    )
    tasks = _rows(
        conn,
        """
        SELECT id, task_type, status, priority, privacy_scope, query, rationale, task_json, updated_at
        FROM exploration_tasks
        WHERE topic_id = ?
        ORDER BY
          CASE status WHEN 'queued' THEN 0 WHEN 'candidate' THEN 1 WHEN 'running' THEN 2 WHEN 'blocked' THEN 3 ELSE 4 END,
          CASE priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 ELSE 2 END,
          updated_at DESC
        LIMIT 12
        """,
        (topic_id,),
    )
    blueprints = _rows(
        conn,
        """
        SELECT id, tier, experiment_type, title, status, dataset, code_plan,
               evaluation_metric, falsification_criteria, updated_at
        FROM experiment_blueprints
        WHERE topic_id = ?
        ORDER BY
          CASE status WHEN 'queued' THEN 0 WHEN 'candidate' THEN 1 WHEN 'compiled_ready' THEN 2 ELSE 3 END,
          CASE tier WHEN 'smoke_test' THEN 0 WHEN 'reproduction' THEN 1 WHEN 'ablation' THEN 2 ELSE 3 END,
          updated_at DESC
        LIMIT 8
        """,
        (topic_id,),
    )
    experiments = _rows(
        conn,
        """
        SELECT er.id, er.status, er.experiment_type, er.title, er.started_at, er.finished_at,
               re.status AS evaluation_status, re.finding
        FROM experiment_runs er
        LEFT JOIN result_evaluations re ON re.experiment_run_id = er.id
        WHERE er.topic_id = ?
        ORDER BY er.started_at DESC
        LIMIT 8
        """,
        (topic_id,),
    )
    forecasts = _rows(
        conn,
        """
        SELECT id, title, status, horizon, confidence, forecast_text, updated_at
        FROM forecast_items
        WHERE topic_id = ?
        ORDER BY updated_at DESC
        LIMIT 5
        """,
        (topic_id,),
    )
    actions = _rows(
        conn,
        """
        SELECT id, action_type, status, priority, target_ref_type, target_ref_id, action_json, updated_at
        FROM research_action_items
        WHERE topic_id = ?
        ORDER BY
          CASE status WHEN 'queued' THEN 0 WHEN 'running' THEN 1 WHEN 'blocked' THEN 2 ELSE 3 END,
          CASE priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 ELSE 2 END,
          updated_at DESC
        LIMIT 8
        """,
        (topic_id,),
    )
    source_coverage = _topic_source_coverage(conn, topic_id)
    document_summary = _topic_document_summary(conn, topic_id)
    evidence_count = int(topic.get("evidence_count") or 0)
    gaps: list[str] = []
    if evidence_count < 3:
        gaps.append("insufficient_topic_evidence")
    if document_summary["chunk_count"] == 0:
        gaps.append("missing_source_document_chunks")
    if not hypotheses:
        gaps.append("missing_research_hypothesis")
    if not blueprints:
        gaps.append("missing_experiment_blueprint")
    if not experiments:
        gaps.append("missing_experiment_run")
    gaps.extend(source_coverage["gaps"])
    open_tasks = [task for task in tasks if task.get("status") in {"queued", "candidate", "running", "blocked"}]
    if not open_tasks and gaps:
        gaps.append("no_open_exploration_task_for_gaps")
    next_actions: list[dict[str, Any]] = []
    for action in actions[:3]:
        payload = _loads(str(action.get("action_json") or ""))
        next_actions.append(
            {
                "kind": "research_action",
                "id": action["id"],
                "title": payload.get("title") or action["action_type"],
                "status": action["status"],
                "priority": action["priority"],
                "target": f"{action.get('target_ref_type') or ''}:{action.get('target_ref_id') or ''}".strip(":"),
            }
        )
    for task in open_tasks[:3]:
        next_actions.append(
            {
                "kind": "exploration_task",
                "id": task["id"],
                "title": task["query"],
                "status": task["status"],
                "priority": task["priority"],
                "task_type": task["task_type"],
            }
        )
    for blueprint in blueprints[:2]:
        if blueprint.get("status") in {"candidate", "queued", "compiled_ready"}:
            next_actions.append(
                {
                    "kind": "experiment_blueprint",
                    "id": blueprint["id"],
                    "title": blueprint["title"],
                    "status": blueprint["status"],
                    "priority": "p0" if blueprint.get("tier") == "smoke_test" else "p1",
                    "task_type": blueprint["experiment_type"],
                }
            )
    if gaps:
        memory_state = "needs_more_context"
    elif open_tasks:
        memory_state = "researching"
    elif blueprints and not experiments:
        memory_state = "ready_for_experiment"
    else:
        memory_state = "ready_for_synthesis"
    return {
        "topic_id": topic_id,
        "title": topic["title"],
        "priority": topic.get("priority") or "p1",
        "activation": {
            "score": float(topic.get("activation_score") or 0),
            "state": topic.get("neuron_state") or "unmaterialized",
            "input_count": int(topic.get("input_count") or 0),
            "output_count": int(topic.get("output_count") or 0),
            "catalyst_count": int(topic.get("catalyst_count") or 0),
        },
        "memory_state": memory_state,
        "evidence_count": evidence_count,
        "source_coverage": source_coverage,
        "documents": document_summary,
        "hypotheses": hypotheses,
        "research_ideas": ideas,
        "exploration_tasks": tasks,
        "task_status_counts": _counts_by_status(tasks),
        "experiment_blueprints": blueprints,
        "experiment_runs": experiments,
        "forecasts": forecasts,
        "research_actions": actions,
        "unresolved_questions": sorted(dict.fromkeys(gaps)),
        "next_actions": next_actions[:8],
    }


def _select_topics(conn: sqlite3.Connection, *, topic_limit: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
          rt.id,
          rt.title,
          rt.priority,
          COALESCE(ne.activation_score, 0) AS activation_score,
          COALESCE(ne.state, 'unmaterialized') AS neuron_state,
          COALESCE(ne.input_count, 0) AS input_count,
          COALESCE(ne.output_count, 0) AS output_count,
          COALESCE(ne.catalyst_count, 0) AS catalyst_count,
          COUNT(te.id) AS evidence_count,
          AVG(te.strength) AS avg_strength
        FROM research_topics rt
        LEFT JOIN information_neurons ne
          ON ne.neuron_type = 'topic' AND ne.ref_id = rt.id
        LEFT JOIN topic_evidence te
          ON te.topic_id = rt.id
         AND te.evidence_type != 'source_candidate'
        WHERE rt.status = 'active'
        GROUP BY rt.id, rt.title, rt.priority, ne.activation_score, ne.state,
                 ne.input_count, ne.output_count, ne.catalyst_count
        ORDER BY
          CASE COALESCE(ne.state, '')
            WHEN 'firing' THEN 0
            WHEN 'activated' THEN 1
            WHEN 'watching' THEN 2
            ELSE 3
          END,
          COALESCE(ne.activation_score, 0) DESC,
          COUNT(te.id) DESC,
          rt.id ASC
        LIMIT ?
        """,
        (topic_limit,),
    ).fetchall()
    return [dict(row) for row in rows]


def _markdown(payload: dict[str, Any]) -> str:
    lines = [
        f"# Research Blackboard — {payload['run_id']}",
        "",
        f"Status: {payload['status']}",
        f"Topics: {payload['summary']['topic_count']}",
        f"Open questions: {payload['summary']['unresolved_question_count']}",
        f"Next actions: {payload['summary']['next_action_count']}",
        "",
        "## Topics",
        "",
    ]
    for topic in payload["topics"]:
        lines.extend(
            [
                f"### {topic['title']}",
                "",
                f"- State: `{topic['memory_state']}` · activation `{topic['activation']['state']}` · score `{topic['activation']['score']}`",
                f"- Evidence: {topic['evidence_count']} · chunks: {topic['documents']['chunk_count']} · sources: {topic['source_coverage']['distinct_source_count']}",
                f"- Open questions: {', '.join(topic['unresolved_questions']) if topic['unresolved_questions'] else 'none'}",
                "- Next actions:",
            ]
        )
        for action in topic["next_actions"][:5]:
            lines.append(f"  - `{action['kind']}` · {action['status']} · {action['title']}")
        if not topic["next_actions"]:
            lines.append("  - none")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def compile_research_blackboard(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    topic_limit: int = 20,
) -> dict[str, Any]:
    """Compile a durable research-memory board from the current runtime state."""

    conn.row_factory = sqlite3.Row
    artifact_dir.mkdir(parents=True, exist_ok=True)
    topics = [_topic_item(conn, topic) for topic in _select_topics(conn, topic_limit=topic_limit)]
    unresolved_count = sum(len(topic["unresolved_questions"]) for topic in topics)
    next_action_count = sum(len(topic["next_actions"]) for topic in topics)
    payload = {
        "schemaVersion": 1,
        "status": "pass" if topics else "no_topics",
        "run_id": run_id,
        "created_at": utc_now(),
        "topics": topics,
        "summary": {
            "topic_count": len(topics),
            "unresolved_question_count": unresolved_count,
            "next_action_count": next_action_count,
            "needs_context_count": sum(1 for topic in topics if topic["memory_state"] == "needs_more_context"),
            "ready_for_experiment_count": sum(1 for topic in topics if topic["memory_state"] == "ready_for_experiment"),
            "ready_for_synthesis_count": sum(1 for topic in topics if topic["memory_state"] == "ready_for_synthesis"),
        },
    }
    out_json = artifact_dir / "research-blackboard.json"
    out_md = artifact_dir / "research-blackboard.md"
    write_json(out_json, payload)
    out_md.write_text(_markdown(payload), encoding="utf-8")
    artifact_id = f"artifact_research_blackboard_{_digest(run_id, out_json)}"
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type,
           size_bytes, created_at, raw_json)
        VALUES (?, ?, NULL, 'research_blackboard_json', ?, NULL, 'application/json',
                ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          uri=excluded.uri,
          size_bytes=excluded.size_bytes,
          raw_json=excluded.raw_json,
          created_at=excluded.created_at
        """,
        (
            artifact_id,
            run_id,
            str(out_json),
            out_json.stat().st_size,
            utc_now(),
            json.dumps({"markdown": str(out_md), "topic_count": len(topics)}, ensure_ascii=False, sort_keys=True),
        ),
    )
    conn.commit()
    return {
        "status": payload["status"],
        "topic_count": len(topics),
        "unresolved_question_count": unresolved_count,
        "next_action_count": next_action_count,
        "artifact_path": str(out_json),
        "markdown_path": str(out_md),
    }


def _gap_task_spec(topic: dict[str, Any], gap: str) -> dict[str, Any]:
    title = str(topic.get("title") or topic.get("topic_id") or "research topic")
    priority = str(topic.get("priority") or "p1")
    if gap in {"missing_source_document_chunks", "too_few_distinct_sources", "too_few_source_types", "too_few_platforms", "insufficient_topic_evidence", "no_open_exploration_task_for_gaps"}:
        return {
            "task_type": "source_universe_gap_expansion",
            "query": f"{title} official papers code labs talks benchmarks community primary sources",
            "rationale": f"Research blackboard gap `{gap}` requires broader source coverage and source-level evidence.",
            "priority": priority,
            "privacy_scope": "public",
            "research_task_spec": {
                "provider_hints": ["brave_web", "arxiv_api", "openalex", "github_repos", "hn_algolia"],
                "evidence_expectations": ["official_source", "paper_or_preprint", "code_or_dataset", "expert_or_lab_commentary"],
                "output_routes": ["source_documents", "topic_backfill", "research_invention"],
            },
        }
    if gap == "overweight_commentary_or_private_context":
        return {
            "task_type": "public_cross_validation_search",
            "query": f"{title} official verification paper source public evidence",
            "rationale": "Reduce commentary/private-source overweight by searching for public cross-validation.",
            "priority": priority,
            "privacy_scope": "public",
            "research_task_spec": {
                "provider_hints": ["brave_web", "arxiv_api", "openalex"],
                "evidence_expectations": ["official_source", "paper_or_preprint"],
                "output_routes": ["topic_backfill", "quality_gate"],
            },
        }
    if gap == "missing_research_hypothesis":
        return {
            "task_type": "research_hypothesis_discovery",
            "query": f"{title} unresolved research questions hypotheses experiments",
            "rationale": "The topic lacks testable research hypotheses.",
            "priority": priority,
            "privacy_scope": "public",
            "research_task_spec": {
                "provider_hints": ["brave_web", "arxiv_api", "openalex"],
                "evidence_expectations": ["paper_or_preprint", "technical_blog", "benchmark_or_dataset"],
                "output_routes": ["research_invention", "hypothesis_portfolio"],
            },
        }
    if gap == "missing_experiment_blueprint":
        return {
            "task_type": "experiment_blueprint_research",
            "query": f"{title} reproduction implementation benchmark ablation dataset metrics",
            "rationale": "The topic needs executable experiment blueprints, not only analysis.",
            "priority": priority,
            "privacy_scope": "public",
            "research_task_spec": {
                "provider_hints": ["github_repos", "arxiv_api", "openalex", "brave_web"],
                "evidence_expectations": ["code_or_dataset", "paper_or_preprint", "benchmark_or_metric"],
                "output_routes": ["experiment_blueprints", "method_patterns"],
            },
        }
    if gap == "missing_experiment_run":
        return {
            "task_type": "experiment_execution_context_search",
            "query": f"{title} minimal experiment implementation baseline evaluation",
            "rationale": "The topic has not yet closed the loop into an executed or reviewed experiment.",
            "priority": priority,
            "privacy_scope": "public",
            "research_task_spec": {
                "provider_hints": ["github_repos", "brave_web"],
                "evidence_expectations": ["code_or_dataset", "implementation_note"],
                "output_routes": ["experiment_runs", "experiment_decision_loop"],
            },
        }
    return {
        "task_type": "blackboard_gap_research",
        "query": f"{title} {gap.replace('_', ' ')}",
        "rationale": f"Research blackboard unresolved question `{gap}` needs follow-up exploration.",
        "priority": priority,
        "privacy_scope": "public",
        "research_task_spec": {
            "provider_hints": ["brave_web", "arxiv_api", "openalex", "github_repos"],
            "evidence_expectations": ["source_level_evidence"],
            "output_routes": ["topic_backfill"],
        },
    }


def schedule_blackboard_exploration_tasks(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    topic_limit: int = 20,
    limit: int = 40,
) -> dict[str, Any]:
    """Materialize blackboard memory gaps as candidate exploration tasks.

    The blackboard is the system's research memory. This bridge makes that
    memory actionable without bypassing the normal exploration scheduler:
    it creates candidate public tasks, and the budgeted scheduler decides when
    to queue/execute them.
    """

    conn.row_factory = sqlite3.Row
    artifact_dir.mkdir(parents=True, exist_ok=True)
    topics = [_topic_item(conn, topic) for topic in _select_topics(conn, topic_limit=topic_limit)]
    now = utc_now()
    inserted = 0
    preserved = 0
    skipped_existing_open = 0
    task_items: list[dict[str, Any]] = []
    seen_specs: set[tuple[str, str, str]] = set()
    for topic in topics:
        topic_id = str(topic["topic_id"])
        open_existing = [
            task
            for task in topic.get("exploration_tasks", [])
            if str(task.get("status") or "") in {"candidate", "queued", "running"}
        ]
        for gap in topic.get("unresolved_questions", []):
            if inserted + preserved >= limit:
                break
            if gap == "no_open_exploration_task_for_gaps":
                continue
            if open_existing and gap not in {"missing_experiment_blueprint", "missing_experiment_run"}:
                skipped_existing_open += 1
                continue
            spec = _gap_task_spec(topic, str(gap))
            task_type = str(spec["task_type"])
            query = str(spec["query"])
            spec_key = (topic_id, task_type, query)
            if spec_key in seen_specs:
                continue
            seen_specs.add(spec_key)
            payload = {
                **spec,
                "generated_by": "research_blackboard.schedule",
                "source_blackboard_run_id": run_id,
                "source_gap": gap,
                "topic_memory_state": topic.get("memory_state"),
                "topic_activation": topic.get("activation", {}),
            }
            task_id = f"task_blackboard_{_digest(topic_id, task_type, query)}"
            before = conn.total_changes
            conn.execute(
                """
                INSERT INTO exploration_tasks
                  (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
                   query, rationale, task_json, created_at, updated_at)
                VALUES (?, ?, NULL, ?, 'candidate', ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
                  status=CASE
                    WHEN exploration_tasks.status IN ('completed', 'running', 'queued') THEN exploration_tasks.status
                    ELSE exploration_tasks.status
                  END,
                  priority=CASE
                    WHEN exploration_tasks.priority = 'p0' THEN exploration_tasks.priority
                    ELSE excluded.priority
                  END,
                  task_json=excluded.task_json,
                  updated_at=excluded.updated_at
                """,
                (
                    task_id,
                    topic_id,
                    task_type,
                    str(spec.get("priority") or "p1"),
                    str(spec.get("privacy_scope") or "public"),
                    query,
                    str(spec.get("rationale") or ""),
                    json.dumps(payload, ensure_ascii=False, sort_keys=True),
                    now,
                    now,
                ),
            )
            if conn.total_changes > before:
                inserted += 1
            else:
                preserved += 1
            task_items.append(
                {
                    "task_id": task_id,
                    "topic_id": topic_id,
                    "topic_title": topic["title"],
                    "task_type": task_type,
                    "query": query,
                    "gap": gap,
                    "priority": str(spec.get("priority") or "p1"),
                    "privacy_scope": str(spec.get("privacy_scope") or "public"),
                }
            )
        if inserted + preserved >= limit:
            break
    conn.commit()
    result = {
        "status": "pass",
        "run_id": run_id,
        "inspected_topic_count": len(topics),
        "materialized_count": len(task_items),
        "inserted_or_updated_count": inserted,
        "preserved_count": preserved,
        "skipped_existing_open_count": skipped_existing_open,
        "tasks": task_items,
    }
    write_json(artifact_dir / "research-blackboard-schedule.json", result)
    append_jsonl(
        artifact_dir / "research-blackboard-scheduler.jsonl",
        {
            "event": "research_blackboard.schedule.completed",
            "run_id": run_id,
            "materialized_count": len(task_items),
            "inserted_or_updated_count": inserted,
            "skipped_existing_open_count": skipped_existing_open,
            "at": now,
        },
    )
    return result
