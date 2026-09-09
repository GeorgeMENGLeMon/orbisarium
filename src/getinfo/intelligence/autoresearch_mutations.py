from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.utils import append_jsonl, utc_now, write_json


AUTORESEARCH_TOPIC_ID = "topic_getinformation_autoresearch"


def _digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:size]


def _loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return default
    return value


def _artifact_root(artifact_dir: Path) -> Path:
    resolved = artifact_dir.resolve()
    for parent in [resolved, *resolved.parents]:
        if parent.name == "runs":
            return parent.parent
    return resolved


def _ensure_autoresearch_topic(conn: sqlite3.Connection, *, now: str) -> None:
    conn.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, main_window_days, deep_window_days,
           extended_window_days, raw_json, created_at, updated_at)
        VALUES (?, 'GetInformation Domain AutoResearch', 'active', 'p0', 30, 90, 150, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET updated_at=excluded.updated_at
        """,
        (
            AUTORESEARCH_TOPIC_ID,
            json.dumps({"source": "autoresearch_mutation_proposals"}, ensure_ascii=False),
            now,
            now,
        ),
    )


def _proposal_plan(task: dict[str, Any], required_acceptance: list[Any]) -> dict[str, Any]:
    mutation_type = str(task["mutation_type"])
    domain = str(task["domain"])
    metric_id = str(task["metric_id"])
    objective = str(task["objective"])
    common = {
        "inspect": [
            f"Inspect latest `{metric_id}` observations and baseline deltas.",
            "Open the relevant traces, artifacts, and fixtures before proposing changes.",
        ],
        "guardrails": [
            "Proposal only; do not modify secrets, activate providers, delete sources, or deploy automatically.",
            "Every proposed change must include a deterministic acceptance check.",
            "Preserve private/public provenance boundaries.",
        ],
        "acceptance": required_acceptance,
    }
    domain_actions = {
        "collector": [
            "Add or update a fixture for the failing source shape.",
            "Propose parser, fallback, retry, or canonicalization changes.",
            "Compare document chunk quality and failure rate against baseline.",
        ],
        "report": [
            "Run report fixture before and after the renderer/rubric change.",
            "Reject output that leaks dashboard metadata or lacks source links.",
            "Compare deep-card mechanism/experiment specificity against baseline.",
        ],
        "research_invention": [
            "Patch lane prompt/rubric or blueprint template only through proposal artifacts.",
            "Evaluate whether hypotheses are falsifiable and blueprints are executable.",
            "Create a before/after artifact comparison.",
        ],
        "research_action": [
            "Inspect planner selection, original-text context receipts, worker quality blockers, and deferred action traces.",
            "Patch only the action compiler, context allocation, planner prompt, or worker rubric through proposal artifacts.",
            "Compare materialization and recursive follow-through against a locked baseline; keep or revert from measured evidence.",
        ],
        "expert_lens": [
            "Check corpus retrieval, lens distinctiveness, and cross-lens debate evidence.",
            "Reject hat-swapping or uncited expert-lens claims.",
            "Require combined experiments from at least two distinct lens contributions.",
        ],
        "skill_factory": [
            "Add eval fixture before changing skill instructions.",
            "Measure reuse, repair impact, and promotion note quality.",
            "Keep activation human-approved.",
        ],
        "ops_runtime": [
            "Inspect the source runtime repair proposal and health/autopilot artifacts.",
            "Patch only repo-local runtime templates, health guards, or WebUI visibility surfaces.",
            "Verify with targeted runtime/autopilot/WebUI tests and a VPS smoke; do not restart production services automatically.",
        ],
    }.get(domain, ["Create a small guarded experiment and compare against baseline."])
    return {
        **common,
        "objective": objective,
        "mutation_type": mutation_type,
        "domain_actions": domain_actions,
    }


def _write_proposal_artifact(
    *,
    artifact_dir: Path,
    proposal_id: str,
    proposal: dict[str, Any],
) -> Path:
    root = _artifact_root(artifact_dir)
    out_dir = root / "evolution" / "autoresearch-mutations"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{proposal_id}.json"
    write_json(path, proposal)
    return path


def _compile_validation_blueprint(
    conn: sqlite3.Connection,
    *,
    task: dict[str, Any],
    proposal_id: str,
    proposal_uri: str,
    now: str,
) -> str:
    title = f"Validate {task['domain']} AutoResearch mutation: {task['metric_id']}"
    blueprint_id = f"experiment_blueprint_{_digest(AUTORESEARCH_TOPIC_ID, proposal_id, title)}"
    blueprint = {
        "tier": "smoke_test",
        "experiment_type": "domain_autoresearch_validation",
        "title": title,
        "domain": task["domain"],
        "metric_id": task["metric_id"],
        "mutation_type": task["mutation_type"],
        "proposal_id": proposal_id,
        "proposal_uri": proposal_uri,
        "dataset": "latest GetInformation run artifacts, existing fixtures, and the relevant baseline metric observation",
        "code_plan": "Create a candidate patch/proposal, run focused fixtures, observe the metric again, and compare against the recorded baseline.",
        "compute_estimate": "local/VPS CPU-scale tests plus optional low-cost AI critic call; no GPU required",
        "evaluation_metric": str(task["metric_id"]),
        "falsification_criteria": "Reject the mutation if the target metric does not improve beyond minimum_delta or any guardrail fails.",
    }
    conn.execute(
        """
        INSERT INTO experiment_blueprints
          (id, topic_id, research_idea_id, tier, experiment_type, title, status,
           dataset, code_plan, compute_estimate, evaluation_metric,
           falsification_criteria, blueprint_json, created_at, updated_at)
        VALUES (?, ?, NULL, 'smoke_test', 'domain_autoresearch_validation', ?, 'candidate',
                ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, tier, title) DO UPDATE SET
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
            blueprint_id,
            AUTORESEARCH_TOPIC_ID,
            title,
            blueprint["dataset"],
            blueprint["code_plan"],
            blueprint["compute_estimate"],
            blueprint["evaluation_metric"],
            blueprint["falsification_criteria"],
            json.dumps(blueprint, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    return blueprint_id


def propose_autoresearch_mutations(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    limit: int = 10,
) -> dict[str, Any]:
    """Compile recommended AutoResearch tasks into proposal artifacts and validation blueprints."""

    conn.row_factory = sqlite3.Row
    now = utc_now()
    _ensure_autoresearch_topic(conn, now=now)
    rows = conn.execute(
        """
        SELECT *
        FROM recommended_autoresearch_tasks
        WHERE status IN ('candidate', 'queued')
        ORDER BY expected_value DESC, updated_at ASC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    proposals: list[dict[str, Any]] = []
    for row in rows:
        task = dict(row)
        required_acceptance = _loads(task.get("required_acceptance_json"), [])
        if not isinstance(required_acceptance, list):
            required_acceptance = []
        task_json = _loads(task.get("task_json"), {})
        proposal_id = f"autoresearch_mutation_{_digest(task['id'], task['mutation_type'])}"
        proposal = {
            "schemaVersion": 1,
            "status": "proposal",
            "targetType": "domain_autoresearch_mutation",
            "proposalId": proposal_id,
            "taskId": task["id"],
            "runId": run_id,
            "domain": task["domain"],
            "metricId": task["metric_id"],
            "mutationType": task["mutation_type"],
            "riskLevel": task["risk_level"],
            "objective": task["objective"],
            "expectedValue": task["expected_value"],
            "requiresHumanApproval": True,
            "activationAllowed": False,
            "task": task_json,
            "plan": _proposal_plan(task, required_acceptance),
            "createdAt": now,
        }
        path = _write_proposal_artifact(
            artifact_dir=artifact_dir,
            proposal_id=proposal_id,
            proposal=proposal,
        )
        blueprint_id = _compile_validation_blueprint(
            conn,
            task=task,
            proposal_id=proposal_id,
            proposal_uri=str(path),
            now=now,
        )
        proposal["validationExperimentBlueprintId"] = blueprint_id
        write_json(path, proposal)
        conn.execute(
            """
            INSERT INTO autoresearch_mutation_proposals
              (id, task_id, run_id, domain, mutation_type, status, proposal_uri,
               proposal_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'proposal', ?, ?, ?, ?)
            ON CONFLICT(task_id, mutation_type) DO UPDATE SET
              run_id=excluded.run_id,
              status=excluded.status,
              proposal_uri=excluded.proposal_uri,
              proposal_json=excluded.proposal_json,
              updated_at=excluded.updated_at
            """,
            (
                proposal_id,
                task["id"],
                run_id,
                task["domain"],
                task["mutation_type"],
                str(path),
                json.dumps(proposal, ensure_ascii=False, sort_keys=True),
                now,
                now,
            ),
        )
        conn.execute(
            """
            UPDATE recommended_autoresearch_tasks
            SET status = 'proposal_created', updated_at = ?
            WHERE id = ?
            """,
            (now, task["id"]),
        )
        proposals.append(
            {
                "proposal_id": proposal_id,
                "task_id": task["id"],
                "domain": task["domain"],
                "metric_id": task["metric_id"],
                "mutation_type": task["mutation_type"],
                "proposal_uri": str(path),
                "validation_experiment_blueprint_id": blueprint_id,
            }
        )
    conn.commit()
    result = {
        "status": "pass",
        "run_id": run_id,
        "proposal_count": len(proposals),
        "validation_blueprint_count": len(proposals),
        "proposals": proposals,
    }
    write_json(artifact_dir / "autoresearch-mutation-proposals.json", result)
    append_jsonl(artifact_dir / "autoresearch-mutations.jsonl", {"event": "autoresearch.mutations_proposed", **result, "at": now})
    return result
