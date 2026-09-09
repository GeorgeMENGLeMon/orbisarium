from __future__ import annotations

import hashlib
import sqlite3
import os
from pathlib import Path
from typing import Any

from getinfo.utils import write_json


def _date_from_artifact_dir(artifact_dir: Path) -> str:
    return artifact_dir.parent.name if artifact_dir.parent.name else "unknown-date"


def _rate(success: int, failure: int) -> float:
    total = success + failure
    return round(success / total, 4) if total else 0.0


def _status_label(success: int, failure: int, last_status: str | None) -> str:
    if not success and not failure:
        return "unproven"
    if failure > success:
        return "degrade_review"
    if last_status == "fail":
        return "watch"
    if success >= 3 and _rate(success, failure) >= 0.8:
        return "promotion_candidate"
    return "probation"


def _report_root(project_root: str | Path, *, report_root: Path | None = None) -> Path:
    if report_root is not None:
        return report_root.expanduser()
    configured = os.environ.get("GETINFO_REPORT_ROOT")
    if configured:
        return Path(configured).expanduser()
    home = os.environ.get("GETINFO_HOME")
    if home:
        return Path(home).expanduser() / "artifacts" / "reports"
    return Path(project_root) / "artifacts" / "reports"


def _rows(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT
          s.id,
          s.name,
          s.type,
          s.platform,
          s.status AS source_status,
          s.tier,
          s.collector,
          COALESCE(sh.success_count, 0) AS success_count,
          COALESCE(sh.failure_count, 0) AS failure_count,
          sh.last_status,
          sh.last_run_id,
          sh.updated_at
        FROM sources s
        LEFT JOIN source_health sh ON sh.source_id = s.id
        ORDER BY
          CASE s.status WHEN 'active' THEN 0 WHEN 'probation' THEN 1 WHEN 'candidate' THEN 2 ELSE 3 END,
          COALESCE(s.tier, 99),
          s.id
        """
    ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        success = int(row["success_count"] or 0)
        failure = int(row["failure_count"] or 0)
        out.append(
            {
                "id": row["id"],
                "name": row["name"],
                "type": row["type"],
                "platform": row["platform"],
                "source_status": row["source_status"],
                "tier": row["tier"],
                "collector": row["collector"],
                "success_count": success,
                "failure_count": failure,
                "success_rate": _rate(success, failure),
                "last_status": row["last_status"] or "unknown",
                "last_run_id": row["last_run_id"],
                "updated_at": row["updated_at"],
                "health_label": _status_label(success, failure, row["last_status"]),
            }
        )
    return out


def _table(rows: list[dict[str, Any]]) -> list[str]:
    lines = [
        "| Source | Type | Status | Health | Success | Failure | Success Rate | Last |",
        "| --- | --- | --- | --- | ---: | ---: | ---: | --- |",
    ]
    for row in rows:
        lines.append(
            "| {name} | {type} | {source_status} | {health_label} | {success_count} | {failure_count} | {success_rate:.0%} | {last_status} |".format(
                **row
            )
        )
    return lines


def _bullet_section(title: str, rows: list[dict[str, Any]], *, empty: str) -> list[str]:
    lines = [f"## {title}", ""]
    if not rows:
        lines.append(f"- {empty}")
        lines.append("")
        return lines
    for row in rows:
        lines.append(
            f"- **{row['name']}** (`{row['id']}`): {row['health_label']}, "
            f"success={row['success_count']}, failure={row['failure_count']}, last={row['last_status']}"
        )
    lines.append("")
    return lines


def _file_receipt(path: Path) -> dict[str, Any]:
    content = path.read_bytes()
    return {
        "path": str(path),
        "size_bytes": len(content),
        "content_sha256": hashlib.sha256(content).hexdigest(),
    }


def build_source_health_summary(
    conn: sqlite3.Connection,
    *,
    artifact_dir: Path,
    project_root: str | Path,
    run_id: str,
    report_root: Path | None = None,
) -> dict[str, Any]:
    date = _date_from_artifact_dir(artifact_dir)
    report_dir = _report_root(project_root, report_root=report_root) / date
    report_dir.mkdir(parents=True, exist_ok=True)
    rows = _rows(conn)
    promotion = [row for row in rows if row["health_label"] == "promotion_candidate"]
    degrade = [row for row in rows if row["health_label"] == "degrade_review"]
    watch = [row for row in rows if row["health_label"] == "watch"]
    observed = [
        row
        for row in rows
        if int(row["success_count"] or 0) + int(row["failure_count"] or 0) > 0
    ]
    successful = [
        row
        for row in observed
        if int(row["success_count"] or 0) > 0 or row["last_status"] == "pass"
    ]
    quality_issues: list[str] = []
    if not rows:
        quality_issues.append("source_registry_empty")
    elif not observed:
        quality_issues.append("source_health_unobserved")
    elif not successful:
        quality_issues.append("all_observed_sources_failed")
    status = "pass" if rows and observed and successful else "partial_quality_failure"
    report_path = report_dir / f"source-health-summary-{date}.md"
    json_path = report_dir / f"source-health-summary-{date}.json"
    lines = [
        "# Source Health Summary",
        "",
        f"- Run: `{run_id}`",
        f"- Date: `{date}`",
        f"- Acceptance status: `{status}`",
        f"- Sources: `{len(rows)}`",
        f"- Observed sources: `{len(observed)}`",
        f"- Sources with successful history: `{len(successful)}`",
        f"- Quality issues: `{', '.join(quality_issues) or 'none'}`",
        f"- Promotion candidates: `{len(promotion)}`",
        f"- Degrade / pause candidates: `{len(degrade)}`",
        f"- Watchlist: `{len(watch)}`",
        "",
        "## Source Table",
        "",
        *_table(rows),
        "",
        *_bullet_section("Promotion Candidates", promotion, empty="No sources currently satisfy promotion criteria."),
        *_bullet_section("Degrade / Pause Candidates", degrade, empty="No sources currently require degrade/pause review."),
        *_bullet_section("Watchlist", watch, empty="No sources currently require watchlist attention."),
    ]
    report_path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    result = {
        "status": status,
        "run_id": run_id,
        "source_count": len(rows),
        "observed_source_count": len(observed),
        "successful_source_count": len(successful),
        "quality_issues": quality_issues,
        "promotion_candidate_count": len(promotion),
        "degrade_candidate_count": len(degrade),
        "watch_count": len(watch),
        "report_path": str(report_path),
        "json_path": str(json_path),
        "sources": rows,
    }
    write_json(json_path, result)
    return {
        **result,
        "output_files": [
            _file_receipt(report_path),
            _file_receipt(json_path),
        ],
    }
