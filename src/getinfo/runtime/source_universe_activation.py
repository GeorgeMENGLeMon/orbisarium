from __future__ import annotations

import json
import sqlite3
import hashlib
from pathlib import Path
from typing import Any

from getinfo.intelligence.exploration_scheduler import schedule_exploration_backlog
from getinfo.intelligence.source_universe import plan_source_universe_coverage
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.state import runtime_state_db_path
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import load_data, utc_now, write_json


OPPORTUNITY_TASK_TYPES = {"opportunity_search", "deadline_opportunity_monitor"}


def _stamp(value: str) -> str:
    return value.replace("-", "").replace(":", "").replace("+00:00", "Z").replace(".", "")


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


def _source_universe_task_rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    rows = conn.execute(
        """
        SELECT id, task_type, status, priority, privacy_scope, query, task_json
        FROM exploration_tasks
        ORDER BY created_at ASC, id ASC
        """
    ).fetchall()
    return [
        row
        for row in rows
        if _loads(row["task_json"]).get("generated_by") == "source_universe.plan"
    ]


def _activation_summary(conn: sqlite3.Connection) -> dict[str, Any]:
    rows = _source_universe_task_rows(conn)
    spec_rows = []
    opportunity_rows = []
    public_rows = []
    private_rows = []
    queued_public_rows = []
    queued_private_rows = []
    completed_public_rows = []
    completed_private_rows = []
    p0_opportunity_rows = []
    for row in rows:
        payload = _loads(row["task_json"])
        spec = payload.get("research_task_spec") if isinstance(payload.get("research_task_spec"), dict) else {}
        if spec:
            spec_rows.append(row)
        if row["task_type"] in OPPORTUNITY_TASK_TYPES:
            opportunity_rows.append(row)
            if row["priority"] == "p0":
                p0_opportunity_rows.append(row)
        if row["privacy_scope"] == "public":
            public_rows.append(row)
            if row["status"] == "queued":
                queued_public_rows.append(row)
            if row["status"] == "completed":
                completed_public_rows.append(row)
        else:
            private_rows.append(row)
            if row["status"] == "queued":
                queued_private_rows.append(row)
            if row["status"] == "completed":
                completed_private_rows.append(row)
    return {
        "sourceUniverseTaskCount": len(rows),
        "taskSpecCount": len(spec_rows),
        "publicTaskCount": len(public_rows),
        "privateTaskCount": len(private_rows),
        "queuedPublicTaskCount": len(queued_public_rows),
        "queuedPrivateTaskCount": len(queued_private_rows),
        "completedPublicTaskCount": len(completed_public_rows),
        "completedPrivateTaskCount": len(completed_private_rows),
        "candidateTaskCount": sum(1 for row in rows if row["status"] == "candidate"),
        "queuedTaskCount": sum(1 for row in rows if row["status"] == "queued"),
        "completedTaskCount": sum(1 for row in rows if row["status"] == "completed"),
        "opportunityTaskCount": len(opportunity_rows),
        "p0OpportunityTaskCount": len(p0_opportunity_rows),
        "sampleTasks": [
            {
                "id": row["id"],
                "taskType": row["task_type"],
                "status": row["status"],
                "priority": row["priority"],
                "privacyScope": row["privacy_scope"],
                "query": row["query"],
                "providerHints": (
                    _loads(row["task_json"])
                    .get("research_task_spec", {})
                    .get("provider_hints", [])
                ),
            }
            for row in rows[:8]
        ],
    }


def _iter_seed_sources(config: dict[str, Any]) -> list[dict[str, Any]]:
    seeds: list[dict[str, Any]] = []
    for domain in config.get("domains", []) or []:
        if not isinstance(domain, dict):
            continue
        for family in domain.get("families", []) or []:
            if not isinstance(family, dict):
                continue
            for source in family.get("seed_sources", []) or []:
                if not isinstance(source, dict) or not source.get("id"):
                    continue
                seeds.append(
                    {
                        **source,
                        "domain_id": domain.get("id"),
                        "domain_title": domain.get("title"),
                        "family_id": family.get("id"),
                        "family_title": family.get("title"),
                        "task_type": family.get("task_type") or config.get("defaults", {}).get("task_type"),
                    }
                )
    return seeds


def _source_registry_gap(
    *,
    source_universe_config_path: Path,
    sources_registry_path: Path,
    limit: int = 40,
) -> dict[str, Any]:
    universe = load_data(source_universe_config_path)
    seeds = _iter_seed_sources(universe if isinstance(universe, dict) else {})
    seed_by_id = {str(seed["id"]): seed for seed in seeds}
    registry_ids: set[str] = set()
    registry_status_by_id: dict[str, str] = {}
    if sources_registry_path.exists():
        registry = load_data(sources_registry_path)
        for source in registry.get("sources", []) or []:
            if not isinstance(source, dict) or not source.get("id"):
                continue
            source_id = str(source["id"])
            registry_ids.add(source_id)
            registry_status_by_id[source_id] = str(source.get("status") or "")
    missing_ids = sorted(set(seed_by_id) - registry_ids)
    missing = [
        {
            "id": source_id,
            "name": str(seed_by_id[source_id].get("name") or source_id),
            "type": str(seed_by_id[source_id].get("type") or ""),
            "platform": str(seed_by_id[source_id].get("platform") or ""),
            "url": str(seed_by_id[source_id].get("url") or ""),
            "domainId": str(seed_by_id[source_id].get("domain_id") or ""),
            "familyId": str(seed_by_id[source_id].get("family_id") or ""),
            "taskType": str(seed_by_id[source_id].get("task_type") or ""),
        }
        for source_id in missing_ids[:limit]
    ]
    opportunity_missing = [
        item
        for item in missing
        if item["taskType"] in OPPORTUNITY_TASK_TYPES
        or item["domainId"] == "domain_developer_opportunities"
    ]
    return {
        "status": "pass",
        "sourceUniverseConfigPath": str(source_universe_config_path),
        "sourcesRegistryPath": str(sources_registry_path),
        "seedSourceCount": len(seed_by_id),
        "registrySourceCount": len(registry_ids),
        "missingRegistrySourceCount": len(missing_ids),
        "reportedMissingSourceCount": len(missing),
        "opportunityMissingSourceCount": len(opportunity_missing),
        "missingSources": missing,
        "registryStatusById": {key: registry_status_by_id[key] for key in sorted(registry_status_by_id) if key in seed_by_id},
        "proposal": {
            "type": "source_registry_promotion_proposal",
            "status": "candidate",
            "reason": "Source-universe seed sources are runtime-materialized but not all are durable repo registry entries.",
            "recommendedAction": "Review missingSources and promote high-trust official/direct sources into config/sources-registry.yaml.",
        },
    }


def _registry_priority(source: dict[str, Any]) -> str:
    domain = str(source.get("domainId") or "")
    task_type = str(source.get("taskType") or "")
    source_type = str(source.get("type") or "")
    url = str(source.get("url") or "")
    if domain in {"domain_developer_opportunities", "domain_policy_finance"}:
        return "p0"
    if task_type in OPPORTUNITY_TASK_TYPES:
        return "p0"
    if any(marker in url for marker in ("openai.com", "anthropic.com", "deepmind.google", "developer.apple.com")):
        return "p0"
    if source_type in {"official_blog", "official_docs", "research_lab", "government_policy", "developer_events"}:
        return "p1"
    return "p2"


def _candidate_registry_entry(source: dict[str, Any]) -> dict[str, Any]:
    source_type = str(source.get("type") or "web")
    platform = str(source.get("platform") or "web")
    family_id = str(source.get("familyId") or "")
    domain_id = str(source.get("domainId") or "")
    return {
        "id": str(source.get("id") or ""),
        "name": str(source.get("name") or source.get("id") or ""),
        "type": source_type,
        "platform": platform,
        "url": str(source.get("url") or ""),
        "status": "candidate",
        "tier": _registry_priority(source),
        "privacy_scope": "public",
        "collector": "source_coverage",
        "branches": ["opportunity_watch"] if source.get("taskType") in OPPORTUNITY_TASK_TYPES else ["research_intelligence"],
        "tags": [tag for tag in [domain_id, family_id, str(source.get("taskType") or "")] if tag],
        "promotion_note_required": True,
        "provenance": {
            "generated_by": "source_universe_registry_gap",
            "domain_id": domain_id,
            "family_id": family_id,
            "task_type": str(source.get("taskType") or ""),
        },
    }


def _write_source_registry_promotion_proposal(
    *,
    profile_name: str,
    repo: Path,
    db_path: Path | None,
    deployment_dir: Path,
    gap: dict[str, Any],
    created_at: str,
    safe_stamp: str,
    max_entries: int = 40,
) -> dict[str, Any]:
    missing = gap.get("missingSources") if isinstance(gap.get("missingSources"), list) else []
    if not missing:
        return {
            "status": "skipped_no_missing_sources",
            "proposalCount": 0,
            "proposalPath": "",
        }

    candidates = [_candidate_registry_entry(source) for source in missing[:max_entries] if isinstance(source, dict)]
    priority_counts: dict[str, int] = {}
    for candidate in candidates:
        priority = str(candidate.get("tier") or "p2")
        priority_counts[priority] = priority_counts.get(priority, 0) + 1
    proposal_id = f"source_registry_promotion_{_digest(created_at, [item.get('id') for item in candidates])}"
    proposal = {
        "schemaVersion": 1,
        "status": "proposal",
        "targetType": "source_registry_entries",
        "proposalId": proposal_id,
        "createdAt": created_at,
        "repo": str(repo),
        "profile": profile_name,
        "requiresHumanApproval": True,
        "activationAllowed": False,
        "productionMutationAllowed": False,
        "allowedActions": [
            "review_candidate_sources",
            "verify_source_urls",
            "add_regression_fixture",
            "apply_candidate_entries_to_config_sources_registry_after_approval",
            "run_source_coverage_smoke_for_promoted_sources",
        ],
        "forbiddenActions": [
            "activate_source_without_review",
            "store_private_login_state_on_vps",
            "delete_existing_sources",
            "modify_provider_secrets",
            "treat_x_or_private_only_evidence_as_public_fact",
        ],
        "summary": {
            "missingRegistrySourceCount": int(gap.get("missingRegistrySourceCount") or len(missing)),
            "reportedMissingSourceCount": len(missing),
            "candidateEntryCount": len(candidates),
            "opportunityMissingSourceCount": int(gap.get("opportunityMissingSourceCount") or 0),
            "priorityCounts": priority_counts,
        },
        "candidateEntries": candidates,
        "reviewChecklist": [
            "Prefer official/direct/person-owned/lab-owned sources before commentary mirrors.",
            "Keep new entries in candidate/probation until source health and adoption are visible.",
            "Verify terms, privacy scope, and whether the source needs Mac-local login before promotion.",
            "After approval, run source coverage and document grounding smoke tests before relying on the source in reports.",
        ],
        "evidence": {
            "sourceUniverseConfigPath": str(gap.get("sourceUniverseConfigPath") or ""),
            "sourcesRegistryPath": str(gap.get("sourcesRegistryPath") or ""),
            "gapArtifactKind": "source-universe-registry-gap",
            "missingSources": missing[:max_entries],
        },
    }
    out_dir = deployment_dir.parent / "evolution" / "source-registry-promotions"
    out_dir.mkdir(parents=True, exist_ok=True)
    proposal_path = out_dir / f"{proposal_id}-{safe_stamp}.json"
    write_json(proposal_path, proposal)
    note_written = _insert_promotion_note(
        db_path=db_path,
        note_id=f"promotion_note_{_digest(proposal_id, created_at)}",
        target_type="source_registry_entries",
        target_id=proposal_id,
        note_md=(
            "## Source registry promotion proposal\n\n"
            f"Candidate entries: `{len(candidates)}`\n\n"
            f"Proposal artifact: `{proposal_path}`\n\n"
            "This is proposal-first. Review and verify sources before editing config/sources-registry.yaml."
        ),
        created_at=created_at,
    )
    return {
        "status": "proposal_created",
        "proposalCount": 1,
        "proposalId": proposal_id,
        "proposalPath": str(proposal_path),
        "candidateEntryCount": len(candidates),
        "priorityCounts": priority_counts,
        "promotionNoteWritten": note_written,
    }


def _insert_promotion_note(
    *,
    db_path: Path | None,
    note_id: str,
    target_type: str,
    target_id: str,
    note_md: str,
    created_at: str,
) -> bool:
    if db_path is None or not db_path.exists():
        return False
    try:
        init_sqlite(db_path)
        with sqlite3.connect(db_path) as conn:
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
            conn.commit()
    except sqlite3.Error:
        return False
    return True


def run_source_universe_activation(
    *,
    repo_root: str | Path,
    profile_name: str | None = None,
    config_path: str | Path | None = None,
    run_id: str | None = None,
    timestamp: str | None = None,
    limit_per_family: int = 3,
    schedule_limit: int = 40,
    budget_points: int = 16,
    execute_private: bool = False,
) -> dict[str, Any]:
    """Materialize the broad source universe and queue public exploration work.

    This is a deployment/runtime acceptance slice, not a crawler. It proves that
    the system can turn broad source coverage policy into durable exploration
    tasks that the deep-research loop can consume on any machine.
    """

    repo = Path(repo_root).expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, repo_root=repo)
    created_at = timestamp or utc_now()
    safe_stamp = _stamp(created_at)
    effective_run_id = run_id or f"source_universe_activation_{safe_stamp}"
    db_path = runtime_state_db_path(profile)
    if db_path is None:
        raise RuntimeError("Runtime state DB is disabled; source universe activation needs durable runtime state.")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    init_sqlite(db_path)

    effective_config = Path(config_path) if config_path is not None else repo / "config" / "source-universe.yaml"
    if not effective_config.is_absolute():
        effective_config = repo / effective_config
    run_artifact_dir = profile.paths["artifacts"] / created_at[:10] / effective_run_id
    deployment_dir = profile.paths["home"] / "artifacts" / "deployment"
    run_artifact_dir.mkdir(parents=True, exist_ok=True)
    deployment_dir.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        plan = plan_source_universe_coverage(
            conn,
            run_id=effective_run_id,
            artifact_dir=run_artifact_dir,
            config_path=effective_config,
            limit_per_family=limit_per_family,
        )
        schedule = schedule_exploration_backlog(
            conn,
            run_id=effective_run_id,
            artifact_dir=run_artifact_dir,
            budget_points=budget_points,
            limit=schedule_limit,
            execute_private=execute_private,
            generated_by="source_universe.plan",
        )
        summary = _activation_summary(conn)
    registry_gap = _source_registry_gap(
        source_universe_config_path=effective_config,
        sources_registry_path=repo / "config" / "sources-registry.yaml",
    )
    registry_promotion = _write_source_registry_promotion_proposal(
        profile_name=profile.name,
        repo=repo,
        db_path=db_path,
        deployment_dir=deployment_dir,
        gap=registry_gap,
        created_at=created_at,
        safe_stamp=safe_stamp,
    )

    checks = {
        "runtime_db_available": db_path.exists(),
        "planned_tasks": int(plan.get("exploration_task_count") or 0) >= 1,
        "task_specs_present": summary["taskSpecCount"] >= summary["sourceUniverseTaskCount"] > 0,
        "public_tasks_queued": (summary["queuedPublicTaskCount"] + summary["completedPublicTaskCount"]) >= 1,
        "opportunity_tasks_prioritized": (
            summary["opportunityTaskCount"] == 0
            or summary["p0OpportunityTaskCount"] >= 1
        ),
        "private_tasks_not_auto_queued": summary["queuedPrivateTaskCount"] == 0,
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
        "configPath": str(effective_config),
        "runArtifactDir": str(run_artifact_dir),
        "plan": plan,
        "schedule": schedule,
        "summary": summary,
        "sourceRegistryGap": registry_gap,
        "sourceRegistryPromotion": registry_promotion,
        "checks": checks,
    }
    artifact_path = deployment_dir / f"source-universe-activation-{safe_stamp}.json"
    gap_artifact_path = deployment_dir / f"source-universe-registry-gap-{safe_stamp}.json"
    result["artifactPath"] = str(artifact_path)
    result["sourceRegistryGapArtifactPath"] = str(gap_artifact_path)
    result["sourceRegistryPromotionArtifactPath"] = str(registry_promotion.get("proposalPath") or "")
    write_json(gap_artifact_path, registry_gap)
    write_json(artifact_path, result)
    return result
