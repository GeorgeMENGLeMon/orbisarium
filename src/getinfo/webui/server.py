from __future__ import annotations

import html
import json
import mimetypes
import os
import re
import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

from getinfo.api.dependencies import RepositoryBackend, ResourceNotFound
from getinfo.runtime.context import RuntimeContext
from getinfo.runtime.doctor import run_runtime_doctor
from getinfo.runtime.goal_loop import run_goal_loop_status
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.state import runtime_state_db_path
from getinfo.studyos.draft_queue import studyos_export_summary


@dataclass
class RunRecord:
    run_id: str
    status: str
    contract_id: str | None
    artifact_dir: Path
    summary_path: Path
    trace_path: Path | None
    started_at: str | None
    finished_at: str | None


def discover_runs(artifacts_root: Path, *, limit: int = 50) -> list[RunRecord]:
    runs: list[RunRecord] = []
    for summary_path in artifacts_root.glob("*/*/summary.json"):
        try:
            payload = json.loads(summary_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        artifact_dir = summary_path.parent
        trace_path = artifact_dir / "trace.jsonl"
        runs.append(
            RunRecord(
                run_id=payload.get("run_id", artifact_dir.name),
                status=payload.get("status", "unknown"),
                contract_id=payload.get("contract_id"),
                artifact_dir=artifact_dir,
                summary_path=summary_path,
                trace_path=trace_path if trace_path.exists() else None,
                started_at=payload.get("started_at"),
                finished_at=payload.get("finished_at"),
            )
        )
    runs.sort(key=lambda item: item.summary_path.stat().st_mtime, reverse=True)
    return runs[:limit]


def discover_reports(reports_root: Path, *, limit: int = 30) -> list[Path]:
    files = [path for path in reports_root.glob("**/*.md") if path.is_file()]
    files.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    return files[:limit]


def _capsule_candidates(artifacts_root: Path) -> list[Path]:
    if not artifacts_root.exists():
        return []
    return [
        path
        for path in artifacts_root.rglob("run.sqlite")
        if path.is_file()
    ]


def latest_capsule(artifacts_root: Path) -> Path | None:
    candidates = _capsule_candidates(artifacts_root)
    if not candidates:
        return None
    candidates.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    return candidates[0]


def _safe_json_loads(value: object) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if not isinstance(value, str) or not value.strip():
        return {}
    try:
        payload = json.loads(value)
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def sqlite_overview(db_path: Path | None) -> dict[str, Any]:
    if db_path is None or not db_path.exists():
        return {"available": False}
    overview: dict[str, Any] = {"available": True, "path": str(db_path)}
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        tables = [
            "runs",
            "sources",
            "people",
            "candidate_items",
            "signal_scores",
            "signal_events",
            "source_documents",
            "document_chunks",
            "exploration_tasks",
            "exploration_runs",
            "research_ideas",
            "research_institute_cycles",
            "hypothesis_portfolio_items",
            "research_action_items",
            "experiment_blueprints",
            "experiment_runs",
            "user_feedback",
            "quality_reports",
            "studyos_exports",
            "autoresearch_metric_observations",
            "autoresearch_baselines",
            "recommended_autoresearch_tasks",
            "autoresearch_mutation_proposals",
            "autoresearch_patch_plans",
            "autoresearch_patch_bundles",
            "autoresearch_patch_executions",
            "autoresearch_candidate_patch_runs",
            "autoresearch_candidate_patch_evaluations",
            "autoresearch_candidate_patch_execution_results",
            "research_dossiers",
            "dossier_evidence",
            "dossier_questions",
            "dossier_hypotheses",
            "dossier_forecasts",
            "dossier_actions",
            "dossier_snapshots",
        ]
        counts: dict[str, int] = {}
        for table in tables:
            try:
                counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            except sqlite3.Error:
                continue
        overview["counts"] = counts
        if "candidate_items" in counts:
            try:
                rows = conn.execute(
                    """
                    SELECT status, COUNT(*) AS n
                    FROM candidate_items
                    GROUP BY status
                    ORDER BY n DESC
                    """
                ).fetchall()
                overview["candidate_status"] = {row["status"]: row["n"] for row in rows}
            except sqlite3.Error:
                pass
    return overview


def exploration_backlog_summary(db_path: Path | None, *, limit: int = 8) -> dict[str, Any]:
    if db_path is None or not db_path.exists():
        return {"available": False, "counts": {}, "privacyCounts": {}, "items": []}
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            status_rows = conn.execute(
                """
                SELECT status, COUNT(*) AS n
                FROM exploration_tasks
                GROUP BY status
                ORDER BY n DESC
                """
            ).fetchall()
            privacy_rows = conn.execute(
                """
                SELECT privacy_scope, COUNT(*) AS n
                FROM exploration_tasks
                GROUP BY privacy_scope
                ORDER BY n DESC
                """
            ).fetchall()
            task_rows = conn.execute(
                """
                SELECT
                  et.id,
                  et.topic_id,
                  COALESCE(rt.title, et.topic_id) AS topic_title,
                  et.task_type,
                  et.status,
                  et.priority,
                  et.privacy_scope,
                  et.query,
                  et.rationale,
                  et.task_json,
                  et.updated_at
                FROM exploration_tasks et
                LEFT JOIN research_topics rt ON rt.id = et.topic_id
                WHERE et.status IN ('queued', 'candidate', 'blocked')
                ORDER BY
                  CASE et.status WHEN 'queued' THEN 0 WHEN 'candidate' THEN 1 ELSE 2 END,
                  CASE et.priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 WHEN 'p2' THEN 2 ELSE 3 END,
                  et.updated_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
    except sqlite3.Error:
        return {"available": False, "counts": {}, "privacyCounts": {}, "items": []}
    items = []
    for row in task_rows:
        try:
            task_payload = json.loads(row["task_json"])
        except Exception:
            task_payload = {}
        spec = task_payload.get("research_task_spec") if isinstance(task_payload.get("research_task_spec"), dict) else {}
        items.append({
            "id": row["id"],
            "title": row["query"],
            "note": f"{row['task_type']} · {row['status']} · {row['topic_title']}",
            "taskType": row["task_type"],
            "status": row["status"],
            "priority": (row["priority"] or "p1").upper(),
            "privacyScope": row["privacy_scope"],
            "topicId": row["topic_id"],
            "topicTitle": row["topic_title"],
            "rationale": row["rationale"],
            "providerHints": [str(item) for item in spec.get("provider_hints", []) if item] if isinstance(spec.get("provider_hints"), list) else [],
            "evidenceExpectations": [str(item) for item in spec.get("evidence_expectations", []) if item] if isinstance(spec.get("evidence_expectations"), list) else [],
            "outputRoutes": [str(item) for item in spec.get("output_routes", []) if item] if isinstance(spec.get("output_routes"), list) else [],
        })
    return {
        "available": True,
        "counts": {row["status"]: row["n"] for row in status_rows},
        "privacyCounts": {row["privacy_scope"]: row["n"] for row in privacy_rows},
        "items": items,
    }


def _source_universe_registry_gap_summary(artifacts_home: Path | None, *, limit: int = 10) -> dict[str, Any]:
    if artifacts_home is None:
        return {"available": False, "status": "missing", "items": []}
    path = _latest_json_direct(artifacts_home / "deployment", ["source-universe-registry-gap-*.json"])
    if path is None:
        return {"available": False, "status": "missing", "items": []}
    raw = _read_json_file(path)
    missing = raw.get("missingSources") if isinstance(raw.get("missingSources"), list) else []
    proposal = raw.get("proposal") if isinstance(raw.get("proposal"), dict) else {}
    return {
        "available": True,
        "status": str(raw.get("status") or "unknown"),
        "path": str(path),
        "seedSourceCount": int(raw.get("seedSourceCount") or 0),
        "registrySourceCount": int(raw.get("registrySourceCount") or 0),
        "missingRegistrySourceCount": int(raw.get("missingRegistrySourceCount") or 0),
        "reportedMissingSourceCount": int(raw.get("reportedMissingSourceCount") or len(missing)),
        "opportunityMissingSourceCount": int(raw.get("opportunityMissingSourceCount") or 0),
        "proposalType": str(proposal.get("type") or ""),
        "proposalStatus": str(proposal.get("status") or ""),
        "recommendedAction": str(proposal.get("recommendedAction") or ""),
        "items": [
            {
                "id": str(item.get("id") or ""),
                "name": str(item.get("name") or item.get("id") or ""),
                "type": str(item.get("type") or ""),
                "platform": str(item.get("platform") or ""),
                "url": str(item.get("url") or ""),
                "domainId": str(item.get("domainId") or ""),
                "familyId": str(item.get("familyId") or ""),
                "taskType": str(item.get("taskType") or ""),
            }
            for item in missing[:limit]
            if isinstance(item, dict)
        ],
    }


def _source_registry_promotion_summary(artifacts_home: Path | None, *, limit: int = 8) -> dict[str, Any]:
    if artifacts_home is None:
        return {"available": False, "status": "missing", "items": []}
    path = _latest_json_direct(artifacts_home / "evolution" / "source-registry-promotions", ["*.json"])
    if path is None:
        return {"available": False, "status": "missing", "items": []}
    raw = _read_json_file(path)
    entries = raw.get("candidateEntries") if isinstance(raw.get("candidateEntries"), list) else []
    summary = raw.get("summary") if isinstance(raw.get("summary"), dict) else {}
    return {
        "available": True,
        "status": str(raw.get("status") or "unknown"),
        "path": str(path),
        "proposalId": str(raw.get("proposalId") or path.stem),
        "targetType": str(raw.get("targetType") or ""),
        "requiresHumanApproval": bool(raw.get("requiresHumanApproval")),
        "activationAllowed": bool(raw.get("activationAllowed")),
        "productionMutationAllowed": bool(raw.get("productionMutationAllowed")),
        "candidateEntryCount": int(summary.get("candidateEntryCount") or len(entries)),
        "opportunityMissingSourceCount": int(summary.get("opportunityMissingSourceCount") or 0),
        "priorityCounts": summary.get("priorityCounts") if isinstance(summary.get("priorityCounts"), dict) else {},
        "items": [
            {
                "id": str(item.get("id") or ""),
                "name": str(item.get("name") or item.get("id") or ""),
                "type": str(item.get("type") or ""),
                "platform": str(item.get("platform") or ""),
                "url": str(item.get("url") or ""),
                "status": str(item.get("status") or ""),
                "tier": str(item.get("tier") or ""),
                "collector": str(item.get("collector") or ""),
                "branches": [str(branch) for branch in item.get("branches", []) if branch] if isinstance(item.get("branches"), list) else [],
            }
            for item in entries[:limit]
            if isinstance(item, dict)
        ],
    }


def _source_registry_promotion_smoke_summary(artifacts_home: Path | None, *, limit: int = 8) -> dict[str, Any]:
    if artifacts_home is None:
        return {"available": False, "status": "missing", "items": []}
    path = _latest_json_direct(artifacts_home / "deployment", ["source-registry-promotion-smoke-*.json"])
    if path is None:
        return {"available": False, "status": "missing", "items": []}
    raw = _read_json_file(path)
    coverage = raw.get("coverage") if isinstance(raw.get("coverage"), dict) else {}
    checks = raw.get("checks") if isinstance(raw.get("checks"), dict) else {}
    return {
        "available": True,
        "status": str(raw.get("status") or "unknown"),
        "path": str(path),
        "proposalId": str(raw.get("proposalId") or ""),
        "dryRun": bool(raw.get("dryRun")),
        "sourceCount": int(coverage.get("source_count") or 0),
        "sourceTypeCount": int(coverage.get("source_type_count") or 0),
        "failedSourceCount": int(coverage.get("failed_source_count") or 0),
        "missingRuntimeSourceIds": [str(item) for item in raw.get("missingRuntimeSourceIds", []) if item] if isinstance(raw.get("missingRuntimeSourceIds"), list) else [],
        "checks": {str(key): bool(value) for key, value in checks.items()},
        "items": [
            {
                "id": str(source_id),
            }
            for source_id in (raw.get("sourceIds") if isinstance(raw.get("sourceIds"), list) else [])[:limit]
        ],
    }


def _source_registry_promotion_apply_summary(artifacts_home: Path | None, *, limit: int = 8) -> dict[str, Any]:
    if artifacts_home is None:
        return {"available": False, "status": "missing", "items": []}
    path = _latest_json_direct(artifacts_home / "deployment", ["source-registry-promotion-apply-*.json"])
    if path is None:
        return {"available": False, "status": "missing", "items": []}
    raw = _read_json_file(path)
    entries = raw.get("candidateEntries") if isinstance(raw.get("candidateEntries"), list) else []
    checks = raw.get("checks") if isinstance(raw.get("checks"), dict) else {}
    return {
        "available": True,
        "status": str(raw.get("status") or "unknown"),
        "path": str(path),
        "proposalId": str(raw.get("proposalId") or ""),
        "execute": bool(raw.get("execute")),
        "applied": bool(raw.get("applied")),
        "candidateEntryCount": int(raw.get("candidateEntryCount") or len(entries)),
        "skippedExistingCount": int(raw.get("skippedExistingCount") or 0),
        "backupPath": str(raw.get("backupPath") or ""),
        "checks": {str(key): bool(value) for key, value in checks.items()},
        "items": [
            {
                "id": str(item.get("id") or ""),
                "name": str(item.get("name") or item.get("id") or ""),
                "type": str(item.get("type") or ""),
                "platform": str(item.get("platform") or ""),
                "url": str(item.get("url") or ""),
                "status": str(item.get("status") or ""),
                "tier": str(item.get("tier") or ""),
                "collector": str(item.get("collector") or ""),
            }
            for item in entries[:limit]
            if isinstance(item, dict)
        ],
    }


def source_universe_summary(db_path: Path | None, *, limit: int = 10, artifacts_home: Path | None = None) -> dict[str, Any]:
    registry_gap = _source_universe_registry_gap_summary(artifacts_home, limit=limit)
    registry_promotion = _source_registry_promotion_summary(artifacts_home, limit=limit)
    registry_promotion_smoke = _source_registry_promotion_smoke_summary(artifacts_home, limit=limit)
    registry_promotion_apply = _source_registry_promotion_apply_summary(artifacts_home, limit=limit)
    if db_path is None or not db_path.exists():
        return {
            "available": False,
            "counts": {},
            "statusCounts": {},
            "taskTypeCounts": {},
            "domainCounts": {},
            "familyCounts": {},
            "seedSourceCount": 0,
            "items": [],
            "families": [],
            "registryGap": registry_gap,
            "registryPromotion": registry_promotion,
            "registryPromotionSmoke": registry_promotion_smoke,
            "registryPromotionApply": registry_promotion_apply,
        }
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            task_rows = conn.execute(
                """
                SELECT
                  et.id,
                  et.topic_id,
                  COALESCE(rt.title, et.topic_id) AS topic_title,
                  et.task_type,
                  et.status,
                  et.priority,
                  et.privacy_scope,
                  et.query,
                  et.rationale,
                  et.task_json,
                  et.updated_at
                FROM exploration_tasks et
                LEFT JOIN research_topics rt ON rt.id = et.topic_id
                WHERE et.task_json LIKE '%source_universe.plan%'
                ORDER BY
                  CASE et.status WHEN 'queued' THEN 0 WHEN 'candidate' THEN 1 WHEN 'blocked' THEN 2 ELSE 3 END,
                  CASE et.priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 WHEN 'p2' THEN 2 ELSE 3 END,
                  et.updated_at DESC
                """
            ).fetchall()
            seed_rows = conn.execute(
                """
                SELECT id, name, type, platform, status, raw_json
                FROM sources
                WHERE raw_json LIKE '%"source_universe"%'
                """
            ).fetchall()
    except sqlite3.Error:
        return {
            "available": False,
            "counts": {},
            "statusCounts": {},
            "taskTypeCounts": {},
            "domainCounts": {},
            "familyCounts": {},
            "seedSourceCount": 0,
            "items": [],
            "families": [],
            "registryGap": registry_gap,
            "registryPromotion": registry_promotion,
            "registryPromotionSmoke": registry_promotion_smoke,
            "registryPromotionApply": registry_promotion_apply,
        }

    status_counts: dict[str, int] = {}
    task_type_counts: dict[str, int] = {}
    priority_counts: dict[str, int] = {}
    domain_counts: dict[str, int] = {}
    family_counts: dict[str, int] = {}
    route_counts: dict[str, int] = {}
    provider_counts: dict[str, int] = {}
    items: list[dict[str, Any]] = []

    for row in task_rows:
        task_payload = _safe_json_loads(row["task_json"])
        spec = task_payload.get("research_task_spec") if isinstance(task_payload.get("research_task_spec"), dict) else {}
        domain_id = str(task_payload.get("domain_id") or spec.get("domain_id") or "unknown")
        family_id = str(task_payload.get("family_id") or spec.get("family_id") or "unknown")
        status = str(row["status"] or "unknown")
        task_type = str(row["task_type"] or "unknown")
        priority = str(row["priority"] or "p1")
        status_counts[status] = status_counts.get(status, 0) + 1
        task_type_counts[task_type] = task_type_counts.get(task_type, 0) + 1
        priority_counts[priority] = priority_counts.get(priority, 0) + 1
        domain_counts[domain_id] = domain_counts.get(domain_id, 0) + 1
        family_counts[family_id] = family_counts.get(family_id, 0) + 1
        output_routes = [str(item) for item in spec.get("output_routes", []) if item] if isinstance(spec.get("output_routes"), list) else []
        provider_hints = [str(item) for item in spec.get("provider_hints", []) if item] if isinstance(spec.get("provider_hints"), list) else []
        evidence_expectations = [str(item) for item in spec.get("evidence_expectations", []) if item] if isinstance(spec.get("evidence_expectations"), list) else []
        for route in output_routes:
            route_counts[route] = route_counts.get(route, 0) + 1
        for provider in provider_hints:
            provider_counts[provider] = provider_counts.get(provider, 0) + 1
        if len(items) < limit:
            items.append(
                {
                    "id": row["id"],
                    "title": row["query"],
                    "note": f"{family_id} · {status} · {row['topic_title']}",
                    "domainId": domain_id,
                    "familyId": family_id,
                    "familyTitle": str(task_payload.get("family_title") or family_id),
                    "domainTitle": str(task_payload.get("domain_title") or domain_id),
                    "taskType": task_type,
                    "status": status,
                    "priority": priority.upper(),
                    "privacyScope": row["privacy_scope"],
                    "topicId": row["topic_id"],
                    "topicTitle": row["topic_title"],
                    "rationale": row["rationale"],
                    "providerHints": provider_hints,
                    "evidenceExpectations": evidence_expectations,
                    "outputRoutes": output_routes,
                }
            )

    source_domain_counts: dict[str, int] = {}
    source_family_counts: dict[str, int] = {}
    for row in seed_rows:
        raw = _safe_json_loads(row["raw_json"])
        source_universe = raw.get("source_universe") if isinstance(raw.get("source_universe"), dict) else {}
        domain_id = str(source_universe.get("domain_id") or "unknown")
        family_id = str(source_universe.get("family_id") or "unknown")
        source_domain_counts[domain_id] = source_domain_counts.get(domain_id, 0) + 1
        source_family_counts[family_id] = source_family_counts.get(family_id, 0) + 1

    families = [
        {
            "familyId": family_id,
            "taskCount": count,
            "seedSourceCount": source_family_counts.get(family_id, 0),
        }
        for family_id, count in sorted(family_counts.items(), key=lambda item: (-item[1], item[0]))
    ][:limit]
    return {
        "available": True,
        "counts": {
            "tasks": len(task_rows),
            "seedSources": len(seed_rows),
            "domains": len(set(domain_counts) | set(source_domain_counts)),
            "families": len(set(family_counts) | set(source_family_counts)),
            "queued": status_counts.get("queued", 0),
            "candidate": status_counts.get("candidate", 0),
            "blocked": status_counts.get("blocked", 0),
            "opportunityTasks": task_type_counts.get("opportunity_search", 0),
            "methodologyTasks": task_type_counts.get("methodology_backfill", 0),
            "marketPolicyTasks": task_type_counts.get("market_policy_backfill", 0),
            "labStrategyTasks": task_type_counts.get("lab_strategy_backfill", 0),
            "paperLineageTasks": task_type_counts.get("paper_lineage_search", 0),
        },
        "statusCounts": status_counts,
        "taskTypeCounts": task_type_counts,
        "priorityCounts": priority_counts,
        "domainCounts": domain_counts,
        "sourceDomainCounts": source_domain_counts,
        "familyCounts": family_counts,
        "sourceFamilyCounts": source_family_counts,
        "routeCounts": route_counts,
        "providerCounts": provider_counts,
        "seedSourceCount": len(seed_rows),
        "items": items,
        "families": families,
        "registryGap": registry_gap,
        "registryPromotion": registry_promotion,
        "registryPromotionSmoke": registry_promotion_smoke,
        "registryPromotionApply": registry_promotion_apply,
    }


def source_gap_summary(db_path: Path | None, *, limit: int = 8) -> dict[str, Any]:
    if db_path is None or not db_path.exists():
        return {"available": False, "counts": {}, "items": []}
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            status_rows = conn.execute(
                """
                SELECT status, COUNT(*) AS n
                FROM exploration_tasks
                WHERE task_type = 'source_universe_gap_expansion'
                   OR task_json LIKE '%information_neurons.source_coverage_gap%'
                GROUP BY status
                ORDER BY n DESC
                """
            ).fetchall()
            task_rows = conn.execute(
                """
                SELECT
                  et.id,
                  et.topic_id,
                  COALESCE(rt.title, et.topic_id) AS topic_title,
                  et.task_type,
                  et.status,
                  et.priority,
                  et.privacy_scope,
                  et.query,
                  et.rationale,
                  et.task_json,
                  et.updated_at
                FROM exploration_tasks et
                LEFT JOIN research_topics rt ON rt.id = et.topic_id
                WHERE et.status IN ('queued', 'candidate', 'blocked')
                  AND (
                    et.task_type = 'source_universe_gap_expansion'
                    OR et.task_json LIKE '%information_neurons.source_coverage_gap%'
                  )
                ORDER BY
                  CASE et.status WHEN 'queued' THEN 0 WHEN 'candidate' THEN 1 ELSE 2 END,
                  CASE et.priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 WHEN 'p2' THEN 2 ELSE 3 END,
                  et.updated_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
    except sqlite3.Error:
        return {"available": False, "counts": {}, "items": []}

    items: list[dict[str, Any]] = []
    for row in task_rows:
        try:
            task_payload = json.loads(row["task_json"])
        except Exception:
            task_payload = {}
        spec = task_payload.get("research_task_spec") if isinstance(task_payload.get("research_task_spec"), dict) else {}
        coverage = task_payload.get("coverage") if isinstance(task_payload.get("coverage"), dict) else {}
        gaps = [str(item) for item in coverage.get("gaps", []) if item] if isinstance(coverage.get("gaps"), list) else []
        diversity_score = coverage.get("diversity_score")
        try:
            diversity_score_value = float(diversity_score)
        except (TypeError, ValueError):
            diversity_score_value = 0.0
        items.append(
            {
                "id": row["id"],
                "title": row["query"],
                "note": f"{row['status']} · {row['topic_title']}",
                "taskType": row["task_type"],
                "status": row["status"],
                "priority": (row["priority"] or "p1").upper(),
                "privacyScope": row["privacy_scope"],
                "topicId": row["topic_id"],
                "topicTitle": row["topic_title"],
                "rationale": row["rationale"],
                "coverageGaps": gaps,
                "diversityScore": diversity_score_value,
                "distinctSourceCount": int(coverage.get("distinct_source_count") or 0),
                "distinctSourceTypeCount": int(coverage.get("distinct_source_type_count") or 0),
                "distinctPlatformCount": int(coverage.get("distinct_platform_count") or 0),
                "providerHints": [str(item) for item in spec.get("provider_hints", []) if item] if isinstance(spec.get("provider_hints"), list) else [],
                "evidenceExpectations": [str(item) for item in spec.get("evidence_expectations", []) if item] if isinstance(spec.get("evidence_expectations"), list) else [],
                "outputRoutes": [str(item) for item in spec.get("output_routes", []) if item] if isinstance(spec.get("output_routes"), list) else [],
            }
        )
    return {
        "available": True,
        "counts": {row["status"]: row["n"] for row in status_rows},
        "items": items,
    }


def _concrete_opportunity_rows(
    db_path: Path | None,
    *,
    limit: int,
) -> tuple[list[dict[str, Any]], dict[str, int], set[str]]:
    rows = _query_rows(
        db_path,
        """
        SELECT
          oe.*,
          om.eligibility_status,
          om.fit_score,
          om.matched_reasons_json,
          om.gaps_json,
          om.rationale AS match_rationale,
          ot.status AS tracker_status,
          ot.cadence_hours,
          ot.next_check_at AS tracker_next_check_at,
          ot.change_state,
          (
            SELECT MIN(remind_at)
            FROM opportunity_reminders reminder
            WHERE reminder.event_id = oe.id
              AND reminder.status IN ('scheduled', 'due')
          ) AS next_reminder_at
        FROM opportunity_events oe
        LEFT JOIN opportunity_matches om
          ON om.event_id = oe.id
         AND om.profile_id = (
           SELECT profile_id
           FROM opportunity_matches ranked_match
           WHERE ranked_match.event_id = oe.id
           ORDER BY ranked_match.fit_score DESC, ranked_match.profile_id
           LIMIT 1
         )
        LEFT JOIN opportunity_trackers ot ON ot.event_id = oe.id
        ORDER BY
          CASE oe.lifecycle_status
            WHEN 'closing' THEN 0
            WHEN 'open' THEN 1
            WHEN 'upcoming' THEN 2
            WHEN 'rolling' THEN 3
            WHEN 'verifying' THEN 4
            ELSE 5
          END,
          CASE WHEN oe.deadline_at IS NULL THEN 1 ELSE 0 END,
          oe.deadline_at,
          COALESCE(om.fit_score, 0) DESC
        LIMIT 200
        """,
    )
    items: list[dict[str, Any]] = []
    normalized_ids: set[str] = set()
    for row in rows:
        event_id = str(row["id"])
        normalized_ids.add(str(row["normalized_event_id"] or ""))
        preparation_rows = _query_rows(
            db_path,
            """
            SELECT id, sequence_no, phase, title, status, due_at, deliverable, step_json
            FROM opportunity_preparation_steps
            WHERE event_id = ?
            ORDER BY sequence_no
            """,
            (event_id,),
        )
        preparation = [
            {
                "id": str(step["id"]),
                "sequence": int(step["sequence_no"]),
                "phase": str(step["phase"]),
                "title": str(step["title"]),
                "status": str(step["status"]),
                "dueAt": str(step["due_at"] or ""),
                "deliverable": str(step["deliverable"] or ""),
                "origin": str(_safe_json_loads(step["step_json"]).get("origin") or ""),
            }
            for step in preparation_rows
        ]
        eligibility = _safe_json_loads(row["eligibility_json"])
        benefits = json.loads(row["benefits_json"]) if row["benefits_json"] else []
        event_payload = _safe_json_loads(row["event_json"])
        fit_score = float(row["fit_score"] or 0.0)
        lifecycle = str(row["lifecycle_status"] or "verifying")
        verification = str(row["verification_status"] or "unverified")
        priority = "P0" if lifecycle == "closing" else "P1" if lifecycle in {"open", "upcoming"} else "P2"
        items.append(
            {
                "id": event_id,
                "eventId": event_id,
                "normalizedEventId": str(row["normalized_event_id"] or ""),
                "title": str(row["title"]),
                "summary": str(event_payload.get("summary") or ""),
                "sourceName": str(row["organizer"] or row["source_id"] or "Unknown organizer"),
                "sourceUrl": str(row["official_url"] or row["canonical_url"]),
                "officialUrl": str(row["official_url"] or ""),
                "actionUrl": str(row["action_url"] or row["canonical_url"]),
                "sourceType": "opportunity_event",
                "sourcePlatform": "lifecycle",
                "score": int(round(fit_score * 100)),
                "scoreStatus": verification,
                "priority": priority,
                "note": f"{lifecycle} · {verification} · fit {fit_score:.0%}",
                "actionType": str(row["event_type"] or "opportunity"),
                "urgency": "high" if lifecycle == "closing" else "medium" if lifecycle == "open" else "watch",
                "actionRequired": lifecycle in {"closing", "open", "upcoming", "rolling"},
                "eligibility": eligibility,
                "benefits": benefits if isinstance(benefits, list) else [],
                "deadlineText": str(event_payload.get("deadline_text") or ""),
                "deadlineAt": str(row["deadline_at"] or ""),
                "deadlineTimezone": str(row["deadline_timezone"] or ""),
                "lifecycleStatus": lifecycle,
                "verificationStatus": verification,
                "matchStatus": str(row["eligibility_status"] or "unknown"),
                "fitScore": fit_score,
                "matchedReasons": json.loads(row["matched_reasons_json"] or "[]"),
                "matchGaps": json.loads(row["gaps_json"] or "[]"),
                "matchRationale": str(row["match_rationale"] or ""),
                "preparationSteps": preparation,
                "preparationProgress": {
                    "total": len(preparation),
                    "completed": sum(1 for step in preparation if step["status"] == "completed"),
                },
                "nextReminderAt": str(row["next_reminder_at"] or ""),
                "trackerStatus": str(row["tracker_status"] or ""),
                "trackerCadenceHours": int(row["cadence_hours"] or 0),
                "nextCheckAt": str(row["tracker_next_check_at"] or row["next_check_at"] or ""),
                "changeState": str(row["change_state"] or ""),
                "concreteEvent": True,
            }
        )
    count_rows = _query_rows(
        db_path,
        """
        SELECT
          (SELECT COUNT(*) FROM opportunity_events) AS concrete_events,
          (SELECT COUNT(*) FROM opportunity_events WHERE verification_status = 'verified') AS verified_events,
          (SELECT COUNT(*) FROM opportunity_matches WHERE eligibility_status = 'eligible') AS eligible_matches,
          (SELECT COUNT(*) FROM opportunity_reminders WHERE status IN ('scheduled', 'due')) AS scheduled_reminders,
          (SELECT COUNT(*) FROM opportunity_trackers WHERE status = 'active') AS active_trackers
        """,
    )
    count_row = count_rows[0] if count_rows else None
    counts = {
        "concreteEvents": int(count_row["concrete_events"] if count_row else 0),
        "verifiedEvents": int(count_row["verified_events"] if count_row else 0),
        "eligibleMatches": int(count_row["eligible_matches"] if count_row else 0),
        "scheduledReminders": int(count_row["scheduled_reminders"] if count_row else 0),
        "activeTrackers": int(count_row["active_trackers"] if count_row else 0),
    }
    return items[:limit], counts, normalized_ids


def opportunity_watch_summary(db_path: Path | None, *, limit: int = 8) -> dict[str, Any]:
    if db_path is None or not db_path.exists():
        return {"available": False, "counts": {}, "items": [], "plannedItems": [], "plannedFamilyCounts": {}}
    rows = _query_rows(
        db_path,
        """
        SELECT
          ne.id AS normalized_event_id,
          ne.canonical_url,
          ne.normalized_json,
          re.url AS source_url,
          re.source_id,
          s.name AS source_name,
          s.type AS source_type,
          s.platform AS source_platform,
          MAX(ss.final_score) AS final_score,
          MAX(ss.status) AS score_status
        FROM normalized_events ne
        LEFT JOIN raw_events re ON re.id = ne.raw_event_id
        LEFT JOIN sources s ON s.id = re.source_id
        LEFT JOIN candidate_items ci ON ci.ref_type = 'normalized_event' AND ci.ref_id = ne.id
        LEFT JOIN signal_scores ss ON ss.candidate_id = ci.id
        WHERE ne.normalized_json LIKE '%opportunity%'
           OR ne.normalized_json LIKE '%opportunity_watch%'
        GROUP BY
          ne.id,
          ne.canonical_url,
          ne.normalized_json,
          re.url,
          re.source_id,
          s.name,
          s.type,
          s.platform
        LIMIT 200
        """,
    )
    concrete_items, concrete_counts, concrete_normalized_ids = _concrete_opportunity_rows(
        db_path,
        limit=limit,
    )
    items: list[dict[str, Any]] = list(concrete_items)
    counts = {
        "total": concrete_counts["concreteEvents"],
        "actionRequired": sum(1 for item in concrete_items if item["actionRequired"]),
        "highUrgency": sum(1 for item in concrete_items if item["urgency"] == "high"),
        "studentRelevant": sum(
            1
            for item in concrete_items
            if bool(item["eligibility"].get("student_required"))
            or "students" in item["eligibility"].get("labels", [])
        ),
        "creditsOrFunding": sum(
            1
            for item in concrete_items
            if any(
                benefit in {"credits", "funding", "free_or_discounted_access"}
                for benefit in item["benefits"]
            )
        ),
        "plannedTasks": 0,
        "queuedPlannedTasks": 0,
        "plannedFamilies": 0,
        **concrete_counts,
    }
    for row in rows:
        if str(row["normalized_event_id"] or "") in concrete_normalized_ids:
            continue
        try:
            normalized = json.loads(row["normalized_json"])
        except Exception:
            continue
        opportunity = normalized.get("opportunity") if isinstance(normalized.get("opportunity"), dict) else {}
        is_opportunity = bool(opportunity.get("is_opportunity")) or normalized.get("section") == "opportunity_watch"
        if not is_opportunity:
            continue
        counts["total"] += 1
        eligibility = [str(item) for item in opportunity.get("eligibility", []) if item]
        benefits = [str(item) for item in opportunity.get("benefits", []) if item]
        action_required = bool(opportunity.get("action_required"))
        if action_required:
            counts["actionRequired"] += 1
        if opportunity.get("urgency") == "high":
            counts["highUrgency"] += 1
        if "students" in eligibility:
            counts["studentRelevant"] += 1
        if any(item in {"credits", "funding", "free_or_discounted_access"} for item in benefits):
            counts["creditsOrFunding"] += 1
        score_value = row["final_score"]
        if score_value is None:
            score_value = opportunity.get("opportunity_score") or 0
        try:
            score = float(score_value)
        except (TypeError, ValueError):
            score = 0.0
        source_name = str(row["source_name"] or row["source_id"] or "Unknown source")
        action_type = str(opportunity.get("action_type") or "opportunity")
        urgency = str(opportunity.get("urgency") or "watch")
        title = str(normalized.get("title") or normalized.get("name") or "Opportunity")
        note_bits = [action_type.replace("_", " "), urgency]
        if eligibility and eligibility != ["unknown"]:
            note_bits.append(", ".join(eligibility))
        if benefits:
            note_bits.append(", ".join(benefits))
        priority = "P0" if urgency == "high" or score >= 80 else "P1" if score >= 60 else "P2"
        items.append(
            {
                "id": row["normalized_event_id"],
                "title": title,
                "summary": str(normalized.get("summary") or normalized.get("description") or ""),
                "sourceName": source_name,
                "sourceUrl": str(row["source_url"] or row["canonical_url"] or normalized.get("url") or ""),
                "sourceType": str(row["source_type"] or normalized.get("source_type") or ""),
                "sourcePlatform": str(row["source_platform"] or ""),
                "score": int(round(score)),
                "scoreStatus": str(row["score_status"] or ""),
                "priority": priority,
                "note": " · ".join(part for part in note_bits if part),
                "actionType": action_type,
                "urgency": urgency,
                "actionRequired": action_required,
                "eligibility": eligibility,
                "benefits": benefits,
                "deadlineText": str(opportunity.get("deadline_text") or ""),
                "opportunityScore": int(opportunity.get("opportunity_score") or 0),
                "keywordHits": [str(item) for item in opportunity.get("keyword_hits", []) if item],
            }
        )
    items.sort(
        key=lambda item: (
            0 if item.get("concreteEvent") else 1,
            0 if item["priority"] == "P0" else 1 if item["priority"] == "P1" else 2,
            -int(item["score"]),
            item["title"],
        )
    )
    planned_rows = _query_rows(
        db_path,
        """
        SELECT
          et.id,
          et.topic_id,
          COALESCE(rt.title, et.topic_id) AS topic_title,
          et.status,
          et.priority,
          et.query,
          et.rationale,
          et.task_json,
          et.updated_at
        FROM exploration_tasks et
        LEFT JOIN research_topics rt ON rt.id = et.topic_id
        WHERE et.task_type IN ('deadline_opportunity_monitor', 'opportunity_search')
          AND et.task_json LIKE '%"generated_by": "source_universe.plan"%'
        ORDER BY
          CASE et.status WHEN 'queued' THEN 0 WHEN 'candidate' THEN 1 WHEN 'blocked' THEN 2 ELSE 3 END,
          CASE et.priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 WHEN 'p2' THEN 2 ELSE 3 END,
          et.updated_at DESC
        LIMIT 200
        """,
    )
    planned_items: list[dict[str, Any]] = []
    planned_family_counts: dict[str, int] = {}
    planned_status_counts: dict[str, int] = {}
    for row in planned_rows:
        payload = _safe_json_loads(row["task_json"])
        spec = payload.get("research_task_spec") if isinstance(payload.get("research_task_spec"), dict) else {}
        family_id = str(payload.get("family_id") or spec.get("family_id") or "unknown")
        family_title = str(payload.get("family_title") or family_id)
        domain_id = str(payload.get("domain_id") or spec.get("domain_id") or "unknown")
        domain_title = str(payload.get("domain_title") or domain_id)
        status = str(row["status"] or "unknown")
        priority = str(row["priority"] or "p1")
        planned_family_counts[family_id] = planned_family_counts.get(family_id, 0) + 1
        planned_status_counts[status] = planned_status_counts.get(status, 0) + 1
        if len(planned_items) < limit:
            provider_hints = [str(item) for item in spec.get("provider_hints", []) if item] if isinstance(spec.get("provider_hints"), list) else []
            expectations = (
                [str(item) for item in spec.get("evidence_expectations", []) if item]
                if isinstance(spec.get("evidence_expectations"), list)
                else []
            )
            routes = [str(item) for item in spec.get("output_routes", []) if item] if isinstance(spec.get("output_routes"), list) else []
            planned_items.append(
                {
                    "id": row["id"],
                    "title": str(row["query"] or family_title),
                    "summary": str(row["rationale"] or ""),
                    "sourceName": family_title,
                    "sourceUrl": "",
                    "sourceType": "planned_opportunity_search",
                    "sourcePlatform": "source_universe",
                    "score": 0,
                    "scoreStatus": "planned",
                    "priority": priority.upper(),
                    "note": f"{family_title} · {status} · {row['topic_title']}",
                    "actionType": "planned_search",
                    "urgency": "watch",
                    "actionRequired": False,
                    "eligibility": [],
                    "benefits": [],
                    "deadlineText": "",
                    "opportunityScore": 0,
                    "keywordHits": [],
                    "domainId": domain_id,
                    "domainTitle": domain_title,
                    "familyId": family_id,
                    "familyTitle": family_title,
                    "topicId": row["topic_id"],
                    "topicTitle": row["topic_title"],
                    "providerHints": provider_hints,
                    "evidenceExpectations": expectations,
                    "outputRoutes": routes,
                }
            )
    counts["plannedTasks"] = len(planned_rows)
    counts["queuedPlannedTasks"] = planned_status_counts.get("queued", 0)
    counts["plannedFamilies"] = len(planned_family_counts)
    return {
        "available": True,
        "counts": counts,
        "items": items[:limit],
        "plannedItems": planned_items,
        "plannedFamilyCounts": planned_family_counts,
        "plannedStatusCounts": planned_status_counts,
    }


def experiment_backlog_summary(db_path: Path | None, *, limit: int = 8) -> dict[str, Any]:
    if db_path is None or not db_path.exists():
        return {"available": False, "counts": {}, "runCounts": {}, "items": [], "recentRuns": []}
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            status_rows = conn.execute(
                """
                SELECT status, COUNT(*) AS n
                FROM experiment_blueprints
                GROUP BY status
                ORDER BY n DESC
                """
            ).fetchall()
            run_status_rows = conn.execute(
                """
                SELECT status, COUNT(*) AS n
                FROM experiment_runs
                GROUP BY status
                ORDER BY n DESC
                """
            ).fetchall()
            has_decisions = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='experiment_decisions'"
            ).fetchone()
            decision_rows = []
            if has_decisions:
                decision_rows = conn.execute(
                    """
                    SELECT decision_type, COUNT(*) AS n
                    FROM experiment_decisions
                    GROUP BY decision_type
                    ORDER BY n DESC
                    """
                ).fetchall()
            blueprint_rows = conn.execute(
                """
                SELECT
                  eb.id,
                  eb.topic_id,
                  COALESCE(rt.title, eb.topic_id) AS topic_title,
                  eb.tier,
                  eb.experiment_type,
                  eb.title,
                  eb.status,
                  eb.compute_estimate,
                  eb.evaluation_metric,
                  eb.updated_at
                FROM experiment_blueprints eb
                LEFT JOIN research_topics rt ON rt.id = eb.topic_id
                WHERE eb.status IN ('candidate', 'queued', 'compiled_blocked', 'compiled_ready')
                ORDER BY
                  CASE eb.status
                    WHEN 'candidate' THEN 0
                    WHEN 'queued' THEN 1
                    WHEN 'compiled_blocked' THEN 2
                    WHEN 'compiled_ready' THEN 3
                    ELSE 4
                  END,
                  CASE eb.tier
                    WHEN 'smoke_test' THEN 0
                    WHEN 'reproduction' THEN 1
                    WHEN 'ablation' THEN 2
                    WHEN 'extension' THEN 3
                    ELSE 4
                  END,
                  eb.updated_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            run_rows = conn.execute(
                """
                SELECT er.id, er.title, er.status, er.experiment_type, er.started_at,
                       COALESCE(re.status, 'unknown') AS evaluation_status
                FROM experiment_runs er
                LEFT JOIN result_evaluations re ON re.experiment_run_id = er.id
                ORDER BY er.started_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
    except sqlite3.Error:
        return {"available": False, "counts": {}, "runCounts": {}, "decisionCounts": {}, "items": [], "recentRuns": []}
    tier_priority = {
        "smoke_test": "P0",
        "reproduction": "P0",
        "ablation": "P1",
        "extension": "P1",
        "new_benchmark": "P1",
        "system_build": "P1",
    }
    items = [
        {
            "id": row["id"],
            "title": row["title"],
            "note": f"{row['tier']} · {row['experiment_type']} · {row['status']} · {row['topic_title']}",
            "tier": row["tier"],
            "experimentType": row["experiment_type"],
            "status": row["status"],
            "priority": tier_priority.get(str(row["tier"] or ""), "P2"),
            "topicId": row["topic_id"],
            "topicTitle": row["topic_title"],
            "computeEstimate": row["compute_estimate"] or "",
            "evaluationMetric": row["evaluation_metric"] or "",
        }
        for row in blueprint_rows
    ]
    recent_runs = [
        {
            "id": row["id"],
            "title": row["title"],
            "status": row["status"],
            "experimentType": row["experiment_type"],
            "evaluationStatus": row["evaluation_status"],
            "startedAt": row["started_at"],
        }
        for row in run_rows
    ]
    return {
        "available": True,
        "counts": {row["status"]: row["n"] for row in status_rows},
        "runCounts": {row["status"]: row["n"] for row in run_status_rows},
        "decisionCounts": {row["decision_type"]: row["n"] for row in decision_rows},
        "items": items,
        "recentRuns": recent_runs,
    }


def dossier_monitor_summary(
    db_path: Path | None,
    *,
    limit: int = 8,
) -> dict[str, Any]:
    empty = {
        "available": False,
        "counts": {},
        "summary": {
            "dossierCount": 0,
            "evidenceCount": 0,
            "openQuestionCount": 0,
            "activeHypothesisCount": 0,
            "activeForecastCount": 0,
            "openActionCount": 0,
        },
        "items": [],
        "latestDossier": None,
        "latestDetail": {
            "questions": [],
            "hypotheses": [],
            "forecasts": [],
            "actions": [],
        },
    }
    if db_path is None or not db_path.exists():
        return empty
    latest_dossier_id = ""
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            status_rows = conn.execute(
                """
                SELECT status, COUNT(*) AS n
                FROM research_dossiers
                GROUP BY status
                ORDER BY n DESC, status ASC
                """
            ).fetchall()
            rows = conn.execute(
                """
                SELECT
                  d.id,
                  d.slug,
                  d.title,
                  d.thesis,
                  d.status,
                  d.maturity,
                  d.priority,
                  d.privacy_scope,
                  d.primary_topic_id,
                  d.version,
                  d.updated_at,
                  (SELECT COUNT(*) FROM dossier_evidence de
                   WHERE de.dossier_id=d.id) AS evidence_count,
                  (SELECT COUNT(*) FROM dossier_questions dq
                   WHERE dq.dossier_id=d.id) AS question_count,
                  (SELECT COUNT(*) FROM dossier_questions dq
                   WHERE dq.dossier_id=d.id
                     AND dq.status NOT IN ('answered', 'closed', 'rejected', 'superseded'))
                    AS open_question_count,
                  (SELECT COUNT(*) FROM dossier_hypotheses dh
                   WHERE dh.dossier_id=d.id) AS hypothesis_count,
                  (SELECT COUNT(*) FROM dossier_hypotheses dh
                   WHERE dh.dossier_id=d.id
                     AND dh.status NOT IN ('rejected', 'closed', 'superseded'))
                    AS active_hypothesis_count,
                  (SELECT COUNT(*) FROM dossier_forecasts df
                   WHERE df.dossier_id=d.id) AS forecast_count,
                  (SELECT COUNT(*) FROM dossier_forecasts df
                   WHERE df.dossier_id=d.id
                     AND df.status NOT IN ('resolved', 'rejected', 'closed', 'superseded'))
                    AS active_forecast_count,
                  (SELECT COUNT(*) FROM dossier_actions da
                   WHERE da.dossier_id=d.id) AS action_count,
                  (SELECT COUNT(*) FROM dossier_actions da
                   WHERE da.dossier_id=d.id
                     AND da.status NOT IN ('completed', 'rejected', 'cancelled', 'superseded'))
                    AS open_action_count,
                  COALESCE(
                    (SELECT ds.dossier_version FROM dossier_snapshots ds
                     WHERE ds.dossier_id=d.id
                     ORDER BY ds.dossier_version DESC, ds.created_at DESC
                     LIMIT 1),
                    0
                  ) AS snapshot_version,
                  COALESCE(
                    (SELECT ds.content_sha256 FROM dossier_snapshots ds
                     WHERE ds.dossier_id=d.id
                     ORDER BY ds.dossier_version DESC, ds.created_at DESC
                     LIMIT 1),
                    ''
                  ) AS snapshot_hash
                FROM research_dossiers d
                ORDER BY
                  CASE d.priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 WHEN 'p2' THEN 2 ELSE 3 END,
                  d.updated_at DESC,
                  d.id ASC
                LIMIT ?
                """,
                (max(1, int(limit)),),
            ).fetchall()

            def count(sql: str) -> int:
                row = conn.execute(sql).fetchone()
                return int(row[0] if row is not None else 0)

            summary = {
                "dossierCount": count("SELECT COUNT(*) FROM research_dossiers"),
                "evidenceCount": count("SELECT COUNT(*) FROM dossier_evidence"),
                "openQuestionCount": count(
                    """
                    SELECT COUNT(*) FROM dossier_questions
                    WHERE status NOT IN ('answered', 'closed', 'rejected', 'superseded')
                    """
                ),
                "activeHypothesisCount": count(
                    """
                    SELECT COUNT(*) FROM dossier_hypotheses
                    WHERE status NOT IN ('rejected', 'closed', 'superseded')
                    """
                ),
                "activeForecastCount": count(
                    """
                    SELECT COUNT(*) FROM dossier_forecasts
                    WHERE status NOT IN ('resolved', 'rejected', 'closed', 'superseded')
                    """
                ),
                "openActionCount": count(
                    """
                    SELECT COUNT(*) FROM dossier_actions
                    WHERE status NOT IN ('completed', 'rejected', 'cancelled', 'superseded')
                    """
                ),
            }
            latest_detail = {
                "questions": [],
                "hypotheses": [],
                "forecasts": [],
                "actions": [],
            }
            if rows:
                latest_row = max(rows, key=lambda row: str(row["updated_at"] or ""))
                latest_id = str(latest_row["id"])
                latest_dossier_id = latest_id
                latest_detail["questions"] = [
                    {
                        "id": str(row["id"]),
                        "text": str(row["question_text"]),
                        "status": str(row["status"]),
                        "priority": str(row["priority"]).upper(),
                        "depth": int(row["depth"] or 0),
                        "answerSummary": str(row["answer_summary"] or ""),
                    }
                    for row in conn.execute(
                        """
                        SELECT id, question_text, status, priority, depth, answer_summary
                        FROM dossier_questions
                        WHERE dossier_id = ?
                        ORDER BY
                          CASE priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 WHEN 'p2' THEN 2 ELSE 3 END,
                          depth ASC,
                          updated_at DESC
                        LIMIT 8
                        """,
                        (latest_id,),
                    ).fetchall()
                ]
                latest_detail["hypotheses"] = [
                    {
                        "id": str(row["id"]),
                        "title": str(row["title"]),
                        "statement": str(row["statement"]),
                        "status": str(row["status"]),
                        "confidence": float(row["confidence"] or 0.0),
                        "falsificationCriteria": str(row["falsification_criteria"] or ""),
                    }
                    for row in conn.execute(
                        """
                        SELECT id, title, statement, status, confidence, falsification_criteria
                        FROM dossier_hypotheses
                        WHERE dossier_id = ?
                        ORDER BY confidence DESC, updated_at DESC
                        LIMIT 8
                        """,
                        (latest_id,),
                    ).fetchall()
                ]
                latest_detail["forecasts"] = [
                    {
                        "id": str(row["id"]),
                        "title": str(row["title"]),
                        "text": str(row["forecast_text"]),
                        "horizon": str(row["horizon"]),
                        "status": str(row["status"]),
                        "confidence": float(row["confidence"] or 0.0),
                    }
                    for row in conn.execute(
                        """
                        SELECT id, title, forecast_text, horizon, status, confidence
                        FROM dossier_forecasts
                        WHERE dossier_id = ?
                        ORDER BY confidence DESC, updated_at DESC
                        LIMIT 8
                        """,
                        (latest_id,),
                    ).fetchall()
                ]
                latest_detail["actions"] = [
                    {
                        "id": str(row["id"]),
                        "objective": str(row["objective"]),
                        "actionType": str(row["action_type"]),
                        "status": str(row["status"]),
                        "priority": str(row["priority"]).upper(),
                        "assignedAgentId": str(row["assigned_agent_id"] or ""),
                        "targetType": str(row["target_ref_type"] or ""),
                        "targetId": str(row["target_ref_id"] or ""),
                    }
                    for row in conn.execute(
                        """
                        SELECT
                          id, objective, action_type, status, priority, assigned_agent_id,
                          target_ref_type, target_ref_id
                        FROM dossier_actions
                        WHERE dossier_id = ?
                        ORDER BY
                          CASE priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 WHEN 'p2' THEN 2 ELSE 3 END,
                          updated_at DESC
                        LIMIT 8
                        """,
                        (latest_id,),
                    ).fetchall()
                ]
    except sqlite3.Error:
        return empty

    items = [
        {
            "id": str(row["id"]),
            "slug": str(row["slug"]),
            "title": str(row["title"]),
            "thesis": str(row["thesis"]),
            "status": str(row["status"]),
            "maturity": str(row["maturity"]),
            "priority": str(row["priority"]).upper(),
            "privacyScope": str(row["privacy_scope"]),
            "topicId": str(row["primary_topic_id"] or ""),
            "version": int(row["version"] or 0),
            "updatedAt": str(row["updated_at"]),
            "evidenceCount": int(row["evidence_count"] or 0),
            "questionCount": int(row["question_count"] or 0),
            "openQuestionCount": int(row["open_question_count"] or 0),
            "hypothesisCount": int(row["hypothesis_count"] or 0),
            "activeHypothesisCount": int(row["active_hypothesis_count"] or 0),
            "forecastCount": int(row["forecast_count"] or 0),
            "activeForecastCount": int(row["active_forecast_count"] or 0),
            "actionCount": int(row["action_count"] or 0),
            "openActionCount": int(row["open_action_count"] or 0),
            "snapshotVersion": int(row["snapshot_version"] or 0),
            "snapshotHash": str(row["snapshot_hash"] or ""),
        }
        for row in rows
    ]
    latest_dossier = next(
        (item for item in items if item["id"] == latest_dossier_id),
        items[0] if items else None,
    )
    return {
        "available": True,
        "counts": {str(row["status"]): int(row["n"]) for row in status_rows},
        "summary": summary,
        "items": items,
        "latestDossier": latest_dossier,
        "latestDetail": latest_detail,
    }


def research_institute_summary(db_path: Path | None, *, limit: int = 8) -> dict[str, Any]:
    if db_path is None or not db_path.exists():
        return {"available": False, "latestCycle": None, "portfolio": [], "actions": [], "actionCounts": {}, "doAgent": {}}
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            latest = conn.execute(
                """
                SELECT *
                FROM research_institute_cycles
                ORDER BY updated_at DESC
                LIMIT 1
                """
            ).fetchone()
            if latest is None:
                return {"available": True, "latestCycle": None, "portfolio": [], "actions": [], "actionCounts": {}, "doAgent": {}}
            portfolio_rows = conn.execute(
                """
                SELECT hpi.*, COALESCE(rt.title, hpi.topic_id) AS topic_title
                FROM hypothesis_portfolio_items hpi
                LEFT JOIN research_topics rt ON rt.id = hpi.topic_id
                WHERE hpi.cycle_id = ?
                ORDER BY hpi.score DESC, hpi.updated_at DESC
                LIMIT ?
                """,
                (latest["id"], limit),
            ).fetchall()
            action_rows = conn.execute(
                """
                SELECT rai.*, COALESCE(rt.title, rai.topic_id) AS topic_title
                FROM research_action_items rai
                LEFT JOIN research_topics rt ON rt.id = rai.topic_id
                WHERE rai.cycle_id = ?
                ORDER BY
                  CASE rai.priority WHEN 'p0' THEN 0 WHEN 'p1' THEN 1 WHEN 'p2' THEN 2 ELSE 3 END,
                  rai.updated_at DESC
                LIMIT ?
                """,
                (latest["id"], limit),
            ).fetchall()
            count_rows = conn.execute(
                """
                SELECT action_type, COUNT(*) AS n
                FROM research_action_items
                WHERE cycle_id = ?
                GROUP BY action_type
                ORDER BY n DESC
                """,
                (latest["id"],),
            ).fetchall()
    except sqlite3.Error:
        return {"available": False, "latestCycle": None, "portfolio": [], "actions": [], "actionCounts": {}, "doAgent": {}}
    try:
        cycle_action_summary = json.loads(latest["action_summary_json"])
    except Exception:
        cycle_action_summary = {}
    do_agent = cycle_action_summary.get("do_agent") if isinstance(cycle_action_summary, dict) else {}
    if not isinstance(do_agent, dict):
        do_agent = {}
    latest_payload = {
        "id": latest["id"],
        "runId": latest["run_id"],
        "status": latest["status"],
        "cycleType": latest["cycle_type"],
        "artifactPath": latest["artifact_path"],
        "updatedAt": latest["updated_at"],
    }
    portfolio = []
    for row in portfolio_rows:
        try:
            next_action = json.loads(row["next_action_json"])
        except Exception:
            next_action = {}
        portfolio.append(
            {
                "id": row["id"],
                "topicId": row["topic_id"],
                "topicTitle": row["topic_title"],
                "status": row["status"],
                "score": row["score"],
                "thesis": row["thesis"],
                "nextAction": next_action,
            }
        )
    actions = []
    for row in action_rows:
        try:
            action = json.loads(row["action_json"])
        except Exception:
            action = {}
        outcome = action.get("outcome") if isinstance(action.get("outcome"), dict) else {}
        artifact_paths = outcome.get("artifact_paths") if isinstance(outcome.get("artifact_paths"), list) else []
        actions.append(
            {
                "id": row["id"],
                "topicId": row["topic_id"],
                "topicTitle": row["topic_title"],
                "actionType": row["action_type"],
                "status": row["status"],
                "priority": (row["priority"] or "p1").upper(),
                "targetRefType": row["target_ref_type"],
                "targetRefId": row["target_ref_id"],
                "title": action.get("title") or action.get("objective") or row["action_type"],
                "objective": action.get("objective") or "",
                "artifactPaths": [str(path) for path in artifact_paths if str(path)],
                "parentActionId": action.get("parent_action_id"),
                "depth": int(action.get("depth") or 0),
            }
        )
    return {
        "available": True,
        "latestCycle": latest_payload,
        "portfolio": portfolio,
        "actions": actions,
        "actionCounts": {row["action_type"]: row["n"] for row in count_rows},
        "doAgent": do_agent,
    }


def research_blackboard_summary(
    db_path: Path | None,
    artifacts_root: Path,
    *,
    limit: int = 8,
) -> dict[str, Any]:
    artifact_path = _latest_json_artifact(artifacts_root, "research-blackboard.json")
    artifact_rows = _query_rows(
        db_path,
        """
        SELECT uri
        FROM artifacts
        WHERE artifact_type = 'research_blackboard_json'
        ORDER BY created_at DESC
        LIMIT 1
        """,
    )
    if artifact_rows:
        candidate = Path(str(artifact_rows[0]["uri"]))
        if candidate.exists():
            artifact_path = candidate
    if artifact_path is None:
        return {
            "available": False,
            "path": "",
            "status": "missing",
            "summary": {},
            "topics": [],
            "unresolvedQuestions": [],
            "nextActions": [],
        }
    payload = _read_json_file(artifact_path)
    topics_raw = payload.get("topics") if isinstance(payload.get("topics"), list) else []
    topics: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    next_actions: list[dict[str, Any]] = []
    for item in topics_raw[:limit]:
        if not isinstance(item, dict):
            continue
        topic_id = str(item.get("topic_id") or item.get("topicId") or "")
        title = str(item.get("title") or topic_id or "Untitled topic")
        activation = item.get("activation") if isinstance(item.get("activation"), dict) else {}
        source_coverage = item.get("source_coverage") if isinstance(item.get("source_coverage"), dict) else {}
        documents = item.get("documents") if isinstance(item.get("documents"), dict) else {}
        questions = [
            str(question)
            for question in item.get("unresolved_questions", [])
            if str(question).strip()
        ][:5] if isinstance(item.get("unresolved_questions"), list) else []
        actions = [
            action
            for action in item.get("next_actions", [])
            if isinstance(action, dict)
        ][:5] if isinstance(item.get("next_actions"), list) else []
        topics.append(
            {
                "topicId": topic_id,
                "title": title,
                "priority": str(item.get("priority") or "p1").upper(),
                "memoryState": str(item.get("memory_state") or item.get("memoryState") or ""),
                "activationState": str(activation.get("state") or ""),
                "activationScore": activation.get("score"),
                "evidenceCount": int(item.get("evidence_count") or item.get("evidenceCount") or 0),
                "distinctSourceCount": int(source_coverage.get("distinct_source_count") or source_coverage.get("distinctSourceCount") or 0),
                "documentChunkCount": int(documents.get("chunk_count") or documents.get("chunkCount") or 0),
                "unresolvedQuestions": questions,
                "nextActions": actions,
            }
        )
        for question in questions:
            unresolved.append(
                {
                    "topicId": topic_id,
                    "topicTitle": title,
                    "question": question,
                    "priority": str(item.get("priority") or "p1").upper(),
                }
            )
        for action in actions:
            next_actions.append(
                {
                    "topicId": topic_id,
                    "topicTitle": title,
                    "kind": str(action.get("kind") or "next_action"),
                    "id": str(action.get("id") or ""),
                    "title": str(action.get("title") or action.get("query") or action.get("kind") or "Next exploration action"),
                    "status": str(action.get("status") or ""),
                    "priority": str(action.get("priority") or item.get("priority") or "p1").upper(),
                }
            )
    return {
        "available": bool(payload),
        "path": str(artifact_path),
        "status": str(payload.get("status") or "unknown"),
        "summary": payload.get("summary") if isinstance(payload.get("summary"), dict) else {},
        "topics": topics,
        "unresolvedQuestions": unresolved[:limit],
        "nextActions": next_actions[:limit],
    }


def self_evolution_summary(
    db_path: Path | None,
    artifacts_home: Path,
    *,
    limit: int = 10,
) -> dict[str, Any]:
    counts: dict[str, int] = {}
    items: list[dict[str, Any]] = []
    skill_counts: dict[str, int] = {}
    if db_path is not None and db_path.exists():
        try:
            with sqlite3.connect(db_path) as conn:
                conn.row_factory = sqlite3.Row
                note_rows = conn.execute(
                    """
                    SELECT target_type, COUNT(*) AS n
                    FROM promotion_notes
                    GROUP BY target_type
                    ORDER BY n DESC
                    """
                ).fetchall()
                counts.update({str(row["target_type"]): int(row["n"]) for row in note_rows})
                skill_rows = conn.execute(
                    """
                    SELECT status, COUNT(*) AS n
                    FROM skill_candidates
                    GROUP BY status
                    ORDER BY n DESC
                    """
                ).fetchall()
                skill_counts = {str(row["status"]): int(row["n"]) for row in skill_rows}
                for table, prefix in [
                    ("recommended_autoresearch_tasks", "autoresearch_task"),
                    ("autoresearch_mutation_proposals", "autoresearch_mutation"),
                    ("autoresearch_patch_plans", "autoresearch_patch_plan"),
                    ("autoresearch_patch_bundles", "autoresearch_patch_bundle"),
                    ("autoresearch_patch_executions", "autoresearch_patch_execution"),
                    ("autoresearch_candidate_patch_runs", "autoresearch_candidate_patch_run"),
                    ("autoresearch_candidate_patch_evaluations", "autoresearch_candidate_patch_evaluation"),
                    ("autoresearch_candidate_patch_execution_results", "autoresearch_candidate_patch_execution_result"),
                ]:
                    try:
                        rows = conn.execute(f"SELECT status, COUNT(*) AS n FROM {table} GROUP BY status").fetchall()
                    except sqlite3.Error:
                        rows = []
                    for row in rows:
                        counts[f"{prefix}:{row['status']}"] = int(row["n"])
                item_rows = conn.execute(
                    """
                    SELECT target_type, target_id, decision, note_md, created_at
                    FROM promotion_notes
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
                for row in item_rows:
                    first_line = next(
                        (line.strip("# ").strip() for line in str(row["note_md"] or "").splitlines() if line.strip()),
                        str(row["target_id"]),
                    )
                    items.append(
                        {
                            "id": row["target_id"],
                            "title": first_line,
                            "targetType": row["target_type"],
                            "decision": row["decision"],
                            "createdAt": row["created_at"],
                            "source": "promotion_notes",
                        }
                    )
        except sqlite3.Error:
            pass

    artifact_counts: dict[str, int] = {}
    evolution_root = artifacts_home / "evolution"
    if evolution_root.exists():
        for directory in sorted(path for path in evolution_root.iterdir() if path.is_dir()):
            files = sorted(directory.glob("*.json"), key=lambda path: path.stat().st_mtime, reverse=True)
            artifact_counts[directory.name] = len(files)
            for path in files[: max(0, limit - len(items))]:
                payload = _read_json_file(path)
                if not payload:
                    continue
                items.append(
                    {
                        "id": str(payload.get("proposalId") or payload.get("skillCandidateId") or path.stem),
                        "title": str(payload.get("skillName") or payload.get("targetType") or path.stem),
                        "targetType": str(payload.get("targetType") or directory.name),
                        "decision": str(payload.get("decision") or payload.get("status") or "proposal"),
                        "createdAt": str(payload.get("createdAt") or ""),
                        "source": "artifact",
                        "path": str(path),
                        "requiresHumanApproval": bool(payload.get("requiresHumanApproval", True)),
                        "activationAllowed": bool(payload.get("activationAllowed", False)),
                    }
                )
    seen: set[tuple[str, str]] = set()
    deduped: list[dict[str, Any]] = []
    for item in items:
        key = (str(item.get("targetType")), str(item.get("id")))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
        if len(deduped) >= limit:
            break
    return {
        "available": bool(counts or skill_counts or artifact_counts or deduped),
        "counts": counts,
        "skillCounts": skill_counts,
        "artifactCounts": artifact_counts,
        "proposalCount": sum(counts.values()) if counts else sum(artifact_counts.values()),
        "items": deduped,
    }


def _read_jsonl_file(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except Exception:
        return rows
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            rows.append(payload)
    return rows


def agent_trace_summary(artifacts_root: Path, *, limit: int = 10) -> dict[str, Any]:
    agent_files = sorted(path for path in artifacts_root.glob("*/*/ai-agents.jsonl") if path.is_file())
    quality_files = sorted(path for path in artifacts_root.glob("*/*/agent-quality-loop.jsonl") if path.is_file())
    debate_files = sorted(path for path in artifacts_root.glob("*/*/expert-lens-debate.json") if path.is_file())
    event_counts: dict[str, int] = {}
    quality_counts: dict[str, int] = {}
    expert_lens: dict[str, int] = {}
    items: list[dict[str, Any]] = []

    def add_item(payload: dict[str, Any], source_path: Path, *, kind: str) -> None:
        run_id = str(payload.get("run_id") or source_path.parent.name)
        agent_id = str(payload.get("agent_id") or payload.get("lane_id") or payload.get("event") or kind)
        status = str(payload.get("status") or payload.get("event") or "unknown")
        timestamp = str(payload.get("at") or payload.get("createdAt") or "")
        if not timestamp:
            try:
                timestamp = datetime.fromtimestamp(source_path.stat().st_mtime, tz=timezone.utc).isoformat()
            except OSError:
                timestamp = ""
        items.append(
            {
                "kind": kind,
                "agentId": agent_id,
                "runId": run_id,
                "status": status,
                "event": str(payload.get("event") or kind),
                "score": payload.get("score") or payload.get("overall_score"),
                "providerStatus": payload.get("provider_status") or "",
                "blockedReason": payload.get("blocked_reason") or "",
                "nextAction": payload.get("next_action") or "",
                "at": timestamp,
                "path": str(source_path),
            }
        )

    for path in agent_files:
        for payload in _read_jsonl_file(path):
            event = str(payload.get("event") or "unknown")
            event_counts[event] = event_counts.get(event, 0) + 1
            add_item(payload, path, kind="ai_agent")
    for path in quality_files:
        for payload in _read_jsonl_file(path):
            status = str(payload.get("status") or "unknown")
            quality_counts[status] = quality_counts.get(status, 0) + 1
            add_item(payload, path, kind="agent_quality")
    for path in debate_files:
        payload = _read_json_file(path)
        if not payload:
            continue
        status = str(payload.get("status") or "unknown")
        expert_lens[status] = expert_lens.get(status, 0) + 1
        add_item(
            {
                "event": "expert_lens_debate",
                "agent_id": "expert_lens_debate",
                "run_id": payload.get("run_id") or path.parent.name,
                "status": status,
                "overall_score": payload.get("overall_score") or payload.get("average_score"),
                "provider_status": payload.get("provider_status") or "",
                "blocked_reason": payload.get("blocked_reason") or "",
                "next_action": payload.get("next_action") or "",
                "createdAt": payload.get("createdAt") or "",
            },
            path,
            kind="expert_lens",
        )
    items.sort(key=lambda item: (item.get("at") or "", item.get("path") or ""), reverse=True)
    return {
        "available": bool(agent_files or quality_files or debate_files),
        "eventCounts": event_counts,
        "qualityCounts": quality_counts,
        "expertLens": expert_lens,
        "items": items[:limit],
        "fileCounts": {
            "aiAgents": len(agent_files),
            "agentQuality": len(quality_files),
            "expertLensDebate": len(debate_files),
        },
    }


def graph_changes_summary(db_path: Path | None, *, limit: int = 10) -> dict[str, Any]:
    if db_path is None or not db_path.exists():
        return {"available": False, "personEdgeCounts": {}, "entityEdgeCounts": {}, "items": []}
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            person_counts = conn.execute(
                """
                SELECT edge_type, COUNT(*) AS n
                FROM person_edges
                GROUP BY edge_type
                ORDER BY n DESC
                """
            ).fetchall()
            entity_counts = conn.execute(
                """
                SELECT edge_type, COUNT(*) AS n
                FROM entity_edges
                GROUP BY edge_type
                ORDER BY n DESC
                """
            ).fetchall()
            person_rows = conn.execute(
                """
                SELECT
                  pe.id,
                  pe.edge_type,
                  pe.confidence,
                  pe.evidence,
                  pe.last_seen_at,
                  COALESCE(p1.display_name, pe.from_person_id) AS from_label,
                  COALESCE(p2.display_name, pe.to_person_id) AS to_label
                FROM person_edges pe
                LEFT JOIN people p1 ON p1.id = pe.from_person_id
                LEFT JOIN people p2 ON p2.id = pe.to_person_id
                ORDER BY pe.last_seen_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            entity_rows = conn.execute(
                """
                SELECT
                  ee.id,
                  ee.edge_type,
                  ee.confidence,
                  ee.evidence_url,
                  ee.last_seen_at,
                  COALESCE(e1.display_name, ee.from_entity_id) AS from_label,
                  COALESCE(e2.display_name, ee.to_entity_id) AS to_label
                FROM entity_edges ee
                LEFT JOIN entities e1 ON e1.id = ee.from_entity_id
                LEFT JOIN entities e2 ON e2.id = ee.to_entity_id
                ORDER BY ee.last_seen_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
    except sqlite3.Error:
        return {"available": False, "personEdgeCounts": {}, "entityEdgeCounts": {}, "items": []}

    items: list[dict[str, Any]] = []
    for row in person_rows:
        items.append(
            {
                "kind": "person_edge",
                "id": row["id"],
                "edgeType": row["edge_type"],
                "confidence": row["confidence"],
                "fromLabel": row["from_label"],
                "toLabel": row["to_label"],
                "evidence": row["evidence"],
                "lastSeenAt": row["last_seen_at"],
            }
        )
    for row in entity_rows:
        items.append(
            {
                "kind": "entity_edge",
                "id": row["id"],
                "edgeType": row["edge_type"],
                "confidence": row["confidence"],
                "fromLabel": row["from_label"],
                "toLabel": row["to_label"],
                "evidence": row["evidence_url"],
                "lastSeenAt": row["last_seen_at"],
            }
        )
    items.sort(key=lambda item: str(item.get("lastSeenAt") or ""), reverse=True)
    return {
        "available": True,
        "personEdgeCounts": {row["edge_type"]: row["n"] for row in person_counts},
        "entityEdgeCounts": {row["edge_type"]: row["n"] for row in entity_counts},
        "items": items[:limit],
    }


def _latest_json_artifact(artifacts_root: Path, pattern: str) -> Path | None:
    candidates = [path for path in artifacts_root.glob(f"*/*/{pattern}") if path.is_file()]
    if not candidates:
        return None
    candidates.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return candidates[0]


def _latest_json_direct(root: Path, patterns: list[str]) -> Path | None:
    candidates: list[Path] = []
    for pattern in patterns:
        candidates.extend(path for path in root.glob(pattern) if path.is_file())
    if not candidates:
        return None
    candidates.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return candidates[0]


def _latest_json_direct_matching(root: Path, patterns: list[str], predicate) -> Path | None:
    candidates: list[Path] = []
    for pattern in patterns:
        candidates.extend(path for path in root.glob(pattern) if path.is_file())
    matches: list[Path] = []
    for path in candidates:
        try:
            payload = _read_json_file(path)
        except Exception:
            continue
        if predicate(payload):
            matches.append(path)
    if not matches:
        return None
    matches.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return matches[0]


def _is_remote_deploy_production_proof(payload: dict[str, Any]) -> bool:
    acceptance = payload.get("acceptance") if isinstance(payload.get("acceptance"), dict) else {}
    bootstrap = payload.get("bootstrap") if isinstance(payload.get("bootstrap"), dict) else {}
    imported = acceptance.get("import") if isinstance(acceptance.get("import"), dict) else {}
    return (
        payload.get("status") == "pass"
        and bootstrap.get("status") == "pass"
        and acceptance.get("status") == "pass"
        and int(imported.get("importedCount") or 0) >= 2
    )


def _is_remote_runner_production_proof(payload: dict[str, Any]) -> bool:
    imported = payload.get("import") if isinstance(payload.get("import"), dict) else {}
    preflight = payload.get("preflight") if isinstance(payload.get("preflight"), dict) else {}
    remote = payload.get("remote") if isinstance(payload.get("remote"), dict) else {}
    return (
        payload.get("status") == "pass"
        and preflight.get("status") == "pass"
        and remote.get("status") == "pass"
        and int(imported.get("importedCount") or 0) >= 2
    )


def _artifact_check_counts(payload: dict[str, Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    checks = payload.get("checks")
    if not isinstance(checks, list):
        return counts
    for item in checks:
        if not isinstance(item, dict):
            continue
        status = str(item.get("status") or "unknown")
        counts[status] = counts.get(status, 0) + 1
    return counts


def _summarize_runtime_artifact(
    path: Path | None,
    *,
    required_profile: str | None = None,
    expected_status: str | None = None,
) -> dict[str, Any]:
    if path is None:
        payload: dict[str, Any] = {"status": "missing", "path": ""}
        if required_profile:
            payload["requiredProfile"] = required_profile
        return payload
    raw = _read_json_file(path)
    status = str(raw.get("status") or "unknown")
    profile = str(raw.get("profile") or raw.get("runtimeProfile") or "")
    if expected_status and status != expected_status:
        status = "fail"
    if required_profile and profile and profile != required_profile:
        status = "wrong_profile"
    failed = [
        item
        for item in raw.get("checks", [])
        if isinstance(item, dict) and str(item.get("status") or "").lower() in {"fail", "warn", "missing"}
    ] if isinstance(raw.get("checks"), list) else []
    summary: dict[str, Any] = {
        "status": status,
        "createdAt": str(raw.get("createdAt") or raw.get("timestamp") or ""),
        "profile": profile,
        "path": str(path),
        "checkCounts": _artifact_check_counts(raw),
        "failedChecks": [
            {
                "id": str(item.get("id") or ""),
                "status": str(item.get("status") or ""),
                "reason": str(item.get("reason") or item.get("message") or ""),
            }
            for item in failed[:8]
        ],
    }
    if required_profile:
        summary["requiredProfile"] = required_profile
    for key in [
        "host",
        "remoteHost",
        "remoteRepo",
        "remoteHome",
        "remoteProfile",
        "localProfile",
        "mode",
        "monthlyEstimateUsd",
        "budgetUsd",
        "secretCount",
        "leakedSecretCount",
        "webuiUrl",
        "endpointCount",
        "passedEndpointCount",
        "bundlePath",
        "returncode",
        "timeoutSeconds",
        "stdoutTail",
        "stderrTail",
        "resourceGroup",
        "vmName",
        "expectedPublicIp",
        "sourceCidr",
        "publicIps",
        "powerState",
        "sshRuleSummary",
    ]:
        if key in raw:
            summary[key] = raw[key]
    if isinstance(raw.get("items"), list):
        secret_items = [item for item in raw["items"] if isinstance(item, dict) and "present" in item]
        if secret_items:
            present_count = sum(1 for item in secret_items if bool(item.get("present")))
            summary.setdefault("presentSecretCount", present_count)
            summary.setdefault("missingSecretCount", len(secret_items) - present_count)
            summary.setdefault("secretCount", len(secret_items))
            summary.setdefault("leakedSecretCount", 0)
    if isinstance(raw.get("agents"), list):
        agents = [item for item in raw["agents"] if isinstance(item, dict)]
        passing_agents = [item for item in agents if item.get("status") == "pass"]
        selected = [
            str(item.get("selected_provider"))
            for item in passing_agents
            if str(item.get("selected_provider") or "").strip()
        ]
        summary.setdefault("agentCount", len(agents))
        summary.setdefault("readyAgentCount", len(passing_agents))
        summary.setdefault("selectedProviders", sorted(set(selected)))
    if isinstance(raw.get("envMarkers"), dict):
        summary.setdefault(
            "presentProviderEnvCount",
            sum(1 for value in raw["envMarkers"].values() if bool(value)),
        )
    if isinstance(raw.get("providerDiagnostics"), dict):
        diagnostics = raw["providerDiagnostics"]
        summary["providerDiagnostics"] = diagnostics
        vertex = diagnostics.get("vertexGemini") if isinstance(diagnostics.get("vertexGemini"), dict) else {}
        if vertex:
            summary["vertexGcloudAvailable"] = bool(vertex.get("gcloudAvailable"))
            summary["vertexAdcTokenAvailable"] = bool(vertex.get("adcTokenAvailable"))
            summary["vertexProjectConfigured"] = bool(vertex.get("projectConfigured"))
            summary["vertexLocationConfigured"] = bool(vertex.get("locationConfigured"))
        cpa = diagnostics.get("cpaChatgpt") if isinstance(diagnostics.get("cpaChatgpt"), dict) else {}
        gemini = diagnostics.get("geminiApiKey") if isinstance(diagnostics.get("geminiApiKey"), dict) else {}
        codex = diagnostics.get("codexCli") if isinstance(diagnostics.get("codexCli"), dict) else {}
        summary["cpaConfigured"] = bool(cpa.get("configured")) if cpa else False
        summary["geminiApiKeyConfigured"] = bool(gemini.get("configured")) if gemini else False
        summary["codexCliAvailable"] = bool(codex.get("available")) if codex else False
    if isinstance(raw.get("remediation"), list):
        summary.setdefault("remediationCommandCount", len(raw["remediation"]))
        summary["remediationIds"] = [
            str(item.get("id") or "")
            for item in raw["remediation"]
            if isinstance(item, dict) and item.get("id")
        ][:8]
        summary["remediationCommands"] = [
            str(item.get("command") or item.get("required_command") or item.get("ssh_command") or item.get("verification") or "")
            for item in raw["remediation"]
            if isinstance(item, dict)
            and (item.get("command") or item.get("required_command") or item.get("ssh_command") or item.get("verification"))
        ][:4]
    if isinstance(raw.get("summary"), dict):
        summary["summary"] = raw["summary"]
    if isinstance(raw.get("preflight"), dict):
        summary["preflightStatus"] = str(raw["preflight"].get("status") or "")
    if isinstance(raw.get("remote"), dict):
        summary["remoteStatus"] = str(raw["remote"].get("status") or "")
    if isinstance(raw.get("import"), dict):
        imported_count = raw["import"].get("importedCount")
        if imported_count is not None:
            summary["importedAcceptanceCount"] = imported_count
    if isinstance(raw.get("fetch"), dict):
        sources = raw["fetch"].get("remoteArtifactSources")
        if isinstance(sources, list):
            summary["remoteArtifactSourceCount"] = len(sources)
    if isinstance(raw.get("validation"), dict):
        validation = raw["validation"]
        summary["validationStatus"] = str(validation.get("status") or "")
        blockers = validation.get("blockers")
        if isinstance(blockers, list):
            summary["validationBlockers"] = [str(item) for item in blockers]
    if isinstance(raw.get("bootstrap"), dict):
        summary["bootstrapStatus"] = str(raw["bootstrap"].get("status") or "")
    if isinstance(raw.get("acceptance"), dict):
        acceptance = raw["acceptance"]
        summary["acceptanceStatus"] = str(acceptance.get("status") or "")
        if isinstance(acceptance.get("preflight"), dict):
            summary.setdefault("preflightStatus", str(acceptance["preflight"].get("status") or ""))
        if isinstance(acceptance.get("remote"), dict):
            summary.setdefault("remoteStatus", str(acceptance["remote"].get("status") or ""))
        if isinstance(acceptance.get("import"), dict):
            imported_count = acceptance["import"].get("importedCount")
            if imported_count is not None:
                summary.setdefault("importedAcceptanceCount", imported_count)
    if isinstance(raw.get("remediation"), dict):
        remediation = raw["remediation"]
        kind = remediation.get("kind")
        if kind:
            summary["remediationKind"] = str(kind)
        local_command = remediation.get("localBootstrapCommand")
        if local_command:
            summary["localBootstrapCommand"] = str(local_command)
        commands = remediation.get("bootstrapCommands")
        if isinstance(commands, list):
            summary["remediationCommandCount"] = len(commands)
    return summary


def _summarize_atlas_handoff(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {"status": "missing", "path": ""}
    raw = _read_json_file(path)
    azure = raw.get("azure") if isinstance(raw.get("azure"), dict) else {}
    vm = azure.get("vm") if isinstance(azure.get("vm"), dict) else {}
    hard_stops = raw.get("hardStops") if isinstance(raw.get("hardStops"), dict) else {}
    commands = raw.get("commands") if isinstance(raw.get("commands"), dict) else {}
    local_validation = (
        commands.get("localProofValidation") if isinstance(commands.get("localProofValidation"), list) else []
    )
    local_proof = commands.get("localProofReturn") if isinstance(commands.get("localProofReturn"), list) else []
    proof_return = raw.get("proofReturn") if isinstance(raw.get("proofReturn"), dict) else {}
    expected = proof_return.get("expectedArtifacts") if isinstance(proof_return.get("expectedArtifacts"), list) else []
    readiness = raw.get("executionReadiness") if isinstance(raw.get("executionReadiness"), dict) else {}
    blockers = readiness.get("blockers") if isinstance(readiness.get("blockers"), list) else []
    webui_proof = raw.get("webuiProof") if isinstance(raw.get("webuiProof"), dict) else {}
    task_pack = raw.get("operatorTaskPack") if isinstance(raw.get("operatorTaskPack"), dict) else {}
    task_steps = task_pack.get("steps") if isinstance(task_pack.get("steps"), list) else []
    completion_gate = task_pack.get("completionGate") if isinstance(task_pack.get("completionGate"), dict) else {}
    forbidden_substitutes = (
        completion_gate.get("forbiddenSubstitutes")
        if isinstance(completion_gate.get("forbiddenSubstitutes"), list)
        else []
    )
    return {
        "status": str(raw.get("status") or "unknown"),
        "createdAt": str(raw.get("createdAt") or ""),
        "path": str(path),
        "targetExecutor": str(raw.get("targetExecutor") or ""),
        "subscription": str(raw.get("subscription") or ""),
        "azureRegion": str(azure.get("region") or ""),
        "resourceGroup": str(azure.get("resourceGroup") or ""),
        "vmSku": str(vm.get("preferredSku") or ""),
        "monthlyEstimateUsd": hard_stops.get("monthlyEstimateUsd"),
        "preferredProofCommand": str(proof_return.get("preferredCommand") or ""),
        "expectedArtifactCount": len(expected),
        "expectedArtifacts": [str(item) for item in expected],
        "readyForExecution": bool(readiness.get("readyForExecution")),
        "executionBlockers": [str(item) for item in blockers],
        "localProofValidationCommand": str(local_validation[0]) if local_validation else "",
        "localProofCommand": str(local_proof[0]) if local_proof else "",
        "webuiTunnelCommand": str(webui_proof.get("tunnelCommand") or ""),
        "webuiAcceptanceCommand": str(webui_proof.get("acceptanceCommand") or ""),
        "operatorTaskPack": {
            "executionMode": str(task_pack.get("executionMode") or ""),
            "stepCount": len(task_steps),
            "completionGateCommand": str(completion_gate.get("command") or ""),
            "requiresCompleteProof": bool(completion_gate.get("requiresCompleteProof")),
            "forbiddenSubstitutes": [str(item) for item in forbidden_substitutes],
        },
    }


def _summarize_ai_provider_handoff(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {"status": "missing", "path": ""}
    raw = _read_json_file(path)
    recommended_path = raw.get("recommendedPath") if isinstance(raw.get("recommendedPath"), dict) else {}
    blockers = raw.get("blockers") if isinstance(raw.get("blockers"), list) else []
    provider_paths = raw.get("providerPaths") if isinstance(raw.get("providerPaths"), list) else []
    provider_statuses: dict[str, str] = {}
    setup_commands: list[str] = []
    verification_commands: list[str] = []
    activation_commands: list[str] = []
    recommended_setup_commands: list[str] = []
    recommended_verification_commands: list[str] = []
    recommended_activation_commands: list[str] = []
    recommended_provider = str(recommended_path.get("provider") or "")
    recommended_provider_status = ""
    post_auth_recovery = raw.get("postAuthRecovery") if isinstance(raw.get("postAuthRecovery"), dict) else {}
    recovery_chain = (
        [str(item) for item in post_auth_recovery.get("chain", []) if item]
        if isinstance(post_auth_recovery.get("chain"), list)
        else []
    )
    recovery_artifacts = (
        [str(item) for item in post_auth_recovery.get("expectedArtifacts", []) if item]
        if isinstance(post_auth_recovery.get("expectedArtifacts"), list)
        else []
    )
    recovery_success = (
        [str(item) for item in post_auth_recovery.get("successCriteria", []) if item]
        if isinstance(post_auth_recovery.get("successCriteria"), list)
        else []
    )
    for item in provider_paths:
        if not isinstance(item, dict):
            continue
        provider_id = str(item.get("id") or "")
        if provider_id:
            provider_statuses[provider_id] = str(item.get("status") or "")
        if provider_id == recommended_provider:
            recommended_provider_status = str(item.get("status") or "")
        commands = item.get("setupCommands")
        if isinstance(commands, list):
            setup_commands.extend(str(command) for command in commands if command)
            if provider_id == recommended_provider:
                recommended_setup_commands.extend(str(command) for command in commands if command)
        verification = item.get("verificationCommand")
        if verification:
            verification_commands.append(str(verification))
            if provider_id == recommended_provider:
                recommended_verification_commands.append(str(verification))
        activation = item.get("activationCommand")
        if activation:
            activation_commands.append(str(activation))
            if provider_id == recommended_provider:
                recommended_activation_commands.append(str(activation))
    return {
        "status": str(raw.get("status") or "unknown"),
        "createdAt": str(raw.get("createdAt") or ""),
        "path": str(path),
        "profile": str(raw.get("profile") or ""),
        "repo": str(raw.get("repo") or ""),
        "envFile": str(raw.get("envFile") or ""),
        "readinessStatus": str(raw.get("readinessStatus") or ""),
        "recommendedProvider": recommended_provider,
        "recommendedProviderStatus": recommended_provider_status,
        "recommendedReason": str(recommended_path.get("reason") or ""),
        "blockerCount": len(blockers),
        "blockers": [str(item) for item in blockers],
        "providerPathCount": len([item for item in provider_paths if isinstance(item, dict)]),
        "providerStatuses": provider_statuses,
        "setupCommandCount": len(setup_commands),
        "setupCommands": setup_commands[:4],
        "verificationCommands": verification_commands[:4],
        "activationCommands": activation_commands[:4],
        "recommendedSetupCommands": recommended_setup_commands[:4],
        "recommendedVerificationCommands": recommended_verification_commands[:4],
        "recommendedActivationCommands": recommended_activation_commands[:4],
        "postAuthRecoveryWatcherCommand": str(post_auth_recovery.get("watcherCommand") or ""),
        "postAuthRecoveryDirectActivationCommand": str(post_auth_recovery.get("directActivationCommand") or ""),
        "postAuthRecoveryAutomatic": bool(post_auth_recovery.get("automaticWhenSystemdTimerActive")),
        "postAuthRecoveryChain": recovery_chain,
        "postAuthRecoveryChainCount": len(recovery_chain),
        "postAuthRecoveryExpectedArtifacts": recovery_artifacts[:8],
        "postAuthRecoveryExpectedArtifactCount": len(recovery_artifacts),
        "postAuthRecoverySuccessCriteria": recovery_success[:8],
        "postAuthRecoverySuccessCriteriaCount": len(recovery_success),
        "jsonPath": str(raw.get("jsonPath") or ""),
        "markdownPath": str(raw.get("markdownPath") or ""),
    }


def _summarize_ai_provider_activation(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {"status": "missing", "path": ""}
    raw = _read_json_file(path)
    steps = [item for item in raw.get("steps", []) if isinstance(item, dict)] if isinstance(raw.get("steps"), list) else []
    step_statuses = {
        str(item.get("id") or f"step_{index}"): str(item.get("status") or "")
        for index, item in enumerate(steps)
    }
    failed_steps = [
        {
            "id": str(item.get("id") or ""),
            "title": str(item.get("title") or ""),
            "status": str(item.get("status") or ""),
            "reason": str(item.get("reason") or item.get("stderrTail") or item.get("stdoutTail") or ""),
        }
        for item in steps
        if item.get("status") in {"fail", "skipped"} and item.get("required")
    ]
    handoff_refresh = raw.get("handoffRefresh") if isinstance(raw.get("handoffRefresh"), dict) else {}
    return {
        "status": str(raw.get("status") or "unknown"),
        "createdAt": str(raw.get("createdAt") or ""),
        "path": str(path),
        "profile": str(raw.get("profile") or ""),
        "repo": str(raw.get("repo") or ""),
        "home": str(raw.get("home") or ""),
        "envFile": str(raw.get("envFile") or ""),
        "execute": bool(raw.get("execute")),
        "skipDailyHeavy": bool(raw.get("skipDailyHeavy")),
        "skipExpertLens": bool(raw.get("skipExpertLens")),
        "stepCount": len(steps),
        "stepStatuses": step_statuses,
        "failedStepCount": len(failed_steps),
        "failedSteps": failed_steps[:6],
        "handoffRefreshStatus": str(handoff_refresh.get("status") or ""),
        "handoffRefreshHandoffStatus": str(handoff_refresh.get("handoffStatus") or ""),
        "handoffRefreshRecommendedProvider": str(handoff_refresh.get("recommendedProvider") or ""),
        "handoffRefreshJsonPath": str(handoff_refresh.get("jsonPath") or ""),
        "handoffRefreshMarkdownPath": str(handoff_refresh.get("markdownPath") or ""),
        "nextManualAction": str(raw.get("nextManualAction") or ""),
        "artifactPath": str(raw.get("artifactPath") or ""),
    }


def _summarize_ai_provider_activation_watcher(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {"status": "missing", "path": ""}
    raw = _read_json_file(path)
    return {
        "status": str(raw.get("status") or "unknown"),
        "createdAt": str(raw.get("createdAt") or ""),
        "path": str(path),
        "profile": str(raw.get("profile") or ""),
        "execute": bool(raw.get("execute")),
        "force": bool(raw.get("force")),
        "action": str(raw.get("action") or ""),
        "readinessStatus": str(raw.get("readinessStatus") or ""),
        "readinessArtifactPath": str(raw.get("readinessArtifactPath") or ""),
        "latestActivationPath": str(raw.get("latestActivationPath") or ""),
        "alreadyActivated": bool(raw.get("alreadyActivated")),
        "activationStatus": str(raw.get("activationStatus") or ""),
        "activationArtifactPath": str(raw.get("activationArtifactPath") or ""),
        "handoffStatus": str(raw.get("handoffStatus") or ""),
        "handoffJsonPath": str(raw.get("handoffJsonPath") or ""),
        "handoffMarkdownPath": str(raw.get("handoffMarkdownPath") or ""),
        "blockerTaskStatus": str(raw.get("blockerTaskStatus") or ""),
        "blockerTaskArtifactPath": str(raw.get("blockerTaskArtifactPath") or ""),
        "blockerTaskId": str(raw.get("blockerTaskId") or ""),
        "nextAction": str(raw.get("nextAction") or ""),
        "artifactPath": str(raw.get("artifactPath") or ""),
    }


def _summarize_ai_provider_blocker_task(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {"status": "missing", "path": ""}
    raw = _read_json_file(path)
    task = raw.get("task") if isinstance(raw.get("task"), dict) else {}
    status = str(raw.get("status") or "unknown")
    return {
        "status": status,
        "createdAt": str(raw.get("createdAt") or ""),
        "path": str(path),
        "profile": str(raw.get("profile") or ""),
        "runtimeStateDb": str(raw.get("runtimeStateDb") or ""),
        "taskInserted": bool(raw.get("taskInserted")),
        "taskId": str(task.get("id") or raw.get("blockerTaskId") or ""),
        "taskType": str(task.get("taskType") or ""),
        "taskStatus": str(task.get("status") or ""),
        "taskPriority": str(task.get("priority") or ""),
        "taskQuery": str(task.get("query") or ""),
        "recommendedProvider": str(raw.get("recommendedProvider") or ""),
        "artifactPath": str(raw.get("artifactPath") or ""),
    }


def _summarize_provider_blocker_notification(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {"status": "missing", "path": ""}
    raw = _read_json_file(path)
    blocker = raw.get("blocker") if isinstance(raw.get("blocker"), dict) else {}
    notification = raw.get("notification") if isinstance(raw.get("notification"), dict) else {}
    blockers = blocker.get("blockers") if isinstance(blocker.get("blockers"), list) else []
    setup_commands = blocker.get("setupCommands") if isinstance(blocker.get("setupCommands"), list) else []
    return {
        "status": str(raw.get("status") or "unknown"),
        "timestamp": str(raw.get("timestamp") or ""),
        "path": str(path),
        "profile": str(raw.get("profile") or ""),
        "notificationStatus": str(notification.get("status") or ""),
        "notificationChannel": str(notification.get("channel") or ""),
        "blocked": bool(blocker.get("blocked")),
        "watcherStatus": str(blocker.get("watcherStatus") or ""),
        "watcherAction": str(blocker.get("watcherAction") or ""),
        "handoffStatus": str(blocker.get("handoffStatus") or ""),
        "readinessStatus": str(blocker.get("readinessStatus") or ""),
        "recommendedProvider": str(blocker.get("recommendedProvider") or ""),
        "recommendedProviderStatus": str(blocker.get("recommendedProviderStatus") or ""),
        "blockerCount": len(blockers),
        "blockers": [str(item) for item in blockers],
        "setupCommands": [str(item) for item in setup_commands],
        "verificationCommand": str(blocker.get("verificationCommand") or ""),
        "activationCommand": str(blocker.get("activationCommand") or ""),
        "nextAction": str(blocker.get("nextAction") or ""),
        "artifactPath": str(raw.get("artifact_path") or ""),
    }


def _summarize_expert_lens_backlog_bridge(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {"status": "missing", "path": ""}
    raw = _read_json_file(path)
    checks = raw.get("checks") if isinstance(raw.get("checks"), dict) else {}
    summary = raw.get("summary") if isinstance(raw.get("summary"), dict) else {}
    status_counts = summary.get("statusCounts") if isinstance(summary.get("statusCounts"), dict) else {}
    task_type_counts = summary.get("taskTypeCounts") if isinstance(summary.get("taskTypeCounts"), dict) else {}
    return {
        "status": str(raw.get("status") or "unknown"),
        "createdAt": str(raw.get("createdAt") or ""),
        "path": str(path),
        "profile": str(raw.get("profile") or ""),
        "runtimeStateDb": str(raw.get("runtimeStateDb") or ""),
        "debatePath": str(raw.get("debatePath") or ""),
        "evaluationPath": str(raw.get("evaluationPath") or ""),
        "insertedTaskCount": int(raw.get("insertedTaskCount") or 0),
        "candidateTaskCount": int(raw.get("candidateTaskCount") or 0),
        "manualBlockedTaskCount": int(raw.get("manualBlockedTaskCount") or 0),
        "checks": checks,
        "statusCounts": {str(key): int(value or 0) for key, value in status_counts.items()},
        "taskTypeCounts": {str(key): int(value or 0) for key, value in task_type_counts.items()},
        "sampleTasks": summary.get("sampleTasks") if isinstance(summary.get("sampleTasks"), list) else [],
        "runArtifactPath": str(raw.get("runArtifactPath") or ""),
        "artifactPath": str(raw.get("artifactPath") or ""),
    }


def _summarize_expert_lens_backlog_executor(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {"status": "missing", "path": ""}
    raw = _read_json_file(path)
    schedule = raw.get("schedule") if isinstance(raw.get("schedule"), dict) else {}
    execution = raw.get("execution") if isinstance(raw.get("execution"), dict) else {}
    grounding = raw.get("grounding") if isinstance(raw.get("grounding"), dict) else {}
    after = raw.get("after") if isinstance(raw.get("after"), dict) else {}
    checks = raw.get("checks") if isinstance(raw.get("checks"), dict) else {}
    return {
        "status": str(raw.get("status") or "unknown"),
        "createdAt": str(raw.get("createdAt") or ""),
        "path": str(path),
        "profile": str(raw.get("profile") or ""),
        "runtimeStateDb": str(raw.get("runtimeStateDb") or ""),
        "runArtifactPath": str(raw.get("runArtifactPath") or ""),
        "queuedCount": int(schedule.get("queued_count") or 0),
        "completedCount": int(execution.get("completed") or 0),
        "blockedCount": int(execution.get("blocked") or 0),
        "insertedEventCount": int(execution.get("inserted_event_count") or 0),
        "roundCount": int(execution.get("round_count") or 0),
        "groundedDocumentCount": int(grounding.get("document_count") or 0),
        "pendingBridgeTaskCount": int(raw.get("pendingBridgeTaskCount") or 0),
        "idleNoPendingTasks": bool(raw.get("idleNoPendingTasks")),
        "expertCorpusDocumentCount": int(after.get("expertCorpusDocumentCount") or 0),
        "expertIdeaSignatureCount": int(after.get("expertIdeaSignatureCount") or 0),
        "sourceDocumentCount": int(after.get("sourceDocumentCount") or 0),
        "documentChunkCount": int(after.get("documentChunkCount") or 0),
        "checks": checks,
        "artifactPath": str(raw.get("artifactPath") or ""),
    }


def _summarize_atlas_task_runner(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {"status": "missing", "path": ""}
    raw = _read_json_file(path)
    selected_step = raw.get("selectedStep") if isinstance(raw.get("selectedStep"), dict) else {}
    readiness = raw.get("executionReadiness") if isinstance(raw.get("executionReadiness"), dict) else {}
    blockers = readiness.get("blockers") if isinstance(readiness.get("blockers"), list) else []
    completion_gate = raw.get("completionGate") if isinstance(raw.get("completionGate"), dict) else {}
    forbidden = (
        completion_gate.get("forbiddenSubstitutes")
        if isinstance(completion_gate.get("forbiddenSubstitutes"), list)
        else []
    )
    return {
        "status": str(raw.get("status") or "unknown"),
        "proofStatus": str(raw.get("proofStatus") or ""),
        "createdAt": str(raw.get("createdAt") or ""),
        "path": str(path),
        "executionMode": str(raw.get("executionMode") or ""),
        "selectedStepId": str(selected_step.get("id") or ""),
        "selectedStepRunOn": str(selected_step.get("runOn") or ""),
        "readyForExecution": bool(readiness.get("readyForExecution")),
        "executionBlockers": [str(item) for item in blockers],
        "completionGateCommand": str(completion_gate.get("command") or ""),
        "requiresCompleteProof": bool(completion_gate.get("requiresCompleteProof")),
        "forbiddenSubstitutes": [str(item) for item in forbidden],
    }


def _summarize_deployment_next_action(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {"status": "missing", "path": ""}
    raw = _read_json_file(path)
    placeholders = raw.get("placeholders") if isinstance(raw.get("placeholders"), list) else []
    local_prerequisites = raw.get("localPrerequisites") if isinstance(raw.get("localPrerequisites"), list) else []
    missing_local = raw.get("missingLocalPrerequisites") if isinstance(raw.get("missingLocalPrerequisites"), list) else []
    local_remediations = raw.get("localPrerequisiteRemediations") if isinstance(raw.get("localPrerequisiteRemediations"), list) else []
    placeholder_sources = raw.get("placeholderValueSources") if isinstance(raw.get("placeholderValueSources"), dict) else {}
    required_external_inputs = raw.get("requiredExternalInputs") if isinstance(raw.get("requiredExternalInputs"), list) else []
    azure_provision_inputs = raw.get("azureProvisionInputs") if isinstance(raw.get("azureProvisionInputs"), list) else []
    operator_sequence = raw.get("operatorSequence") if isinstance(raw.get("operatorSequence"), list) else []
    return {
        "status": str(raw.get("status") or "unknown"),
        "proofStatus": str(raw.get("proofStatus") or ""),
        "createdAt": str(raw.get("createdAt") or ""),
        "path": str(path),
        "shellRunbookPath": str(raw.get("shellRunbookPath") or ""),
        "cloudInitPath": str(raw.get("cloudInitPath") or ""),
        "azureProvisionRunbookPath": str(raw.get("azureProvisionRunbookPath") or ""),
        "dimensionId": str(raw.get("dimensionId") or ""),
        "missingEvidenceId": str(raw.get("missingEvidenceId") or ""),
        "command": str(raw.get("command") or ""),
        "resolvedCommand": str(raw.get("resolvedCommand") or raw.get("command") or ""),
        "blockedByPlaceholders": bool(raw.get("blockedByPlaceholders")),
        "placeholders": [str(item) for item in placeholders],
        "placeholderValueSources": {str(key): str(value) for key, value in placeholder_sources.items()},
        "requiredExternalInputs": required_external_inputs,
        "azureProvisionInputs": azure_provision_inputs,
        "operatorSequence": operator_sequence,
        "envExportTemplate": str(raw.get("envExportTemplate") or ""),
        "envExportCommand": str(raw.get("envExportCommand") or ""),
        "localPrerequisitesPassed": bool(raw.get("localPrerequisitesPassed", True)),
        "localPrerequisites": local_prerequisites,
        "missingLocalPrerequisites": missing_local,
        "localPrerequisiteRemediations": local_remediations,
        "publicSshKey": str(raw.get("publicSshKey") or ""),
        "publicSshKeyPath": str(raw.get("publicSshKeyPath") or ""),
        "nextAfterFailure": str(raw.get("nextAfterFailure") or ""),
    }


def _summarize_deployment_proof_verification(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {"status": "missing", "path": ""}
    raw = _read_json_file(path)
    contracts = raw.get("contracts") if isinstance(raw.get("contracts"), dict) else {}
    contract_statuses: dict[str, str] = {}
    contract_reasons: dict[str, list[str]] = {}

    def as_int(value: Any) -> int:
        try:
            return int(value or 0)
        except (TypeError, ValueError):
            return 0

    source_coverage_evidence: dict[str, Any] = {}
    for name, contract in contracts.items():
        if not isinstance(contract, dict):
            continue
        contract_name = str(name)
        contract_statuses[contract_name] = str(contract.get("status") or "")
        reasons = contract.get("reasons")
        if isinstance(reasons, list):
            contract_reasons[contract_name] = [str(item) for item in reasons[:5]]
        if contract_name == "sourceCoverageEvidence":
            source_coverage_evidence = {
                "status": str(contract.get("status") or ""),
                "artifactName": str(contract.get("artifactName") or ""),
                "sourceCount": as_int(contract.get("sourceCount")),
                "sourceTypeCount": as_int(contract.get("sourceTypeCount")),
                "eventCount": as_int(contract.get("eventCount")),
                "eventSourceCount": as_int(contract.get("eventSourceCount")),
            }
    return {
        "status": str(raw.get("status") or "unknown"),
        "createdAt": str(raw.get("createdAt") or ""),
        "path": str(path),
        "completeProof": bool(raw.get("completeProof")),
        "contractStatuses": contract_statuses,
        "contractReasons": contract_reasons,
        "sourceCoverageEvidence": source_coverage_evidence,
        "source": str(raw.get("source") or ""),
    }


def _summarize_goal_autopilot(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {"status": "missing"}
    raw = _read_json_file(path)
    decision = raw.get("decision") if isinstance(raw.get("decision"), dict) else {}
    gate = decision.get("gate") if isinstance(decision.get("gate"), dict) else {}
    post_gate = raw.get("postBlockingGate") if isinstance(raw.get("postBlockingGate"), dict) else {}
    provider_handoff = raw.get("providerHandoff") if isinstance(raw.get("providerHandoff"), dict) else {}
    command_results = raw.get("commandResults") if isinstance(raw.get("commandResults"), list) else []
    followups = raw.get("followupActions") if isinstance(raw.get("followupActions"), list) else []
    failed_results = [
        item
        for item in command_results
        if isinstance(item, dict) and int(item.get("returncode") or 0) != 0
    ]
    manual_followups = [
        item
        for item in followups
        if isinstance(item, dict) and bool(item.get("requiresManual"))
    ]
    return {
        "status": str(raw.get("status") or "unknown"),
        "path": str(path),
        "createdAt": str(raw.get("createdAt") or ""),
        "goalStatus": str(raw.get("goalStatus") or ""),
        "goalSummary": raw.get("goalSummary") if isinstance(raw.get("goalSummary"), dict) else {},
        "postGoalStatus": str(raw.get("postGoalStatus") or ""),
        "postGoalSummary": raw.get("postGoalSummary") if isinstance(raw.get("postGoalSummary"), dict) else {},
        "executeRequested": bool(raw.get("executeRequested")),
        "decisionStatus": str(decision.get("status") or ""),
        "decisionReason": str(decision.get("reason") or ""),
        "canExecute": bool(decision.get("canExecute")),
        "command": str(decision.get("command") or ""),
        "dimensionId": str(gate.get("dimensionId") or ""),
        "gateId": str(gate.get("id") or ""),
        "gateStatus": str(gate.get("status") or ""),
        "latestEvidencePath": str(gate.get("latestPath") or ""),
        "postGateId": str(post_gate.get("id") or ""),
        "postDimensionId": str(post_gate.get("dimensionId") or ""),
        "postLatestEvidencePath": str(post_gate.get("latestPath") or ""),
        "commandResultCount": len(command_results),
        "failedCommandResultCount": len(failed_results),
        "followupActionCount": len(followups),
        "manualActionCount": len(manual_followups),
        "nextAction": str(raw.get("nextAction") or ""),
        "firstFollowupTitle": str((followups[0] if followups and isinstance(followups[0], dict) else {}).get("title") or ""),
        "firstFollowupCommand": str((followups[0] if followups and isinstance(followups[0], dict) else {}).get("command") or ""),
        "providerHandoff": {
            "status": str(provider_handoff.get("status") or ""),
            "handoffStatus": str(provider_handoff.get("handoffStatus") or ""),
            "readinessStatus": str(provider_handoff.get("readinessStatus") or ""),
            "recommendedProvider": str(provider_handoff.get("recommendedProvider") or ""),
            "recommendedReason": str(provider_handoff.get("recommendedReason") or ""),
            "blockerCount": int(provider_handoff.get("blockerCount") or 0),
            "jsonPath": str(provider_handoff.get("jsonPath") or ""),
            "markdownPath": str(provider_handoff.get("markdownPath") or ""),
        },
        "markdownPath": str(raw.get("markdownPath") or ""),
    }


def deployment_monitor_summary(artifacts_home: Path) -> dict[str, Any]:
    readiness_dir = artifacts_home / "readiness"
    deployment_dir = artifacts_home / "deployment"
    security_dir = artifacts_home / "security"
    readiness = _summarize_runtime_artifact(
        _latest_json_direct(readiness_dir, ["runtime-readiness-*.json"])
    )
    post_deploy = _summarize_runtime_artifact(
        _latest_json_direct(deployment_dir, ["post-deploy-*.json"])
    )
    deployment_acceptance = _summarize_runtime_artifact(
        _latest_json_direct(deployment_dir, ["acceptance-*.json"])
    )
    vps_acceptance = _summarize_runtime_artifact(
        _latest_json_direct(deployment_dir, ["vps-acceptance-*.json"]),
        required_profile="vps_public",
        expected_status="pass",
    )
    webui_remote_acceptance = _summarize_runtime_artifact(
        _latest_json_direct(deployment_dir, ["webui-remote-acceptance-*.json"]),
        required_profile="vps_public",
        expected_status="pass",
    )
    remote_runner = _summarize_runtime_artifact(
        _latest_json_direct(deployment_dir, ["remote-vps-acceptance-*.json"])
    )
    remote_runner_production_proof = _summarize_runtime_artifact(
        _latest_json_direct_matching(
            deployment_dir,
            ["remote-vps-acceptance-*.json"],
            _is_remote_runner_production_proof,
        )
    )
    remote_vps_probe = _summarize_runtime_artifact(
        _latest_json_direct(deployment_dir, ["remote-vps-probe-*.json"])
    )
    remote_deploy = _summarize_runtime_artifact(
        _latest_json_direct(deployment_dir, ["remote-vps-deploy-*.json"])
    )
    remote_deploy_production_proof = _summarize_runtime_artifact(
        _latest_json_direct_matching(
            deployment_dir,
            ["remote-vps-deploy-*.json"],
            _is_remote_deploy_production_proof,
        )
    )
    deployment_proof_verification = _summarize_deployment_proof_verification(
        _latest_json_direct(deployment_dir, ["deployment-proof-verification-*.json"])
    )
    atlas_handoff = _summarize_atlas_handoff(
        _latest_json_direct(deployment_dir, ["atlas-handoff-*.json"])
    )
    atlas_task_runner = _summarize_atlas_task_runner(
        _latest_json_direct(deployment_dir, ["atlas-task-runner-*.json"])
    )
    deployment_next_action = _summarize_deployment_next_action(
        _latest_json_direct(deployment_dir, ["deployment-next-action-*.json"])
    )
    azure_ssh_diagnostics = _summarize_runtime_artifact(
        _latest_json_direct(deployment_dir, ["azure-ssh-diagnostics-*.json"])
    )
    cost_guard = _summarize_runtime_artifact(
        _latest_json_direct(deployment_dir, ["azure-cost-guard-*.json", "*cost*.json"])
    )
    ai_provider_readiness = _summarize_runtime_artifact(
        _latest_json_direct(deployment_dir, ["ai-provider-readiness-*.json"])
    )
    ai_provider_handoff = _summarize_ai_provider_handoff(
        _latest_json_direct(deployment_dir, ["ai-provider-handoff-*.json"])
    )
    ai_provider_activation = _summarize_ai_provider_activation(
        _latest_json_direct(deployment_dir, ["ai-provider-activation-[0-9]*.json"])
    )
    ai_provider_activation_watcher = _summarize_ai_provider_activation_watcher(
        _latest_json_direct(deployment_dir, ["ai-provider-activation-watcher-*.json"])
    )
    ai_provider_blocker_task = _summarize_ai_provider_blocker_task(
        _latest_json_direct(deployment_dir, ["ai-provider-blocker-task-*.json"])
    )
    provider_blocker_notification = _summarize_provider_blocker_notification(
        _latest_json_direct(artifacts_home / "notifications", ["provider-blocker-[0-9]*.json"])
    )
    expert_lens_backlog_bridge = _summarize_expert_lens_backlog_bridge(
        _latest_json_direct(deployment_dir, ["expert-lens-backlog-bridge-*.json"])
    )
    expert_lens_backlog_executor = _summarize_expert_lens_backlog_executor(
        _latest_json_direct(deployment_dir, ["expert-lens-backlog-executor-*.json"])
    )
    secrets_inventory = _summarize_runtime_artifact(
        _latest_json_direct(security_dir, ["secrets-inventory-*.json", "*secrets*.json"])
    )
    components = {
        "readiness": readiness,
        "postDeploy": post_deploy,
        "deploymentAcceptance": deployment_acceptance,
        "vpsAcceptance": vps_acceptance,
        "webuiRemoteAcceptance": webui_remote_acceptance,
        "remoteRunner": remote_runner,
        "remoteRunnerProductionProof": remote_runner_production_proof,
        "remoteVpsProbe": remote_vps_probe,
        "remoteDeploy": remote_deploy,
        "remoteDeployProductionProof": remote_deploy_production_proof,
        "deploymentProofVerification": deployment_proof_verification,
        "atlasHandoff": atlas_handoff,
        "atlasTaskRunner": atlas_task_runner,
        "deploymentNextAction": deployment_next_action,
        "azureSshDiagnostics": azure_ssh_diagnostics,
        "costGuard": cost_guard,
        "aiProviderReadiness": ai_provider_readiness,
        "aiProviderHandoff": ai_provider_handoff,
        "aiProviderActivation": ai_provider_activation,
        "aiProviderActivationWatcher": ai_provider_activation_watcher,
        "aiProviderBlockerTask": ai_provider_blocker_task,
        "providerBlockerNotification": provider_blocker_notification,
        "expertLensBacklogBridge": expert_lens_backlog_bridge,
        "expertLensBacklogExecutor": expert_lens_backlog_executor,
        "secretsInventory": secrets_inventory,
    }
    missing = [name for name, item in components.items() if item.get("status") == "missing"]
    failing = [
        name
        for name, item in components.items()
        if item.get("status") in {"fail", "wrong_profile", "error"}
    ]
    warning = [
        name
        for name, item in components.items()
        if item.get("status") in {"warn", "warning"}
    ]
    if failing:
        status = "fail"
    elif warning:
        status = "warn"
    elif missing:
        status = "partial"
    else:
        status = "pass"
    return {
        "available": any(item.get("status") != "missing" for item in components.values()),
        "status": "missing" if len(missing) == len(components) else status,
        "missingComponents": missing,
        "failingComponents": failing,
        "warningComponents": warning,
        **components,
    }


def _compact_goal_missing_evidence(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    compacted: list[dict[str, Any]] = []
    for item in items[:12]:
        gate_id = str(item.get("id") or "")
        compact: dict[str, Any] = {
            "id": gate_id,
            "status": str(item.get("status") or ""),
            "kind": str(item.get("kind") or ""),
            "path": str(item.get("path") or ""),
        }
        for key in ["field", "equals", "min", "match_count", "best_value"]:
            if key in item:
                compact[key] = item[key]
        if item.get("kind") == "json_fields_match":
            compact["sameFileRequired"] = bool(item.get("sameFileRequired", True))
            compact["conditionCount"] = int(item.get("condition_count") or 0)
            conditions = item.get("conditions")
            if isinstance(conditions, list):
                compact["conditions"] = [
                    {str(key): value for key, value in condition.items() if key in {"field", "equals", "min"}}
                    for condition in conditions
                    if isinstance(condition, dict)
                ][:8]
            descriptions = {
                "deployment_proof_verification_complete": "complete deployment proof verification contract",
                "remote_vps_single_receipt_complete": "same-file remote acceptance contract",
                "vps_acceptance_single_artifact": "same-file VPS acceptance contract",
                "webui_remote_acceptance_single_artifact": "same-file remote WebUI acceptance contract",
                "ai_provider_readiness_passed": "dynamic AI provider readiness contract",
            }
            compact["description"] = descriptions.get(gate_id, "same-file JSON proof contract")
        command = _production_gate_remediation_command(gate_id)
        if command:
            compact["remediationCommand"] = command
        compacted.append(compact)
    return compacted


def _production_gate_remediation_command(gate_id: str) -> str:
    if gate_id == "deployment_proof_verification_complete":
        return (
            "python3 scripts/verify_deployment_proof.py artifacts/deployment "
            "--profile local_dev --repo-root <local-repo>"
        )
    if gate_id == "remote_vps_probe_passed":
        return "python3 scripts/remote_vps_probe.py --host info --profile local_dev"
    remote_runner_ids = {
        "remote_vps_single_receipt_complete",
        "remote_vps_acceptance_receipt_passed",
        "remote_vps_preflight_passed",
        "remote_vps_execution_passed",
        "remote_vps_imported_artifacts",
    }
    vps_acceptance_ids = {
        "vps_acceptance_single_artifact",
        "vps_acceptance_passed",
        "vps_acceptance_profile",
        "webui_remote_acceptance_single_artifact",
        "webui_remote_acceptance_artifact",
        "webui_remote_acceptance_profile",
    }
    if gate_id in remote_runner_ids:
        return (
            "python3 scripts/remote_vps_deploy.py --host <user@vps-host> "
            "--ssh-key <path-to-ssh-key> --bundle <runtime-bundle.tar.gz> "
            "--repo-url <repo-url> --local-profile local_dev --repo-root <local-repo>"
        )
    if gate_id in vps_acceptance_ids:
        return (
            "python3 scripts/vps_acceptance.py --profile vps_public --repo-root /opt/getinformation/repo "
            "--include-secrets-inventory --require-ai-secrets --require-search-secrets "
            "--include-cost-guard --webui-url http://127.0.0.1:8765 --require-webui"
        )
    if gate_id == "azure_cost_guard_passed":
        return "python3 scripts/azure_student_cost_guard.py --profile vps_public --monthly-cap-usd 10"
    if gate_id == "secrets_inventory_passed":
        return "python3 scripts/runtime_secrets_inventory.py --profile vps_public --require-ai --require-search"
    if gate_id == "ai_provider_readiness_passed":
        return "python3 scripts/ai_provider_readiness.py --profile vps_public"
    if gate_id.startswith("expert_lens_"):
        return (
            "python3 scripts/ai_provider_readiness.py --profile vps_public && "
            "GETINFO_HOME=/opt/getinformation python3 scripts/run_contract.py --contract contracts/daily-heavy-intelligence.yaml && "
            "python3 scripts/expert_lens_acceptance.py --profile vps_public"
        )
    if gate_id in {"report_push_notification_sent", "report_push_state_artifact"}:
        return (
            "python3 scripts/notify_latest_report.py --profile vps_public "
            "--repo-root /opt/getinformation/repo --webui-url http://127.0.0.1:8765"
        )
    if gate_id in {"runtime_restore_acceptance_passed", "runtime_restore_mode"}:
        return (
            "python3 scripts/restore_acceptance.py --bundle <getinformation-runtime-bundle.tar.gz> "
            "--profile vps_public --repo-root /opt/getinformation/repo"
        )
    return ""


def deployment_production_gate_summary(goal_loop: dict[str, Any]) -> dict[str, Any]:
    dimension_ids = {"deployment_ops_migration", "webui_monitoring"}
    if not goal_loop.get("available", True):
        return {
            "status": "unavailable",
            "missingCount": 0,
            "dimensions": {},
            "reason": goal_loop.get("reason", "goal loop unavailable"),
        }
    dimensions: dict[str, Any] = {}
    missing_count = 0
    for dimension in goal_loop.get("dimensions", []):
        if not isinstance(dimension, dict) or dimension.get("id") not in dimension_ids:
            continue
        gap = dimension.get("next_gap") if isinstance(dimension.get("next_gap"), dict) else {}
        missing = gap.get("missing_evidence") if isinstance(gap.get("missing_evidence"), list) else []
        compact_missing = _compact_goal_missing_evidence([item for item in missing if isinstance(item, dict)])
        missing_count += len(compact_missing)
        dimensions[str(dimension["id"])] = {
            "label": str(dimension.get("label") or dimension.get("id")),
            "currentStatus": str(dimension.get("current_status") or ""),
            "targetStatus": str(dimension.get("target_status") or ""),
            "isComplete": bool(dimension.get("is_complete")),
            "nextTarget": str(gap.get("target_status") or ""),
            "missingEvidence": compact_missing,
            "missingCount": len(compact_missing),
        }
    status = "pass" if dimensions and missing_count == 0 and all(item["isComplete"] for item in dimensions.values()) else "missing"
    return {
        "status": status,
        "missingCount": missing_count,
        "dimensions": dimensions,
    }


def _failed_steps_from_runs(artifacts_root: Path, *, limit: int = 10) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    trace_paths = sorted(
        (path for path in artifacts_root.glob("*/*/trace.jsonl") if path.is_file()),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for trace_path in trace_paths[:20]:
        for row in _read_jsonl_file(trace_path):
            if row.get("event") != "step.completed":
                continue
            result = row.get("result") if isinstance(row.get("result"), dict) else {}
            if result.get("status") != "fail":
                continue
            items.append(
                {
                    "runId": trace_path.parent.name,
                    "stepId": str(row.get("step_id") or ""),
                    "status": "fail",
                    "reason": str(result.get("reason") or result.get("error") or ""),
                    "at": str(row.get("at") or ""),
                    "path": str(trace_path),
                }
            )
            if len(items) >= limit:
                return items
    return items


def source_monitor_summary(
    db_path: Path | None,
    artifacts_root: Path,
    *,
    limit: int = 10,
) -> dict[str, Any]:
    coverage_path = _latest_json_artifact(artifacts_root, "source-coverage.json")
    coverage = _read_json_file(coverage_path) if coverage_path else {}
    if coverage_path is not None:
        coverage["path"] = str(coverage_path)
    if db_path is None or not db_path.exists():
        return {
            "available": bool(coverage),
            "coverage": coverage,
            "sourceTypeCounts": {},
            "statusCounts": {},
            "healthCounts": {},
            "failedSources": [],
            "items": [],
            "failedSteps": _failed_steps_from_runs(artifacts_root, limit=limit),
        }
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            type_rows = conn.execute(
                """
                SELECT COALESCE(type, 'unknown') AS type, COUNT(*) AS n
                FROM sources
                GROUP BY COALESCE(type, 'unknown')
                ORDER BY n DESC
                """
            ).fetchall()
            status_rows = conn.execute(
                """
                SELECT status, COUNT(*) AS n
                FROM sources
                GROUP BY status
                ORDER BY n DESC
                """
            ).fetchall()
            health_rows = conn.execute(
                """
                SELECT COALESCE(last_status, 'unknown') AS last_status, COUNT(*) AS n
                FROM source_health
                GROUP BY COALESCE(last_status, 'unknown')
                ORDER BY n DESC
                """
            ).fetchall()
            source_rows = conn.execute(
                """
                SELECT
                  s.id,
                  s.name,
                  s.type,
                  s.platform,
                  s.status,
                  s.collector,
                  COALESCE(sh.success_count, 0) AS success_count,
                  COALESCE(sh.failure_count, 0) AS failure_count,
                  COALESCE(sh.last_status, 'unknown') AS last_status,
                  sh.last_run_id,
                  sh.updated_at
                FROM sources s
                LEFT JOIN source_health sh ON sh.source_id = s.id
                ORDER BY
                  CASE COALESCE(sh.last_status, 'unknown') WHEN 'fail' THEN 0 WHEN 'warn' THEN 1 WHEN 'unknown' THEN 2 ELSE 3 END,
                  COALESCE(sh.failure_count, 0) DESC,
                  s.name ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            candidate_rows = conn.execute(
                """
                SELECT
                  s.id,
                  s.name,
                  s.type,
                  s.platform,
                  s.status,
                  s.collector,
                  s.raw_json,
                  COALESCE(sh.last_status, 'unknown') AS last_status,
                  sh.updated_at
                FROM sources s
                LEFT JOIN source_health sh ON sh.source_id = s.id
                WHERE s.status IN ('candidate', 'probation')
                  AND (
                    s.collector = 'deep_research_source_discovery'
                    OR s.raw_json LIKE '%deep_research_source_discovery%'
                    OR s.raw_json LIKE '%source_discovery%'
                  )
                ORDER BY
                  CASE s.status WHEN 'probation' THEN 0 WHEN 'candidate' THEN 1 ELSE 2 END,
                  CASE COALESCE(sh.last_status, 'unknown') WHEN 'pass' THEN 0 WHEN 'unknown' THEN 1 ELSE 2 END,
                  s.name ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
    except sqlite3.Error:
        return {
            "available": bool(coverage),
            "coverage": coverage,
            "sourceTypeCounts": {},
            "statusCounts": {},
            "healthCounts": {},
            "failedSources": [],
            "sourceCandidates": {"counts": {}, "items": []},
            "items": [],
            "failedSteps": _failed_steps_from_runs(artifacts_root, limit=limit),
        }
    items = [
        {
            "id": row["id"],
            "name": row["name"],
            "type": row["type"] or "unknown",
            "platform": row["platform"] or "",
            "status": row["status"],
            "collector": row["collector"] or "",
            "successCount": row["success_count"],
            "failureCount": row["failure_count"],
            "lastStatus": row["last_status"],
            "lastRunId": row["last_run_id"] or "",
            "updatedAt": row["updated_at"] or "",
        }
        for row in source_rows
    ]
    failed_sources = [item for item in items if item["lastStatus"] == "fail" or item["failureCount"] > 0]
    source_candidate_items: list[dict[str, Any]] = []
    candidate_counts: dict[str, int] = {}
    for row in candidate_rows:
        raw = _safe_json_loads(row["raw_json"])
        candidate_counts[str(row["status"])] = candidate_counts.get(str(row["status"]), 0) + 1
        source_candidate_items.append(
            {
                "id": row["id"],
                "name": row["name"],
                "type": row["type"] or "unknown",
                "platform": row["platform"] or "",
                "status": row["status"],
                "collector": row["collector"] or "",
                "lastStatus": row["last_status"],
                "updatedAt": row["updated_at"] or "",
                "sourceUrl": str(raw.get("source_url") or ""),
                "host": str(raw.get("host") or ""),
                "provider": str(raw.get("provider") or ""),
                "taskId": str(raw.get("task_id") or ""),
                "taskType": str(raw.get("task_type") or ""),
                "topicId": str(raw.get("topic_id") or ""),
                "normalizedEventId": str(raw.get("normalized_event_id") or ""),
                "routes": [str(item) for item in raw.get("routes", []) if item] if isinstance(raw.get("routes"), list) else [],
                "note": f"{row['type'] or 'source'} · {row['platform'] or 'web'} · {row['status']}",
            }
        )
    return {
        "available": True,
        "coverage": coverage,
        "sourceTypeCounts": {row["type"]: row["n"] for row in type_rows},
        "statusCounts": {row["status"]: row["n"] for row in status_rows},
        "healthCounts": {row["last_status"]: row["n"] for row in health_rows},
        "failedSources": failed_sources,
        "sourceCandidates": {"counts": candidate_counts, "items": source_candidate_items},
        "items": items,
        "failedSteps": _failed_steps_from_runs(artifacts_root, limit=limit),
    }


def trace_tail(
    trace_path: Path | None,
    *,
    limit: int = 120,
    max_bytes: int = 512_000,
    max_line_chars: int = 4_096,
) -> list[str]:
    if trace_path is None or not trace_path.exists():
        return []
    file_size = trace_path.stat().st_size
    start = max(0, file_size - max(1, max_bytes))
    with trace_path.open("rb") as handle:
        handle.seek(start)
        payload = handle.read(max(1, max_bytes))
    lines = payload.decode("utf-8", errors="ignore").splitlines()
    if start and lines:
        lines = lines[1:]
    suffix = "... [truncated]"
    bounded = [
        (
            line[: max(0, max_line_chars - len(suffix))] + suffix
            if len(line) > max_line_chars
            else line
        )
        for line in lines[-limit:]
    ]
    return bounded


def _slugify(text: str, fallback: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or fallback


def _clean_heading(text: str) -> str:
    return re.sub(r"^\d+[\.\)]\s*", "", text.strip())


def _extract_markdown_links(text: str) -> list[dict[str, str]]:
    links: list[dict[str, str]] = []
    for label, url in re.findall(r"\[([^\]]+)\]\(([^)]+)\)", text):
        if url.startswith("http://") or url.startswith("https://"):
            links.append({"label": label.strip(), "url": url.strip()})
    return links


def _collect_block_value(lines: list[str], heading: str, stops: set[str]) -> str:
    capture = False
    parts: list[str] = []
    for raw in lines:
        line = raw.strip()
        if not line:
            if capture and parts:
                break
            continue
        if capture:
            if any(line.startswith(stop) for stop in stops):
                break
            parts.append(line)
        elif line.startswith(heading):
            rest = line.split("：", 1)[1] if "：" in line else line.split(":", 1)[1] if ":" in line else ""
            if rest.strip():
                return rest.strip()
            capture = True
    return " ".join(parts).strip()


def _fallback_excerpt(lines: list[str]) -> str:
    parts: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("```"):
            continue
        if re.match(r"^(类型|Type|评分|Score|置信度|Confidence|状态|Status|摘要|Summary|为什么重要|Why it matters|来源|Source|反馈命令)", stripped):
            continue
        if stripped.startswith("- [") or stripped.startswith("["):
            continue
        parts.append(stripped)
        if len(" ".join(parts)) > 180:
            break
    return " ".join(parts).strip()


def _parse_report_items(report_path: Path | None) -> tuple[str | None, list[dict[str, Any]]]:
    if report_path is None or not report_path.exists():
        return None, []
    text = report_path.read_text(encoding="utf-8", errors="ignore")
    lines = text.splitlines()
    report_title = None
    current_section = "Signal"
    current_title: str | None = None
    block: list[str] = []
    items: list[dict[str, Any]] = []

    stop_keys = {
        "为什么重要",
        "Why it matters",
        "来源",
        "Source",
        "反馈命令",
        "Actions",
        "逐项说明",
        "对系统设计的直接影响",
    }

    def flush() -> None:
        nonlocal current_title, block
        if not current_title:
            return
        raw_text = "\n".join(block).strip()
        links = _extract_markdown_links(raw_text)
        type_value = _collect_block_value(block, "类型", stop_keys) or _collect_block_value(block, "Type", stop_keys)
        score_match = re.search(r"(?:评分|Score)\s*[：:]\s*([0-9]+(?:\.[0-9]+)?)", raw_text)
        score = int(float(score_match.group(1))) if score_match else 70
        confidence = _collect_block_value(block, "置信度", stop_keys) or _collect_block_value(block, "Confidence", stop_keys) or "unknown"
        status = _collect_block_value(block, "状态", stop_keys) or _collect_block_value(block, "Status", stop_keys) or "accepted"
        summary = _collect_block_value(block, "摘要", stop_keys) or _collect_block_value(block, "Summary", stop_keys)
        why = _collect_block_value(block, "为什么重要", stop_keys) or _collect_block_value(block, "Why it matters", stop_keys)
        excerpt = summary or why or _fallback_excerpt(block)
        source_label = links[0]["label"] if links else report_path.stem
        source_url = links[0]["url"] if links else ""
        base_id = _slugify(current_title, f"signal-{len(items) + 1}")
        items.append(
            {
                "id": base_id,
                "title": current_title,
                "score": score,
                "confidence": confidence,
                "status": status,
                "route": current_section,
                "type": type_value or current_section,
                "sourceLabel": source_label,
                "sourceUrl": source_url,
                "summary": summary or excerpt or current_title,
                "sourcePreview": why or excerpt or current_title,
                "links": links[:6] or [{"label": "Open report", "url": "/reports"}],
                "taxonomy": [
                    ["Category", type_value or current_section],
                    ["Report file", report_path.name],
                    ["Report folder", report_path.parent.name],
                ],
                "wikiLinks": [
                    {"label": "Open reports", "href": "/reports"},
                    {"label": "Sources page", "href": "/?page=sources"},
                    {"label": "Runs page", "href": "/?page=runs"},
                ],
                "relations": [
                    ["Section", current_section],
                    ["Confidence", confidence],
                    ["Status", status],
                ],
                "strength": {
                    "trust": min(97, max(45, score + 4)),
                    "novelty": min(92, max(42, score - 8)),
                    "graph": min(90, max(35, score - 14)),
                    "actionability": min(95, max(40, score - 2)),
                },
                "blurb": excerpt or current_title,
            }
        )
        current_title = None
        block = []

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("# ") and report_title is None:
            report_title = stripped[2:].strip()
            continue
        if stripped.startswith("## "):
            flush()
            current_section = _clean_heading(stripped[3:])
            continue
        if stripped.startswith("### "):
            flush()
            current_title = _clean_heading(stripped[4:])
            block = []
            continue
        if current_title:
            block.append(line)
    flush()
    return report_title, items


def _pick_featured_report(reports_root: Path) -> Path | None:
    candidates = discover_reports(reports_root, limit=200)
    for preferred_name in (
        "ai-daily-brief.obsidian-private.zh.md",
        "ai-daily-brief.zh.md",
        "ai-daily-brief.formal.zh.md",
    ):
        preferred = [path for path in candidates if path.name == preferred_name]
        if preferred:
            preferred.sort(key=lambda item: item.stat().st_mtime, reverse=True)
            return preferred[0]
    preferred_daily: list[Path] = []
    for path in candidates:
        name = path.name
        if "ai-daily-brief" not in name:
            continue
        if not name.endswith(".zh.md") and ".formal.zh.md" not in name:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        if len(text) > 1200 and "### " in text:
            preferred_daily.append(path)
    if preferred_daily:
        preferred_daily.sort(key=lambda item: item.stat().st_mtime, reverse=True)
        return preferred_daily[0]

    ranked: list[tuple[int, Path]] = []
    for path in candidates:
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        score = len(text)
        if "## " in text:
            score += 500
        if "### " in text:
            score += 700
        if "[总结图]" in text:
            score -= 1500
        if "ai-daily-brief" in path.name:
            score += 2200
        if "period-report" in path.name:
            score -= 600
        if path.name.endswith(".formal.zh.md"):
            score += 200
        if path.name.endswith(".zh.md"):
            score += 120
        if "日报" in text or "Daily" in text:
            score += 100
        ranked.append((score, path))
    if not ranked:
        return candidates[0] if candidates else None
    ranked.sort(key=lambda item: item[0], reverse=True)
    return ranked[0][1]


def _read_json_file(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _latest_report_gate_for_report(artifacts_root: Path, report_path: Path | None = None) -> Path | None:
    patterns: list[str] = []
    if report_path is not None:
        date_folder = report_path.parent.name
        if date_folder:
            patterns.append(f"{date_folder}/*/report-promotion-gate.json")
    patterns.append("*/**/report-promotion-gate.json")
    candidates: list[Path] = []
    seen: set[Path] = set()
    for pattern in patterns:
        for path in artifacts_root.glob(pattern):
            if path.is_file() and path not in seen:
                seen.add(path)
                candidates.append(path)
    if not candidates:
        return None
    candidates.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return candidates[0]


def _summarize_report_gate(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {
            "available": False,
            "status": "missing",
            "path": "",
            "summary": {},
            "repairExecutionPlan": {},
            "credentialReadiness": {},
            "nextContractSteps": [],
        }
    raw = _read_json_file(path)
    summary = raw.get("summary") if isinstance(raw.get("summary"), dict) else {}
    repair_plan = raw.get("repairExecutionPlan") if isinstance(raw.get("repairExecutionPlan"), dict) else {}
    credential_readiness = (
        repair_plan.get("credentialReadiness")
        if isinstance(repair_plan.get("credentialReadiness"), dict)
        else raw.get("credentialReadiness") if isinstance(raw.get("credentialReadiness"), dict) else {}
    )
    next_steps = repair_plan.get("nextContractSteps") if isinstance(repair_plan.get("nextContractSteps"), list) else []
    blocked_hints = repair_plan.get("blockedHints") if isinstance(repair_plan.get("blockedHints"), list) else []
    missing_credentials = [
        str(name)
        for name, ready in credential_readiness.items()
        if isinstance(name, str) and not bool(ready)
    ]
    repair_count = int(summary.get("repairTaskCount") or 0)
    promoted_count = int(summary.get("promotedSignalEventCount") or 0)
    gated_count = int(summary.get("gatedWatchlistCount") or 0)
    analysis_ready_count = int(summary.get("analysisReadySignalCount") or 0)
    if promoted_count > 0 and gated_count == 0:
        status = "ready"
    elif repair_count > 0 or gated_count > 0 or analysis_ready_count == 0:
        status = "repair_needed"
    else:
        status = str(raw.get("status") or "unknown")
    task_type_counts = (
        repair_plan.get("taskTypeCounts") if isinstance(repair_plan.get("taskTypeCounts"), dict) else {}
    )
    return {
        "available": True,
        "status": status,
        "path": str(path),
        "createdAt": str(raw.get("createdAt") or raw.get("generatedAt") or ""),
        "summary": summary,
        "repairExecutionPlan": {
            "status": str(repair_plan.get("status") or status),
            "recordInsightRepairCount": int(repair_plan.get("recordInsightRepairCount") or 0),
            "taskTypeCounts": task_type_counts,
            "nextContractSteps": [str(item) for item in next_steps[:10]],
            "blockedHints": [str(item) for item in blocked_hints[:8]],
            "credentialReadiness": credential_readiness,
            "missingCredentials": missing_credentials,
        },
        "credentialReadiness": credential_readiness,
        "missingCredentials": missing_credentials,
        "nextContractSteps": [str(item) for item in next_steps[:10]],
        "blockedHints": [str(item) for item in blocked_hints[:8]],
    }


def _ops_event_from_health(path: Path, *, display_path: str) -> dict[str, Any]:
    payload = _read_json_file(path)
    failed = payload.get("failedChecks") if isinstance(payload.get("failedChecks"), list) else []
    note = ", ".join(str(item.get("id", "")) for item in failed[:3] if isinstance(item, dict)) or "All checks passing"
    notification = payload.get("notification") if isinstance(payload.get("notification"), dict) else {}
    autopilot = payload.get("autopilot") if isinstance(payload.get("autopilot"), dict) else {}
    autopilot_summary = autopilot.get("summary") if isinstance(autopilot.get("summary"), dict) else {}
    if autopilot:
        note = (
            f"{note} · autopilot {autopilot.get('status', 'unknown')} "
            f"({autopilot_summary.get('automatedCount', 0)} automated, "
            f"{autopilot_summary.get('failedCount', 0)} failed)"
        )
    repair = payload.get("repairProposals") if isinstance(payload.get("repairProposals"), dict) else {}
    return {
        "kind": "runtime_health",
        "title": "Runtime health",
        "status": str(payload.get("status") or "unknown"),
        "notificationStatus": str(notification.get("status") or ""),
        "timestamp": str(payload.get("timestamp") or path.stem.removeprefix("health-")),
        "note": note,
        "path": display_path,
        "autopilotStatus": str(autopilot.get("status") or ""),
        "autopilotSummary": autopilot_summary,
        "repairProposalCount": int(repair.get("proposalCount") or 0),
    }


def _ops_event_from_report_notification(path: Path, *, display_path: str) -> dict[str, Any]:
    payload = _read_json_file(path)
    report = payload.get("report") if isinstance(payload.get("report"), dict) else {}
    notification = payload.get("notification") if isinstance(payload.get("notification"), dict) else {}
    return {
        "kind": "report_notification",
        "title": str(report.get("title") or "Report notification"),
        "status": str(payload.get("status") or "unknown"),
        "notificationStatus": str(notification.get("status") or ""),
        "timestamp": str(payload.get("timestamp") or path.stem.removeprefix("report-")),
        "note": str(report.get("relative_path") or report.get("path") or "No report path"),
        "path": display_path,
    }


def _ops_event_from_provider_blocker_notification(path: Path, *, display_path: str) -> dict[str, Any]:
    payload = _read_json_file(path)
    blocker = payload.get("blocker") if isinstance(payload.get("blocker"), dict) else {}
    notification = payload.get("notification") if isinstance(payload.get("notification"), dict) else {}
    provider = str(blocker.get("recommendedProvider") or "unknown")
    readiness = str(blocker.get("readinessStatus") or "unknown")
    action = str(blocker.get("watcherAction") or "unknown")
    return {
        "kind": "provider_blocker_notification",
        "title": "AI provider blocker",
        "status": str(payload.get("status") or "unknown"),
        "notificationStatus": str(notification.get("status") or ""),
        "timestamp": str(payload.get("timestamp") or path.stem.removeprefix("provider-blocker-")),
        "note": f"{provider} · readiness {readiness} · {action}",
        "path": display_path,
        "recommendedProvider": provider,
        "readinessStatus": readiness,
    }


def _query_rows(db_path: Path | None, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
    if db_path is None or not db_path.exists():
        return []
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            return conn.execute(sql, params).fetchall()
    except sqlite3.Error:
        return []


def candidate_card_rows(
    db_path: Path | None,
    *,
    limit: int = 8,
) -> list[sqlite3.Row]:
    bounded_limit = max(0, int(limit))
    if not bounded_limit:
        return []
    scored = _query_rows(
        db_path,
        """
        WITH top_scores AS (
          SELECT candidate_id, MAX(final_score) AS final_score
          FROM signal_scores
          GROUP BY candidate_id
          ORDER BY final_score DESC
          LIMIT ?
        )
        SELECT
          ci.id,
          ci.candidate_type,
          ci.status,
          ci.priority,
          ci.evidence_json,
          top_scores.final_score
        FROM top_scores
        JOIN candidate_items AS ci ON ci.id = top_scores.candidate_id
        ORDER BY top_scores.final_score DESC, ci.last_seen_at DESC
        """,
        (bounded_limit,),
    )
    remaining = bounded_limit - len(scored)
    if remaining <= 0:
        return scored
    unscored = _query_rows(
        db_path,
        """
        SELECT
          ci.id,
          ci.candidate_type,
          ci.status,
          ci.priority,
          ci.evidence_json,
          NULL AS final_score
        FROM candidate_items AS ci
        WHERE NOT EXISTS (
          SELECT 1
          FROM signal_scores AS ss
          WHERE ss.candidate_id = ci.id
        )
        ORDER BY ci.last_seen_at DESC
        LIMIT ?
        """,
        (remaining,),
    )
    return scored + unscored


def _preferred_capsule(artifacts_root: Path) -> Path | None:
    candidates = _capsule_candidates(artifacts_root)
    if not candidates:
        return None
    real = [
        path
        for path in candidates
        if not any(
            part.startswith("test_") or part == "test_run"
            for part in path.relative_to(artifacts_root).parts
        )
    ]
    pool = real or candidates
    pool.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    return pool[0]


def _run_label(run: RunRecord) -> str:
    match = re.search(r"(\d{8}T\d{6}Z)", run.run_id)
    if match:
        stamp = match.group(1)
        pretty = f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]} {stamp[9:11]}:{stamp[11:13]}"
        contract = run.contract_id or run.run_id.split("_", 1)[0]
        return f"{contract} / {pretty}"
    return run.run_id


def _parse_candidate_name(evidence_json: str) -> tuple[str, str]:
    try:
        payload = json.loads(evidence_json)
    except Exception:
        return ("candidate item", "")
    name = payload.get("name") or payload.get("title") or payload.get("id") or "candidate item"
    note = payload.get("collector") or payload.get("platform") or payload.get("url") or ""
    return str(name), str(note)


def _report_label(path: Path) -> str:
    name = path.name
    if "obsidian-private" in name:
        return "Obsidian Daily"
    if "research-brief" in name:
        return "Research Brief"
    if name.endswith(".en.md"):
        return "English Export"
    if "period-report" in name:
        return "Period Report"
    return "Report"


def _html_page(title: str, body: str) -> bytes:
    page = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(title)}</title>
  <style>
    :root {{
      --bg: #f7f5ef;
      --fg: #1f2937;
      --muted: #6b7280;
      --card: #ffffff;
      --line: #ddd6c9;
      --accent: #1769aa;
      --accent-2: #0f9d58;
      --warn: #b45309;
      --bad: #b91c1c;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: linear-gradient(180deg, #f7f5ef 0%, #efe8db 100%);
      color: var(--fg);
      font: 14px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }}
    a {{ color: var(--accent); text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    .wrap {{ max-width: 1180px; margin: 0 auto; padding: 24px; }}
    .top {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
      margin-bottom: 20px;
    }}
    .title {{ font-size: 28px; font-weight: 700; letter-spacing: 0; }}
    .subtitle {{ color: var(--muted); margin-top: 4px; }}
    .nav {{ display: flex; gap: 14px; flex-wrap: wrap; }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 14px;
      margin: 18px 0 24px;
    }}
    .card {{
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 14px;
      box-shadow: 0 1px 2px rgba(0,0,0,0.03);
    }}
    .label {{ color: var(--muted); font-size: 12px; text-transform: uppercase; }}
    .value {{ font-size: 24px; font-weight: 700; margin-top: 8px; }}
    .section {{ margin-top: 18px; }}
    .section h2 {{ font-size: 18px; margin: 0 0 12px; }}
    table {{
      width: 100%;
      border-collapse: collapse;
      background: var(--card);
      border: 1px solid var(--line);
      border-radius: 8px;
      overflow: hidden;
    }}
    th, td {{
      text-align: left;
      padding: 10px 12px;
      border-bottom: 1px solid var(--line);
      vertical-align: top;
    }}
    th {{ font-size: 12px; color: var(--muted); text-transform: uppercase; }}
    tr:last-child td {{ border-bottom: 0; }}
    .pill {{
      display: inline-block;
      border-radius: 999px;
      padding: 3px 8px;
      font-size: 12px;
      background: #eef2ff;
      color: #3730a3;
    }}
    .pill.pass {{ background: #e8f5ec; color: #166534; }}
    .pill.fail {{ background: #fce8e6; color: #991b1b; }}
    .pill.running {{ background: #fff4db; color: #92400e; }}
    pre {{
      background: #111827;
      color: #e5e7eb;
      padding: 14px;
      border-radius: 8px;
      overflow: auto;
      white-space: pre-wrap;
      word-break: break-word;
    }}
    .mono {{ font-family: ui-monospace, "SFMono-Regular", Menlo, monospace; }}
    .small {{ color: var(--muted); font-size: 12px; }}
  </style>
</head>
<body>
  <div class="wrap">
    {body}
  </div>
</body>
</html>
"""
    return page.encode("utf-8")


def _status_pill(status: str) -> str:
    tone = "running"
    lowered = status.lower()
    if "pass" in lowered:
        tone = "pass"
    elif "fail" in lowered:
        tone = "fail"
    return f'<span class="pill {tone}">{html.escape(status)}</span>'


class GetInfoHandler(BaseHTTPRequestHandler):
    server: "GetInfoWebServer"

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/runtime-doctor":
            self._send_json(self.server.runtime_doctor_payload())
            return
        if parsed.path == "/api/ops-feed":
            self._send_json(self.server.ops_feed_payload())
            return
        if parsed.path == "/api/latest-report":
            self._send_json(*self.server.latest_report_payload(parse_qs(parsed.query)))
            return
        if parsed.path == "/api/goal-loop":
            self._send_json(self.server.goal_loop_payload())
            return
        if parsed.path == "/api/intelligence-monitor":
            self._send_json(self.server.intelligence_monitor_payload())
            return
        if parsed.path == "/api/dossiers":
            self._send_json(self.server.dossier_monitor_payload())
            return
        if parsed.path.startswith("/api/dossiers/"):
            dossier_id = unquote(parsed.path.removeprefix("/api/dossiers/"))
            self._send_json(*self.server.dossier_workspace_payload(dossier_id))
            return
        if parsed.path.startswith("/api/artifacts/"):
            artifact_id = unquote(parsed.path.removeprefix("/api/artifacts/"))
            self._send_file(self.server.resolve_runtime_artifact(artifact_id))
            return
        if parsed.path == "/api/source-monitor":
            self._send_json(self.server.source_monitor_payload())
            return
        if parsed.path == "/api/source-universe":
            self._send_json(self.server.source_universe_payload())
            return
        if parsed.path == "/api/opportunity-watch":
            self._send_json(self.server.opportunity_watch_payload())
            return
        if parsed.path == "/api/source-gaps":
            self._send_json(self.server.source_gaps_payload())
            return
        if parsed.path == "/api/research-blackboard":
            self._send_json(self.server.research_blackboard_payload())
            return
        if parsed.path == "/api/deployment-monitor":
            self._send_json(self.server.deployment_monitor_payload())
            return
        if parsed.path == "/healthz":
            self._send_json(*self.server.healthz_payload(parse_qs(parsed.query)))
            return
        if parsed.path == "/":
            self._send_html(self.server.render_unified_app(parse_qs(parsed.query)))
            return
        if parsed.path == "/runs":
            self._redirect("/?page=runs")
            return
        if parsed.path == "/reports":
            self._redirect("/?page=dashboard")
            return
        if parsed.path == "/db":
            self._redirect("/?page=sources")
            return
        if parsed.path == "/run":
            params = parse_qs(parsed.query)
            run_id = params.get("id", [""])[0]
            target = f"/?page=runs&run_id={quote(run_id)}" if run_id else "/?page=runs"
            self._redirect(target)
            return
        if parsed.path == "/designs":
            self._send_html(self.server.render_designs())
            return
        if parsed.path.startswith("/artifacts/ui-previews-v2/"):
            rel = parsed.path.removeprefix("/artifacts/ui-previews-v2/")
            self._send_file(self.server.resolve_preview_v2_file(rel, generated=True))
            return
        if parsed.path in {
            "/obsidian-fonts.css",
            "/preview-shell.css",
            "/preview-state.js",
            "/detail-data.js",
            "/detail-view.js",
            "/webui-live-data.js",
        }:
            self._send_file(self.server.resolve_preview_v2_file(parsed.path.removeprefix("/"), generated=False))
            return
        direct_preview = self.server.resolve_preview_v2_file(parsed.path.removeprefix("/"), generated=False)
        if direct_preview is not None and direct_preview.exists() and direct_preview.suffix in {".html", ".md"}:
            self._send_file(direct_preview)
            return
        if parsed.path.startswith("/designs/static/"):
            rel = parsed.path.removeprefix("/designs/static/")
            self._send_file(self.server.resolve_preview_file(rel, generated=False))
            return
        if parsed.path.startswith("/designs/artifacts/"):
            rel = parsed.path.removeprefix("/designs/artifacts/")
            self._send_file(self.server.resolve_preview_file(rel, generated=True))
            return
        if parsed.path.startswith("/designs/v2/static/"):
            rel = parsed.path.removeprefix("/designs/v2/static/")
            self._send_file(self.server.resolve_preview_v2_file(rel, generated=False))
            return
        if parsed.path.startswith("/designs/v2/artifacts/"):
            rel = parsed.path.removeprefix("/designs/v2/artifacts/")
            self._send_file(self.server.resolve_preview_v2_file(rel, generated=True))
            return
        self.send_error(HTTPStatus.NOT_FOUND, "Not Found")

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A003
        return

    def _send_html(self, body: bytes) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, payload: dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path | None) -> None:
        if path is None or not path.exists() or not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Not Found")
            return
        body = path.read_bytes()
        mime, _ = mimetypes.guess_type(path.name)
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime or "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, location: str) -> None:
        self.send_response(HTTPStatus.FOUND)
        self.send_header("Location", location)
        self.end_headers()


class GetInfoWebServer(ThreadingHTTPServer):
    def __init__(self, address: tuple[str, int], project_root: Path):
        super().__init__(address, GetInfoHandler)
        self.project_root = project_root
        self.runtime_profile = resolve_runtime_profile(repo_root=project_root)
        self.artifacts_root = self.runtime_profile.paths["artifacts"]
        self.reports_root = self.runtime_profile.paths["reports"]
        self.feedback_db = self.runtime_profile.paths["home"] / "artifacts/feedback.sqlite"
        self.runtime_state_db = runtime_state_db_path(self.runtime_profile)
        self.preview_root = project_root / "docs/ui-previews"
        self.preview_artifacts_root = project_root / "artifacts/ui-previews"
        self.preview_v2_root = project_root / "docs/ui-previews-v2"
        self.preview_v2_artifacts_root = project_root / "artifacts/ui-previews-v2"
        self._ui_payload_cache: dict[str, Any] | None = None
        self._ui_payload_cached_at = 0.0
        self._ui_payload_refreshing = False
        self._ui_payload_lock = threading.Lock()
        self._ui_payload_ttl_seconds = max(
            5.0,
            float(os.environ.get("GETINFO_WEBUI_CACHE_TTL_SECONDS", "60")),
        )

    def _layout(self, title: str, content: str) -> bytes:
        nav = """
<div class="top">
  <div>
    <div class="title">GetInformation UI</div>
    <div class="subtitle">Read-only runtime dashboard</div>
  </div>
  <div class="nav">
    <a href="/">Dashboard</a>
    <a href="/runs">Runs</a>
    <a href="/reports">Reports</a>
    <a href="/db">DB</a>
    <a href="/designs">Design Lab</a>
  </div>
</div>
"""
        return _html_page(title, nav + content)

    def resolve_preview_file(self, relative_path: str, *, generated: bool) -> Path | None:
        root = self.preview_artifacts_root if generated else self.preview_root
        candidate = (root / relative_path).resolve()
        try:
            candidate.relative_to(root.resolve())
        except ValueError:
            return None
        return candidate

    def resolve_preview_v2_file(self, relative_path: str, *, generated: bool) -> Path | None:
        root = self.preview_v2_artifacts_root if generated else self.preview_v2_root
        candidate = (root / relative_path).resolve()
        try:
            candidate.relative_to(root.resolve())
        except ValueError:
            return None
        return candidate

    def display_path(self, path: Path) -> str:
        resolved = path.resolve()
        for root in [self.project_root, self.runtime_profile.paths["home"]]:
            try:
                return str(resolved.relative_to(root.resolve()))
            except ValueError:
                continue
        return str(resolved)

    def runtime_doctor_payload(self) -> dict[str, Any]:
        def compact(payload: dict[str, Any]) -> dict[str, Any]:
            failed = [
                {
                    "id": str(check.get("id", "")),
                    "reason": str(check.get("reason") or check.get("error") or ""),
                    "path": str(check.get("path") or ""),
                }
                for check in payload.get("checks", [])
                if check.get("status") == "fail"
            ]
            return {
                "status": payload.get("status", "unknown"),
                "failedChecks": failed,
                "checkCount": len(payload.get("checks", [])),
            }

        try:
            deployment = run_runtime_doctor(
                profile_name=self.runtime_profile.name,
                repo_root=self.project_root,
                include_health=False,
            )
        except Exception as exc:
            deployment = {"status": "fail", "checks": [{"id": "doctor.deployment", "status": "fail", "error": str(exc)}]}
        try:
            health = run_runtime_doctor(
                profile_name=self.runtime_profile.name,
                repo_root=self.project_root,
                include_health=True,
            )
        except Exception as exc:
            health = {"status": "fail", "checks": [{"id": "doctor.health", "status": "fail", "error": str(exc)}]}
        return {
            "deployment": compact(deployment),
            "health": compact(health),
        }

    def ops_feed_payload(self, *, limit: int = 8) -> dict[str, Any]:
        home = self.runtime_profile.paths["home"]
        candidates: list[Path] = []
        for root, pattern in [
            (home / "artifacts" / "notifications", "report-[0-9]*.json"),
            (home / "artifacts" / "notifications", "provider-blocker-[0-9]*.json"),
            (home / "artifacts" / "health", "health-[0-9]*.json"),
        ]:
            if root.exists():
                candidates.extend(path for path in root.glob(pattern) if path.is_file())
        candidates.sort(key=lambda path: path.stat().st_mtime, reverse=True)
        items: list[dict[str, Any]] = []
        for path in candidates[:limit]:
            display = self.display_path(path)
            if path.name.startswith("report-"):
                items.append(_ops_event_from_report_notification(path, display_path=display))
            elif path.name.startswith("provider-blocker-"):
                items.append(_ops_event_from_provider_blocker_notification(path, display_path=display))
            elif path.name.startswith("health-"):
                items.append(_ops_event_from_health(path, display_path=display))
        return {
            "items": items,
            "count": len(candidates),
        }

    def latest_report_payload(self, params: dict[str, list[str]]) -> tuple[dict[str, Any], HTTPStatus]:
        include_body = params.get("include_body", ["0"])[0].lower() in {"1", "true", "yes", "on"}
        report = _pick_featured_report(self.reports_root)
        if report is None:
            return {"status": "no_report", "report": None}, HTTPStatus.NOT_FOUND
        title, _items = _parse_report_items(report)
        report_gate = _summarize_report_gate(_latest_report_gate_for_report(self.artifacts_root, report))
        try:
            relative_path = str(report.relative_to(self.reports_root))
        except ValueError:
            relative_path = report.name
        report_payload: dict[str, Any] = {
            "title": title or report.stem,
            "name": report.name,
            "path": str(report),
            "displayPath": self.display_path(report),
            "relativePath": relative_path,
            "sizeBytes": report.stat().st_size,
            "mtimeNs": report.stat().st_mtime_ns,
            "qualityGate": report_gate,
        }
        if include_body:
            report_payload["body"] = report.read_text(encoding="utf-8", errors="replace")
        return {"status": "ready", "report": report_payload}, HTTPStatus.OK

    def goal_loop_payload(self) -> dict[str, Any]:
        config_path = self.project_root / "config" / "goal-loop.yaml"
        if not config_path.exists():
            return {
                "available": False,
                "status": "unavailable",
                "reason": "config/goal-loop.yaml is missing",
                "summary": {
                    "dimension_count": 0,
                    "complete_dimension_count": 0,
                    "weakest_high_impact_dimension": None,
                },
                "dimensions": [],
            }
        try:
            payload = run_goal_loop_status(repo_root=self.project_root, config_path=config_path)
        except Exception as exc:
            return {
                "available": False,
                "status": "fail",
                "reason": str(exc),
                "summary": {
                    "dimension_count": 0,
                    "complete_dimension_count": 0,
                    "weakest_high_impact_dimension": None,
                },
                "dimensions": [],
            }
        payload["available"] = True
        return payload

    def intelligence_monitor_payload(self) -> dict[str, Any]:
        capsule = _preferred_capsule(self.artifacts_root) or latest_capsule(self.artifacts_root)
        runtime_db = self.runtime_state_db if self.runtime_state_db is not None and self.runtime_state_db.exists() else None
        data_db = runtime_db or capsule
        research_institute = research_institute_summary(data_db)
        if not research_institute.get("latestCycle") and capsule is not None and capsule != data_db:
            research_institute = research_institute_summary(capsule)
        dossiers = dossier_monitor_summary(data_db)
        if not dossiers.get("items") and capsule is not None and capsule != data_db:
            dossiers = dossier_monitor_summary(capsule)
        return {
            "agentTraces": agent_trace_summary(self.artifacts_root),
            "graphChanges": graph_changes_summary(data_db),
            "dossiers": dossiers,
            "researchInstitute": research_institute,
            "studyosExport": studyos_export_summary(data_db),
            "selfEvolution": self_evolution_summary(data_db, self.runtime_profile.paths["home"] / "artifacts"),
        }

    def dossier_monitor_payload(self) -> dict[str, Any]:
        capsule = _preferred_capsule(self.artifacts_root) or latest_capsule(self.artifacts_root)
        runtime_db = self.runtime_state_db if self.runtime_state_db is not None and self.runtime_state_db.exists() else None
        data_db = runtime_db or capsule
        dossiers = dossier_monitor_summary(data_db)
        if not dossiers.get("items") and capsule is not None and capsule != data_db:
            dossiers = dossier_monitor_summary(capsule)
        return dossiers

    def dossier_workspace_payload(
        self,
        dossier_id: str,
    ) -> tuple[dict[str, Any], HTTPStatus]:
        capsule = _preferred_capsule(self.artifacts_root) or latest_capsule(
            self.artifacts_root
        )
        runtime_db = (
            self.runtime_state_db
            if self.runtime_state_db is not None and self.runtime_state_db.exists()
            else None
        )
        data_db = runtime_db or capsule
        if not dossier_id or data_db is None:
            return (
                {
                    "summary": {"id": dossier_id, "status": "unavailable"},
                    "_meta": {
                        "status": "unavailable",
                        "issues": ["runtime state is unavailable"],
                    },
                },
                HTTPStatus.SERVICE_UNAVAILABLE,
            )
        profile_runtime_db = runtime_state_db_path(self.runtime_profile)
        database_url = (
            self.runtime_profile.database_url
            if runtime_db is not None
            and data_db.resolve() == profile_runtime_db.resolve()
            and self.runtime_profile.database_url
            else None
        )
        context = RuntimeContext(
            environment=(
                "production"
                if self.runtime_profile.name.startswith("vps_")
                else "development"
            ),
            repo_root=self.project_root.resolve(),
            runtime_root=self.runtime_profile.paths["home"].resolve(),
            data_root=self.runtime_profile.paths["data"].resolve(),
            artifact_root=self.artifacts_root.resolve(),
            report_root=self.reports_root.resolve(),
            database_url=database_url,
            runtime_state_db=data_db.resolve(),
            capsule_path=(data_db.resolve() if data_db == capsule else capsule),
            profile=self.runtime_profile,
        )
        try:
            result = RepositoryBackend(context).get_resource(
                "dossiers",
                dossier_id,
            )
        except ResourceNotFound:
            return (
                {
                    "summary": {"id": dossier_id, "status": "not_found"},
                    "_meta": {
                        "status": "not_found",
                        "issues": [f"dossier not found: {dossier_id}"],
                    },
                },
                HTTPStatus.NOT_FOUND,
            )
        payload = {
            **result.data,
            "_meta": {
                "status": result.status,
                "issues": list(result.issues),
            },
        }
        return payload, HTTPStatus.OK

    def resolve_runtime_artifact(self, artifact_id: str) -> Path | None:
        capsule = _preferred_capsule(self.artifacts_root) or latest_capsule(
            self.artifacts_root
        )
        runtime_db = (
            self.runtime_state_db
            if self.runtime_state_db is not None and self.runtime_state_db.exists()
            else None
        )
        data_db = runtime_db or capsule
        if not artifact_id or data_db is None:
            return None
        try:
            with sqlite3.connect(data_db) as connection:
                row = connection.execute(
                    "SELECT uri FROM artifacts WHERE id=?",
                    (artifact_id,),
                ).fetchone()
        except sqlite3.Error:
            return None
        if row is None or not row[0]:
            return None
        candidate = Path(str(row[0])).expanduser()
        if not candidate.is_absolute():
            candidate = self.project_root / candidate
        candidate = candidate.resolve()
        allowed_roots = (
            self.project_root.resolve(),
            self.runtime_profile.paths["home"].resolve(),
        )
        if not any(
            candidate == root or candidate.is_relative_to(root)
            for root in allowed_roots
        ):
            return None
        return candidate if candidate.is_file() else None

    def research_blackboard_payload(self) -> dict[str, Any]:
        capsule = _preferred_capsule(self.artifacts_root) or latest_capsule(self.artifacts_root)
        runtime_db = self.runtime_state_db if self.runtime_state_db is not None and self.runtime_state_db.exists() else None
        data_db = runtime_db or capsule
        return research_blackboard_summary(data_db, self.artifacts_root)

    def source_monitor_payload(self) -> dict[str, Any]:
        capsule = _preferred_capsule(self.artifacts_root) or latest_capsule(self.artifacts_root)
        runtime_db = self.runtime_state_db if self.runtime_state_db is not None and self.runtime_state_db.exists() else None
        data_db = runtime_db or capsule
        return source_monitor_summary(data_db, self.artifacts_root)

    def source_universe_payload(self) -> dict[str, Any]:
        capsule = _preferred_capsule(self.artifacts_root) or latest_capsule(self.artifacts_root)
        runtime_db = self.runtime_state_db if self.runtime_state_db is not None and self.runtime_state_db.exists() else None
        data_db = runtime_db or capsule
        return source_universe_summary(data_db, artifacts_home=self.runtime_profile.paths["home"] / "artifacts")

    def opportunity_watch_payload(self) -> dict[str, Any]:
        capsule = _preferred_capsule(self.artifacts_root) or latest_capsule(self.artifacts_root)
        runtime_db = self.runtime_state_db if self.runtime_state_db is not None and self.runtime_state_db.exists() else None
        data_db = runtime_db or capsule
        return opportunity_watch_summary(data_db)

    def source_gaps_payload(self) -> dict[str, Any]:
        capsule = _preferred_capsule(self.artifacts_root) or latest_capsule(self.artifacts_root)
        runtime_db = self.runtime_state_db if self.runtime_state_db is not None and self.runtime_state_db.exists() else None
        data_db = runtime_db or capsule
        return source_gap_summary(data_db)

    def deployment_monitor_payload(self, goal_loop: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = deployment_monitor_summary(self.runtime_profile.paths["home"] / "artifacts")
        payload["productionGates"] = deployment_production_gate_summary(goal_loop or self.goal_loop_payload())
        payload["goalAutopilot"] = _summarize_goal_autopilot(
            _latest_json_direct(
                self.runtime_profile.paths["home"] / "artifacts" / "goals" / "latest",
                ["goal-autopilot.json"],
            )
        )
        return payload

    def healthz_payload(self, params: dict[str, list[str]]) -> tuple[dict[str, Any], HTTPStatus]:
        include_health = params.get("include_health", ["0"])[0].lower() in {"1", "true", "yes", "on"}
        doctor = self.runtime_doctor_payload()
        failed_checks = [check["id"] for check in doctor["deployment"]["failedChecks"]]
        status = "pass" if doctor["deployment"]["status"] == "pass" else "fail"
        health_status = "not_checked"
        if include_health:
            health_status = doctor["health"]["status"]
            failed_checks.extend(check["id"] for check in doctor["health"]["failedChecks"])
            if health_status != "pass":
                status = "fail"
        payload = {
            "status": status,
            "deployment": doctor["deployment"]["status"],
            "health": health_status,
            "includeHealth": include_health,
            "failedChecks": failed_checks,
        }
        http_status = HTTPStatus.OK if status == "pass" else HTTPStatus.SERVICE_UNAVAILABLE
        return payload, http_status

    def render_unified_app(self, params: dict[str, list[str]]) -> bytes:
        template = (self.preview_v2_root / "index.html").read_text(encoding="utf-8")
        payload = self._ui_payload(params)
        payload_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
        server_data = f"<script>window.GETINFO_SERVER_DATA = {payload_json};</script>"
        rendered = template.replace("<!--SERVER_DATA-->", server_data)
        return rendered.encode("utf-8")

    def _ui_payload(self, params: dict[str, list[str]]) -> dict[str, Any]:
        if params.get("run_id", [""])[0]:
            return self._build_ui_payload(params)
        now = time.monotonic()
        with self._ui_payload_lock:
            if self._ui_payload_cache is None:
                self._ui_payload_cache = self._build_ui_payload({})
                self._ui_payload_cached_at = time.monotonic()
                return self._ui_payload_cache
            cached = self._ui_payload_cache
            is_stale = now - self._ui_payload_cached_at >= self._ui_payload_ttl_seconds
            if is_stale and not self._ui_payload_refreshing:
                self._ui_payload_refreshing = True
                threading.Thread(
                    target=self._refresh_ui_payload,
                    name="getinfo-webui-payload-refresh",
                    daemon=True,
                ).start()
            return cached

    def _refresh_ui_payload(self) -> None:
        try:
            payload = self._build_ui_payload({})
            with self._ui_payload_lock:
                self._ui_payload_cache = payload
                self._ui_payload_cached_at = time.monotonic()
        finally:
            with self._ui_payload_lock:
                self._ui_payload_refreshing = False

    def prewarm_ui_payload(self) -> None:
        self._ui_payload({})

    def _build_ui_payload(self, params: dict[str, list[str]]) -> dict[str, Any]:
        featured_report = _pick_featured_report(self.reports_root)
        report_title, report_items = _parse_report_items(featured_report)
        report_gate = _summarize_report_gate(_latest_report_gate_for_report(self.artifacts_root, featured_report))
        capsule = _preferred_capsule(self.artifacts_root) or latest_capsule(self.artifacts_root)
        runtime_db = self.runtime_state_db if self.runtime_state_db is not None and self.runtime_state_db.exists() else None
        data_db = runtime_db or capsule
        overview = sqlite_overview(data_db)
        exploration_backlog = exploration_backlog_summary(data_db)
        source_gaps = source_gap_summary(data_db)
        experiment_backlog = experiment_backlog_summary(data_db)
        opportunity_watch = opportunity_watch_summary(data_db)
        runtime_doctor = self.runtime_doctor_payload()
        ops_feed = self.ops_feed_payload()
        goal_loop = self.goal_loop_payload()
        intelligence_monitor = self.intelligence_monitor_payload()
        source_monitor = self.source_monitor_payload()
        source_universe = self.source_universe_payload()
        research_blackboard = self.research_blackboard_payload()
        deployment_monitor = self.deployment_monitor_payload(goal_loop)
        runs_all = discover_runs(self.artifacts_root, limit=200)
        real_runs = [run for run in runs_all if "test_" not in run.run_id and run.run_id != "test_run"] or runs_all
        recent_runs = real_runs[:6]
        selected_run_id = params.get("run_id", [""])[0]
        active_run = next((run for run in runs_all if run.run_id == selected_run_id), None) or (recent_runs[0] if recent_runs else None)

        candidate_rows = candidate_card_rows(data_db)
        candidate_cards: list[dict[str, Any]] = []
        for row in candidate_rows:
            name, note = _parse_candidate_name(row["evidence_json"])
            candidate_cards.append(
                {
                    "id": row["id"],
                    "title": name,
                    "note": f"{row['candidate_type']} · {row['status']}" + (f" · {note}" if note else ""),
                    "score": int(round(row["final_score"] or 0)),
                    "priority": (row["priority"] or "").upper(),
                }
            )

        detail_items = {item["id"]: item for item in report_items}
        if not detail_items:
            for card in candidate_cards[:4]:
                detail_items[card["id"]] = {
                    "id": card["id"],
                    "title": card["title"],
                    "score": card["score"] or 60,
                    "confidence": "medium",
                    "status": "candidate",
                    "route": "Candidate Queue",
                    "type": card["note"],
                    "sourceLabel": "Runtime SQLite" if runtime_db else "SQLite capsule",
                    "sourceUrl": "",
                    "summary": card["note"],
                    "sourcePreview": card["note"],
                    "links": [{"label": "Legacy runs", "url": "/runs"}],
                    "taxonomy": [["Category", "candidate item"], ["Database", data_db.name if data_db else "none"]],
                    "wikiLinks": [{"label": "Sources page", "href": "/?page=sources"}],
                    "relations": [["Priority", card["priority"] or "P1"]],
                    "strength": {"trust": 60, "novelty": 72, "graph": 55, "actionability": 62},
                    "blurb": card["note"],
                }

        candidate_status = overview.get("candidate_status", {})
        pass_count = sum(1 for run in recent_runs if "pass" in run.status.lower())
        fail_count = sum(1 for run in recent_runs if "fail" in run.status.lower())
        coverage = int(round((pass_count / max(1, len(recent_runs))) * 100)) if recent_runs else 0

        top_signal_cards = report_items[:3] if report_items else [
            {
                "id": card["id"],
                "route": "Candidate",
                "title": card["title"],
                "blurb": card["note"],
            }
            for card in candidate_cards[:3]
        ]

        gate_summary = report_gate.get("summary") if isinstance(report_gate.get("summary"), dict) else {}
        gate_repair_plan = (
            report_gate.get("repairExecutionPlan") if isinstance(report_gate.get("repairExecutionPlan"), dict) else {}
        )
        if report_gate.get("status") == "repair_needed":
            hero_lead = (
                "报告质量门正在拦截浅层内容："
                f"{gate_summary.get('gatedWatchlistCount', 0)} 条候选需要 record-level 深挖，"
                f"{gate_summary.get('repairTaskCount', 0)} 个 repair task 已生成。"
                "下一轮会先补原文 chunks、探索任务、research invention 和 AI review，再升格到正式 brief。"
            )
        else:
            hero_lead = (report_items[0]["summary"] if report_items else "No featured report item yet. The runtime shell is connected and ready to ingest structured reports.") or "No featured report item yet."

        backlog_actions = [
            {
                "title": item["title"],
                "note": item["note"],
                "priority": item["priority"],
            }
            for item in exploration_backlog.get("items", [])[:4]
        ]
        source_gap_actions = [
            {
                "title": item["title"],
                "note": "source gap · " + ", ".join(item.get("coverageGaps", [])[:3]),
                "priority": item["priority"],
            }
            for item in source_gaps.get("items", [])[:3]
        ]
        source_candidate_actions = [
            {
                "title": item["name"],
                "note": "source candidate · "
                + (item.get("sourceUrl") or item.get("host") or item.get("collector") or item.get("note") or ""),
                "priority": "P1" if item.get("status") == "probation" else "P2",
            }
            for item in source_monitor.get("sourceCandidates", {}).get("items", [])[:3]
        ]
        source_universe_actions = [
            {
                "title": item["title"],
                "note": "source universe · "
                + item.get("familyId", "")
                + (f" · {item.get('status')}" if item.get("status") else ""),
                "priority": item["priority"],
            }
            for item in source_universe.get("items", [])[:3]
        ]
        experiment_actions = [
            {
                "title": item["title"],
                "note": item["note"],
                "priority": item["priority"],
            }
            for item in experiment_backlog.get("items", [])[:3]
        ]
        opportunity_actions = [
            {
                "title": item["title"],
                "note": item["note"],
                "priority": item["priority"],
            }
            for item in opportunity_watch.get("items", [])[:4]
        ]
        blackboard_actions = [
            {
                "title": item["title"],
                "note": "blackboard · "
                + item.get("topicTitle", "")
                + (f" · {item.get('status')}" if item.get("status") else ""),
                "priority": item["priority"],
            }
            for item in research_blackboard.get("nextActions", [])[:3]
        ]
        candidate_actions = [
            {
                "title": card["title"],
                "note": card["note"],
                "priority": card["priority"] or "P1",
            }
            for card in candidate_cards[:4]
        ]
        action_queue = (
            source_gap_actions
            + source_candidate_actions
            + source_universe_actions
            + blackboard_actions
            + opportunity_actions
            + backlog_actions
            + experiment_actions
            + candidate_actions
        )[:6]

        signals_items = [
            {
                "id": item["id"],
                "title": item["title"],
                "note": f"{item['type']} · {item['status']}",
                "score": item["score"],
            }
            for item in report_items[:6]
        ] or candidate_cards[:6]

        source_rows = _query_rows(
            data_db,
            """
            SELECT id, name, type, status, raw_json
            FROM sources
            ORDER BY
              CASE status WHEN 'active' THEN 0 WHEN 'probation' THEN 1 ELSE 2 END,
              name ASC
            LIMIT 8
            """,
        )
        sources: list[dict[str, str]] = []
        for row in source_rows:
            lane = ""
            try:
                raw = json.loads(row["raw_json"])
                branches = raw.get("branch") or raw.get("branches") or []
                if isinstance(branches, list) and branches:
                    lane = str(branches[0]).replace("_", " ")
            except Exception:
                lane = ""
            sources.append(
                {
                    "name": row["name"],
                    "type": row["type"] or "source",
                    "status": row["status"],
                    "lane": lane,
                }
            )

        people_rows = _query_rows(
            data_db,
            """
            SELECT id, display_name, priority, raw_json
            FROM people
            ORDER BY COALESCE(trust_score, 0) DESC, display_name ASC
            LIMIT 8
            """,
        )
        people: list[dict[str, str]] = []
        for row in people_rows:
            channel_row = _query_rows(
                data_db,
                """
                SELECT platform, handle
                FROM person_channels
                WHERE parent_person_id = ?
                ORDER BY CASE platform WHEN 'x' THEN 0 WHEN 'blog' THEN 1 ELSE 2 END
                LIMIT 1
                """,
                (row["id"],),
            )
            channel = ""
            if channel_row:
                platform = channel_row[0]["platform"] or ""
                handle = channel_row[0]["handle"] or ""
                channel = f"{platform} · {handle}" if handle else platform
            focus = ""
            try:
                raw = json.loads(row["raw_json"])
                focus = raw.get("focus") or raw.get("area") or raw.get("topic") or ""
            except Exception:
                focus = ""
            people.append(
                {
                    "name": row["display_name"],
                    "channel": channel,
                    "priority": row["priority"] or "",
                    "focus": str(focus),
                }
            )

        active_summary: dict[str, Any] = {}
        active_trace = ""
        if active_run is not None:
            try:
                active_summary = json.loads(active_run.summary_path.read_text(encoding="utf-8"))
            except Exception:
                active_summary = {}
            active_trace = "\n".join(trace_tail(active_run.trace_path))

        meta = {
            "editionDate": featured_report.parent.name if featured_report else (recent_runs[0].artifact_dir.parent.name if recent_runs else "No data"),
            "briefId": featured_report.stem if featured_report else (recent_runs[0].run_id if recent_runs else "No data"),
            "timezone": "Asia/Shanghai",
            "privacy": "private",
            "reportTitle": report_title or "AI Intelligence Daily",
        }

        return {
            "meta": meta,
            "counts": {
                "signals": str(len(report_items) or overview.get("counts", {}).get("signal_events", 0) or len(detail_items)),
                "shortlisted": str(candidate_status.get("shortlisted", len(candidate_cards))),
                "failed": str(fail_count),
                "coverage": f"{coverage}%",
                "review_queue": str(candidate_status.get("candidate", 0) + candidate_status.get("shortlisted", 0) or len(candidate_cards)),
                "exploration_backlog": str(
                    exploration_backlog.get("counts", {}).get("queued", 0)
                    + exploration_backlog.get("counts", {}).get("candidate", 0)
                ),
                "source_gaps": str(
                    source_gaps.get("counts", {}).get("queued", 0)
                    + source_gaps.get("counts", {}).get("candidate", 0)
                    + source_gaps.get("counts", {}).get("blocked", 0)
                ),
                "source_candidates": str(
                    source_monitor.get("sourceCandidates", {}).get("counts", {}).get("candidate", 0)
                    + source_monitor.get("sourceCandidates", {}).get("counts", {}).get("probation", 0)
                ),
                "source_universe_tasks": str(source_universe.get("counts", {}).get("tasks", 0)),
                "source_universe_families": str(source_universe.get("counts", {}).get("families", 0)),
                "blackboard_topics": str(research_blackboard.get("summary", {}).get("topic_count", 0)),
                "blackboard_questions": str(research_blackboard.get("summary", {}).get("unresolved_question_count", 0)),
                "experiment_backlog": str(
                    experiment_backlog.get("counts", {}).get("candidate", 0)
                    + experiment_backlog.get("counts", {}).get("queued", 0)
                    + experiment_backlog.get("counts", {}).get("compiled_blocked", 0)
                ),
                "opportunity_watch": str(opportunity_watch.get("counts", {}).get("total", 0)),
                "goal_ready": (
                    f"{goal_loop.get('summary', {}).get('complete_dimension_count', 0)}/"
                    f"{goal_loop.get('summary', {}).get('dimension_count', 0)}"
                ),
                "brief": "Ready" if featured_report else "Draft",
                "formal_signals": str(gate_summary.get("promotedSignalEventCount", len(report_items))),
                "report_gate_repairs": str(gate_summary.get("repairTaskCount", 0)),
                "studyos_exports": str(
                    intelligence_monitor.get("studyosExport", {}).get("counts", {}).get("exported", 0)
                ),
                "evolution_proposals": str(
                    intelligence_monitor.get("selfEvolution", {}).get("proposalCount", 0)
                ),
                "dossiers": str(
                    intelligence_monitor.get("dossiers", {}).get("summary", {}).get("dossierCount", 0)
                ),
                "dossier_open_actions": str(
                    intelligence_monitor.get("dossiers", {}).get("summary", {}).get("openActionCount", 0)
                ),
            },
            "database": {
                "primary": "postgres" if self.runtime_profile.database_url else "sqlite",
                "postgresConfigured": bool(self.runtime_profile.database_url),
                "runtimeStateDb": str(runtime_db) if runtime_db else "",
                "capsuleDb": str(capsule) if capsule else "",
                "displayDb": str(data_db) if data_db else "",
                "access": "ssh_tunnel_required" if self.runtime_profile.database_url else "local_sqlite",
            },
            "hero": {
                "title": "Daily Lead",
                "lead": hero_lead,
                "topSignals": top_signal_cards,
                "actionQueue": action_queue,
            },
            "reportGate": report_gate,
            "detailItems": detail_items,
            "signals": {
                "items": signals_items,
            },
            "runs": {
                "items": [
                    {
                        "runId": run.run_id,
                        "label": _run_label(run),
                        "status": run.status,
                    }
                    for run in recent_runs
                ],
                "active": {
                    "runId": active_run.run_id,
                    "status": active_run.status,
                    "contract": active_run.contract_id or active_summary.get("contract_id") or "unknown",
                    "capsulePath": self.display_path(active_run.artifact_dir / "run.sqlite") if (active_run.artifact_dir / "run.sqlite").exists() else "Unavailable",
                    "artifactDir": self.display_path(active_run.artifact_dir),
                    "startedAt": active_run.started_at or active_summary.get("started_at") or "unknown",
                    "finishedAt": active_run.finished_at or active_summary.get("finished_at") or "unknown",
                    "trace": active_trace,
                } if active_run else None,
            },
            "sources": {
                "items": sources,
                "people": people,
            },
            "explorationBacklog": exploration_backlog,
            "sourceUniverse": source_universe,
            "sourceGaps": source_gaps,
            "experimentBacklog": experiment_backlog,
            "opportunityWatch": opportunity_watch,
            "researchBlackboard": research_blackboard,
            "runtimeDoctor": runtime_doctor,
            "opsFeed": ops_feed,
            "goalLoop": goal_loop,
            "agentTraces": intelligence_monitor["agentTraces"],
            "graphChanges": intelligence_monitor["graphChanges"],
            "dossiers": intelligence_monitor["dossiers"],
            "researchInstitute": intelligence_monitor["researchInstitute"],
            "studyosExport": intelligence_monitor["studyosExport"],
            "selfEvolution": intelligence_monitor["selfEvolution"],
            "sourceMonitor": source_monitor,
            "deploymentMonitor": deployment_monitor,
        }

    def render_dashboard(self) -> bytes:
        runs = discover_runs(self.artifacts_root, limit=12)
        reports = discover_reports(self.reports_root, limit=8)
        latest_db = latest_capsule(self.artifacts_root)
        runtime_db = self.runtime_state_db if self.runtime_state_db is not None and self.runtime_state_db.exists() else None
        display_db = runtime_db or latest_db
        overview = sqlite_overview(display_db)
        runtime_doctor = self.runtime_doctor_payload()
        goal_loop = self.goal_loop_payload()
        intelligence_monitor = self.intelligence_monitor_payload()
        source_monitor = self.source_monitor_payload()
        deployment_monitor = self.deployment_monitor_payload(goal_loop)
        featured_report = _pick_featured_report(self.reports_root)
        report_gate = _summarize_report_gate(_latest_report_gate_for_report(self.artifacts_root, featured_report))

        cards = [
            ("Runs Indexed", str(len(discover_runs(self.artifacts_root, limit=500)))),
            ("Reports Indexed", str(len(discover_reports(self.reports_root, limit=500)))),
            ("Latest Capsule", latest_db.name if latest_db else "Unavailable"),
            ("Runtime State", runtime_db.name if runtime_db else "Unavailable"),
            ("Feedback DB", "Present" if self.feedback_db.exists() else "Unavailable"),
        ]
        card_html = "".join(
            f'<div class="card"><div class="label">{html.escape(label)}</div><div class="value">{html.escape(value)}</div></div>'
            for label, value in cards
        )
        run_rows = "".join(
            f"<tr>"
            f"<td><a href='/run?id={html.escape(run.run_id)}' class='mono'>{html.escape(run.run_id)}</a></td>"
            f"<td>{_status_pill(run.status)}</td>"
            f"<td class='small'>{html.escape(run.artifact_dir.name)}</td>"
            f"</tr>"
            for run in runs
        )
        report_rows = "".join(
            f"<tr><td>{html.escape(path.parent.name)}</td><td>{html.escape(_report_label(path))}</td><td class='mono'>{html.escape(path.name)}</td><td class='small'>{html.escape(self.display_path(path))}</td></tr>"
            for path in reports
        )
        report_gate_summary = report_gate.get("summary") if isinstance(report_gate.get("summary"), dict) else {}
        report_gate_repair = (
            report_gate.get("repairExecutionPlan") if isinstance(report_gate.get("repairExecutionPlan"), dict) else {}
        )
        report_gate_cards = "".join(
            [
                f"<div class='card'><div class='label'>Report Gate</div><div class='value'>{html.escape(str(report_gate.get('status', 'missing')))}</div><div class='small'>{html.escape(str(report_gate.get('createdAt', '')))}</div></div>",
                f"<div class='card'><div class='label'>Formal Signals</div><div class='value'>{html.escape(str(report_gate_summary.get('promotedSignalEventCount', 0)))}</div><div class='small'>analysis-ready {html.escape(str(report_gate_summary.get('analysisReadySignalCount', 0)))}</div></div>",
                f"<div class='card'><div class='label'>Gated Watchlist</div><div class='value'>{html.escape(str(report_gate_summary.get('gatedWatchlistCount', 0)))}</div><div class='small'>repair tasks {html.escape(str(report_gate_summary.get('repairTaskCount', 0)))}</div></div>",
                f"<div class='card'><div class='label'>Record Repairs</div><div class='value'>{html.escape(str(report_gate_repair.get('recordInsightRepairCount', 0)))}</div><div class='small'>record-level analysis</div></div>",
                f"<div class='card'><div class='label'>Paper Backfill</div><div class='value'>{html.escape(str(report_gate_repair.get('paperFulltextBackfillCount', report_gate_summary.get('paperFulltextBackfillTaskCount', 0))))}</div><div class='small'>full text → lineage → experiments</div></div>",
            ]
        )
        report_gate_missing_credentials = report_gate_repair.get("missingCredentials")
        if not isinstance(report_gate_missing_credentials, list):
            report_gate_missing_credentials = []
        report_gate_next_steps = report_gate_repair.get("nextContractSteps")
        if not isinstance(report_gate_next_steps, list):
            report_gate_next_steps = []
        report_gate_blocked_hints = report_gate_repair.get("blockedHints")
        if not isinstance(report_gate_blocked_hints, list):
            report_gate_blocked_hints = []
        report_gate_step_rows = "".join(
            f"<tr>"
            f"<td class='mono'>{html.escape(str(index))}</td>"
            f"<td>{html.escape(str(step))}</td>"
            f"</tr>"
            for index, step in enumerate(report_gate_next_steps[:8], start=1)
        )
        report_gate_hint_rows = "".join(
            f"<tr><td>{html.escape(str(item))}</td></tr>"
            for item in (report_gate_blocked_hints[:4] or report_gate_missing_credentials[:4])
        )
        doctor_cards = "".join(
            f"<div class='card'><div class='label'>{html.escape(label)}</div><div class='value'>{html.escape(str(payload.get('status', 'unknown')))}</div><div class='small'>{len(payload.get('failedChecks', []))} failed checks</div></div>"
            for label, payload in [
                ("Deployment", runtime_doctor["deployment"]),
                ("Health Mode", runtime_doctor["health"]),
            ]
        )
        failed_doctor_rows = "".join(
            f"<tr><td>{html.escape(scope)}</td><td class='mono'>{html.escape(item.get('id', ''))}</td><td>{html.escape(item.get('reason', ''))}</td><td class='small'>{html.escape(item.get('path', ''))}</td></tr>"
            for scope, payload in [
                ("Deployment", runtime_doctor["deployment"]),
                ("Health Mode", runtime_doctor["health"]),
            ]
            for item in payload.get("failedChecks", [])
        )
        goal_summary = goal_loop.get("summary", {})
        goal_complete = goal_summary.get("complete_dimension_count", 0)
        goal_total = goal_summary.get("dimension_count", 0)
        goal_cards = "".join(
            [
                f"<div class='card'><div class='label'>Goal Status</div><div class='value'>{html.escape(str(goal_loop.get('status', 'unknown')))}</div></div>",
                f"<div class='card'><div class='label'>Production Ready</div><div class='value'>{html.escape(str(goal_complete))}/{html.escape(str(goal_total))}</div></div>",
                f"<div class='card'><div class='label'>Weakest Dimension</div><div class='value' style='font-size:18px'>{html.escape(str(goal_summary.get('weakest_high_impact_dimension') or 'none'))}</div></div>",
            ]
        )
        incomplete_goal_dimensions = [
            item for item in goal_loop.get("dimensions", [])
            if isinstance(item, dict) and not item.get("is_complete")
        ]
        goal_rows = "".join(
            f"<tr>"
            f"<td>{html.escape(str(item.get('label') or item.get('id') or 'unknown'))}</td>"
            f"<td class='mono'>{html.escape(str(item.get('id') or ''))}</td>"
            f"<td>{html.escape(str(item.get('current_status') or 'unknown'))}</td>"
            f"<td>{html.escape(str(item.get('target_status') or 'unknown'))}</td>"
            f"<td class='small'>{html.escape(', '.join(str(gap.get('id')) for gap in ((item.get('next_gap') or {}).get('missing_evidence') or [])[:3] if isinstance(gap, dict)))}</td>"
            f"</tr>"
            for item in incomplete_goal_dimensions
        )
        agent_traces = intelligence_monitor["agentTraces"]
        graph_changes = intelligence_monitor["graphChanges"]
        agent_cards = "".join(
            [
                f"<div class='card'><div class='label'>AI Agent Events</div><div class='value'>{sum(agent_traces.get('eventCounts', {}).values())}</div></div>",
                f"<div class='card'><div class='label'>Quality Reviews</div><div class='value'>{sum(agent_traces.get('qualityCounts', {}).values())}</div></div>",
                f"<div class='card'><div class='label'>Expert Debates</div><div class='value'>{sum(agent_traces.get('expertLens', {}).values())}</div></div>",
            ]
        )
        agent_rows = "".join(
            f"<tr>"
            f"<td>{html.escape(str(item.get('kind') or ''))}</td>"
            f"<td class='mono'>{html.escape(str(item.get('agentId') or ''))}</td>"
            f"<td>{html.escape(str(item.get('status') or ''))}</td>"
            f"<td>{html.escape(str(item.get('runId') or ''))}</td>"
            f"</tr>"
            for item in agent_traces.get("items", [])[:6]
        )
        graph_cards = "".join(
            [
                f"<div class='card'><div class='label'>Person Edges</div><div class='value'>{sum(graph_changes.get('personEdgeCounts', {}).values())}</div></div>",
                f"<div class='card'><div class='label'>Entity Edges</div><div class='value'>{sum(graph_changes.get('entityEdgeCounts', {}).values())}</div></div>",
            ]
        )
        graph_rows = "".join(
            f"<tr>"
            f"<td>{html.escape(str(item.get('kind') or ''))}</td>"
            f"<td>{html.escape(str(item.get('edgeType') or ''))}</td>"
            f"<td>{html.escape(str(item.get('fromLabel') or ''))} → {html.escape(str(item.get('toLabel') or ''))}</td>"
            f"<td>{html.escape(str(item.get('confidence') or ''))}</td>"
            f"</tr>"
            for item in graph_changes.get("items", [])[:6]
        )
        source_coverage = source_monitor.get("coverage") or {}
        source_cards = "".join(
            [
                f"<div class='card'><div class='label'>Covered Sources</div><div class='value'>{html.escape(str(source_coverage.get('source_count', 0)))}</div></div>",
                f"<div class='card'><div class='label'>Covered Events</div><div class='value'>{html.escape(str(source_coverage.get('event_count', 0)))}</div></div>",
                f"<div class='card'><div class='label'>Failed Sources</div><div class='value'>{len(source_monitor.get('failedSources', []))}</div></div>",
            ]
        )
        source_rows = "".join(
            f"<tr>"
            f"<td>{html.escape(str(item.get('name') or ''))}</td>"
            f"<td>{html.escape(str(item.get('type') or ''))}</td>"
            f"<td>{html.escape(str(item.get('lastStatus') or item.get('status') or ''))}</td>"
            f"<td>{html.escape(str(item.get('failureCount') or 0))}</td>"
            f"</tr>"
            for item in source_monitor.get("items", [])[:8]
        )
        failed_step_rows = "".join(
            f"<tr>"
            f"<td class='mono'>{html.escape(str(item.get('stepId') or ''))}</td>"
            f"<td>{html.escape(str(item.get('reason') or ''))}</td>"
            f"<td>{html.escape(str(item.get('runId') or ''))}</td>"
            f"</tr>"
            for item in source_monitor.get("failedSteps", [])[:6]
        )
        deployment_cards = "".join(
            [
                f"<div class='card'><div class='label'>Runtime Readiness</div><div class='value'>{html.escape(str(deployment_monitor.get('readiness', {}).get('status', 'missing')))}</div><div class='small'>{html.escape(str(deployment_monitor.get('readiness', {}).get('profile', '')))}</div></div>",
                f"<div class='card'><div class='label'>Post Deploy</div><div class='value'>{html.escape(str(deployment_monitor.get('postDeploy', {}).get('status', 'missing')))}</div><div class='small'>{html.escape(str(deployment_monitor.get('postDeploy', {}).get('profile', '')))}</div></div>",
                f"<div class='card'><div class='label'>VPS Acceptance</div><div class='value'>{html.escape(str(deployment_monitor.get('vpsAcceptance', {}).get('status', 'missing')))}</div><div class='small'>requires vps_public</div></div>",
                f"<div class='card'><div class='label'>Remote WebUI Acceptance</div><div class='value'>{html.escape(str(deployment_monitor.get('webuiRemoteAcceptance', {}).get('status', 'missing')))}</div><div class='small'>requires vps_public</div></div>",
                f"<div class='card'><div class='label'>Remote VPS Probe</div><div class='value'>{html.escape(str(deployment_monitor.get('remoteVpsProbe', {}).get('status', 'missing')))}</div><div class='small'>ssh live check</div></div>",
                f"<div class='card'><div class='label'>Remote VPS Deploy</div><div class='value'>{html.escape(str(deployment_monitor.get('remoteDeploy', {}).get('status', 'missing')))}</div><div class='small'>bootstrap + acceptance</div></div>",
                f"<div class='card'><div class='label'>Atlas Handoff</div><div class='value'>{html.escape(str(deployment_monitor.get('atlasHandoff', {}).get('status', 'missing')))}</div><div class='small'>{html.escape(str(deployment_monitor.get('atlasHandoff', {}).get('preferredProofCommand', '')))}</div></div>",
                f"<div class='card'><div class='label'>Cost Guard</div><div class='value'>{html.escape(str(deployment_monitor.get('costGuard', {}).get('status', 'missing')))}</div><div class='small'>{html.escape(str(deployment_monitor.get('costGuard', {}).get('monthlyEstimateUsd', '')))}</div></div>",
                f"<div class='card'><div class='label'>AI Provider Readiness</div><div class='value'>{html.escape(str(deployment_monitor.get('aiProviderReadiness', {}).get('status', 'missing')))}</div><div class='small'>agents {html.escape(str(deployment_monitor.get('aiProviderReadiness', {}).get('readyAgentCount', 0)))}/{html.escape(str(deployment_monitor.get('aiProviderReadiness', {}).get('agentCount', 0)))}</div></div>",
                f"<div class='card'><div class='label'>AI Provider Handoff</div><div class='value'>{html.escape(str(deployment_monitor.get('aiProviderHandoff', {}).get('status', 'missing')))}</div><div class='small'>{html.escape(str(deployment_monitor.get('aiProviderHandoff', {}).get('recommendedProvider', '')))}</div></div>",
                f"<div class='card'><div class='label'>AI Provider Activation</div><div class='value'>{html.escape(str(deployment_monitor.get('aiProviderActivation', {}).get('status', 'missing')))}</div><div class='small'>steps {html.escape(str(deployment_monitor.get('aiProviderActivation', {}).get('stepCount', 0)))} / failed {html.escape(str(deployment_monitor.get('aiProviderActivation', {}).get('failedStepCount', 0)))}</div></div>",
                f"<div class='card'><div class='label'>Provider Watcher</div><div class='value'>{html.escape(str(deployment_monitor.get('aiProviderActivationWatcher', {}).get('status', 'missing')))}</div><div class='small'>{html.escape(str(deployment_monitor.get('aiProviderActivationWatcher', {}).get('action', '')))}</div></div>",
                f"<div class='card'><div class='label'>Provider Blocker Task</div><div class='value'>{html.escape(str(deployment_monitor.get('aiProviderBlockerTask', {}).get('taskStatus') or deployment_monitor.get('aiProviderBlockerTask', {}).get('status', 'missing')))}</div><div class='small'>{html.escape(str(deployment_monitor.get('aiProviderBlockerTask', {}).get('recommendedProvider', '')))}</div></div>",
                f"<div class='card'><div class='label'>Provider Blocker Push</div><div class='value'>{html.escape(str(deployment_monitor.get('providerBlockerNotification', {}).get('notificationStatus', 'missing')))}</div><div class='small'>{html.escape(str(deployment_monitor.get('providerBlockerNotification', {}).get('recommendedProvider', '')))}</div></div>",
                f"<div class='card'><div class='label'>Goal Autopilot</div><div class='value'>{html.escape(str(deployment_monitor.get('goalAutopilot', {}).get('status', 'missing')))}</div><div class='small'>{html.escape(str(deployment_monitor.get('goalAutopilot', {}).get('gateId', '')))}</div></div>",
                f"<div class='card'><div class='label'>Secrets Inventory</div><div class='value'>{html.escape(str(deployment_monitor.get('secretsInventory', {}).get('status', 'missing')))}</div><div class='small'>leaked {html.escape(str(deployment_monitor.get('secretsInventory', {}).get('leakedSecretCount', 'unknown')))}</div></div>",
            ]
        )

        def deployment_detail(item: dict[str, Any]) -> str:
            remote_parts = []
            if item.get("bootstrapStatus"):
                remote_parts.append(f"bootstrap {item.get('bootstrapStatus')}")
            if item.get("acceptanceStatus"):
                remote_parts.append(f"acceptance {item.get('acceptanceStatus')}")
            if item.get("preflightStatus"):
                remote_parts.append(f"preflight {item.get('preflightStatus')}")
            if item.get("remoteStatus"):
                remote_parts.append(f"remote {item.get('remoteStatus')}")
            if item.get("importedAcceptanceCount") is not None:
                remote_parts.append(f"imported {item.get('importedAcceptanceCount')}")
            if item.get("remoteArtifactSourceCount") is not None:
                remote_parts.append(f"sources {item.get('remoteArtifactSourceCount')}")
            if item.get("returncode") is not None:
                remote_parts.append(f"returncode {item.get('returncode')}")
            if item.get("timeoutSeconds") is not None:
                remote_parts.append(f"timeout {item.get('timeoutSeconds')}s")
            if item.get("stderrTail"):
                remote_parts.append(str(item.get("stderrTail")).strip())
            elif item.get("stdoutTail"):
                remote_parts.append(str(item.get("stdoutTail")).strip())
            if item.get("powerState"):
                remote_parts.append(f"power {item.get('powerState')}")
            public_ips = item.get("publicIps")
            if isinstance(public_ips, list) and public_ips:
                remote_parts.append("ips " + ", ".join(str(ip) for ip in public_ips[:4]))
            ssh_rule_summary = item.get("sshRuleSummary")
            if isinstance(ssh_rule_summary, dict):
                remote_parts.append(f"ssh rules {ssh_rule_summary.get('matchCount', 0)}")
            if item.get("mode"):
                remote_parts.append(str(item.get("mode")))
            if item.get("validationStatus"):
                remote_parts.append(f"validation {item.get('validationStatus')}")
            blockers = item.get("validationBlockers")
            if isinstance(blockers, list) and blockers:
                remote_parts.append(", ".join(str(blocker) for blocker in blockers[:4]))
            if item.get("targetExecutor"):
                remote_parts.append(str(item.get("targetExecutor")))
            if item.get("preferredProofCommand"):
                remote_parts.append(str(item.get("preferredProofCommand")))
            if item.get("expectedArtifactCount") is not None:
                remote_parts.append(f"artifacts {item.get('expectedArtifactCount')}")
            if item.get("proofStatus"):
                remote_parts.append(str(item.get("proofStatus")))
            if item.get("executionMode"):
                remote_parts.append(str(item.get("executionMode")))
            if item.get("agentCount") is not None:
                remote_parts.append(f"agents {item.get('readyAgentCount', 0)}/{item.get('agentCount')}")
            if item.get("stepCount") is not None:
                remote_parts.append(f"steps {item.get('stepCount')} failed {item.get('failedStepCount', 0)}")
            if item.get("taskStatus"):
                remote_parts.append(f"task {item.get('taskStatus')}")
            if item.get("taskId"):
                remote_parts.append(str(item.get("taskId")))
            if item.get("taskType"):
                remote_parts.append(str(item.get("taskType")))
            if item.get("taskQuery"):
                remote_parts.append(str(item.get("taskQuery")))
            step_statuses = item.get("stepStatuses")
            if isinstance(step_statuses, dict) and step_statuses:
                remote_parts.append(
                    ", ".join(f"{key}:{value}" for key, value in list(step_statuses.items())[:5])
                )
            if item.get("handoffRefreshHandoffStatus"):
                remote_parts.append(
                    f"handoff {item.get('handoffRefreshHandoffStatus')} via {item.get('handoffRefreshRecommendedProvider')}"
                )
            if item.get("nextManualAction"):
                remote_parts.append(str(item.get("nextManualAction")))
            if item.get("recommendedProvider"):
                provider_status = str(item.get("recommendedProviderStatus") or "")
                suffix = f" ({provider_status})" if provider_status else ""
                remote_parts.append(f"recommended {item.get('recommendedProvider')}{suffix}")
            if item.get("recommendedReason"):
                remote_parts.append(str(item.get("recommendedReason")))
            if item.get("blockerCount") is not None:
                remote_parts.append(f"blockers {item.get('blockerCount')}")
            handoff_blockers = item.get("blockers")
            if isinstance(handoff_blockers, list) and handoff_blockers:
                remote_parts.append(", ".join(str(blocker) for blocker in handoff_blockers[:3]))
            setup_commands = item.get("setupCommands")
            if isinstance(setup_commands, list) and setup_commands:
                remote_parts.append("setup " + " | ".join(str(value) for value in setup_commands[:2]))
            recommended_setup_commands = item.get("recommendedSetupCommands")
            if isinstance(recommended_setup_commands, list) and recommended_setup_commands:
                remote_parts.append("recommended setup " + " | ".join(str(value) for value in recommended_setup_commands[:2]))
            verification_commands = item.get("verificationCommands")
            if isinstance(verification_commands, list) and verification_commands:
                remote_parts.append("verify " + " | ".join(str(value) for value in verification_commands[:2]))
            recommended_verification_commands = item.get("recommendedVerificationCommands")
            if isinstance(recommended_verification_commands, list) and recommended_verification_commands:
                remote_parts.append("recommended verify " + " | ".join(str(value) for value in recommended_verification_commands[:1]))
            activation_commands = item.get("activationCommands")
            if isinstance(activation_commands, list) and activation_commands:
                remote_parts.append("activate " + " | ".join(str(value) for value in activation_commands[:2]))
            recommended_activation_commands = item.get("recommendedActivationCommands")
            if isinstance(recommended_activation_commands, list) and recommended_activation_commands:
                remote_parts.append("recommended activate " + " | ".join(str(value) for value in recommended_activation_commands[:1]))
            selected_providers = item.get("selectedProviders")
            if isinstance(selected_providers, list) and selected_providers:
                remote_parts.append("providers " + ", ".join(str(provider) for provider in selected_providers[:4]))
            if item.get("presentProviderEnvCount") is not None:
                remote_parts.append(f"provider env {item.get('presentProviderEnvCount')}")
            if item.get("selectedStepId"):
                remote_parts.append(str(item.get("selectedStepId")))
            if item.get("selectedStepRunOn"):
                remote_parts.append(str(item.get("selectedStepRunOn")))
            if item.get("dimensionId"):
                remote_parts.append(str(item.get("dimensionId")))
            if item.get("missingEvidenceId"):
                remote_parts.append(str(item.get("missingEvidenceId")))
            if item.get("shellRunbookPath"):
                remote_parts.append(str(item.get("shellRunbookPath")))
            if item.get("cloudInitPath"):
                remote_parts.append(str(item.get("cloudInitPath")))
            if item.get("azureProvisionRunbookPath"):
                remote_parts.append(str(item.get("azureProvisionRunbookPath")))
            if item.get("blockedByPlaceholders") is not None:
                remote_parts.append(f"placeholders {str(bool(item.get('blockedByPlaceholders'))).lower()}")
            placeholders = item.get("placeholders")
            if isinstance(placeholders, list) and placeholders:
                remote_parts.append(", ".join(str(placeholder) for placeholder in placeholders[:4]))
            required_inputs = item.get("requiredExternalInputs")
            if isinstance(required_inputs, list) and required_inputs:
                remote_parts.append(
                    ", ".join(
                        f"{entry.get('label')}:{entry.get('status')}"
                        for entry in required_inputs[:4]
                        if isinstance(entry, dict)
                    )
                )
                remote_parts.append(
                    ", ".join(
                        str((entry.get("envNames") or [""])[0])
                        for entry in required_inputs[:4]
                        if isinstance(entry, dict) and isinstance(entry.get("envNames"), list)
                    )
                )
            azure_inputs = item.get("azureProvisionInputs")
            if isinstance(azure_inputs, list) and azure_inputs:
                remote_parts.append(
                    ", ".join(
                        f"{entry.get('name')}:{entry.get('status')}"
                        for entry in azure_inputs[:5]
                        if isinstance(entry, dict)
                    )
                )
            operator_sequence = item.get("operatorSequence")
            if isinstance(operator_sequence, list) and operator_sequence:
                remote_parts.append(
                    ", ".join(
                        f"{entry.get('id')}:{entry.get('runOn')}"
                        for entry in operator_sequence[:4]
                        if isinstance(entry, dict)
                    )
                )
                remote_parts.append(
                    " | ".join(
                        str(entry.get("command") or "")
                        for entry in operator_sequence[:4]
                        if isinstance(entry, dict) and entry.get("command")
                    )
                )
            if item.get("localPrerequisitesPassed") is not None:
                remote_parts.append(f"local prereqs {str(bool(item.get('localPrerequisitesPassed'))).lower()}")
            missing_local_prereqs = item.get("missingLocalPrerequisites")
            if isinstance(missing_local_prereqs, list) and missing_local_prereqs:
                remote_parts.append(
                    ", ".join(str(entry.get("kind") or entry.get("path") or entry) for entry in missing_local_prereqs[:4] if isinstance(entry, dict))
                )
            local_remediations = item.get("localPrerequisiteRemediations")
            if isinstance(local_remediations, list) and local_remediations:
                remote_parts.append(
                    " | ".join(str(entry.get("command") or entry) for entry in local_remediations[:2] if isinstance(entry, dict))
                )
            if item.get("publicSshKey"):
                remote_parts.append(str(item.get("publicSshKey")))
            if item.get("envExportTemplate"):
                remote_parts.append(str(item.get("envExportTemplate")))
            if item.get("command"):
                remote_parts.append(str(item.get("resolvedCommand") or item.get("command")))
            if item.get("readyForExecution") is not None:
                remote_parts.append(f"ready {str(bool(item.get('readyForExecution'))).lower()}")
            execution_blockers = item.get("executionBlockers")
            if isinstance(execution_blockers, list) and execution_blockers:
                remote_parts.append(", ".join(str(blocker) for blocker in execution_blockers[:4]))
            if item.get("localProofValidationCommand"):
                remote_parts.append(str(item.get("localProofValidationCommand")))
            if item.get("localProofCommand"):
                remote_parts.append(str(item.get("localProofCommand")))
            if item.get("webuiTunnelCommand"):
                remote_parts.append(str(item.get("webuiTunnelCommand")))
            if item.get("webuiAcceptanceCommand"):
                remote_parts.append(str(item.get("webuiAcceptanceCommand")))
            operator_task_pack = item.get("operatorTaskPack")
            if isinstance(operator_task_pack, dict) and operator_task_pack:
                execution_mode = str(operator_task_pack.get("executionMode") or "")
                if execution_mode:
                    remote_parts.append(f"task pack {execution_mode}")
                step_count = operator_task_pack.get("stepCount")
                if step_count is not None:
                    remote_parts.append(f"steps {step_count}")
            if item.get("remediationKind"):
                remote_parts.append(str(item.get("remediationKind")))
            if item.get("localBootstrapCommand"):
                remote_parts.append(str(item.get("localBootstrapCommand")))
            if item.get("remediationCommandCount") is not None:
                remote_parts.append(f"commands {item.get('remediationCommandCount')}")
            remediation_ids = item.get("remediationIds")
            if isinstance(remediation_ids, list) and remediation_ids:
                remote_parts.append("remediation " + ", ".join(str(value) for value in remediation_ids[:4]))
            remediation_commands = item.get("remediationCommands")
            if isinstance(remediation_commands, list) and remediation_commands:
                remote_parts.append(" | ".join(str(value) for value in remediation_commands[:2]))
            if any(
                key in item
                for key in (
                    "vertexGcloudAvailable",
                    "vertexAdcTokenAvailable",
                    "vertexProjectConfigured",
                    "vertexLocationConfigured",
                    "cpaConfigured",
                    "geminiApiKeyConfigured",
                    "codexCliAvailable",
                )
            ):
                remote_parts.append(
                    "vertex "
                    f"gcloud {str(bool(item.get('vertexGcloudAvailable'))).lower()} / "
                    f"adc {str(bool(item.get('vertexAdcTokenAvailable'))).lower()} / "
                    f"project {str(bool(item.get('vertexProjectConfigured'))).lower()} / "
                    f"location {str(bool(item.get('vertexLocationConfigured'))).lower()}"
                )
                remote_parts.append(
                    "provider keys "
                    f"cpa {str(bool(item.get('cpaConfigured'))).lower()} / "
                    f"gemini {str(bool(item.get('geminiApiKeyConfigured'))).lower()} / "
                    f"codex {str(bool(item.get('codexCliAvailable'))).lower()}"
                )
            contract_statuses = item.get("contractStatuses")
            if isinstance(contract_statuses, dict):
                remote_parts.extend(
                    f"{name} {status}"
                    for name, status in contract_statuses.items()
                    if name and status
                )
            source_coverage_evidence = item.get("sourceCoverageEvidence")
            if isinstance(source_coverage_evidence, dict) and source_coverage_evidence:
                status = str(source_coverage_evidence.get("status") or "")
                event_count = source_coverage_evidence.get("eventCount")
                source_count = source_coverage_evidence.get("sourceCount")
                artifact_name = str(source_coverage_evidence.get("artifactName") or "")
                evidence_parts = []
                if status:
                    evidence_parts.append(status)
                if event_count is not None:
                    evidence_parts.append(f"events {event_count}")
                if source_count is not None:
                    evidence_parts.append(f"sources {source_count}")
                if artifact_name:
                    evidence_parts.append(artifact_name)
                if evidence_parts:
                    remote_parts.append("coverage evidence " + " · ".join(evidence_parts))
            if item.get("gateId") or item.get("decisionStatus"):
                remote_parts.append(
                    "gate "
                    + str(item.get("dimensionId") or "")
                    + "/"
                    + str(item.get("gateId") or "")
                    + " decision "
                    + str(item.get("decisionStatus") or "")
                )
                if item.get("failedCommandResultCount"):
                    remote_parts.append(f"failed commands {item.get('failedCommandResultCount')}")
                if item.get("manualActionCount"):
                    remote_parts.append(f"manual actions {item.get('manualActionCount')}")
                if item.get("firstFollowupTitle"):
                    remote_parts.append(str(item.get("firstFollowupTitle")))
            if remote_parts:
                host = str(item.get("host") or item.get("remoteHost") or "")
                suffix = f" · {host}" if host else ""
                return ", ".join(str(part) for part in remote_parts) + suffix
            return str(item.get("path") or "")

        deployment_rows = "".join(
            f"<tr>"
            f"<td>{html.escape(label)}</td>"
            f"<td>{html.escape(str(item.get('status') or 'missing'))}</td>"
            f"<td>{html.escape(str(item.get('profile') or item.get('requiredProfile') or ''))}</td>"
            f"<td class='small'>{html.escape(deployment_detail(item))}</td>"
            f"</tr>"
            for label, item in [
                ("Runtime Readiness", deployment_monitor.get("readiness", {})),
                ("Post Deploy", deployment_monitor.get("postDeploy", {})),
                ("Local Deployment Acceptance", deployment_monitor.get("deploymentAcceptance", {})),
                ("VPS Acceptance", deployment_monitor.get("vpsAcceptance", {})),
                ("Remote WebUI Acceptance", deployment_monitor.get("webuiRemoteAcceptance", {})),
                ("Remote VPS Deploy", deployment_monitor.get("remoteDeploy", {})),
                ("Remote Deploy Production Proof", deployment_monitor.get("remoteDeployProductionProof", {})),
                ("Deployment Proof Verification", deployment_monitor.get("deploymentProofVerification", {})),
                ("Remote Acceptance Runner", deployment_monitor.get("remoteRunner", {})),
                ("Remote Runner Production Proof", deployment_monitor.get("remoteRunnerProductionProof", {})),
                ("Remote VPS Probe", deployment_monitor.get("remoteVpsProbe", {})),
                ("Atlas Handoff", deployment_monitor.get("atlasHandoff", {})),
                ("Atlas Task Runner", deployment_monitor.get("atlasTaskRunner", {})),
                ("Deployment Next Action", deployment_monitor.get("deploymentNextAction", {})),
                ("Azure SSH Diagnostics", deployment_monitor.get("azureSshDiagnostics", {})),
                ("Cost Guard", deployment_monitor.get("costGuard", {})),
                ("AI Provider Readiness", deployment_monitor.get("aiProviderReadiness", {})),
                ("AI Provider Handoff", deployment_monitor.get("aiProviderHandoff", {})),
                ("AI Provider Activation", deployment_monitor.get("aiProviderActivation", {})),
                ("AI Provider Activation Watcher", deployment_monitor.get("aiProviderActivationWatcher", {})),
                ("AI Provider Blocker Task", deployment_monitor.get("aiProviderBlockerTask", {})),
                ("Provider Blocker Push", deployment_monitor.get("providerBlockerNotification", {})),
                ("Goal Autopilot", deployment_monitor.get("goalAutopilot", {})),
                ("Secrets Inventory", deployment_monitor.get("secretsInventory", {})),
            ]
        )
        production_gates = deployment_monitor.get("productionGates", {})
        production_gate_rows = ""
        if isinstance(production_gates, dict):
            gate_dimensions = production_gates.get("dimensions", {})
            if isinstance(gate_dimensions, dict):
                for dimension_id, dimension in gate_dimensions.items():
                    if not isinstance(dimension, dict):
                        continue
                    missing = dimension.get("missingEvidence", [])
                    if not isinstance(missing, list) or not missing:
                        production_gate_rows += (
                            f"<tr>"
                            f"<td>{html.escape(str(dimension.get('label') or dimension_id))}</td>"
                            f"<td>{html.escape(str(dimension.get('currentStatus') or ''))}</td>"
                            f"<td colspan='4'>No missing production gate evidence.</td>"
                            f"</tr>"
                        )
                        continue
                    for item in missing[:8]:
                        if not isinstance(item, dict):
                            continue
                        production_gate_rows += (
                            f"<tr>"
                            f"<td>{html.escape(str(dimension.get('label') or dimension_id))}</td>"
                            f"<td>{html.escape(str(dimension.get('currentStatus') or ''))}</td>"
                            f"<td class='mono'>{html.escape(str(item.get('id') or ''))}</td>"
                            f"<td>{html.escape(str(item.get('status') or ''))}</td>"
                            f"<td class='small'>{html.escape(' · '.join(part for part in [str(item.get('path') or ''), str(item.get('description') or '')] if part))}</td>"
                            f"<td class='small mono'>{html.escape(str(item.get('remediationCommand') or ''))}</td>"
                            f"</tr>"
                        )
        db_card = ""
        if overview.get("available"):
            db_card = "".join(
                f"<div class='card'><div class='label'>{html.escape(name)}</div><div class='value'>{count}</div></div>"
                for name, count in overview.get("counts", {}).items()
            )
        content = f"""
<div class="grid">{card_html}</div>
<div class="section">
  <h2>Runtime Doctor</h2>
  <div class="grid">{doctor_cards}</div>
  <table>
    <thead><tr><th>Scope</th><th>Check</th><th>Reason</th><th>Path</th></tr></thead>
    <tbody>{failed_doctor_rows or '<tr><td colspan=\"4\">All doctor checks are passing.</td></tr>'}</tbody>
  </table>
</div>
<div class="section">
  <h2>Goal Loop</h2>
  <div class="grid">{goal_cards}</div>
  <table>
    <thead><tr><th>Dimension</th><th>ID</th><th>Current</th><th>Target</th><th>Missing Evidence</th></tr></thead>
    <tbody>{goal_rows or '<tr><td colspan=\"5\">All goal dimensions reached their target status.</td></tr>'}</tbody>
  </table>
</div>
<div class="section">
  <h2>Report Quality Gate</h2>
  <div class="grid">{report_gate_cards}</div>
  <p class="small">The daily brief is only considered formal when high-value items have record-level source chunks, analysis artifacts, invention hypotheses, experiment blueprints, and source links.</p>
  <table>
    <thead><tr><th>#</th><th>Next Contract Step</th></tr></thead>
    <tbody>{report_gate_step_rows or '<tr><td colspan="2">No report repair steps reported.</td></tr>'}</tbody>
  </table>
  <table style="margin-top:12px">
    <thead><tr><th>Blocked Hint / Missing Credential</th></tr></thead>
    <tbody>{report_gate_hint_rows or '<tr><td>No report gate blocker hints.</td></tr>'}</tbody>
  </table>
</div>
<div class="section">
  <h2>Agent Traces</h2>
  <div class="grid">{agent_cards}</div>
  <table>
    <thead><tr><th>Kind</th><th>Agent</th><th>Status/Event</th><th>Run</th></tr></thead>
    <tbody>{agent_rows or '<tr><td colspan=\"4\">No agent trace artifacts yet.</td></tr>'}</tbody>
  </table>
</div>
<div class="section">
  <h2>Graph Changes</h2>
  <div class="grid">{graph_cards}</div>
  <table>
    <thead><tr><th>Kind</th><th>Edge</th><th>Link</th><th>Confidence</th></tr></thead>
    <tbody>{graph_rows or '<tr><td colspan=\"4\">No graph edges in the current runtime database.</td></tr>'}</tbody>
  </table>
</div>
<div class="section">
  <h2>Source Monitor</h2>
  <div class="grid">{source_cards}</div>
  <table>
    <thead><tr><th>Source</th><th>Type</th><th>Last Status</th><th>Failures</th></tr></thead>
    <tbody>{source_rows or '<tr><td colspan=\"4\">No source registry rows in the current runtime database.</td></tr>'}</tbody>
  </table>
  <table style="margin-top:12px">
    <thead><tr><th>Failed Step</th><th>Reason</th><th>Run</th></tr></thead>
    <tbody>{failed_step_rows or '<tr><td colspan=\"3\">No failed collector or contract steps in recent traces.</td></tr>'}</tbody>
  </table>
</div>
<div class="section">
  <h2>Deployment Monitor</h2>
  <div class="grid">{deployment_cards}</div>
  <table>
    <thead><tr><th>Component</th><th>Status</th><th>Profile</th><th>Artifact</th></tr></thead>
    <tbody>{deployment_rows}</tbody>
  </table>
  <h3>Production Gate Gaps</h3>
  <table>
    <thead><tr><th>Dimension</th><th>Current</th><th>Missing Gate</th><th>Status</th><th>Path</th><th>Command</th></tr></thead>
    <tbody>{production_gate_rows or '<tr><td colspan="6">No deployment production gate gaps reported.</td></tr>'}</tbody>
  </table>
</div>
<div class="section">
  <h2>Latest Runs</h2>
  <table>
    <thead><tr><th>Run</th><th>Status</th><th>Artifact Dir</th></tr></thead>
    <tbody>{run_rows or '<tr><td colspan=\"3\">No run artifacts yet.</td></tr>'}</tbody>
  </table>
</div>
<div class="section">
  <h2>Latest Reports</h2>
  <table>
    <thead><tr><th>Date Folder</th><th>Kind</th><th>Report</th><th>Path</th></tr></thead>
    <tbody>{report_rows or '<tr><td colspan=\"4\">No reports yet.</td></tr>'}</tbody>
  </table>
</div>
<div class="section">
  <h2>{'Runtime State Overview' if runtime_db else 'Latest Capsule Overview'}</h2>
  <div class="grid">{db_card or '<div class=\"card\">No runtime database available yet.</div>'}</div>
</div>
"""
        return self._layout("Dashboard", content)

    def render_runs(self) -> bytes:
        runs = discover_runs(self.artifacts_root, limit=100)
        rows = "".join(
            f"<tr>"
            f"<td><a href='/run?id={html.escape(run.run_id)}' class='mono'>{html.escape(run.run_id)}</a></td>"
            f"<td>{_status_pill(run.status)}</td>"
            f"<td>{html.escape(run.contract_id or 'unknown')}</td>"
            f"<td class='small'>{html.escape(self.display_path(run.artifact_dir))}</td>"
            f"</tr>"
            for run in runs
        )
        content = f"""
<div class="section">
  <h2>Runs</h2>
  <table>
    <thead><tr><th>Run ID</th><th>Status</th><th>Contract</th><th>Artifact</th></tr></thead>
    <tbody>{rows or '<tr><td colspan=\"4\">No runs found.</td></tr>'}</tbody>
  </table>
</div>
"""
        return self._layout("Runs", content)

    def render_reports(self) -> bytes:
        reports = discover_reports(self.reports_root, limit=80)
        rows = "".join(
            f"<tr><td>{html.escape(path.parent.name)}</td><td>{html.escape(_report_label(path))}</td><td class='mono'>{html.escape(path.name)}</td><td class='small'>{html.escape(self.display_path(path))}</td></tr>"
            for path in reports
        )
        content = f"""
<div class="section">
  <h2>Reports</h2>
  <table>
    <thead><tr><th>Folder</th><th>Kind</th><th>File</th><th>Path</th></tr></thead>
    <tbody>{rows or '<tr><td colspan=\"4\">No reports found.</td></tr>'}</tbody>
  </table>
</div>
"""
        return self._layout("Reports", content)

    def render_db(self) -> bytes:
        capsule = latest_capsule(self.artifacts_root)
        capsule_overview = sqlite_overview(capsule)
        runtime_db = self.runtime_state_db if self.runtime_state_db is not None and self.runtime_state_db.exists() else None
        runtime_overview = sqlite_overview(runtime_db)
        feedback_overview = sqlite_overview(self.feedback_db if self.feedback_db.exists() else None)

        def render_overview(title: str, payload: dict[str, Any]) -> str:
            if not payload.get("available"):
                return f"<div class='card'>{html.escape(title)} unavailable.</div>"
            counts = payload.get("counts", {})
            cards = "".join(
                f"<div class='card'><div class='label'>{html.escape(name)}</div><div class='value'>{count}</div></div>"
                for name, count in counts.items()
            )
            details = ""
            if payload.get("candidate_status"):
                details = "<pre>" + html.escape(
                    json.dumps(payload["candidate_status"], ensure_ascii=False, indent=2)
                ) + "</pre>"
            return (
                f"<div class='section'><h2>{html.escape(title)}</h2>"
                f"<div class='small mono'>{html.escape(payload['path'])}</div>"
                f"<div class='grid'>{cards}</div>{details}</div>"
            )

        content = (
            render_overview("Runtime State DB", runtime_overview)
            + render_overview("Latest Run Capsule", capsule_overview)
            + render_overview("Feedback DB", feedback_overview)
        )
        return self._layout("DB", content)

    def render_designs(self) -> bytes:
        preview_index = self.resolve_preview_file("index.html", generated=False)
        gallery = self.resolve_preview_file("gallery.html", generated=True)
        preview_v2_index = self.resolve_preview_v2_file("index.html", generated=False)
        gallery_v2 = self.resolve_preview_v2_file("gallery.html", generated=True)
        screenshots = sorted(self.preview_artifacts_root.glob("*.png"))
        screenshots_v2 = sorted(self.preview_v2_artifacts_root.glob("*.png"))
        rows = "".join(
            f"<tr><td class='mono'>{html.escape(path.name)}</td><td class='small'>{html.escape(str(path.relative_to(self.project_root)))}</td></tr>"
            for path in screenshots[:30]
        )
        rows_v2 = "".join(
            f"<tr><td class='mono'>{html.escape(path.name)}</td><td class='small'>{html.escape(str(path.relative_to(self.project_root)))}</td></tr>"
            for path in screenshots_v2[:30]
        )
        content = f"""
<div class="section">
  <h2>Design Preview Lab</h2>
  <div class="grid">
    <div class="card">
      <div class="label">Preview Source</div>
      <div style="margin-top:10px"><a href="/designs/static/index.html">Open static preview index</a></div>
      <div class="small" style="margin-top:8px">{html.escape(str(preview_index.relative_to(self.project_root))) if preview_index else 'Unavailable'}</div>
    </div>
    <div class="card">
      <div class="label">Screenshot Gallery</div>
      <div style="margin-top:10px"><a href="/designs/artifacts/gallery.html">Open gallery</a></div>
      <div class="small" style="margin-top:8px">{html.escape(str(gallery.relative_to(self.project_root))) if gallery and gallery.exists() else 'Unavailable'}</div>
    </div>
    <div class="card">
      <div class="label">Preview Source v2</div>
      <div style="margin-top:10px"><a href="/designs/v2/static/index.html">Open static preview index</a></div>
      <div class="small" style="margin-top:8px">{html.escape(str(preview_v2_index.relative_to(self.project_root))) if preview_v2_index else 'Unavailable'}</div>
    </div>
    <div class="card">
      <div class="label">Screenshot Gallery v2</div>
      <div style="margin-top:10px"><a href="/designs/v2/artifacts/gallery.html">Open gallery</a></div>
      <div class="small" style="margin-top:8px">{html.escape(str(gallery_v2.relative_to(self.project_root))) if gallery_v2 and gallery_v2.exists() else 'Unavailable'}</div>
    </div>
  </div>
</div>
<div class="section">
  <h2>Generated Screenshots v1</h2>
  <table>
    <thead><tr><th>File</th><th>Path</th></tr></thead>
    <tbody>{rows or '<tr><td colspan=\"2\">No screenshots generated yet.</td></tr>'}</tbody>
  </table>
</div>
<div class="section">
  <h2>Generated Screenshots v2</h2>
  <table>
    <thead><tr><th>File</th><th>Path</th></tr></thead>
    <tbody>{rows_v2 or '<tr><td colspan=\"2\">No screenshots generated yet.</td></tr>'}</tbody>
  </table>
</div>
"""
        return self._layout("Design Lab", content)

    def render_run_detail(self, run_id: str) -> bytes:
        runs = discover_runs(self.artifacts_root, limit=500)
        match = next((run for run in runs if run.run_id == run_id), None)
        if match is None:
            return self._layout(
                "Run Not Found",
                f"<div class='card'>No run found for <span class='mono'>{html.escape(run_id)}</span>.</div>",
            )
        summary = json.loads(match.summary_path.read_text(encoding="utf-8"))
        trace = "\n".join(trace_tail(match.trace_path))
        content = f"""
<div class="section">
  <h2>Run Summary</h2>
  <div class="card">
    <div>Status: {_status_pill(match.status)}</div>
    <div class="small mono" style="margin-top:8px">{html.escape(str(match.artifact_dir.relative_to(self.project_root)))}</div>
  </div>
  <pre>{html.escape(json.dumps(summary, ensure_ascii=False, indent=2))}</pre>
</div>
<div class="section">
  <h2>Trace Tail</h2>
  <pre>{html.escape(trace or 'No trace lines available.')}</pre>
</div>
"""
        return self._layout(f"Run {run_id}", content)


def serve(project_root: str | Path, host: str = "127.0.0.1", port: int = 8765) -> None:
    root = Path(project_root).resolve()
    server = GetInfoWebServer((host, port), root)
    server.prewarm_ui_payload()
    print(f"GetInformation UI serving on http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def env_port(default: int = 8765) -> int:
    try:
        return int(os.environ.get("GETINFO_WEBUI_PORT", default))
    except ValueError:
        return default
