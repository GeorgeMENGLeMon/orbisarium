from __future__ import annotations

import argparse
import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from getinfo.runtime.profile import resolve_runtime_profile


def _stamp(created_at: datetime) -> str:
    return created_at.strftime("%Y%m%dT%H%M%S%f%z")


def _latest_run_dir(artifact_root: Path) -> Path | None:
    dirs = [path.parent for path in artifact_root.glob("*/*/report-promotion-gate.json")]
    if not dirs:
        return None
    return sorted(dirs, key=lambda path: (path / "report-promotion-gate.json").stat().st_mtime, reverse=True)[0]


def _load_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def _check_gate(run_dir: Path, *, min_signals: int) -> dict[str, Any]:
    path = run_dir / "report-promotion-gate.json"
    if not path.exists():
        return {"id": "report_promotion.gate", "status": "fail", "reason": "missing report-promotion-gate.json"}
    gate = _load_json(path)
    summary = gate.get("summary") if isinstance(gate.get("summary"), dict) else {}
    failures = []
    if gate.get("status") != "pass":
        failures.append("gate_status_not_pass")
    if int(summary.get("analysisReadySignalCount") or 0) < min_signals:
        failures.append("not_enough_analysis_ready_signals")
    if int(summary.get("promotedSignalEventCount") or 0) < min_signals:
        failures.append("not_enough_promoted_signal_events")
    if int(summary.get("outputCount") or 0) < 3:
        failures.append("missing_report_outputs")
    return {
        "id": "report_promotion.gate",
        "status": "fail" if failures else "pass",
        "path": str(path),
        "failures": failures,
        "summary": summary,
    }


def _check_sqlite(run_dir: Path, *, min_signals: int) -> dict[str, Any]:
    path = run_dir / "run.sqlite"
    if not path.exists():
        return {"id": "report_promotion.sqlite", "status": "fail", "reason": "missing run.sqlite"}
    try:
        with sqlite3.connect(path) as conn:
            conn.row_factory = sqlite3.Row
            promoted = conn.execute(
                "SELECT COUNT(*) AS n FROM signal_events WHERE json_extract(signal_json, '$.promoted_by') = 'report-promotion-gate-v1'"
            ).fetchone()["n"]
            quality = conn.execute("SELECT COUNT(*) AS n FROM quality_reports WHERE status = 'pass'").fetchone()["n"]
            reports = conn.execute("SELECT COUNT(*) AS n FROM report_outputs WHERE status = 'rendered'").fetchone()["n"]
            repair_tasks = conn.execute(
                "SELECT COUNT(*) AS n FROM exploration_tasks WHERE task_type IN ('expert_lens_depth_repair', 'report_quality_repair')"
            ).fetchone()["n"]
    except sqlite3.Error as exc:
        return {"id": "report_promotion.sqlite", "status": "fail", "reason": str(exc), "path": str(path)}
    failures = []
    if promoted < min_signals:
        failures.append("promoted_signal_events_below_threshold")
    if quality < 1:
        failures.append("missing_quality_report")
    if reports < 3:
        failures.append("missing_rendered_reports")
    return {
        "id": "report_promotion.sqlite",
        "status": "fail" if failures else "pass",
        "path": str(path),
        "failures": failures,
        "promotedSignalEventCount": promoted,
        "qualityReportCount": quality,
        "renderedReportCount": reports,
        "repairTaskCount": repair_tasks,
    }


def _check_report_files(profile_name: str, *, min_bytes: int) -> dict[str, Any]:
    profile = resolve_runtime_profile(profile_name)
    reports_root = profile.paths["reports"]
    date_dirs = (
        sorted(
            [path for path in reports_root.iterdir() if path.is_dir() and re.fullmatch(r"\d{4}-\d{2}-\d{2}", path.name)],
            reverse=True,
        )
        if reports_root.exists()
        else []
    )
    latest_dir = date_dirs[0] if date_dirs else None
    if latest_dir is None:
        return {"id": "report_promotion.files", "status": "fail", "reason": "missing reports directory"}
    required = [
        latest_dir / "ai-daily-brief.obsidian-private.zh.md",
        latest_dir / "research-brief.zh.md",
        latest_dir / "ai-daily-brief.en.md",
    ]
    files = []
    failures = []
    for path in required:
        size = path.stat().st_size if path.exists() else 0
        files.append({"path": str(path), "sizeBytes": size})
        if size < min_bytes:
            failures.append(f"{path.name}_too_small")
    return {
        "id": "report_promotion.files",
        "status": "fail" if failures else "pass",
        "latestReportDir": str(latest_dir),
        "failures": failures,
        "files": files,
    }


def run_report_promotion_acceptance(
    *,
    profile_name: str | None = None,
    run_id: str | None = None,
    min_signals: int = 3,
    min_report_bytes: int = 1000,
) -> dict[str, Any]:
    profile = resolve_runtime_profile(profile_name)
    artifact_root = profile.paths["artifacts"]
    run_dir = None
    if run_id:
        matches = list(artifact_root.glob(f"*/*{run_id}*"))
        run_dir = next((path for path in matches if path.is_dir()), None)
    if run_dir is None:
        run_dir = _latest_run_dir(artifact_root)
    created_at = datetime.now(UTC)
    checks = []
    if run_dir is None:
        checks.append({"id": "report_promotion.run", "status": "fail", "reason": "no run with report-promotion-gate.json"})
    else:
        checks.extend([
            _check_gate(run_dir, min_signals=min_signals),
            _check_sqlite(run_dir, min_signals=min_signals),
        ])
    checks.append(_check_report_files(profile.name, min_bytes=min_report_bytes))
    status = "pass" if all(check.get("status") == "pass" for check in checks) else "fail"
    summary = {
        "analysisReadySignalCount": 0,
        "promotedSignalEventCount": 0,
        "renderedReportCount": 0,
        "repairTaskCount": 0,
    }
    for check in checks:
        gate_summary = check.get("summary") if isinstance(check.get("summary"), dict) else {}
        if gate_summary:
            summary["analysisReadySignalCount"] = int(gate_summary.get("analysisReadySignalCount") or 0)
        if "promotedSignalEventCount" in check:
            summary["promotedSignalEventCount"] = int(check.get("promotedSignalEventCount") or 0)
        if "renderedReportCount" in check:
            summary["renderedReportCount"] = int(check.get("renderedReportCount") or 0)
        if "repairTaskCount" in check:
            summary["repairTaskCount"] = int(check.get("repairTaskCount") or 0)
    payload = {
        "schemaVersion": 1,
        "status": status,
        "createdAt": created_at.isoformat(),
        "profile": profile.name,
        "runArtifactDir": str(run_dir) if run_dir else None,
        "summary": summary,
        "checks": checks,
    }
    out_dir = profile.paths["home"] / "artifacts" / "deployment"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"report-promotion-acceptance-{_stamp(created_at)}.json"
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    payload["artifactPath"] = str(out_path)
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate report promotion from signals to analysis artifacts to final reports.")
    parser.add_argument("--profile", default=None)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--min-signals", type=int, default=3)
    parser.add_argument("--min-report-bytes", type=int, default=1000)
    args = parser.parse_args(argv)
    payload = run_report_promotion_acceptance(
        profile_name=args.profile,
        run_id=args.run_id,
        min_signals=args.min_signals,
        min_report_bytes=args.min_report_bytes,
    )
    print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if payload["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
