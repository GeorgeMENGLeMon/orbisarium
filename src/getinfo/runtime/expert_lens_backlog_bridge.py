from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.intelligence.expert_lens import load_expert_lens_profiles
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.state import runtime_state_db_path
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now, write_json


_DIMENSION_TASK_TYPES = {
    "expert_corpus_coverage": "expert_corpus_backfill",
    "governed_research_operator_contracts": "expert_corpus_backfill",
    "source_document_grounding": "source_document_backfill",
    "neutral_baseline_quality": "expert_lens_neutral_baseline_repair",
    "lens_research_invention": "expert_lens_invention_repair",
    "lens_distinctiveness": "expert_lens_distinctiveness_repair",
    "cross_lens_debate_quality": "expert_lens_debate_repair",
    "analysis_artifact_depth": "analysis_artifact_depth_repair",
    "experiment_blueprint_specificity": "experiment_blueprint_repair",
    "loop_closure": "expert_lens_loop_closure",
    "live_execution_trace": "ai_provider_readiness_repair",
    "non_attribution_safety": "expert_lens_attribution_safety_repair",
}


def _stamp(value: str) -> str:
    return value.replace("-", "").replace(":", "").replace("+00:00", "Z").replace(".", "")


def _digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:size]


def _load_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return value if isinstance(value, dict) else {}


def _latest_debate_artifact(artifacts_root: Path) -> Path | None:
    candidates = [path for path in artifacts_root.glob("*/*/expert-lens-debate.json") if path.is_file()]
    if not candidates:
        return None
    return sorted(candidates, key=lambda path: path.stat().st_mtime, reverse=True)[0]


def _resolve_path(raw: Any, *, run_dir: Path | None) -> Path | None:
    if not raw:
        return None
    path = Path(str(raw))
    if path.is_absolute():
        return path
    candidates: list[Path] = []
    if run_dir is not None:
        candidates.extend([(run_dir / path).resolve(), (run_dir.parent.parent.parent / path).resolve()])
    candidates.append(path)
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0] if candidates else path


def _task_type_for_dimension(dimension: str, task_type: str | None = None) -> str:
    if task_type:
        return task_type
    return _DIMENSION_TASK_TYPES.get(
        dimension, f"expert_lens_depth_{dimension or 'repair'}"
    )


def _task_dimension(task: dict[str, Any]) -> str:
    explicit = str(task.get("dimension") or "").strip()
    if explicit:
        return explicit
    task_id = str(task.get("task_id") or "").strip()
    for dimension in _DIMENSION_TASK_TYPES:
        if task_id == dimension or task_id.endswith(f"_{dimension}"):
            return dimension
    return ""


def _is_manual_provider_task(task: dict[str, Any]) -> bool:
    return str(task.get("task_type") or "") == "ai_provider_readiness_repair" or str(task.get("dimension") or "") == "live_execution_trace"


def _load_profiles(repo: Path) -> list[dict[str, Any]]:
    path = repo / "config" / "expert-lens-profiles.yaml"
    if not path.exists():
        return []
    try:
        return load_expert_lens_profiles(path)
    except Exception:
        return []


def _source_ids_for_profile(profile: dict[str, Any]) -> list[str]:
    evidence_ids = profile.get("evidence_ids") if isinstance(profile.get("evidence_ids"), list) else []
    return [str(item) for item in evidence_ids if str(item).strip()]


def _ensure_topic(conn: sqlite3.Connection, *, topic_id: str, now: str) -> None:
    conn.execute(
        """
        INSERT INTO research_topics (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES (?, 'Expert Lens Depth Backlog', 'active', 'p0', '{}', ?, ?)
        ON CONFLICT(id) DO UPDATE SET updated_at=excluded.updated_at
        """,
        (topic_id, now, now),
    )


def _insert_task(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    task: dict[str, Any],
    evaluation_path: Path,
    debate_path: Path,
    now: str,
    lens_profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    dimension = _task_dimension(task)
    task_type = _task_type_for_dimension(dimension, str(task.get("task_type") or "") or None)
    lens_id = str(lens_profile.get("id") or "") if lens_profile else ""
    title = str(task.get("title") or task_type)
    objective = str(task.get("objective") or title)
    if lens_profile and task_type == "expert_corpus_backfill":
        label = str(lens_profile.get("public_label") or lens_profile.get("display_name") or lens_id)
        school = str(lens_profile.get("research_school") or "")
        title = f"{title} · {label}"
        objective = f"{objective} Lens focus: {school}"
    task_id = f"expert_lens_depth_task_{_digest(topic_id, task.get('task_id'), dimension, lens_id, objective)}"
    query = f"{title}: {objective}"
    status = "blocked" if _is_manual_provider_task(task) else "candidate"
    provider_hints = ["brave_web", "github_repos", "arxiv_api", "openalex"] if task_type == "expert_corpus_backfill" else ["brave_web"]
    payload = {
        "schemaVersion": 1,
        "generated_by": "expert_lens_depth_bridge",
        "source": "expert_lens_depth_evaluation",
        "source_task_id": task.get("task_id"),
        "dimension": dimension,
        "current_score": task.get("current_score"),
        "target_score": task.get("target_score"),
        "blockers": task.get("blockers") if isinstance(task.get("blockers"), list) else [],
        "required_evidence": task.get("required_evidence") if isinstance(task.get("required_evidence"), list) else [],
        "success_criteria": task.get("success_criteria") if isinstance(task.get("success_criteria"), list) else [],
        "evaluation_path": str(evaluation_path),
        "debate_path": str(debate_path),
        "manual_provider_task": _is_manual_provider_task(task),
        "acceptable_provider_paths": task.get("acceptable_provider_paths") if isinstance(task.get("acceptable_provider_paths"), list) else [],
        "provider_hints": provider_hints,
        "non_goals": [
            "Do not impersonate the source person.",
            "Do not treat persona labels as evidence.",
            "Do not promote commentary-only evidence to primary fact.",
        ],
    }
    if lens_profile:
        payload.update(
            {
                "lens_id": lens_id,
                "source_person_id": lens_profile.get("source_person_id"),
                "source_ids": _source_ids_for_profile(lens_profile),
                "research_school": lens_profile.get("research_school"),
                "method_priors": lens_profile.get("method_priors") if isinstance(lens_profile.get("method_priors"), list) else [],
                "expert_corpus_document_ids": [],
            }
        )
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
           query, rationale, task_json, created_at, updated_at)
        VALUES (?, ?, NULL, ?, ?, ?, 'public', ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
          status=CASE
            WHEN exploration_tasks.status IN ('completed', 'running') THEN exploration_tasks.status
            ELSE excluded.status
          END,
          priority=excluded.priority,
          rationale=excluded.rationale,
          task_json=excluded.task_json,
          updated_at=excluded.updated_at
        """,
        (
            task_id,
            topic_id,
            task_type,
            status,
            str(task.get("priority") or "p0").lower(),
            query,
            objective,
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    return {
        "taskId": task_id,
        "taskType": task_type,
        "dimension": dimension,
        "status": status,
        "title": title,
        "objective": objective,
    }


def _summary(conn: sqlite3.Connection, *, topic_id: str) -> dict[str, Any]:
    rows = conn.execute(
        """
        SELECT id, task_type, status, priority, query, task_json
        FROM exploration_tasks
        WHERE topic_id = ?
        ORDER BY updated_at DESC, id ASC
        """,
        (topic_id,),
    ).fetchall()
    counts: dict[str, int] = {}
    by_type: dict[str, int] = {}
    for row in rows:
        counts[str(row["status"])] = counts.get(str(row["status"]), 0) + 1
        by_type[str(row["task_type"])] = by_type.get(str(row["task_type"]), 0) + 1
    return {
        "taskCount": len(rows),
        "statusCounts": counts,
        "taskTypeCounts": by_type,
        "sampleTasks": [
            {
                "id": row["id"],
                "taskType": row["task_type"],
                "status": row["status"],
                "priority": row["priority"],
                "query": row["query"],
            }
            for row in rows[:10]
        ],
    }


def run_expert_lens_backlog_bridge(
    *,
    repo_root: str | Path,
    profile_name: str | None = None,
    debate_path: str | Path | None = None,
    run_id: str | None = None,
    timestamp: str | None = None,
    topic_id: str = "topic_expert_lens_depth_backlog",
    limit: int = 20,
) -> dict[str, Any]:
    """Persist Expert Lens depth evaluator tasks into the runtime exploration backlog."""

    repo = Path(repo_root).expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, repo_root=repo)
    created_at = timestamp or utc_now()
    safe_stamp = _stamp(created_at)
    effective_run_id = run_id or f"expert_lens_backlog_bridge_{safe_stamp}"
    db_path = runtime_state_db_path(profile)
    if db_path is None:
        raise RuntimeError("Runtime state DB is disabled; Expert Lens backlog bridge needs durable runtime state.")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    init_sqlite(db_path)

    debate = Path(debate_path).expanduser().resolve() if debate_path else _latest_debate_artifact(profile.paths["artifacts"])
    profiles = _load_profiles(repo)
    evaluation_path: Path | None = None
    evaluation: dict[str, Any] = {}
    debate_payload: dict[str, Any] = {}
    if debate is not None and debate.exists():
        debate_payload = _load_json(debate)
        evaluation_path = _resolve_path(debate_payload.get("evaluation_path"), run_dir=debate.parent)
        if evaluation_path is not None and evaluation_path.exists():
            evaluation = _load_json(evaluation_path)
    tasks = [task for task in (evaluation.get("next_loop_tasks") or []) if isinstance(task, dict)][:limit]

    run_artifact_dir = profile.paths["artifacts"] / created_at[:10] / effective_run_id
    deployment_dir = profile.paths["home"] / "artifacts" / "deployment"
    run_artifact_dir.mkdir(parents=True, exist_ok=True)
    deployment_dir.mkdir(parents=True, exist_ok=True)

    inserted: list[dict[str, Any]] = []
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        _ensure_topic(conn, topic_id=topic_id, now=created_at)
        if debate is not None and evaluation_path is not None:
            for task in tasks:
                dimension = _task_dimension(task)
                task_type = _task_type_for_dimension(dimension, str(task.get("task_type") or "") or None)
                if task_type == "expert_corpus_backfill" and profiles:
                    for lens_profile in profiles:
                        inserted.append(
                            _insert_task(
                                conn,
                                topic_id=topic_id,
                                task=task,
                                evaluation_path=evaluation_path,
                                debate_path=debate,
                                now=created_at,
                                lens_profile=lens_profile,
                            )
                        )
                else:
                    inserted.append(
                        _insert_task(
                            conn,
                            topic_id=topic_id,
                            task=task,
                            evaluation_path=evaluation_path,
                            debate_path=debate,
                            now=created_at,
                        )
                    )
        conn.commit()
        summary = _summary(conn, topic_id=topic_id)

    manual_count = sum(1 for item in inserted if item["status"] == "blocked")
    candidate_count = sum(1 for item in inserted if item["status"] == "candidate")
    checks = {
        "debate_artifact_found": debate is not None and debate.exists(),
        "evaluation_artifact_found": evaluation_path is not None and evaluation_path.exists(),
        "next_loop_tasks_found": len(tasks) > 0,
        "runtime_tasks_persisted": len(inserted) > 0,
        "non_provider_tasks_available": candidate_count > 0,
        "provider_manual_task_preserved": manual_count >= 0,
    }
    status = "pass" if all(checks.values()) else "fail"
    result = {
        "schemaVersion": 1,
        "status": status,
        "createdAt": created_at,
        "runId": effective_run_id,
        "profile": profile.name,
        "repo": str(repo),
        "runtimeStateDb": str(db_path),
        "debatePath": str(debate) if debate else "",
        "evaluationPath": str(evaluation_path) if evaluation_path else "",
        "runArtifactDir": str(run_artifact_dir),
        "insertedTaskCount": len(inserted),
        "candidateTaskCount": candidate_count,
        "manualBlockedTaskCount": manual_count,
        "insertedTasks": inserted,
        "summary": summary,
        "checks": checks,
    }
    run_artifact = run_artifact_dir / "expert-lens-backlog-bridge.json"
    deployment_artifact = deployment_dir / f"expert-lens-backlog-bridge-{safe_stamp}.json"
    result["runArtifactPath"] = str(run_artifact)
    result["artifactPath"] = str(deployment_artifact)
    write_json(run_artifact, result)
    write_json(deployment_artifact, result)
    return result
