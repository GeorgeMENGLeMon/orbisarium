from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.utils import append_jsonl, utc_now, write_json


PRIORITY_ORDER = {"p0": 0, "p1": 1, "p2": 2}

_DIRECT_EVIDENCE_TASK_TYPES = {
    "benchmark_protocol_backfill",
    "dataset_provenance_search",
    "mechanism_ablation_search",
    "official_results_search",
    "paper_fulltext_backfill",
    "paper_lineage_backfill",
    "paper_lineage_search",
    "reproduction_or_experiment_probe",
    "reproduction_probe",
    "source_document_backfill",
    "source_document_reread",
    "source_repository_reread",
}
_BOUNDED_FETCH_TASK_TYPES = {
    "paper_fulltext_backfill",
    "source_document_backfill",
    "source_document_reread",
    "source_repository_reread",
}
_CROSS_CHECK_TASK_TYPES = {
    "contradiction_and_counterfactual_check",
    "cross_source_validation",
    "github_implementation_search",
    "lab_strategy_backfill",
}
_BROAD_BACKFILL_TASK_TYPES = {
    "adjacent_topic_search",
    "author_knowledge_backfill",
    "contextual_backfill",
    "neuron_cross_domain_deepening",
    "neuron_gap_deepening",
}


def task_execution_rank(task_type: str, query: str = "") -> int:
    """Prefer bounded primary-evidence checks before open-ended discovery."""

    normalized_type = str(task_type or "").strip().lower()
    normalized_query = str(query or "").strip().lower()
    has_exact_target = bool(
        re.search(r"https?://\S+", normalized_query)
        or re.search(r"\bsite:[a-z0-9.-]+/[^\s]+", normalized_query)
        or re.search(r"\b(?:arxiv:|id:)\d{4}\.\d{4,5}\b", normalized_query)
    )
    if normalized_type in _BOUNDED_FETCH_TASK_TYPES:
        return 0 if has_exact_target else 1
    if normalized_type in _DIRECT_EVIDENCE_TASK_TYPES:
        return 1 if has_exact_target else 2
    if normalized_type in _CROSS_CHECK_TASK_TYPES:
        return 3
    if normalized_type in _BROAD_BACKFILL_TASK_TYPES:
        return 5
    return 4


def task_execution_sort_key(row: Any) -> tuple[int, int, str, str]:
    return (
        PRIORITY_ORDER.get(str(row["priority"] or "p1"), 3),
        task_execution_rank(str(row["task_type"] or ""), str(row["query"] or "")),
        str(row["created_at"] or ""),
        str(row["id"] or ""),
    )


def _fair_rows_by_topic(rows: list[sqlite3.Row]) -> list[sqlite3.Row]:
    """Round-robin topics without crossing priority/execution-rank bands."""

    bands: dict[tuple[int, int], dict[str, list[sqlite3.Row]]] = {}
    band_order: list[tuple[int, int]] = []
    for row in rows:
        sort_key = task_execution_sort_key(row)
        band = (sort_key[0], sort_key[1])
        if band not in bands:
            bands[band] = {}
            band_order.append(band)
        topic_id = str(row["topic_id"] or "")
        bands[band].setdefault(topic_id, []).append(row)

    ordered: list[sqlite3.Row] = []
    for band in band_order:
        topic_queues = bands[band]
        while any(topic_queues.values()):
            for queue in topic_queues.values():
                if queue:
                    ordered.append(queue.pop(0))
    return ordered


def _task_cost(task_type: str) -> int:
    lowered = task_type.lower()
    if any(token in lowered for token in ("paper", "lineage", "lab", "contextual", "author")):
        return 2
    if any(token in lowered for token in ("private", "browser", "zhihu", "logged")):
        return 3
    return 1


def _row_to_item(row: sqlite3.Row, *, cost: int, reason: str | None = None) -> dict[str, Any]:
    return {
        "task_id": row["id"],
        "topic_id": row["topic_id"],
        "task_type": row["task_type"],
        "status": row["status"],
        "priority": row["priority"] or "p1",
        "privacy_scope": row["privacy_scope"],
        "query": row["query"],
        "rationale": row["rationale"],
        "cost": cost,
        **({"reason": reason} if reason else {}),
    }


def _loads(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def schedule_exploration_backlog(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    budget_points: int = 12,
    limit: int = 30,
    execute_private: bool = False,
    generated_by: str | None = None,
    topic_ids: tuple[str, ...] | None = None,
    origin_run_id: str | None = None,
    fair_by_topic: bool = False,
) -> dict[str, Any]:
    """Queue exploration tasks within a small deterministic execution budget.

    The scheduler is deliberately conservative. Public candidate tasks can be
    promoted to `queued`; private/browser/login tasks stay `candidate` unless a
    local run explicitly enables private execution. This keeps VPS public runs
    from accidentally consuming personal logged-in work.
    """

    conn.row_factory = sqlite3.Row
    scoped_topic_ids = tuple(dict.fromkeys(str(item) for item in (topic_ids or ()) if str(item)))
    topic_filter = ""
    params: list[Any] = []
    if scoped_topic_ids:
        topic_filter = f"AND topic_id IN ({','.join('?' for _ in scoped_topic_ids)})"
        params.extend(scoped_topic_ids)
    rows = conn.execute(
        f"""
        SELECT *
        FROM exploration_tasks
        WHERE status IN ('candidate', 'queued')
          {topic_filter}
        ORDER BY
          CASE priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 WHEN 'p2' THEN 2 ELSE 3 END,
          created_at ASC
        """,
        tuple(params),
    ).fetchall()
    if generated_by or origin_run_id:
        rows = [
            row
            for row in rows
            if (
                not generated_by
                or _loads(row["task_json"]).get("generated_by") == generated_by
            )
            and (
                not origin_run_id
                or _loads(row["task_json"]).get("origin_run_id") == origin_run_id
            )
        ]
    rows = sorted(rows, key=task_execution_sort_key)
    if fair_by_topic:
        rows = _fair_rows_by_topic(rows)
    rows = rows[:limit]
    used = 0
    queued: list[dict[str, Any]] = []
    deferred: list[dict[str, Any]] = []
    private_deferred = 0
    now = utc_now()
    for row in rows:
        cost = _task_cost(str(row["task_type"] or ""))
        if row["privacy_scope"] != "public" and not execute_private:
            private_deferred += 1
            deferred.append(_row_to_item(row, cost=cost, reason="private_scope_requires_local_execution"))
            continue
        if used + cost > budget_points:
            deferred.append(_row_to_item(row, cost=cost, reason="budget_exhausted"))
            continue
        used += cost
        queued.append(_row_to_item(row, cost=cost))
        conn.execute(
            """
            UPDATE exploration_tasks
            SET status='queued', updated_at=?
            WHERE id=?
            """,
            (now, row["id"]),
        )
    conn.commit()
    result = {
        "status": "pass",
        "run_id": run_id,
        "inspected": len(rows),
        "queued_count": len(queued),
        "deferred_count": len(deferred),
        "private_deferred_count": private_deferred,
        "budget_used": used,
        "budget_points": budget_points,
        "topic_ids": list(scoped_topic_ids),
        "origin_run_id": origin_run_id,
        "fair_by_topic": fair_by_topic,
        "queued": queued,
        "deferred": deferred,
    }
    artifact_dir.mkdir(parents=True, exist_ok=True)
    write_json(
        artifact_dir / "exploration-backlog-schedule.json",
        {
            "run_id": run_id,
            "budget": {"used": used, "limit": budget_points},
            "topic_ids": list(scoped_topic_ids),
            "origin_run_id": origin_run_id,
            "fair_by_topic": fair_by_topic,
            "queued": queued,
            "deferred": deferred,
            "created_at": now,
        },
    )
    append_jsonl(
        artifact_dir / "exploration-scheduler.jsonl",
        {
            "event": "exploration_scheduler.completed",
            **{key: result[key] for key in ("run_id", "inspected", "queued_count", "deferred_count", "private_deferred_count", "budget_used", "budget_points", "topic_ids", "origin_run_id", "fair_by_topic")},
            "at": now,
        },
    )
    return result
