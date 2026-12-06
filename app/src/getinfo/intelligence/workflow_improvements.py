from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from pathlib import Path
from typing import Any, Mapping

from getinfo.collectors.common import trim_text
from getinfo.utils import utc_now, write_json


_SYSTEM_TARGETS = {
    "collector", "source_registry", "source_discovery", "document_grounding",
    "retrieval", "context_allocation", "agent_orchestration", "analysis_quality_gate",
    "research_invention", "expert_lens", "report_quality", "knowledge_graph",
    "evaluation", "webui",
}
_COMPARISON_FIELDS = {
    "baseline", "treatment", "dataset", "metric", "stopping_rule",
    "falsification_criteria", "estimated_cost",
}


def _stable_id(prefix: str, *parts: object) -> str:
    raw = "\n".join(str(part or "") for part in parts).encode("utf-8")
    return f"{prefix}_{hashlib.sha256(raw).hexdigest()[:18]}"


def _provider_readiness(env: Mapping[str, str]) -> dict[str, bool]:
    return {
        "cpa_chatgpt": bool(env.get("GETINFO_CPA_API_KEY") or env.get("CPA_API_KEY")),
        "deepseek": bool(env.get("GETINFO_DEEPSEEK_API_KEY") or env.get("DEEPSEEK_API_KEY")),
    }


def _json_object(raw: object) -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    try:
        parsed = json.loads(str(raw or "{}"))
    except (TypeError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _string_list(raw: object) -> list[str]:
    if isinstance(raw, str):
        return [raw] if raw.strip() else []
    if not isinstance(raw, list):
        return []
    return [str(item).strip() for item in raw if str(item).strip()]


def _target_components(row: sqlite3.Row, pattern: dict[str, Any]) -> list[str]:
    configured = _string_list(pattern.get("target_components") or pattern.get("reusable_in"))
    if not configured:
        try:
            configured = _string_list(json.loads(row["reusable_in_json"] or "[]"))
        except json.JSONDecodeError:
            configured = []
    return list(dict.fromkeys(item for item in configured if item in _SYSTEM_TARGETS))


def _grounded_source(
    conn: sqlite3.Connection,
    pattern: dict[str, Any],
) -> tuple[dict[str, Any] | None, str | None]:
    document_id = str(pattern.get("source_document_id") or "").strip()
    if not document_id:
        return None, "missing_source_document_id"
    document = conn.execute(
        "SELECT id, source_url, title, source_type, privacy_scope, raw_json FROM source_documents WHERE id=?",
        (document_id,),
    ).fetchone()
    if document is None:
        return None, "missing_source_document"
    requested = _string_list(pattern.get("evidence_chunk_ids"))
    if requested:
        placeholders = ",".join("?" for _ in requested)
        chunks = conn.execute(
            f"SELECT id, text FROM document_chunks WHERE document_id=? AND id IN ({placeholders}) ORDER BY chunk_index",
            (document_id, *requested),
        ).fetchall()
        if len(chunks) != len(set(requested)):
            return None, "missing_grounded_document_chunks"
    else:
        chunks = conn.execute(
            "SELECT id, text FROM document_chunks WHERE document_id=? ORDER BY chunk_index LIMIT 8",
            (document_id,),
        ).fetchall()
    if not chunks:
        return None, "missing_grounded_document_chunks"
    raw = _json_object(document["raw_json"])
    return {
        "document_id": str(document["id"]),
        "title": str(document["title"] or ""),
        "url": str(document["source_url"] or ""),
        "source_type": str(document["source_type"] or ""),
        "privacy_scope": str(document["privacy_scope"] or "public"),
        "chunk_ids": [str(chunk["id"]) for chunk in chunks],
        "evidence_excerpt": trim_text("\n".join(str(chunk["text"] or "") for chunk in chunks), 1200),
        "author": str(pattern.get("researcher") or raw.get("author") or ""),
        "lab": str(pattern.get("lab") or raw.get("lab") or ""),
    }, None


def _comparison_readiness(comparison: dict[str, Any]) -> tuple[bool, list[str]]:
    missing = [field for field in sorted(_COMPARISON_FIELDS) if not str(comparison.get(field) or "").strip()]
    if str(comparison.get("risk") or "").strip().lower() != "low":
        missing.append("risk=low")
    if comparison.get("reversible") is not True:
        missing.append("reversible=true")
    return not missing, missing


def _proposal_note(proposal: dict[str, Any]) -> str:
    source = proposal["source"]
    return "\n".join([
        f"## {proposal['title']}", "",
        f"Source: {source['title']} ({source['url']})",
        f"Researcher/Lab: {source['author'] or 'unknown'} / {source['lab'] or 'unknown'}",
        f"Target components: {', '.join(proposal['target_components'])}",
        f"Suggested change: {proposal['suggested_change']}",
        f"Expected benefit: {proposal['expected_benefit']}",
        f"Risks: {'; '.join(proposal['risks']) or 'Not yet enumerated'}",
        f"Experiment status: {proposal['experiment']['status']}", "",
        "Human approval is required. This proposal cannot mutate code, providers, secrets, sources, or deployment state.",
    ])


def _persist_optional_blueprint(
    conn: sqlite3.Connection,
    *,
    proposal: dict[str, Any],
    comparison: dict[str, Any],
    provider_readiness: dict[str, bool],
    now: str,
) -> str:
    blueprint_id = _stable_id("exp_workflow", proposal["proposal_id"], comparison["baseline"], comparison["treatment"])
    payload = {
        "proposal_id": proposal["proposal_id"],
        "hypothesis": proposal["expected_benefit"],
        **comparison,
        "provider_readiness": provider_readiness,
        "execution_allowed": False,
        "requires_human_approval": True,
        "same_fixture_required": True,
        "same_metric_required": True,
    }
    conn.execute(
        """
        INSERT INTO experiment_blueprints
          (id, topic_id, research_idea_id, tier, experiment_type, title, status,
           dataset, code_plan, compute_estimate, evaluation_metric,
           falsification_criteria, blueprint_json, created_at, updated_at)
        VALUES (?, ?, NULL, 'workflow_validation', 'workflow_improvement_validation', ?,
                'candidate_human_approval', ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, tier, title) DO UPDATE SET
          status=excluded.status, dataset=excluded.dataset, code_plan=excluded.code_plan,
          compute_estimate=excluded.compute_estimate,
          evaluation_metric=excluded.evaluation_metric,
          falsification_criteria=excluded.falsification_criteria,
          blueprint_json=excluded.blueprint_json, updated_at=excluded.updated_at
        """,
        (
            blueprint_id, proposal["topic_id"], f"Validate: {proposal['title']}",
            str(comparison["dataset"]),
            f"Run baseline and treatment on the same fixed fixture. {proposal['suggested_change']}",
            str(comparison["estimated_cost"]), str(comparison["metric"]),
            str(comparison["falsification_criteria"]),
            json.dumps(payload, ensure_ascii=False, sort_keys=True), now, now,
        ),
    )
    return blueprint_id


def propose_workflow_improvements(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    env: Mapping[str, str] | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    values = os.environ if env is None else env
    readiness = _provider_readiness(values)
    rows = conn.execute(
        """
        SELECT id, name, topic_id, pattern_type, reusable_in_json, pattern_json
        FROM method_patterns
        WHERE status IN ('candidate', 'active', 'proposed')
        ORDER BY updated_at DESC, id LIMIT ?
        """,
        (max(1, int(limit)),),
    ).fetchall()
    proposals: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    blueprint_count = 0
    now = utc_now()
    for row in rows:
        pattern = _json_object(row["pattern_json"])
        targets = _target_components(row, pattern)
        if not targets:
            blocked.append({"method_pattern_id": row["id"], "reason": "not_relevant_to_getinformation"})
            continue
        source, blocker = _grounded_source(conn, pattern)
        if blocker:
            blocked.append({"method_pattern_id": row["id"], "reason": blocker})
            continue
        suggested_change = trim_text(str(pattern.get("suggested_change") or ""), 1200)
        expected_benefit = trim_text(str(pattern.get("expected_benefit") or ""), 800)
        if not suggested_change or not expected_benefit:
            blocked.append({"method_pattern_id": row["id"], "reason": "missing_transfer_hypothesis"})
            continue
        proposal_id = _stable_id("workflow_improvement", row["id"], source["document_id"])
        comparison = _json_object(pattern.get("baseline_treatment"))
        comparison_ready, missing = _comparison_readiness(comparison)
        proposal = {
            "proposal_id": proposal_id, "run_id": run_id,
            "topic_id": str(row["topic_id"] or ""), "method_pattern_id": str(row["id"]),
            "title": trim_text(str(row["name"] or "Workflow improvement"), 180),
            "method": trim_text(str(pattern.get("description") or ""), 1200),
            "target_components": targets, "suggested_change": suggested_change,
            "expected_benefit": expected_benefit, "risks": _string_list(pattern.get("risks")),
            "negative_transfer_conditions": _string_list(pattern.get("negative_transfer_conditions")),
            "confidence": float(pattern.get("confidence") or 0.0), "source": source,
            "provider_readiness": readiness, "requiresHumanApproval": True,
            "autoMutationAllowed": False,
            "experiment": {
                "status": "ready_for_human_approval" if comparison_ready else "suggestion_only",
                "missing_requirements": missing, "blueprint_id": None,
            },
        }
        if comparison_ready:
            proposal["experiment"]["blueprint_id"] = _persist_optional_blueprint(
                conn, proposal=proposal, comparison=comparison,
                provider_readiness=readiness, now=now,
            )
            blueprint_count += 1
        conn.execute(
            "DELETE FROM promotion_notes WHERE target_type='workflow_improvement' AND target_id=?",
            (proposal_id,),
        )
        conn.execute(
            """INSERT INTO promotion_notes (id, target_type, target_id, decision, note_md, created_at)
               VALUES (?, 'workflow_improvement', ?, 'proposed_human_review', ?, ?)""",
            (_stable_id("note", proposal_id), proposal_id, _proposal_note(proposal), now),
        )
        proposals.append(proposal)
    artifact_dir.mkdir(parents=True, exist_ok=True)
    artifact_path = artifact_dir / "workflow-improvement-proposals.json"
    write_json(artifact_path, {
        "schema_version": 1, "run_id": run_id, "generated_at": now,
        "proposals": proposals, "blocked": blocked,
        "governance": {
            "proposal_first": True, "human_approval_required": True,
            "automatic_mutation_allowed": False, "experiments_optional": True,
        },
    })
    conn.commit()
    status = "pass" if proposals else "blocked_missing_evidence" if blocked else "no_candidates"
    return {
        "status": status, "run_id": run_id, "formal_proposal_count": len(proposals),
        "blocked_count": len(blocked), "experiment_blueprint_count": blueprint_count,
        "artifact_path": str(artifact_path),
    }
