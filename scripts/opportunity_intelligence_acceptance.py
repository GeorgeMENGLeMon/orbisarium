#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from getinfo.collectors.common import ensure_runtime_source, insert_raw_normalized_event
from getinfo.collectors.source_coverage import _extract_opportunity_metadata, _topic_ids_for_source
from getinfo.intelligence.source_universe import plan_source_universe_coverage
from getinfo.intelligence.opportunity_events import (
    audit_opportunity_events,
    expand_opportunity_events,
)
from getinfo.ranking.candidate_queue import build_candidate_queue
from getinfo.ranking.ranker import score_candidates
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now, write_json


def _stamp(value: str) -> str:
    return value.replace("-", "").replace(":", "").replace("+00:00", "Z").replace(".", "")


def _load_json(value: object) -> dict[str, object]:
    if not isinstance(value, str) or not value:
        return {}
    try:
        loaded = json.loads(value)
    except Exception:
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _source_universe_opportunity_checks(conn: sqlite3.Connection, *, repo_root: Path, artifact_dir: Path) -> dict[str, object]:
    expected_families = {
        "student_competitions_grants",
        "ai_tooling_free_credits",
        "open_source_contributor_programs",
        "research_fellowships_residencies",
        "benchmark_challenge_trackers",
        "ai_startup_cloud_credit_programs",
        "student_scholarships_mobility_and_research_visits",
    }
    expected_sources = {
        "src_apple_swift_student_challenge",
        "src_google_summer_of_code",
        "src_google_phd_fellowship",
        "src_neurips_competitions",
        "src_google_cloud_ai_startup",
        "src_csc_scholarship",
        "src_github_student_pack",
    }
    plan = plan_source_universe_coverage(
        conn,
        run_id="opportunity_intelligence_source_universe_acceptance",
        artifact_dir=artifact_dir,
        config_path=repo_root / "config" / "source-universe.yaml",
        limit_per_family=1,
    )
    rows = conn.execute(
        """
        SELECT task_type, status, priority, query, task_json
        FROM exploration_tasks
        WHERE task_type IN ('deadline_opportunity_monitor', 'opportunity_search')
          AND task_json LIKE '%"generated_by": "source_universe.plan"%'
        """
    ).fetchall()
    source_rows = conn.execute(
        """
        SELECT id, type, platform, raw_json
        FROM sources
        WHERE raw_json LIKE '%"source_universe"%'
        """
    ).fetchall()
    family_ids: set[str] = set()
    queued_family_ids: set[str] = set()
    provider_hints: set[str] = set()
    route_counts: dict[str, int] = {}
    expectation_counts: dict[str, int] = {}
    family_summaries: list[dict[str, object]] = []
    missing_spec_tasks: list[str] = []
    for row in rows:
        payload = _load_json(row["task_json"])
        spec = payload.get("research_task_spec") if isinstance(payload.get("research_task_spec"), dict) else {}
        family_id = str(payload.get("family_id") or spec.get("family_id") or "unknown")
        family_ids.add(family_id)
        if row["status"] == "queued":
            queued_family_ids.add(family_id)
        routes = [str(item) for item in spec.get("output_routes", []) if item] if isinstance(spec.get("output_routes"), list) else []
        expectations = (
            [str(item) for item in spec.get("evidence_expectations", []) if item]
            if isinstance(spec.get("evidence_expectations"), list)
            else []
        )
        providers = [str(item) for item in spec.get("provider_hints", []) if item] if isinstance(spec.get("provider_hints"), list) else []
        for route in routes:
            route_counts[route] = route_counts.get(route, 0) + 1
        for expectation in expectations:
            expectation_counts[expectation] = expectation_counts.get(expectation, 0) + 1
        provider_hints.update(providers)
        if not {"opportunity_watch", "learning_action_queue"}.issubset(set(routes)):
            missing_spec_tasks.append(str(row["query"]))
        if not {"deadline_or_application_window", "eligibility", "benefit_or_prize", "action_url"}.issubset(set(expectations)):
            missing_spec_tasks.append(str(row["query"]))
        family_summaries.append(
            {
                "familyId": family_id,
                "status": row["status"],
                "priority": row["priority"],
                "query": row["query"],
                "providerHints": providers,
                "evidenceExpectations": expectations,
                "outputRoutes": routes,
            }
        )
    source_ids = {str(row["id"]) for row in source_rows}
    checks = {
        "source_universe_plan_passed": plan.get("status") == "pass",
        "developer_opportunity_families_present": expected_families.issubset(family_ids),
        "developer_opportunity_seed_sources_present": expected_sources.issubset(source_ids),
        "opportunity_tasks_route_to_watch_and_actions": not missing_spec_tasks,
        "opportunity_tasks_have_search_providers": {"brave_web", "hn_algolia", "github_repos"}.intersection(provider_hints) == {"brave_web", "hn_algolia", "github_repos"},
        "opportunity_tasks_are_prioritized": bool(rows) and all(str(row["priority"] or "").lower() in {"p0", "p1"} for row in rows),
    }
    return {
        "status": "pass" if all(checks.values()) else "fail",
        "checks": checks,
        "plan": {
            "status": plan.get("status"),
            "domainCount": plan.get("domain_count"),
            "familyCount": plan.get("family_count"),
            "seedSourceCount": plan.get("seed_source_count"),
            "explorationTaskCount": plan.get("exploration_task_count"),
        },
        "expectedFamilies": sorted(expected_families),
        "presentFamilies": sorted(family_ids),
        "queuedFamilies": sorted(queued_family_ids),
        "missingFamilies": sorted(expected_families - family_ids),
        "expectedSeedSources": sorted(expected_sources),
        "presentSeedSources": sorted(source_ids & expected_sources),
        "missingSeedSources": sorted(expected_sources - source_ids),
        "providerHints": sorted(provider_hints),
        "routeCounts": route_counts,
        "expectationCounts": expectation_counts,
        "familySummaries": sorted(family_summaries, key=lambda item: str(item["familyId"])),
        "missingSpecTasks": missing_spec_tasks,
    }


def run_acceptance(*, repo_root: Path, profile_name: str | None = None) -> dict[str, object]:
    profile = resolve_runtime_profile(profile_name=profile_name, repo_root=repo_root)
    created_at = utc_now()
    artifact_dir = profile.paths["home"] / "artifacts" / "deployment"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    db_path = artifact_dir / f"opportunity-intelligence-acceptance-{_stamp(created_at)}.sqlite"
    init_sqlite(db_path)
    deadline = datetime.now(UTC) + timedelta(days=90)
    deadline_text = deadline.strftime("%B %d, %Y at 23:59 UTC")
    item = {
        "title": "AI Student Developer Challenge offers cloud credits",
        "url": "https://example.com/student-ai-challenge",
        "summary": (
            f"Applications are now open for university students. Apply by {deadline_text} "
            "to receive cloud credits, workshops, and prize opportunities for AI agent projects."
        ),
        "raw": {
            "excerpt": (
                "The challenge is for students and developers building AI tools. "
                "Participants can register, submit a project, and receive credits."
            )
        },
        "fetch_method": "acceptance_fixture",
    }
    source_type = "developer_events"
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        ensure_runtime_source(
            conn,
            source_id="src_acceptance_student_ai_challenge",
            name="Acceptance Student AI Challenge",
            source_type=source_type,
            platform="web",
            collector="event_page",
            status="candidate",
            tier=2,
            raw={"url": item["url"]},
        )
        opportunity = _extract_opportunity_metadata(source_type, item) or {}
        opportunity.update(
            {
                "organizer": "Acceptance AI Lab",
                "event_type": "student_competition",
                "official_url": item["url"],
                "action_url": item["url"] + "/apply",
                "deadline_at": deadline.replace(hour=23, minute=59, second=0, microsecond=0).isoformat(),
                "deadline_timezone": "UTC",
                "eligibility_rules": {
                    "student_required": True,
                    "allowed_regions": ["global"],
                },
                "deliverables": ["student verification", "AI agent project submission"],
            }
        )
        normalized = {
            "title": item["title"],
            "summary": item["summary"],
            "section": "opportunity_watch" if opportunity else "developer_platform",
            "priority": "p1",
            "commentary_source": False,
            "topic_ids": list(
                dict.fromkeys(_topic_ids_for_source(source_type, f"{item['title']} {item['summary']}") + ["topic_developer_opportunities"])
            ),
            "published_at": "2026-06-17T00:00:00Z",
            "fingerprint": item["url"],
            "opportunity": opportunity,
        }
        raw_event_id, normalized_event_id = insert_raw_normalized_event(
            conn,
            source_id="src_acceptance_student_ai_challenge",
            url=item["url"],
            title=item["title"],
            normalized=normalized,
            raw_payload={"source": "acceptance_fixture", "item": item},
            provenance={
                "collector": "opportunity_intelligence_acceptance",
                "source_type": source_type,
                "opportunity_intelligence": bool(opportunity),
            },
            canonical_url=item["url"],
            event_key=item["url"],
        )
        source_document_id = f"doc_{normalized_event_id}"
        source_text = (
            "Acceptance AI Lab opens its student developer challenge worldwide. "
            "Applicants must provide student verification and an AI agent project submission. "
            f"The official deadline is {deadline_text}."
        )
        conn.execute(
            """
            INSERT INTO source_documents
              (id, normalized_event_id, raw_event_id, source_url, title, source_type,
               privacy_scope, license_status, extraction_method, raw_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'developer_events', 'public', 'public_reference',
                    'acceptance_fixture', '{}', ?, ?)
            """,
            (
                source_document_id,
                normalized_event_id,
                raw_event_id,
                item["url"],
                item["title"],
                created_at,
                created_at,
            ),
        )
        conn.execute(
            """
            INSERT INTO document_chunks
              (id, document_id, chunk_index, block_ids_json, text, char_count,
               content_hash, raw_json, created_at)
            VALUES (?, ?, 0, '[]', ?, ?, 'acceptance_opportunity_hash', '{}', ?)
            """,
            (
                f"chunk_{normalized_event_id}",
                source_document_id,
                source_text,
                len(source_text),
                created_at,
            ),
        )
        conn.commit()
        lifecycle = expand_opportunity_events(
            conn,
            run_id="opportunity_intelligence_acceptance",
            artifact_dir=artifact_dir / "opportunity-lifecycle-acceptance",
            profile_path=repo_root / "config/personal-opportunity-profile.yaml",
            ai_mode="deterministic",
            now=datetime.now(UTC),
        )
        lifecycle_quality = audit_opportunity_events(
            conn,
            run_id="opportunity_intelligence_acceptance",
            artifact_dir=artifact_dir / "opportunity-lifecycle-acceptance",
        )
        build_candidate_queue(conn)
        score_candidates(conn, run_id="opportunity_intelligence_acceptance")
        source_universe = _source_universe_opportunity_checks(conn, repo_root=repo_root, artifact_dir=artifact_dir)
        row = conn.execute(
            """
            SELECT ss.features_json, ss.final_score, ss.status
            FROM signal_scores ss
            JOIN candidate_items ci ON ci.id = ss.candidate_id
            WHERE ci.ref_type = 'normalized_event'
            LIMIT 1
            """
        ).fetchone()
        features = json.loads(row["features_json"]) if row else {}
        final_score = float(row["final_score"]) if row else 0.0
        score_status = str(row["status"]) if row else "missing"
        lifecycle_row = conn.execute(
            """
            SELECT
              oe.verification_status,
              oe.lifecycle_status,
              om.eligibility_status,
              om.fit_score,
              ot.status AS tracker_status,
              (SELECT COUNT(*) FROM opportunity_preparation_steps ps WHERE ps.event_id = oe.id) AS preparation_count,
              (SELECT COUNT(*) FROM opportunity_reminders reminder WHERE reminder.event_id = oe.id AND reminder.status = 'scheduled') AS reminder_count
            FROM opportunity_events oe
            LEFT JOIN opportunity_matches om ON om.event_id = oe.id
            LEFT JOIN opportunity_trackers ot ON ot.event_id = oe.id
            LIMIT 1
            """
        ).fetchone()
    checks = {
        "opportunity_detected": bool(opportunity.get("is_opportunity")),
        "student_eligibility": "students" in opportunity.get("eligibility", []),
        "credits_benefit": "credits" in opportunity.get("benefits", []),
        "deadline_text_present": bool(opportunity.get("deadline_text")),
        "actionability_high": float(features.get("actionability") or 0) >= 0.66,
        "not_rejected_by_ranker": score_status != "rejected",
        "shortlisted_by_ranker": score_status in {"shortlisted", "accepted"},
        "source_universe_opportunity_coverage": source_universe["status"] == "pass",
        "concrete_event_created": int(lifecycle.get("event_count") or 0) >= 1,
        "deadline_verified": bool(lifecycle_row and lifecycle_row["verification_status"] == "verified"),
        "personal_match_created": bool(
            lifecycle_row
            and lifecycle_row["eligibility_status"] in {"eligible", "unknown"}
            and float(lifecycle_row["fit_score"] or 0) > 0
        ),
        "preparation_route_created": bool(
            lifecycle_row and int(lifecycle_row["preparation_count"] or 0) >= 6
        ),
        "deadline_reminders_scheduled": bool(
            lifecycle_row and int(lifecycle_row["reminder_count"] or 0) >= 1
        ),
        "automatic_tracker_active": bool(
            lifecycle_row and lifecycle_row["tracker_status"] == "active"
        ),
        "opportunity_quality_gate": lifecycle_quality["status"] == "pass",
    }
    status = "pass" if all(checks.values()) else "fail"
    result = {
        "schemaVersion": 1,
        "status": status,
        "createdAt": created_at,
        "profile": profile.name,
        "repo": str(repo_root),
        "dbPath": str(db_path),
        "checks": checks,
        "opportunity": opportunity,
        "sourceUniverseOpportunityCoverage": source_universe,
        "opportunityLifecycle": lifecycle,
        "opportunityLifecycleQuality": lifecycle_quality,
        "features": features,
        "finalScore": final_score,
        "scoreStatus": score_status,
    }
    artifact_path = artifact_dir / f"opportunity-intelligence-acceptance-{_stamp(created_at)}.json"
    result["artifactPath"] = str(artifact_path)
    write_json(artifact_path, result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate opportunity intelligence extraction and ranking.")
    parser.add_argument("--repo-root", default=str(ROOT))
    parser.add_argument("--profile", default=None)
    args = parser.parse_args()
    result = run_acceptance(repo_root=Path(args.repo_root).expanduser().resolve(), profile_name=args.profile)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
