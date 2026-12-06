from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.collectors.common import trim_text
from getinfo.utils import append_jsonl, utc_now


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


def _neuron_id(neuron_type: str, ref_id: str) -> str:
    if neuron_type == "topic":
        return f"neuron_{ref_id}"
    return f"neuron_{neuron_type}_{_digest(ref_id)}"


def _synapse_id(
    *,
    from_neuron_id: str,
    to_neuron_id: str,
    synapse_type: str,
    evidence_ref_type: str | None,
    evidence_ref_id: str | None,
) -> str:
    return f"synapse_{_digest(from_neuron_id, to_neuron_id, synapse_type, evidence_ref_type, evidence_ref_id)}"


def _activation_state(score: float, refractory_score: float) -> str:
    if refractory_score >= 0.55 and score < 75:
        return "refractory"
    if score >= 82:
        return "firing"
    if score >= 62:
        return "activated"
    return "watching"


def _upsert_synapse(
    conn: sqlite3.Connection,
    *,
    from_neuron_id: str,
    to_neuron_id: str,
    synapse_type: str,
    weight: float,
    evidence_ref_type: str | None,
    evidence_ref_id: str | None,
    raw: dict[str, Any],
) -> str:
    now = utc_now()
    synapse_id = _synapse_id(
        from_neuron_id=from_neuron_id,
        to_neuron_id=to_neuron_id,
        synapse_type=synapse_type,
        evidence_ref_type=evidence_ref_type,
        evidence_ref_id=evidence_ref_id,
    )
    conn.execute(
        """
        INSERT INTO information_synapses
          (id, from_neuron_id, to_neuron_id, synapse_type, weight, evidence_ref_type,
           evidence_ref_id, raw_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(from_neuron_id, to_neuron_id, synapse_type, evidence_ref_type, evidence_ref_id)
        DO UPDATE SET
          weight=MAX(information_synapses.weight, excluded.weight),
          raw_json=excluded.raw_json,
          updated_at=excluded.updated_at
        """,
        (
            synapse_id,
            from_neuron_id,
            to_neuron_id,
            synapse_type,
            weight,
            evidence_ref_type,
            evidence_ref_id,
            json.dumps(raw, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    return synapse_id


def _select_topics(conn: sqlite3.Connection, *, limit: int) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT
          rt.id,
          rt.title,
          rt.priority,
          COUNT(te.id) AS evidence_count,
          AVG(te.strength) AS avg_strength,
          SUM(CASE WHEN te.layer = 'commentary' THEN 1 ELSE 0 END) AS commentary_count,
          SUM(CASE WHEN te.privacy_level != 'public' THEN 1 ELSE 0 END) AS private_count
        FROM research_topics rt
        LEFT JOIN topic_evidence te ON te.topic_id = rt.id
        WHERE rt.status = 'active'
        GROUP BY rt.id, rt.title, rt.priority
        ORDER BY COALESCE(avg_strength, 0) DESC, evidence_count DESC, rt.id ASC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()


def _topic_evidence(conn: sqlite3.Connection, topic_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT te.*, ne.normalized_json
        FROM topic_evidence te
        LEFT JOIN normalized_events ne ON ne.id = te.ref_id AND te.evidence_type = 'normalized_event'
        WHERE te.topic_id = ?
        ORDER BY te.strength DESC, te.observed_at DESC
        LIMIT 80
        """,
        (topic_id,),
    ).fetchall()


def _outgoing_tasks(conn: sqlite3.Connection, topic_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT *
        FROM exploration_tasks
        WHERE topic_id = ?
        ORDER BY
          CASE priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 ELSE 2 END,
          created_at DESC
        LIMIT 40
        """,
        (topic_id,),
    ).fetchall()


def _hypotheses(conn: sqlite3.Connection, topic_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT *
        FROM research_hypotheses
        WHERE topic_id = ?
        ORDER BY confidence DESC, updated_at DESC
        LIMIT 30
        """,
        (topic_id,),
    ).fetchall()


def _source_coverage(conn: sqlite3.Connection, topic_id: str) -> dict[str, Any]:
    rows = conn.execute(
        """
        SELECT
          te.source_id,
          te.privacy_level,
          te.layer,
          s.type AS source_type,
          s.platform AS platform
        FROM topic_evidence te
        LEFT JOIN sources s ON s.id = te.source_id
        WHERE te.topic_id = ?
        """,
        (topic_id,),
    ).fetchall()
    source_ids = {str(row["source_id"]) for row in rows if row["source_id"]}
    source_types = {str(row["source_type"]) for row in rows if row["source_type"]}
    platforms = {str(row["platform"]) for row in rows if row["platform"]}
    public_count = sum(1 for row in rows if row["privacy_level"] == "public")
    commentary_count = sum(1 for row in rows if row["layer"] == "commentary")
    private_count = sum(1 for row in rows if row["privacy_level"] != "public")
    evidence_count = len(rows)
    diversity_score = min(
        1.0,
        len(source_ids) / 4 * 0.42
        + len(source_types) / 4 * 0.34
        + len(platforms) / 3 * 0.24,
    )
    gaps: list[str] = []
    if evidence_count > 0 and len(source_ids) < 3:
        gaps.append("too_few_distinct_sources")
    if evidence_count > 0 and len(source_types) < 3:
        gaps.append("too_few_source_types")
    if evidence_count > 0 and len(platforms) < 2:
        gaps.append("too_few_platforms")
    if evidence_count > 0 and public_count == 0:
        gaps.append("missing_public_evidence")
    if commentary_count + private_count >= max(2, evidence_count * 0.6):
        gaps.append("overweight_commentary_or_private_context")
    return {
        "evidence_count": evidence_count,
        "distinct_source_count": len(source_ids),
        "distinct_source_type_count": len(source_types),
        "distinct_platform_count": len(platforms),
        "source_ids": sorted(source_ids)[:12],
        "source_types": sorted(source_types)[:12],
        "platforms": sorted(platforms)[:12],
        "public_count": public_count,
        "commentary_count": commentary_count,
        "private_count": private_count,
        "diversity_score": round(diversity_score, 3),
        "gaps": gaps,
    }


def _catalyst_topics(conn: sqlite3.Connection, topic_id: str) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT
          other.topic_id,
          rt.title,
          COUNT(*) AS shared_evidence_count,
          AVG(other.strength) AS avg_strength
        FROM topic_evidence self
        JOIN topic_evidence other
          ON other.evidence_type = self.evidence_type
         AND other.ref_id = self.ref_id
         AND other.topic_id != self.topic_id
        JOIN research_topics rt ON rt.id = other.topic_id
        WHERE self.topic_id = ?
        GROUP BY other.topic_id, rt.title
        ORDER BY shared_evidence_count DESC, avg_strength DESC
        LIMIT 20
        """,
        (topic_id,),
    ).fetchall()


def _insert_source_coverage_gap_task(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    title: str,
    state: str,
    activation_score: float,
    coverage: dict[str, Any],
) -> str | None:
    gap_eligible_refractory = (
        state == "refractory"
        and activation_score >= 55
        and any(
            gap in set(str(item) for item in coverage.get("gaps", []) if item)
            for gap in {"overweight_commentary_or_private_context", "too_few_distinct_sources", "too_few_source_types"}
        )
    )
    if state not in {"firing", "activated"} and not gap_eligible_refractory:
        return None
    gaps = [str(item) for item in coverage.get("gaps", []) if item]
    if not gaps:
        return None
    if float(coverage.get("diversity_score") or 0) >= 0.72:
        return None
    query = trim_text(
        " ".join(
            [
                title,
                "official sources papers code benchmarks people labs finance policy developer opportunities competitions grants",
            ]
        ),
        420,
    )
    task_type = "source_universe_gap_expansion"
    task_id = f"task_source_gap_{_digest(topic_id, task_type, query)}"
    now = utc_now()
    payload = {
        "generated_by": "information_neurons.source_coverage_gap",
        "neuron_topic_id": topic_id,
        "activation_score": round(activation_score, 2),
        "activation_state": state,
        "coverage": coverage,
        "research_task_spec": {
            "schema_version": 1,
            "task_type": task_type,
            "provider_hints": ["brave_web", "arxiv_api", "openalex", "github_repos", "hn_algolia"],
            "evidence_expectations": [
                "official_or_primary_source",
                "paper_or_preprint",
                "code_or_dataset",
                "author_or_lab_signal",
                "market_policy_or_opportunity_signal",
                "counter_evidence",
            ],
            "success_criteria": [
                "Add at least three distinct public source URLs.",
                "Include at least two source types beyond the current dominant channel.",
                "Route uncovered opportunities, competitions, grants, credits, or developer programs into opportunity_watch.",
                "Create child tasks for missing paper/code/lab/finance-policy evidence instead of stopping at a single item.",
            ],
            "output_routes": [
                "source_discovery",
                "topic_backfill",
                "people_graph",
                "research_invention",
                "opportunity_watch",
                "forecast_watchlist",
            ],
            "claim_layers": ["fact", "commentary", "inference", "forecast"],
            "followup_policy": {
                "allow_child_tasks": True,
                "queue_public_children": True,
                "private_children_status": "candidate",
                "missing_evidence_creates_followup": True,
            },
        },
        "purpose": (
            "This activated topic appears source-narrow. Expand the information neuron beyond its "
            "current evidence wall by searching primary sources, papers, code, people/labs, finance/policy, "
            "developer opportunities, competitions, grants, and counter-evidence."
        ),
    }
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
           query, rationale, task_json, created_at, updated_at)
        VALUES (?, ?, NULL, ?, 'candidate', ?, 'public', ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
          status=CASE
            WHEN exploration_tasks.status IN ('completed', 'running', 'queued') THEN exploration_tasks.status
            ELSE exploration_tasks.status
          END,
          priority=CASE
            WHEN exploration_tasks.priority = 'p0' THEN exploration_tasks.priority
            ELSE excluded.priority
          END,
          rationale=excluded.rationale,
          task_json=excluded.task_json,
          updated_at=excluded.updated_at
        """,
        (
            task_id,
            topic_id,
            task_type,
            "p0" if state == "firing" or activation_score >= 62 else "p1",
            query,
            trim_text(
                "Activated information neuron has narrow source coverage; expand across official, paper, code, people/lab, finance/policy, and opportunity channels before analysis hardens.",
                700,
            ),
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    return task_id


def _insert_neuron_followup_task(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    title: str,
    state: str,
    activation_score: float,
    catalysts: list[sqlite3.Row],
    evidence_count: int,
    output_count: int,
) -> str | None:
    if state not in {"firing", "activated"}:
        return None
    if output_count >= 4 and state != "firing":
        return None
    catalyst_titles = [str(row["title"]) for row in catalysts[:3] if row["title"]]
    catalyst_clause = " ".join(catalyst_titles)
    task_type = "neuron_cross_domain_deepening" if catalysts else "neuron_gap_deepening"
    query = trim_text(
        " ".join(
            part
            for part in [
                title,
                catalyst_clause,
                "papers code lab strategy people graph finance policy contradictions experiments",
            ]
            if part
        ),
        400,
    )
    task_id = f"task_neuron_{_digest(topic_id, task_type, query)}"
    now = utc_now()
    payload = {
        "generated_by": "information_neurons.build",
        "neuron_topic_id": topic_id,
        "activation_score": round(activation_score, 2),
        "activation_state": state,
        "evidence_count": evidence_count,
        "output_count_before_insert": output_count,
        "catalyst_topics": [
            {
                "topic_id": str(row["topic_id"]),
                "title": row["title"],
                "shared_evidence_count": row["shared_evidence_count"],
            }
            for row in catalysts[:5]
        ],
        "purpose": (
            "Treat this topic as an activated information neuron: reread its evidence, "
            "follow neighboring topics, and search for research inventions, experiments, "
            "market/policy implications, and missing counter-evidence."
        ),
    }
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
           query, rationale, task_json, created_at, updated_at)
        VALUES (?, ?, NULL, ?, 'candidate', ?, 'public', ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
          status=CASE
            WHEN exploration_tasks.status IN ('completed', 'running', 'queued') THEN exploration_tasks.status
            ELSE exploration_tasks.status
          END,
          priority=CASE
            WHEN exploration_tasks.priority = 'p0' THEN exploration_tasks.priority
            ELSE excluded.priority
          END,
          rationale=excluded.rationale,
          task_json=excluded.task_json,
          updated_at=excluded.updated_at
        """,
        (
            task_id,
            topic_id,
            task_type,
            "p0" if state == "firing" else "p1",
            query,
            trim_text(
                "Activated information neuron follow-up: search beyond the isolated item and connect it to papers, people, labs, code, markets, policy, contradictions, and experiments.",
                700,
            ),
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    return task_id


def build_information_neurons(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    topic_limit: int = 20,
) -> dict[str, Any]:
    """Materialize topic-level information neurons and synapses.

    A topic neuron receives evidence synapses, emits exploration/hypothesis
    branches, and catalyzes adjacent topic neurons when they share evidence.
    """

    conn.row_factory = sqlite3.Row
    trace_path = artifact_dir / "information-neurons.jsonl"
    topics = _select_topics(conn, limit=topic_limit)
    neuron_count = 0
    synapse_count = 0
    generated_task_count = 0
    states: dict[str, int] = {}
    for topic in topics:
        topic_id = str(topic["id"])
        title = str(topic["title"])
        neuron_id = _neuron_id("topic", topic_id)
        evidence_rows = _topic_evidence(conn, topic_id)
        tasks = _outgoing_tasks(conn, topic_id)
        hypotheses = _hypotheses(conn, topic_id)
        catalysts = _catalyst_topics(conn, topic_id)
        coverage = _source_coverage(conn, topic_id)
        avg_strength = float(topic["avg_strength"] or 0)
        evidence_count = int(topic["evidence_count"] or len(evidence_rows))
        commentary_count = int(topic["commentary_count"] or 0)
        private_count = int(topic["private_count"] or 0)
        input_count = len(evidence_rows)
        output_count = len(tasks) + len(hypotheses)
        catalyst_count = len(catalysts)
        refractory_score = min(1.0, (commentary_count + private_count) / max(1, evidence_count) * 0.7)
        activation_score = min(
            100.0,
            avg_strength * 0.56
            + min(input_count, 12) * 2.2
            + min(output_count, 12) * 1.9
            + min(catalyst_count, 10) * 2.6
            - refractory_score * 12,
        )
        state = _activation_state(activation_score, refractory_score)
        states[state] = states.get(state, 0) + 1

        incoming = []
        for evidence in evidence_rows:
            ref_id = str(evidence["ref_id"])
            normalized = _loads(evidence["normalized_json"])
            evidence_neuron_id = _neuron_id("event", ref_id)
            incoming.append(
                {
                    "ref_id": ref_id,
                    "title": normalized.get("title") or ref_id,
                    "strength": evidence["strength"],
                    "layer": evidence["layer"],
                }
            )
            synapse_count += 1
            _upsert_synapse(
                conn,
                from_neuron_id=evidence_neuron_id,
                to_neuron_id=neuron_id,
                synapse_type="incoming_evidence",
                weight=float(evidence["strength"] or 0),
                evidence_ref_type=str(evidence["evidence_type"]),
                evidence_ref_id=ref_id,
                raw={
                    "topic_id": topic_id,
                    "layer": evidence["layer"],
                    "privacy_level": evidence["privacy_level"],
                    "title": normalized.get("title"),
                },
            )

        outgoing = []
        for task in tasks:
            task_id = str(task["id"])
            outgoing.append({"task_id": task_id, "task_type": task["task_type"], "query": task["query"]})
            synapse_count += 1
            _upsert_synapse(
                conn,
                from_neuron_id=neuron_id,
                to_neuron_id=_neuron_id("task", task_id),
                synapse_type="outgoing_exploration",
                weight=0.72 if str(task["priority"]) == "p0" else 0.55,
                evidence_ref_type="exploration_task",
                evidence_ref_id=task_id,
                raw={"topic_id": topic_id, "task_type": task["task_type"], "query": task["query"]},
            )
        for hypothesis in hypotheses:
            hypothesis_id = str(hypothesis["id"])
            synapse_count += 1
            _upsert_synapse(
                conn,
                from_neuron_id=neuron_id,
                to_neuron_id=_neuron_id("hypothesis", hypothesis_id),
                synapse_type="outgoing_hypothesis",
                weight=float(hypothesis["confidence"] or 0),
                evidence_ref_type="research_hypothesis",
                evidence_ref_id=hypothesis_id,
                raw={"topic_id": topic_id, "title": hypothesis["title"], "layer": hypothesis["layer"]},
            )

        catalyst_payload = []
        for catalyst in catalysts:
            other_topic_id = str(catalyst["topic_id"])
            catalyst_payload.append(
                {
                    "topic_id": other_topic_id,
                    "title": catalyst["title"],
                    "shared_evidence_count": catalyst["shared_evidence_count"],
                }
            )
            synapse_count += 1
            _upsert_synapse(
                conn,
                from_neuron_id=neuron_id,
                to_neuron_id=_neuron_id("topic", other_topic_id),
                synapse_type="catalyst_topic",
                weight=min(1.0, 0.35 + float(catalyst["shared_evidence_count"] or 0) * 0.18),
                evidence_ref_type="topic_evidence_overlap",
                evidence_ref_id=topic_id,
                raw={"from_topic_id": topic_id, "to_topic_id": other_topic_id, "title": catalyst["title"]},
            )

        generated_task_id = _insert_neuron_followup_task(
            conn,
            topic_id=topic_id,
            title=title,
            state=state,
            activation_score=activation_score,
            catalysts=catalysts,
            evidence_count=evidence_count,
            output_count=output_count,
        )
        if generated_task_id:
            generated_task_count += 1
            output_count += 1
            outgoing.append(
                {
                    "task_id": generated_task_id,
                    "task_type": "neuron_cross_domain_deepening" if catalysts else "neuron_gap_deepening",
                    "query": "activated information neuron follow-up",
                }
            )
            synapse_count += 1
            _upsert_synapse(
                conn,
                from_neuron_id=neuron_id,
                to_neuron_id=_neuron_id("task", generated_task_id),
                synapse_type="outgoing_neuron_deepening",
                weight=0.84 if state == "firing" else 0.68,
                evidence_ref_type="exploration_task",
                evidence_ref_id=generated_task_id,
                raw={"topic_id": topic_id, "activation_score": round(activation_score, 2), "state": state},
            )

        coverage_task_id = _insert_source_coverage_gap_task(
            conn,
            topic_id=topic_id,
            title=title,
            state=state,
            activation_score=activation_score,
            coverage=coverage,
        )
        if coverage_task_id:
            generated_task_count += 1
            output_count += 1
            outgoing.append(
                {
                    "task_id": coverage_task_id,
                    "task_type": "source_universe_gap_expansion",
                    "query": "activated source coverage gap expansion",
                }
            )
            synapse_count += 1
            _upsert_synapse(
                conn,
                from_neuron_id=neuron_id,
                to_neuron_id=_neuron_id("task", coverage_task_id),
                synapse_type="source_coverage_gap_expansion",
                weight=0.88 if state == "firing" else 0.7,
                evidence_ref_type="exploration_task",
                evidence_ref_id=coverage_task_id,
                raw={
                    "topic_id": topic_id,
                    "activation_score": round(activation_score, 2),
                    "state": state,
                    "coverage": coverage,
                },
            )

        neuron_json = {
            "metaphor": "information_as_neuron",
            "neuron_id": neuron_id,
            "topic_id": topic_id,
            "title": title,
            "activation": {
                "score": round(activation_score, 2),
                "state": state,
                "incoming_synapses": input_count,
                "refractory_score": round(refractory_score, 3),
            },
            "synapses": {
                "incoming_evidence": incoming[:12],
                "catalyst_topics": catalyst_payload[:12],
            },
            "source_coverage": coverage,
            "branches": {
                "outgoing_tasks": len(tasks),
                "outgoing_hypotheses": len(hypotheses),
                "generated_followup_task_id": generated_task_id,
                "generated_source_coverage_task_id": coverage_task_id,
                "sample_tasks": outgoing[:8],
            },
            "interpretation": (
                "This information neuron should be read through its inputs, neighboring activated topics, "
                "and outgoing exploration branches, not as an isolated item."
            ),
        }
        conn.execute(
            """
            INSERT INTO information_neurons
              (id, neuron_type, ref_id, title, activation_score, state, input_count,
               output_count, catalyst_count, refractory_score, neuron_json, updated_at)
            VALUES (?, 'topic', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(neuron_type, ref_id) DO UPDATE SET
              title=excluded.title,
              activation_score=excluded.activation_score,
              state=excluded.state,
              input_count=excluded.input_count,
              output_count=excluded.output_count,
              catalyst_count=excluded.catalyst_count,
              refractory_score=excluded.refractory_score,
              neuron_json=excluded.neuron_json,
              updated_at=excluded.updated_at
            """,
            (
                neuron_id,
                topic_id,
                title,
                activation_score,
                state,
                input_count,
                output_count,
                catalyst_count,
                refractory_score,
                json.dumps(neuron_json, ensure_ascii=False, sort_keys=True),
                utc_now(),
            ),
        )
        append_jsonl(
            trace_path,
            {
                "event": "information_neuron.upserted",
                "run_id": run_id,
                "neuron_id": neuron_id,
                "topic_id": topic_id,
                "activation_score": round(activation_score, 2),
                "state": state,
                "at": utc_now(),
            },
        )
        neuron_count += 1

    conn.commit()
    result = {
        "status": "pass",
        "neuron_count": neuron_count,
        "synapse_count": synapse_count,
        "generated_task_count": generated_task_count,
        "states": states,
    }
    append_jsonl(trace_path, {"event": "information_neurons.completed", **result, "at": utc_now()})
    return result
