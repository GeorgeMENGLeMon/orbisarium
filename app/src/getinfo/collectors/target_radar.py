from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from getinfo.collectors.papers import (
    collect_paper_sources,
    quarantine_mismatched_exact_paper_events,
)
from getinfo.collectors.source_coverage import (
    collect_source_coverage,
    quarantine_rejected_source_coverage_events,
)
from getinfo.collectors.x_sources import collect_x_sources
from getinfo.utils import write_json


X_SOURCE_TYPES = ("personal_x",)
PAPER_SOURCE_TYPES = (
    "paper_index",
    "paper_author_watch",
    "paper",
    "google_scholar",
)


def _empty_lane(collector: str) -> dict[str, Any]:
    return {
        "status": "pass",
        "collector": collector,
        "source_ids": [],
        "source_count": 0,
        "event_count": 0,
        "failed_source_count": 0,
        "reason": "no_target_sources",
    }


def _target_source_rows(connection: sqlite3.Connection) -> list[sqlite3.Row]:
    connection.row_factory = sqlite3.Row
    return connection.execute(
        """
        SELECT DISTINCT source.id, source.type
        FROM sources source
        LEFT JOIN entity_profiles_v2 person_profile
          ON person_profile.entity_id=source.parent_person_id
         AND person_profile.entity_type='person'
        WHERE source.status IN ('candidate', 'probation', 'active')
          AND (
            person_profile.entity_id IS NOT NULL
            OR json_extract(source.raw_json, '$.target_radar') = 1
          )
        ORDER BY source.type, source.id
        """
    ).fetchall()


def quality_gate_target_radar_events(
    connection: sqlite3.Connection,
    *,
    run_id: str | None = None,
) -> dict[str, Any]:
    rejected_pages = quarantine_rejected_source_coverage_events(
        connection,
        run_id=run_id,
    )
    exact_papers = quarantine_mismatched_exact_paper_events(connection)
    passed = all(
        str(result.get("status") or "").lower() in {"pass", "passed"}
        for result in (rejected_pages, exact_papers)
    )
    return {
        "status": "pass" if passed else "fail",
        "run_id": run_id,
        "quarantined_event_count": int(
            rejected_pages.get("quarantined_event_count") or 0
        )
        + int(exact_papers.get("quarantined_event_count") or 0),
        "successful_rejected_receipt_count_after": int(
            rejected_pages.get("successful_rejected_receipt_count_after") or 0
        ),
        "rejectedPageCaptures": rejected_pages,
        "exactPaperMismatches": exact_papers,
    }


def collect_target_radar_public_sources(
    connection: sqlite3.Connection,
    *,
    artifact_dir: str | Path,
    run_id: str,
    limit_per_source: int = 3,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Collect only public sources owned by governed Target Radar entities."""

    output_dir = Path(artifact_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    rows = _target_source_rows(connection)
    x_ids = tuple(str(row["id"]) for row in rows if str(row["type"]) in X_SOURCE_TYPES)
    paper_ids = tuple(
        str(row["id"]) for row in rows if str(row["type"]) in PAPER_SOURCE_TYPES
    )
    generic_rows = [
        row
        for row in rows
        if str(row["type"]) not in {*X_SOURCE_TYPES, *PAPER_SOURCE_TYPES}
    ]
    generic_ids = tuple(str(row["id"]) for row in generic_rows)
    generic_types = tuple(sorted({str(row["type"]) for row in generic_rows}))

    x_result = (
        collect_x_sources(
            connection,
            artifact_dir=output_dir,
            source_types=X_SOURCE_TYPES,
            source_ids=x_ids,
            limit_per_source=limit_per_source,
            dry_run=dry_run,
        )
        if x_ids
        else _empty_lane("x_sources")
    )
    coverage_result = (
        collect_source_coverage(
            connection,
            artifact_dir=output_dir,
            source_types=generic_types,
            source_ids=generic_ids,
            limit_per_source=limit_per_source,
            dry_run=dry_run,
            run_id=run_id,
        )
        if generic_ids
        else _empty_lane("source_coverage")
    )
    paper_result = (
        collect_paper_sources(
            connection,
            artifact_dir=output_dir,
            source_types=PAPER_SOURCE_TYPES,
            source_ids=paper_ids,
            default_max_results=limit_per_source,
            dry_run=dry_run,
        )
        if paper_ids
        else _empty_lane("paper_sources")
    )
    lane_results = {
        "x": x_result,
        "officialAndOwnedWeb": coverage_result,
        "papers": paper_result,
    }
    failed_sources = int(coverage_result.get("failed_source_count") or 0)
    lane_failed = any(
        str(result.get("status") or "").lower() not in {"pass", "passed"}
        for result in lane_results.values()
    )
    result = {
        "status": "partial" if lane_failed or failed_sources else "pass",
        "collector": "target_radar_public",
        "run_id": run_id,
        "dry_run": dry_run,
        "target_source_count": len(rows),
        "event_count": sum(int(item.get("event_count") or 0) for item in lane_results.values()),
        "failed_source_count": failed_sources,
        "lanes": lane_results,
        "privacy": {
            "scope": "public_only",
            "private_browser_data_read": False,
            "private_browser_data_uploaded": False,
        },
    }
    write_json(output_dir / "target-radar-collection.json", result)
    return result
