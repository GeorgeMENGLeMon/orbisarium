from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.utils import append_jsonl, utc_now, write_json


def _digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:size]


def _artifact_root(artifact_dir: Path) -> Path:
    resolved = artifact_dir.resolve()
    for parent in [resolved, *resolved.parents]:
        if parent.name == "runs":
            return parent.parent
    return resolved


def _write_promotion_artifact(
    *,
    artifact_dir: Path,
    run_id: str,
    candidate_id: str,
    candidate: dict[str, Any],
    evidence: dict[str, Any],
    evaluation_status: str,
    note_id: str,
    created_at: str,
) -> Path:
    promotion_dir = _artifact_root(artifact_dir) / "evolution" / "skill-promotions"
    promotion_dir.mkdir(parents=True, exist_ok=True)
    path = promotion_dir / f"{candidate_id}-{_digest(run_id, note_id)}.json"
    write_json(
        path,
        {
            "schemaVersion": 1,
            "status": "proposal",
            "targetType": "skill_candidate",
            "skillCandidateId": candidate_id,
            "skillName": candidate["name"],
            "runId": run_id,
            "createdAt": created_at,
            "requiresHumanApproval": True,
            "activationAllowed": False,
            "decision": "proposal",
            "evidence": evidence,
            "evaluation": {
                "status": evaluation_status,
                "score": float(candidate["score"]),
            },
            "promotionNoteId": note_id,
            "promotionNote": (
                f"## {candidate['name']}\n\n"
                f"{candidate['reason']}\n\n"
                f"Score: {candidate['score']:.2f}\n\n"
                "Human approval is required before activation."
            ),
        },
    )
    return path


def _write_evolution_proposal_artifact(
    *,
    artifact_dir: Path,
    proposal_type: str,
    proposal_id: str,
    payload: dict[str, Any],
) -> Path:
    proposal_dir = _artifact_root(artifact_dir) / "evolution" / proposal_type
    proposal_dir.mkdir(parents=True, exist_ok=True)
    path = proposal_dir / f"{proposal_id}.json"
    write_json(path, payload)
    return path


def _insert_proposal_note(
    conn: sqlite3.Connection,
    *,
    note_id: str,
    target_type: str,
    target_id: str,
    note_md: str,
    created_at: str,
) -> None:
    conn.execute(
        """
        INSERT INTO promotion_notes (id, target_type, target_id, decision, note_md, created_at)
        VALUES (?, ?, ?, 'proposal', ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          note_md=excluded.note_md,
          created_at=excluded.created_at
        """,
        (note_id, target_type, target_id, note_md, created_at),
    )


def _failed_run_repair_candidates(conn: sqlite3.Connection, *, limit: int = 5) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT id, contract_id, status, started_at, finished_at, artifact_dir
        FROM runs
        WHERE LOWER(status) NOT IN ('pass', 'passed', 'completed', 'success')
        ORDER BY started_at DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [dict(row) for row in rows]


def _source_repair_candidates(conn: sqlite3.Connection, *, limit: int = 8) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT
          sh.source_id,
          sh.success_count,
          sh.failure_count,
          sh.last_status,
          sh.last_run_id,
          sh.updated_at,
          s.name,
          s.type,
          s.platform,
          s.collector,
          s.status AS source_status
        FROM source_health sh
        LEFT JOIN sources s ON s.id = sh.source_id
        WHERE sh.failure_count > 0
          AND (sh.failure_count >= sh.success_count OR LOWER(COALESCE(sh.last_status, '')) NOT IN ('pass', 'passed', 'success'))
        ORDER BY sh.failure_count DESC, sh.updated_at DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [dict(row) for row in rows]


def _blocked_analysis_candidates(conn: sqlite3.Connection, *, limit: int = 5) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT id, run_id, topic_id, status, artifact_json, quality_json, created_at, updated_at
        FROM analysis_artifacts
        WHERE status != 'pass'
           OR quality_json LIKE '%blocker%'
           OR quality_json LIKE '%missing_source_document_chunks%'
        ORDER BY updated_at DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    candidates: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        try:
            item["quality"] = json.loads(str(item.pop("quality_json") or "{}"))
        except json.JSONDecodeError:
            item["quality"] = {}
        try:
            item["artifact"] = json.loads(str(item.pop("artifact_json") or "{}"))
        except json.JSONDecodeError:
            item["artifact"] = {}
        candidates.append(item)
    return candidates


def _write_failed_run_repair_proposals(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    created_at: str,
) -> int:
    count = 0
    for failed in _failed_run_repair_candidates(conn):
        proposal_id = f"failed_run_repair_{_digest(failed['id'], failed['status'])}"
        note_id = f"promotion_note_{_digest(run_id, proposal_id)}"
        proposal = {
            "schemaVersion": 1,
            "status": "proposal",
            "targetType": "failed_run_repair",
            "proposalId": proposal_id,
            "runId": run_id,
            "failedRun": failed,
            "requiresHumanApproval": True,
            "activationAllowed": False,
            "allowedActions": [
                "inspect_trace",
                "create_patch_branch",
                "write_repair_plan",
                "add_regression_test",
            ],
            "forbiddenActions": [
                "modify_secrets",
                "activate_provider",
                "delete_sources",
                "deploy_without_review",
            ],
            "repairPlan": [
                "Inspect the failed run trace and summary artifacts.",
                "Identify whether the failure is collector, provider, storage, report, or WebUI related.",
                "Create a patch/proposal artifact with a focused regression test.",
                "Leave production config unchanged until human approval.",
            ],
            "createdAt": created_at,
        }
        path = _write_evolution_proposal_artifact(
            artifact_dir=artifact_dir,
            proposal_type="failed-run-repairs",
            proposal_id=proposal_id,
            payload=proposal,
        )
        _insert_proposal_note(
            conn,
            note_id=note_id,
            target_type="failed_run_repair",
            target_id=proposal_id,
            note_md=(
                f"## Failed run repair: {failed['id']}\n\n"
                f"Contract: `{failed['contract_id']}`\n\n"
                f"Status: `{failed['status']}`\n\n"
                f"Artifact dir: `{failed['artifact_dir']}`\n\n"
                f"Proposal artifact: `{path}`\n\n"
                "Human approval is required before deployment or config mutation."
            ),
            created_at=created_at,
        )
        append_jsonl(
            artifact_dir / "skill-factory-loop.jsonl",
            {
                "event": "evolution.failed_run_repair_proposed",
                "proposal_id": proposal_id,
                "failed_run_id": failed["id"],
                "proposal_artifact": str(path),
                "at": created_at,
            },
        )
        count += 1
    return count


def _write_source_repair_proposals(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    created_at: str,
) -> int:
    count = 0
    for source in _source_repair_candidates(conn):
        proposal_id = f"source_repair_{_digest(source['source_id'], source.get('last_status'))}"
        note_id = f"promotion_note_{_digest(run_id, proposal_id)}"
        proposal = {
            "schemaVersion": 1,
            "status": "proposal",
            "targetType": "source_repair",
            "proposalId": proposal_id,
            "runId": run_id,
            "source": source,
            "requiresHumanApproval": True,
            "activationAllowed": False,
            "allowedActions": [
                "inspect_source_health",
                "add_collector_fixture",
                "propose_pause_or_degrade",
                "propose_fallback_route",
            ],
            "forbiddenActions": [
                "delete_source",
                "promote_to_active",
                "enable_paid_provider",
                "modify_secrets",
            ],
            "repairPlan": [
                "Check whether the source failure is transient, auth-related, parser-related, or rate-limit related.",
                "Add a deterministic fixture reproducing the failing payload shape.",
                "Prefer fallback/degrade/pause proposal over direct production mutation.",
                "Require a human promotion note before source status changes to active/paused.",
            ],
            "createdAt": created_at,
        }
        path = _write_evolution_proposal_artifact(
            artifact_dir=artifact_dir,
            proposal_type="source-repairs",
            proposal_id=proposal_id,
            payload=proposal,
        )
        _insert_proposal_note(
            conn,
            note_id=note_id,
            target_type="source_repair",
            target_id=proposal_id,
            note_md=(
                f"## Source repair: {source['source_id']}\n\n"
                f"Name: {source.get('name') or 'unknown'}\n\n"
                f"Failures: {source['failure_count']} · Successes: {source['success_count']} · Last status: `{source.get('last_status')}`\n\n"
                f"Proposal artifact: `{path}`\n\n"
                "This is a proposal only; source deletion, activation, or secret changes are forbidden without approval."
            ),
            created_at=created_at,
        )
        append_jsonl(
            artifact_dir / "skill-factory-loop.jsonl",
            {
                "event": "evolution.source_repair_proposed",
                "proposal_id": proposal_id,
                "source_id": source["source_id"],
                "proposal_artifact": str(path),
                "at": created_at,
            },
        )
        count += 1
    return count


def _write_analysis_repair_proposals(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    created_at: str,
) -> int:
    count = 0
    for artifact in _blocked_analysis_candidates(conn):
        blockers = artifact.get("quality", {}).get("blockers") if isinstance(artifact.get("quality"), dict) else []
        proposal_id = f"analysis_repair_{_digest(artifact['id'], blockers)}"
        note_id = f"promotion_note_{_digest(run_id, proposal_id)}"
        proposal = {
            "schemaVersion": 1,
            "status": "proposal",
            "targetType": "analysis_repair",
            "proposalId": proposal_id,
            "runId": run_id,
            "analysisArtifact": artifact,
            "requiresHumanApproval": True,
            "activationAllowed": False,
            "allowedActions": [
                "schedule_source_document_grounding",
                "create_exploration_task",
                "add_quality_fixture",
                "write_analysis_gap_report",
            ],
            "forbiddenActions": [
                "render_shallow_report_as_final",
                "invent_missing_sources",
                "mark_private_evidence_public",
            ],
            "repairPlan": [
                "Inspect missing source chunks, expert lens depth score, and analysis blockers.",
                "Queue the minimum public exploration tasks needed to fill missing evidence.",
                "Add a regression fixture so shallow artifacts stay blocked.",
                "Re-run daily-heavy only after document grounding and quality gates pass.",
            ],
            "createdAt": created_at,
        }
        path = _write_evolution_proposal_artifact(
            artifact_dir=artifact_dir,
            proposal_type="analysis-repairs",
            proposal_id=proposal_id,
            payload=proposal,
        )
        _insert_proposal_note(
            conn,
            note_id=note_id,
            target_type="analysis_repair",
            target_id=proposal_id,
            note_md=(
                f"## Analysis repair: {artifact['id']}\n\n"
                f"Topic: `{artifact['topic_id']}`\n\n"
                f"Blockers: `{blockers}`\n\n"
                f"Proposal artifact: `{path}`\n\n"
                "Do not render this analysis as final until grounding and quality gates pass."
            ),
            created_at=created_at,
        )
        append_jsonl(
            artifact_dir / "skill-factory-loop.jsonl",
            {
                "event": "evolution.analysis_repair_proposed",
                "proposal_id": proposal_id,
                "analysis_artifact_id": artifact["id"],
                "proposal_artifact": str(path),
                "at": created_at,
            },
        )
        count += 1
    return count


def run_skill_factory_loop(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
) -> dict[str, Any]:
    """Create skill candidates from repeated successful loop evidence.

    No skill is promoted to active automatically. This only creates candidates,
    evaluations, and promotion notes for human review.
    """

    trace_path = artifact_dir / "skill-factory-loop.jsonl"
    completed_explorations = conn.execute("SELECT COUNT(*) FROM exploration_tasks WHERE status = 'completed'").fetchone()[0]
    ready_experiments = conn.execute("SELECT COUNT(*) FROM result_evaluations WHERE status = 'ready'").fetchone()[0]
    analysis_count = conn.execute("SELECT COUNT(*) FROM analysis_artifacts WHERE status = 'pass'").fetchone()[0]
    candidates: list[dict[str, Any]] = []
    if completed_explorations:
        candidates.append(
            {
                "name": "getinfo-exploration-task-runner",
                "reason": "Completed exploration tasks can be turned into a reusable search/backfill workflow.",
                "score": min(1.0, 0.45 + completed_explorations * 0.1),
            }
        )
    if ready_experiments:
        candidates.append(
            {
                "name": "getinfo-reproduction-planner",
                "reason": "Ready experiment evaluations show reproduction plans can be compiled into repeatable experiment artifacts.",
                "score": min(1.0, 0.5 + ready_experiments * 0.1),
            }
        )
    if analysis_count:
        candidates.append(
            {
                "name": "getinfo-analysis-artifact-writer",
                "reason": "Passing analysis artifacts can be standardized into a stronger analysis-first writing skill.",
                "score": min(1.0, 0.5 + analysis_count * 0.05),
            }
        )
    created = 0
    now = utc_now()
    for candidate in candidates:
        candidate_id = f"skill_candidate_{_digest(candidate['name'])}"
        evaluation_status = "probation_ready" if candidate["score"] >= 0.7 else "needs_more_evidence"
        evidence = {
            "run_id": run_id,
            "completed_explorations": completed_explorations,
            "ready_experiments": ready_experiments,
            "analysis_artifacts": analysis_count,
            "reason": candidate["reason"],
        }
        conn.execute(
            """
            INSERT INTO skill_candidates (id, name, status, evidence_json, created_at)
            VALUES (?, ?, 'candidate', ?, ?)
            ON CONFLICT(id) DO UPDATE SET evidence_json=excluded.evidence_json
            """,
            (candidate_id, candidate["name"], json.dumps(evidence, ensure_ascii=False, sort_keys=True), now),
        )
        conn.execute(
            """
            INSERT INTO skill_evaluations
              (id, skill_candidate_id, run_id, status, score, eval_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET status=excluded.status, score=excluded.score, eval_json=excluded.eval_json
            """,
            (
                f"skill_eval_{_digest(run_id, candidate_id)}",
                candidate_id,
                run_id,
                evaluation_status,
                float(candidate["score"]),
                json.dumps(evidence, ensure_ascii=False, sort_keys=True),
                now,
            ),
        )
        note_id = f"promotion_note_{_digest(run_id, candidate_id)}"
        conn.execute(
            """
            INSERT INTO promotion_notes (id, target_type, target_id, decision, note_md, created_at)
            VALUES (?, 'skill_candidate', ?, 'proposal', ?, ?)
            ON CONFLICT(id) DO UPDATE SET note_md=excluded.note_md
            """,
            (
                note_id,
                candidate_id,
                f"## {candidate['name']}\n\n{candidate['reason']}\n\nScore: {candidate['score']:.2f}\n\nHuman approval is required before activation.",
                now,
            ),
        )
        promotion_artifact = _write_promotion_artifact(
            artifact_dir=artifact_dir,
            run_id=run_id,
            candidate_id=candidate_id,
            candidate=candidate,
            evidence=evidence,
            evaluation_status=evaluation_status,
            note_id=note_id,
            created_at=now,
        )
        created += 1
        append_jsonl(
            trace_path,
            {
                "event": "skill_candidate.proposed",
                "skill_candidate_id": candidate_id,
                "promotion_artifact": str(promotion_artifact),
                "at": now,
            },
        )
    failed_run_repair_count = _write_failed_run_repair_proposals(
        conn,
        run_id=run_id,
        artifact_dir=artifact_dir,
        created_at=now,
    )
    source_repair_count = _write_source_repair_proposals(
        conn,
        run_id=run_id,
        artifact_dir=artifact_dir,
        created_at=now,
    )
    analysis_repair_count = _write_analysis_repair_proposals(
        conn,
        run_id=run_id,
        artifact_dir=artifact_dir,
        created_at=now,
    )
    conn.commit()
    result = {
        "status": "pass",
        "skill_candidate_count": created,
        "failed_run_repair_proposal_count": failed_run_repair_count,
        "source_repair_proposal_count": source_repair_count,
        "analysis_repair_proposal_count": analysis_repair_count,
        "evolution_proposal_count": failed_run_repair_count + source_repair_count + analysis_repair_count,
    }
    append_jsonl(trace_path, {"event": "skill_factory.completed", **result, "at": utc_now()})
    return result
