from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.collectors.common import trim_text
from getinfo.utils import append_jsonl, utc_now, write_json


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


def _json_list(raw: str | None) -> list[Any]:
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return value if isinstance(value, list) else []


def _cycle_id(run_id: str) -> str:
    return f"research_institute_cycle_{_digest(run_id)}"


def _portfolio_item_id(cycle_id: str, topic_id: str, thesis: str) -> str:
    return f"hypothesis_portfolio_{_digest(cycle_id, topic_id, thesis)}"


def _action_item_id(
    cycle_id: str,
    topic_id: str,
    action_type: str,
    target_ref_type: str | None,
    target_ref_id: str | None,
) -> str:
    return f"research_action_{_digest(cycle_id, topic_id, action_type, target_ref_type, target_ref_id)}"


def _task_id(topic_id: str, task_type: str, query: str) -> str:
    return f"task_{_digest(topic_id, task_type, query)}"


def _blueprint_id(topic_id: str, tier: str, title: str) -> str:
    return f"experiment_blueprint_{_digest(topic_id, tier, title)}"


def _artifact_id(run_id: str, cycle_id: str) -> str:
    return f"artifact_research_institute_cycle_{_digest(run_id, cycle_id)}"


def _select_topics(conn: sqlite3.Connection, *, limit: int) -> list[dict[str, Any]]:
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
          COALESCE(ne.neuron_json, '{}') AS neuron_json,
          COUNT(te.id) AS evidence_count,
          AVG(te.strength) AS avg_strength,
          SUM(CASE WHEN te.layer = 'fact' THEN 1 ELSE 0 END) AS fact_count,
          SUM(CASE WHEN te.layer = 'commentary' THEN 1 ELSE 0 END) AS commentary_count
        FROM research_topics rt
        LEFT JOIN information_neurons ne
          ON ne.neuron_type = 'topic' AND ne.ref_id = rt.id
        LEFT JOIN topic_evidence te
          ON te.topic_id = rt.id
         AND te.evidence_type != 'source_candidate'
        WHERE rt.status = 'active'
        GROUP BY rt.id, rt.title, rt.priority, ne.activation_score, ne.state,
                 ne.input_count, ne.output_count, ne.catalyst_count, ne.neuron_json
        ORDER BY
          CASE COALESCE(ne.state, '')
            WHEN 'firing' THEN 0
            WHEN 'activated' THEN 1
            WHEN 'watching' THEN 2
            ELSE 3
          END,
          COALESCE(ne.activation_score, 0) DESC,
          COALESCE(AVG(te.strength), 0) DESC,
          COUNT(te.id) DESC,
          rt.id ASC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [dict(row) for row in rows]


def _topic_bundle(conn: sqlite3.Connection, topic_id: str) -> dict[str, Any]:
    hypotheses = [
        dict(row)
        for row in conn.execute(
            """
            SELECT *
            FROM research_hypotheses
            WHERE topic_id = ?
            ORDER BY confidence DESC, updated_at DESC
            LIMIT 12
            """,
            (topic_id,),
        ).fetchall()
    ]
    ideas = [
        dict(row)
        for row in conn.execute(
            """
            SELECT *
            FROM research_ideas
            WHERE topic_id = ?
            ORDER BY innovation_score DESC, updated_at DESC
            LIMIT 8
            """,
            (topic_id,),
        ).fetchall()
    ]
    blueprints = [
        dict(row)
        for row in conn.execute(
            """
            SELECT *
            FROM experiment_blueprints
            WHERE topic_id = ?
            ORDER BY
              CASE tier
                WHEN 'smoke_test' THEN 0
                WHEN 'reproduction' THEN 1
                WHEN 'ablation' THEN 2
                WHEN 'extension' THEN 3
                ELSE 4
              END,
              updated_at DESC
            LIMIT 12
            """,
            (topic_id,),
        ).fetchall()
    ]
    tasks = [
        dict(row)
        for row in conn.execute(
            """
            SELECT *
            FROM exploration_tasks
            WHERE topic_id = ?
            ORDER BY
              CASE status WHEN 'queued' THEN 0 WHEN 'candidate' THEN 1 WHEN 'blocked' THEN 2 ELSE 3 END,
              updated_at DESC
            LIMIT 12
            """,
            (topic_id,),
        ).fetchall()
    ]
    documents = [
        dict(row)
        for row in conn.execute(
            """
            SELECT sd.id AS document_id, sd.title, sd.source_url, dc.id AS chunk_id,
                   dc.chunk_index, dc.text
            FROM topic_evidence te
            JOIN source_documents sd
              ON sd.normalized_event_id = te.ref_id
              OR (te.evidence_url IS NOT NULL AND sd.source_url = te.evidence_url)
            JOIN document_chunks dc ON dc.document_id = sd.id
            WHERE te.topic_id = ?
              AND te.evidence_type != 'source_candidate'
            ORDER BY te.strength DESC, dc.chunk_index ASC
            LIMIT 10
            """,
            (topic_id,),
        ).fetchall()
    ]
    experiments = [
        dict(row)
        for row in conn.execute(
            """
            SELECT er.*, re.status AS evaluation_status, re.metric_json
            FROM experiment_runs er
            LEFT JOIN result_evaluations re ON re.experiment_run_id = er.id
            WHERE er.topic_id = ?
            ORDER BY er.started_at DESC
            LIMIT 12
            """,
            (topic_id,),
        ).fetchall()
    ]
    forecasts = [
        dict(row)
        for row in conn.execute(
            """
            SELECT *
            FROM forecast_items
            WHERE topic_id = ?
            ORDER BY updated_at DESC
            LIMIT 8
            """,
            (topic_id,),
        ).fetchall()
    ]
    return {
        "hypotheses": hypotheses,
        "ideas": ideas,
        "blueprints": blueprints,
        "tasks": tasks,
        "documents": documents,
        "experiments": experiments,
        "forecasts": forecasts,
    }


def _topic_evidence_ids(conn: sqlite3.Connection, topic_id: str, *, limit: int = 16) -> list[str]:
    rows = conn.execute(
        """
        SELECT ref_id
        FROM topic_evidence
        WHERE topic_id = ?
          AND evidence_type != 'source_candidate'
        ORDER BY strength DESC, observed_at DESC
        LIMIT ?
        """,
        (topic_id, limit),
    ).fetchall()
    return [str(row["ref_id"]) for row in rows if row["ref_id"]]


def _blueprint_complete(row: dict[str, Any]) -> bool:
    return all(str(row.get(key) or "").strip() for key in ("dataset", "code_plan", "compute_estimate", "evaluation_metric", "falsification_criteria"))


def _best_blueprint(blueprints: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not blueprints:
        return None
    ranked = sorted(
        blueprints,
        key=lambda row: (
            0 if _blueprint_complete(row) else 1,
            {"smoke_test": 0, "reproduction": 1, "ablation": 2, "extension": 3}.get(str(row.get("tier")), 4),
            str(row.get("updated_at") or ""),
        ),
    )
    return ranked[0]


def _hypothesis_payload(row: dict[str, Any]) -> dict[str, Any]:
    payload = _loads(str(row.get("hypothesis_json") or ""))
    return {
        "id": row.get("id"),
        "title": row.get("title"),
        "confidence": float(row.get("confidence") or 0),
        "evidence_ids": _json_list(str(row.get("evidence_ids_json") or "")),
        "payload": payload,
        "predicted_observation": payload.get("predicted_observation") or payload.get("prediction") or "",
        "disconfirming_evidence": payload.get("disconfirming_evidence") or payload.get("falsification_criteria") or "",
    }


def _fallback_hypothesis(topic: dict[str, Any], evidence_ids: list[str]) -> dict[str, Any]:
    title = f"{topic['title']}: hidden mechanism hypothesis"
    return {
        "id": None,
        "title": title,
        "confidence": 0.42,
        "evidence_ids": evidence_ids[:8],
        "payload": {
            "title": title,
            "layer": "inference",
            "claim": "This activated topic likely contains a reusable mechanism that should be stress-tested before it becomes a research direction.",
            "predicted_observation": "A minimal reproduction or adjacent-domain probe reveals a repeatable mechanism rather than a one-off signal.",
            "disconfirming_evidence": "The signal collapses under stronger baselines, better source coverage, or explicit ablation.",
        },
        "predicted_observation": "A minimal reproduction or adjacent-domain probe reveals a repeatable mechanism.",
        "disconfirming_evidence": "The signal collapses under stronger baselines or explicit ablation.",
    }


def _portfolio_score(
    *,
    topic: dict[str, Any],
    hypothesis: dict[str, Any],
    bundle: dict[str, Any],
    blueprint: dict[str, Any] | None,
) -> tuple[float, str, dict[str, Any]]:
    evidence_count = int(topic.get("evidence_count") or 0)
    fact_count = int(topic.get("fact_count") or 0)
    commentary_count = int(topic.get("commentary_count") or 0)
    document_count = len(bundle["documents"])
    completed_tasks = sum(1 for task in bundle["tasks"] if task.get("status") == "completed")
    queued_tasks = sum(1 for task in bundle["tasks"] if task.get("status") in {"queued", "candidate"})
    ready_experiments = sum(1 for exp in bundle["experiments"] if exp.get("evaluation_status") == "ready")
    activation = float(topic.get("activation_score") or 0)
    confidence = float(hypothesis.get("confidence") or 0)
    blueprint_ready = 1.0 if blueprint and _blueprint_complete(blueprint) else 0.35 if blueprint else 0.0
    falsifiable = 1.0 if hypothesis.get("disconfirming_evidence") else 0.0
    predicted = 1.0 if hypothesis.get("predicted_observation") else 0.0
    score = min(
        100.0,
        activation * 0.24
        + min(evidence_count, 12) * 3.2
        + min(fact_count, 6) * 3.5
        + min(document_count, 8) * 3.0
        + confidence * 18
        + blueprint_ready * 13
        + falsifiable * 6
        + predicted * 5
        + min(completed_tasks, 3) * 3
        + min(ready_experiments, 2) * 4
        - min(commentary_count, 6) * 1.2
    )
    if document_count == 0 or evidence_count < 2:
        status = "needs_evidence"
    elif not blueprint:
        status = "needs_experiment_blueprint"
    elif not _blueprint_complete(blueprint):
        status = "needs_blueprint_detail"
    elif not completed_tasks and queued_tasks == 0:
        status = "needs_exploration"
    elif ready_experiments:
        status = "ready_for_review"
    else:
        status = "ready_for_experiment"
    diagnostics = {
        "evidence_count": evidence_count,
        "fact_count": fact_count,
        "commentary_count": commentary_count,
        "document_chunk_count": document_count,
        "completed_exploration_tasks": completed_tasks,
        "queued_or_candidate_tasks": queued_tasks,
        "ready_experiments": ready_experiments,
        "activation_score": activation,
        "hypothesis_confidence": confidence,
        "blueprint_ready": bool(blueprint_ready >= 1.0),
        "falsifiable": bool(falsifiable),
        "has_prediction": bool(predicted),
    }
    return round(score, 3), status, diagnostics


def _ensure_exploration_task(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    action_type: str,
    query: str,
    rationale: str,
    priority: str,
    parent_hypothesis_id: str | None,
) -> str:
    now = utc_now()
    task_type = action_type
    task_id = _task_id(topic_id, task_type, query)
    payload = {
        "generated_by": "research_institute_loop",
        "status": "queued",
        "privacy_scope": "public",
        "parent_hypothesis_id": parent_hypothesis_id,
    }
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
           query, rationale, task_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, 'queued', ?, 'public', ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
          status=CASE
            WHEN exploration_tasks.status IN ('completed', 'running') THEN exploration_tasks.status
            ELSE 'queued'
          END,
          priority=excluded.priority,
          rationale=excluded.rationale,
          task_json=excluded.task_json,
          updated_at=excluded.updated_at
        """,
        (
            task_id,
            topic_id,
            parent_hypothesis_id,
            task_type,
            priority,
            trim_text(query, 400),
            rationale,
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    return task_id


def _ensure_blueprint(
    conn: sqlite3.Connection,
    *,
    topic: dict[str, Any],
    hypothesis: dict[str, Any],
    idea_id: str | None,
) -> str:
    title = trim_text(f"Smoke-test: {hypothesis['title']}", 260)
    topic_id = str(topic["id"])
    now = utc_now()
    blueprint_id = _blueprint_id(topic_id, "smoke_test", title)
    plan = {
        "title": title,
        "tier": "smoke_test",
        "experiment_type": "hypothesis_stress_test",
        "research_question": hypothesis["title"],
        "dataset": "Small public fixture or 10-30 hand-checkable cases collected from the topic evidence.",
        "code_plan": "Implement a baseline runner, a variant for the hypothesized mechanism, and a JSON result table.",
        "compute_estimate": "Laptop/API-scale first pass; no dedicated GPU until the smoke test passes.",
        "evaluation_metric": "Baseline delta, failure cluster quality, falsification hit rate, and reproducibility of the predicted observation.",
        "falsification_criteria": hypothesis.get("disconfirming_evidence") or "If the variant does not improve or explain failures versus the baseline, downgrade the hypothesis.",
        "generated_by": "research_institute_loop",
    }
    conn.execute(
        """
        INSERT INTO experiment_blueprints
          (id, topic_id, research_idea_id, tier, experiment_type, title, status,
           dataset, code_plan, compute_estimate, evaluation_metric, falsification_criteria,
           blueprint_json, created_at, updated_at)
        VALUES (?, ?, ?, 'smoke_test', 'hypothesis_stress_test', ?, 'queued',
                ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, tier, title) DO UPDATE SET
          status=CASE
            WHEN experiment_blueprints.status LIKE 'compiled%' THEN experiment_blueprints.status
            ELSE 'queued'
          END,
          dataset=excluded.dataset,
          code_plan=excluded.code_plan,
          compute_estimate=excluded.compute_estimate,
          evaluation_metric=excluded.evaluation_metric,
          falsification_criteria=excluded.falsification_criteria,
          blueprint_json=excluded.blueprint_json,
          updated_at=excluded.updated_at
        """,
        (
            blueprint_id,
            topic_id,
            idea_id,
            title,
            plan["dataset"],
            plan["code_plan"],
            plan["compute_estimate"],
            plan["evaluation_metric"],
            plan["falsification_criteria"],
            json.dumps(plan, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    return blueprint_id


def _insert_action(
    conn: sqlite3.Connection,
    *,
    cycle_id: str,
    topic_id: str,
    action_type: str,
    status: str,
    priority: str,
    target_ref_type: str | None,
    target_ref_id: str | None,
    action: dict[str, Any],
) -> str:
    now = utc_now()
    action_id = _action_item_id(cycle_id, topic_id, action_type, target_ref_type, target_ref_id)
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
            action_id,
            cycle_id,
            topic_id,
            action_type,
            status,
            priority,
            target_ref_type,
            target_ref_id,
            json.dumps(action, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    return action_id


def _insert_forecast_from_hypothesis(
    conn: sqlite3.Connection,
    *,
    cycle_id: str,
    topic_id: str,
    hypothesis: dict[str, Any],
) -> str | None:
    claim = str(hypothesis.get("claim") or hypothesis.get("predicted_observation") or "").strip()
    test = str(hypothesis.get("test") or "").strip()
    falsification = str(
        hypothesis.get("falsification")
        or hypothesis.get("disconfirming_evidence")
        or ""
    ).strip()
    if claim or test or falsification:
        predicted = trim_text(
            "；".join(
                part
                for part in (
                    f"claim: {claim}" if claim else "",
                    f"test: {test}" if test else "",
                    f"falsification: {falsification}" if falsification else "",
                )
                if part
            ),
            700,
        )
    else:
        predicted = trim_text(
            f"Backfill papers, code, benchmarks, lab updates, and implementation attempts for `{hypothesis.get('title')}`; keep it only if evidence converges into a measurable experiment.",
            500,
        )
    now = utc_now()
    title = trim_text(str(hypothesis.get("title") or "Research hypothesis forecast"), 260)
    forecast_id = f"forecast_{_digest(cycle_id, topic_id, title)}"
    conn.execute(
        """
        INSERT INTO forecast_items
          (id, analysis_run_id, topic_id, title, forecast_text, trigger_conditions_json,
           horizon, confidence, status, raw_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, '30-90 days', ?, 'watching', ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          forecast_text=excluded.forecast_text,
          trigger_conditions_json=excluded.trigger_conditions_json,
          confidence=excluded.confidence,
          raw_json=excluded.raw_json,
          updated_at=excluded.updated_at
        """,
        (
            forecast_id,
            cycle_id,
            topic_id,
            title,
            predicted,
            json.dumps(
                [
                    "new paper/code appears that matches the predicted observation",
                    "smoke-test experiment supports or falsifies the hypothesis",
                    "cross-source evidence changes the topic activation score",
                ],
                ensure_ascii=False,
            ),
            float(hypothesis.get("confidence") or 0.45),
            json.dumps({"source": "research_institute_loop", "hypothesis_id": hypothesis.get("id")}, ensure_ascii=False),
            now,
            now,
        ),
    )
    return forecast_id


def _cycle_markdown(payload: dict[str, Any]) -> str:
    lines = [
        f"# Research Institute Cycle — {payload['run_id']}",
        "",
        f"Status: {payload['status']}",
        f"Selected topics: {payload['summary']['selected_topic_count']}",
        f"Portfolio items: {payload['summary']['portfolio_item_count']}",
        f"Actions: {payload['summary']['action_count']}",
        "",
        "## Portfolio",
        "",
    ]
    for item in payload["portfolio"]:
        lines.extend(
            [
                f"### {item['topic_title']}",
                "",
                f"- Thesis: {item['thesis']}",
                f"- Status: {item['status']}",
                f"- Score: {item['score']}",
                f"- Next action: {item['next_action']['type']}",
                "",
            ]
        )
    lines.extend(["## Action Queue", ""])
    for action in payload["actions"]:
        lines.extend([f"- `{action['action_type']}` · {action['status']} · {action['title']}"])
    return "\n".join(lines).strip() + "\n"


def run_research_institute_loop(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    topic_limit: int = 5,
    min_portfolio_score: float = 45.0,
) -> dict[str, Any]:
    """Build one inspectable private-research-institute cycle.

    This stage is the controller above individual analysts. It reads activated
    topic neurons, hypotheses, research ideas, experiment blueprints, forecasts,
    and exploration backlog, then compiles them into a portfolio and action
    queue for the next loop.
    """

    conn.row_factory = sqlite3.Row
    artifact_dir.mkdir(parents=True, exist_ok=True)
    trace_path = artifact_dir / "research-institute-loop.jsonl"
    cycle_id = _cycle_id(run_id)
    now = utc_now()
    topics = _select_topics(conn, limit=topic_limit)
    portfolio: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []
    created_blueprints = 0
    created_exploration_tasks = 0
    created_forecasts = 0
    for topic in topics:
        topic_id = str(topic["id"])
        bundle = _topic_bundle(conn, topic_id)
        evidence_ids = _topic_evidence_ids(conn, topic_id)
        hypotheses = [_hypothesis_payload(dict(row)) for row in bundle["hypotheses"]]
        if not hypotheses:
            hypotheses = [_fallback_hypothesis(topic, evidence_ids)]
        idea_id = str(bundle["ideas"][0]["id"]) if bundle["ideas"] else None
        blueprint = _best_blueprint(bundle["blueprints"])
        for hypothesis in hypotheses[:3]:
            score, status, diagnostics = _portfolio_score(
                topic=topic,
                hypothesis=hypothesis,
                bundle=bundle,
                blueprint=blueprint,
            )
            if score < min_portfolio_score and status not in {"needs_evidence", "needs_exploration"}:
                continue
            if blueprint is None or status == "needs_experiment_blueprint":
                blueprint_id = _ensure_blueprint(conn, topic=topic, hypothesis=hypothesis, idea_id=idea_id)
                created_blueprints += 1
                target_ref_type = "experiment_blueprint"
                target_ref_id = blueprint_id
                action_type = "compile_experiment_blueprint"
                action_title = f"Compile smoke-test blueprint for {hypothesis['title']}"
            elif status in {"needs_evidence", "needs_exploration", "needs_blueprint_detail"}:
                query = trim_text(
                    f"{topic['title']} {hypothesis['title']} evidence code paper benchmark contradiction",
                    400,
                )
                task_id = _ensure_exploration_task(
                    conn,
                    topic_id=topic_id,
                    action_type="hypothesis_stress_test",
                    query=query,
                    rationale=(
                        "Generated by the research institute loop to break the single-item information barrier, "
                        "stress-test the hypothesis, and find code/paper/benchmark/contradiction evidence."
                    ),
                    priority="p0" if score >= 70 else "p1",
                    parent_hypothesis_id=str(hypothesis.get("id") or "") or None,
                )
                created_exploration_tasks += 1
                target_ref_type = "exploration_task"
                target_ref_id = task_id
                action_type = "execute_hypothesis_stress_test"
                action_title = f"Stress-test hypothesis evidence for {hypothesis['title']}"
            else:
                target_ref_type = "experiment_blueprint" if blueprint else "topic"
                target_ref_id = str(blueprint.get("id")) if blueprint else topic_id
                action_type = "run_or_review_experiment"
                action_title = f"Run/review experiment for {hypothesis['title']}"
            forecast_id = _insert_forecast_from_hypothesis(
                conn,
                cycle_id=cycle_id,
                topic_id=topic_id,
                hypothesis=hypothesis,
            )
            created_forecasts += 1 if forecast_id else 0
            next_action = {
                "type": action_type,
                "title": action_title,
                "target_ref_type": target_ref_type,
                "target_ref_id": target_ref_id,
                "diagnostics": diagnostics,
            }
            item = {
                "topic_id": topic_id,
                "topic_title": topic["title"],
                "neuron_state": topic["neuron_state"],
                "activation_score": float(topic.get("activation_score") or 0),
                "hypothesis_id": hypothesis.get("id"),
                "research_idea_id": idea_id,
                "thesis": trim_text(str(hypothesis["title"]), 320),
                "status": status,
                "score": score,
                "evidence_ids": hypothesis.get("evidence_ids") or evidence_ids[:8],
                "next_action": next_action,
            }
            portfolio.append(item)
            action_id = _insert_action(
                conn,
                cycle_id=cycle_id,
                topic_id=topic_id,
                action_type=action_type,
                status="queued",
                priority="p0" if score >= 70 else "p1",
                target_ref_type=target_ref_type,
                target_ref_id=target_ref_id,
                action={
                    "title": action_title,
                    "portfolio_score": score,
                    "hypothesis": hypothesis,
                    "next_action": next_action,
                },
            )
            actions.append(
                {
                    "id": action_id,
                    "topic_id": topic_id,
                    "topic_title": topic["title"],
                    "action_type": action_type,
                    "status": "queued",
                    "priority": "p0" if score >= 70 else "p1",
                    "target_ref_type": target_ref_type,
                    "target_ref_id": target_ref_id,
                    "title": action_title,
                }
            )
            conn.execute(
                """
                INSERT INTO hypothesis_portfolio_items
                  (id, cycle_id, topic_id, hypothesis_id, research_idea_id, status, score,
                   thesis, evidence_ids_json, next_action_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cycle_id, topic_id, thesis) DO UPDATE SET
                  status=excluded.status,
                  score=excluded.score,
                  evidence_ids_json=excluded.evidence_ids_json,
                  next_action_json=excluded.next_action_json,
                  updated_at=excluded.updated_at
                """,
                (
                    _portfolio_item_id(cycle_id, topic_id, item["thesis"]),
                    cycle_id,
                    topic_id,
                    hypothesis.get("id"),
                    idea_id,
                    status,
                    score,
                    item["thesis"],
                    json.dumps(item["evidence_ids"], ensure_ascii=False),
                    json.dumps(next_action, ensure_ascii=False, sort_keys=True),
                    now,
                    now,
                ),
            )
            append_jsonl(
                trace_path,
                {
                    "event": "research_institute.portfolio_item",
                    "cycle_id": cycle_id,
                    "topic_id": topic_id,
                    "status": status,
                    "score": score,
                    "action_type": action_type,
                    "at": utc_now(),
                },
            )
            break
    portfolio.sort(key=lambda item: float(item["score"]), reverse=True)
    action_summary = {
        "created_blueprints": created_blueprints,
        "created_exploration_tasks": created_exploration_tasks,
        "created_forecasts": created_forecasts,
        "action_count": len(actions),
        "action_types": sorted({action["action_type"] for action in actions}),
    }
    payload = {
        "schemaVersion": 1,
        "status": "pass" if portfolio else "no_topics",
        "run_id": run_id,
        "cycle_id": cycle_id,
        "cycle_type": "private_research_institute_loop",
        "created_at": now,
        "selected_topics": topics,
        "portfolio": portfolio,
        "actions": actions,
        "summary": {
            "selected_topic_count": len(topics),
            "portfolio_item_count": len(portfolio),
            "action_count": len(actions),
            **action_summary,
        },
    }
    out_json = artifact_dir / "research-institute-cycle.json"
    write_json(out_json, payload)
    out_md = artifact_dir / "research-institute-cycle.md"
    out_md.write_text(_cycle_markdown(payload), encoding="utf-8")
    conn.execute(
        """
        INSERT INTO artifacts
          (id, run_id, raw_event_id, artifact_type, uri, content_sha256, media_type,
           size_bytes, created_at, raw_json)
        VALUES (?, ?, NULL, 'research_institute_cycle_json', ?, NULL, 'application/json', ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          uri=excluded.uri,
          size_bytes=excluded.size_bytes,
          raw_json=excluded.raw_json,
          created_at=excluded.created_at
        """,
        (
            _artifact_id(run_id, cycle_id),
            run_id,
            str(out_json),
            out_json.stat().st_size,
            now,
            json.dumps({"cycle_id": cycle_id, "markdown": str(out_md)}, ensure_ascii=False, sort_keys=True),
        ),
    )
    conn.execute(
        """
        INSERT INTO research_institute_cycles
          (id, run_id, cycle_type, status, selected_topics_json, portfolio_json,
           action_summary_json, artifact_path, created_at, updated_at)
        VALUES (?, ?, 'private_research_institute_loop', ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          status=excluded.status,
          selected_topics_json=excluded.selected_topics_json,
          portfolio_json=excluded.portfolio_json,
          action_summary_json=excluded.action_summary_json,
          artifact_path=excluded.artifact_path,
          updated_at=excluded.updated_at
        """,
        (
            cycle_id,
            run_id,
            payload["status"],
            json.dumps(topics, ensure_ascii=False, sort_keys=True),
            json.dumps(portfolio, ensure_ascii=False, sort_keys=True),
            json.dumps(action_summary, ensure_ascii=False, sort_keys=True),
            str(out_json),
            now,
            utc_now(),
        ),
    )
    conn.commit()
    append_jsonl(trace_path, {"event": "research_institute.completed", **payload["summary"], "status": payload["status"], "at": utc_now()})
    return {
        "status": payload["status"],
        "cycle_id": cycle_id,
        "selected_topic_count": len(topics),
        "portfolio_item_count": len(portfolio),
        "action_count": len(actions),
        "created_blueprint_count": created_blueprints,
        "created_exploration_task_count": created_exploration_tasks,
        "created_forecast_count": created_forecasts,
        "artifact_path": str(out_json),
    }
