from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.collectors.common import trim_text
from getinfo.sources.registry import SourceUniverseService
from getinfo.utils import append_jsonl, load_data, utc_now, write_json


def _digest(*parts: object, size: int = 16) -> str:
    raw = "\n".join("" if part is None else str(part) for part in parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:size]


def _default_priority(domain: dict[str, Any], family: dict[str, Any], defaults: dict[str, Any]) -> str:
    task_type = str(family.get("task_type") or defaults.get("task_type") or "")
    if family.get("priority") or domain.get("priority"):
        return str(family.get("priority") or domain.get("priority"))
    if task_type == "opportunity_search":
        return "p0"
    return str(defaults.get("priority") or "p1")


def _provider_hints(task_type: str, family: dict[str, Any]) -> list[str]:
    configured = family.get("provider_hints")
    if isinstance(configured, list) and configured:
        return [str(item) for item in configured if str(item)]
    mapping = {
        "deadline_opportunity_monitor": ["brave_web", "hn_algolia", "github_repos"],
        "opportunity_search": ["brave_web", "hn_algolia", "github_repos"],
        "paper_lineage_search": ["arxiv_api", "openalex", "github_repos", "brave_web"],
        "lab_strategy_backfill": ["brave_web", "arxiv_api", "openalex", "github_repos"],
        "market_policy_backfill": ["brave_web", "hn_algolia"],
        "methodology_backfill": ["brave_web", "github_repos", "arxiv_api", "hn_algolia"],
        "person_article_backfill": ["brave_web", "github_repos", "arxiv_api", "openalex", "hn_algolia"],
        "source_universe_search": ["brave_web", "hn_algolia"],
    }
    return mapping.get(task_type, ["brave_web", "hn_algolia"])


def _evidence_expectations(task_type: str, family: dict[str, Any]) -> list[str]:
    configured = family.get("evidence_expectations")
    if isinstance(configured, list) and configured:
        return [str(item) for item in configured if str(item)]
    mapping = {
        "deadline_opportunity_monitor": [
            "official_or_direct_program_page",
            "opening_date_or_current_status",
            "deadline_or_application_window",
            "timezone",
            "eligibility",
            "benefit_or_prize",
            "application_steps",
            "action_url",
            "reminder_or_followup_cadence",
        ],
        "opportunity_search": [
            "official_or_direct_program_page",
            "deadline_or_application_window",
            "eligibility",
            "benefit_or_prize",
            "action_url",
        ],
        "paper_lineage_search": [
            "paper_or_preprint",
            "code_or_dataset",
            "benchmark_or_evaluation",
            "author_or_lab_signal",
        ],
        "lab_strategy_backfill": [
            "official_lab_page",
            "recent_papers",
            "talk_or_project_page",
            "people_or_team_signal",
        ],
        "market_policy_backfill": [
            "primary_market_or_policy_source",
            "AI_relevance_chain",
            "time_sensitive_catalyst",
            "counter_evidence",
        ],
        "methodology_backfill": [
            "primary_author_artifact",
            "repo_or_code",
            "method_metric",
            "transferable_workflow",
        ],
        "person_article_backfill": [
            "author_owned_original_article",
            "related_project_or_code",
            "related_paper_or_method_lineage",
            "downstream_expert_reaction",
            "actionable_research_or_build_opportunity",
        ],
    }
    return mapping.get(task_type, ["distinct_sources", "source_url", "summary"])


def _output_routes(task_type: str) -> list[str]:
    if task_type == "deadline_opportunity_monitor":
        return ["opportunity_watch", "calendar_reminder_candidates", "daily_flash", "learning_action_queue", "report_push", "source_discovery"]
    if task_type == "opportunity_search":
        return ["opportunity_watch", "learning_action_queue", "source_discovery"]
    if task_type in {"paper_lineage_search", "lab_strategy_backfill", "methodology_backfill", "person_article_backfill"}:
        return ["topic_backfill", "people_graph", "research_invention", "experiment_blueprints"]
    if task_type == "market_policy_backfill":
        return ["finance_info", "topic_backfill", "forecast_watchlist"]
    return ["topic_backfill", "source_discovery"]


def _build_research_task_spec(
    *,
    domain: dict[str, Any],
    family: dict[str, Any],
    query: str,
    defaults: dict[str, Any],
) -> dict[str, Any]:
    task_type = str(family.get("task_type") or defaults.get("task_type") or "source_universe_search")
    expectations = _evidence_expectations(task_type, family)
    return {
        "schema_version": 1,
        "task_type": task_type,
        "domain_id": domain.get("id"),
        "family_id": family.get("id"),
        "provider_hints": _provider_hints(task_type, family),
        "evidence_expectations": expectations,
        "success_criteria": [
            f"Find evidence for: {item.replace('_', ' ')}" for item in expectations[:5]
        ],
        "output_routes": _output_routes(task_type),
        "claim_layers": ["fact", "commentary", "inference", "forecast"] if task_type == "market_policy_backfill" else ["fact", "commentary", "inference"],
        "followup_policy": {
            "allow_child_tasks": True,
            "queue_public_children": True,
            "private_children_status": "candidate",
            "missing_evidence_creates_followup": True,
        },
        "non_goals": [
            "Do not treat X or private-only evidence as public fact.",
            "Do not stop at a headline; preserve source URLs and route unresolved gaps into exploration tasks.",
        ],
        "query": query,
    }


def _topic_title(topic_id: str) -> str:
    words = topic_id.removeprefix("topic_").replace("_", " ")
    return words[:1].upper() + words[1:]


def _ensure_topic(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    domain: dict[str, Any],
    family: dict[str, Any] | None,
    now: str,
) -> None:
    raw = {
        "source": "source_universe",
        "domain_id": domain.get("id"),
        "family_id": family.get("id") if family else None,
        "rationale": family.get("rationale") if family else domain.get("rationale"),
    }
    conn.execute(
        """
        INSERT INTO research_topics
          (id, title, status, priority, raw_json, created_at, updated_at)
        VALUES (?, ?, 'active', ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          title=COALESCE(research_topics.title, excluded.title),
          priority=COALESCE(research_topics.priority, excluded.priority),
          raw_json=excluded.raw_json,
          updated_at=excluded.updated_at
        """,
        (
            topic_id,
            str(domain.get("title") or _topic_title(topic_id)),
            str(domain.get("priority") or "p1"),
            json.dumps(raw, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )


def _merged_source_payload(
    conn: sqlite3.Connection,
    *,
    source_id: str,
    seed_payload: dict[str, Any],
    source_universe: dict[str, Any],
) -> dict[str, Any]:
    row = conn.execute(
        "SELECT raw_json FROM sources WHERE id = ?",
        (source_id,),
    ).fetchone()
    existing: dict[str, Any] = {}
    if row and row[0]:
        try:
            decoded = json.loads(str(row[0]))
        except (TypeError, json.JSONDecodeError):
            decoded = {}
        if isinstance(decoded, dict):
            existing = decoded
    merged = {
        **seed_payload,
        **existing,
    }
    for key in ("id", "name", "type", "platform", "url", "canonical_url"):
        value = seed_payload.get(key)
        if value not in (None, ""):
            merged[key] = value
    merged["source_universe"] = source_universe
    return merged


def _upsert_seed_source(
    conn: sqlite3.Connection,
    *,
    source: dict[str, Any],
    domain: dict[str, Any],
    family: dict[str, Any],
    defaults: dict[str, Any],
    now: str,
) -> str:
    source_id = str(source["id"])
    payload = _merged_source_payload(
        conn,
        source_id=source_id,
        seed_payload=source,
        source_universe={
            "domain_id": domain.get("id"),
            "family_id": family.get("id"),
            "rationale": domain.get("rationale"),
        },
    )
    conn.execute(
        """
        INSERT INTO sources
          (id, name, type, platform, status, tier, parent_person_id, collector, raw_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
          name=excluded.name,
          type=excluded.type,
          platform=excluded.platform,
          status=CASE
            WHEN sources.status = 'active' THEN sources.status
            ELSE excluded.status
          END,
          tier=COALESCE(sources.tier, excluded.tier),
          parent_person_id=COALESCE(sources.parent_person_id, excluded.parent_person_id),
          collector=COALESCE(sources.collector, excluded.collector),
          raw_json=excluded.raw_json
        """,
        (
            source_id,
            str(source.get("name") or source_id),
            source.get("type") or family.get("source_type") or "source_discovery",
            source.get("platform") or "web",
            source.get("status") or defaults.get("status") or "candidate",
            int(source.get("tier") or family.get("tier") or 2),
            source.get("parent_person_id"),
            source.get("collector") or family.get("collector") or "source_universe_discovery",
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
        ),
    )
    conn.execute(
        """
        INSERT INTO source_health (source_id, updated_at)
        VALUES (?, ?)
        ON CONFLICT(source_id) DO NOTHING
        """,
        (source_id, now),
    )
    return source_id


def _insert_task(
    conn: sqlite3.Connection,
    *,
    topic_id: str,
    domain: dict[str, Any],
    family: dict[str, Any],
    query: str,
    defaults: dict[str, Any],
    now: str,
) -> str:
    task_type = str(family.get("task_type") or defaults.get("task_type") or "source_universe_search")
    privacy_scope = str(family.get("privacy_scope") or domain.get("privacy_scope") or defaults.get("privacy_scope") or "public")
    status = "queued" if family.get("auto_queue") is True and privacy_scope == "public" else "candidate"
    priority = _default_priority(domain, family, defaults)
    task_id = f"source_universe_task_{_digest(topic_id, task_type, query)}"
    payload = {
        "generated_by": "source_universe.plan",
        "domain_id": domain.get("id"),
        "domain_title": domain.get("title"),
        "family_id": family.get("id"),
        "family_title": family.get("title"),
        "seed_source_ids": [str(src.get("id")) for src in family.get("seed_sources", []) if isinstance(src, dict) and src.get("id")],
        "coverage_goal": family.get("coverage_goal") or domain.get("rationale"),
        "research_task_spec": _build_research_task_spec(
            domain=domain,
            family=family,
            query=query,
            defaults=defaults,
        ),
    }
    conn.execute(
        """
        INSERT INTO exploration_tasks
          (id, topic_id, parent_hypothesis_id, task_type, status, priority, privacy_scope,
           query, rationale, task_json, created_at, updated_at)
        VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(topic_id, task_type, query) DO UPDATE SET
          status=CASE
            WHEN exploration_tasks.status IN ('completed', 'running', 'queued') THEN exploration_tasks.status
            ELSE excluded.status
          END,
          priority=excluded.priority,
          privacy_scope=excluded.privacy_scope,
          rationale=excluded.rationale,
          task_json=excluded.task_json,
          updated_at=excluded.updated_at
        """,
        (
            task_id,
            topic_id,
            task_type,
            status,
            priority,
            privacy_scope,
            query,
            trim_text(
                str(family.get("rationale") or domain.get("rationale") or "Generated from the source universe coverage map."),
                700,
            ),
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
            now,
            now,
        ),
    )
    return task_id


def _iter_families(config: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for domain in config.get("domains", []) or []:
        if not isinstance(domain, dict):
            continue
        for family in domain.get("families", []) or []:
            if isinstance(family, dict):
                pairs.append((domain, family))
    return pairs


def plan_source_universe_coverage(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    artifact_dir: Path,
    config_path: str | Path,
    limit_per_family: int = 3,
    domain_ids: tuple[str, ...] = (),
    family_ids: tuple[str, ...] = (),
    dry_run: bool = False,
    governed_config_path: str | Path | None = None,
    governed_object_root: str | Path | None = None,
) -> dict[str, Any]:
    """Turn the broad research-institute source universe into actionable backlog.

    This stage is intentionally not a crawler. It keeps the system from
    confusing a few current feeds with "reading the world" by materializing
    explicit exploration tasks and seed source candidates across research,
    finance/policy, developer opportunities, communities, people, and methods.
    """

    config_file = Path(config_path).resolve()
    if governed_config_path is None and config_file.name == "source-universe.yaml":
        adjacent_v2 = config_file.with_name("source-universe-v2.yaml")
        if adjacent_v2.exists():
            governed_config_path = adjacent_v2
    config = load_data(config_path)
    defaults = config.get("defaults") if isinstance(config.get("defaults"), dict) else {}
    now = utc_now()
    trace_path = artifact_dir / "source-universe.jsonl"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    requested_domains = {str(item) for item in domain_ids if str(item)}
    requested_families = {str(item) for item in family_ids if str(item)}
    family_pairs = [
        (domain, family)
        for domain, family in _iter_families(config)
        if (not requested_domains or str(domain.get("id") or "") in requested_domains)
        and (not requested_families or str(family.get("id") or "") in requested_families)
    ]
    domain_count = len(
        {str(domain.get("id") or "") for domain, _family in family_pairs}
    )
    source_ids: list[str] = []
    task_ids: list[str] = []
    topic_ids: list[str] = []
    family_summaries: list[dict[str, Any]] = []

    for domain, family in family_pairs:
        domain_topics = [str(t) for t in domain.get("topic_ids", []) or [] if str(t)]
        family_topics = [str(t) for t in family.get("topic_ids", []) or [] if str(t)]
        topics = list(dict.fromkeys(family_topics + domain_topics)) or ["topic_research_workflow"]
        primary_topic = topics[0]
        topic_ids.extend(topics)
        queries = [str(q).strip() for q in family.get("queries", []) or [] if str(q).strip()]
        selected_queries = queries[: max(0, limit_per_family)]
        seed_sources = [s for s in family.get("seed_sources", []) or [] if isinstance(s, dict) and s.get("id")]
        if not dry_run:
            for topic_id in topics:
                _ensure_topic(conn, topic_id=topic_id, domain=domain, family=family, now=now)
            for source in seed_sources:
                source_ids.append(
                    _upsert_seed_source(
                        conn,
                        source=source,
                        domain=domain,
                        family=family,
                        defaults=defaults,
                        now=now,
                    )
                )
            for query in selected_queries:
                task_ids.append(
                    _insert_task(
                        conn,
                        topic_id=primary_topic,
                        domain=domain,
                        family=family,
                        query=query,
                        defaults=defaults,
                        now=now,
                    )
                )
        family_summary = {
            "domain_id": domain.get("id"),
            "family_id": family.get("id"),
            "primary_topic_id": primary_topic,
            "query_count": len(selected_queries),
            "seed_source_count": len(seed_sources),
        }
        family_summaries.append(family_summary)
        append_jsonl(trace_path, {"event": "source_universe.family_planned", **family_summary, "dry_run": dry_run, "at": now})

    if not dry_run:
        conn.commit()

    result = {
        "status": "pass",
        "run_id": run_id,
        "dry_run": dry_run,
        "domain_ids": sorted(requested_domains),
        "family_ids": sorted(requested_families),
        "domain_count": domain_count,
        "family_count": len(family_pairs),
        "topic_count": len(set(topic_ids)),
        "seed_source_count": len(set(source_ids)) if not dry_run else sum(item["seed_source_count"] for item in family_summaries),
        "exploration_task_count": len(set(task_ids)) if not dry_run else sum(item["query_count"] for item in family_summaries),
        "families": family_summaries,
    }
    if (
        not dry_run
        and governed_config_path is not None
        and not requested_domains
        and not requested_families
    ):
        repo_root = config_file.parents[1]
        service = SourceUniverseService.from_repo_config(
            conn,
            dialect="sqlite",
            object_root=(
                governed_object_root
                or artifact_dir.parent.parent / "source-objects"
            ),
            repo_root=repo_root,
        )
        result["governed_seed"] = service.seed_from_config(
            governed_config_path,
            repo_root=repo_root,
        )
        if result["governed_seed"].get("status") != "pass":
            result["status"] = "partial"
    write_json(artifact_dir / "source-universe-coverage.json", result)
    append_jsonl(trace_path, {"event": "source_universe.completed", **result, "at": now})
    return result
