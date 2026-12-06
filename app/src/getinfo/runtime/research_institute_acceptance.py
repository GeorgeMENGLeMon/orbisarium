from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import read_jsonl, utc_now, write_json


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _status(checks: list[dict[str, Any]]) -> str:
    return "fail" if any(check.get("status") == "fail" for check in checks) else "pass"


def _pass(check_id: str, **payload: Any) -> dict[str, Any]:
    return {"id": check_id, "status": "pass", **payload}


def _fail(check_id: str, reason: str, **payload: Any) -> dict[str, Any]:
    return {"id": check_id, "status": "fail", "reason": reason, **payload}


def _load_json(path: Path | None) -> dict[str, Any]:
    if path is None or not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"_load_error": exc.__class__.__name__}
    return payload if isinstance(payload, dict) else {"_load_error": "not_object"}


def _run_dir_candidates(artifact_root: Path, *, run_id: str | None = None) -> list[Path]:
    if not artifact_root.exists():
        return []
    dirs = [path.parent for path in artifact_root.glob("*/*/research-institute-cycle.json")]
    if run_id:
        dirs = [path for path in dirs if path.name == run_id]
    return sorted(dirs, key=lambda path: (path / "research-institute-cycle.json").stat().st_mtime, reverse=True)


def _latest_run_dir(artifact_root: Path, *, run_id: str | None = None) -> Path | None:
    candidates = _run_dir_candidates(artifact_root, run_id=run_id)
    return candidates[0] if candidates else None


def _check_cycle_summary(
    payload: dict[str, Any],
    path: Path | None,
    *,
    min_portfolio_items: int,
    min_actions: int,
) -> dict[str, Any]:
    if path is None or not path.exists():
        return _fail("research_institute.summary", "research-institute-cycle.json is missing")
    if payload.get("_load_error"):
        return _fail("research_institute.summary", f"summary could not be loaded: {payload['_load_error']}", path=str(path))
    summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    failures: list[str] = []
    if payload.get("status") != "pass":
        failures.append("status is not pass")
    if int(summary.get("portfolio_item_count") or 0) < min_portfolio_items:
        failures.append(f"portfolio_item_count below {min_portfolio_items}")
    if int(summary.get("action_count") or 0) < min_actions:
        failures.append(f"action_count below {min_actions}")
    if not payload.get("portfolio"):
        failures.append("portfolio is empty")
    if not payload.get("actions"):
        failures.append("actions are empty")
    data = {
        "path": str(path),
        "portfolioItemCount": int(summary.get("portfolio_item_count") or 0),
        "actionCount": int(summary.get("action_count") or 0),
        "createdBlueprintCount": int(summary.get("created_blueprints") or 0),
        "createdExplorationTaskCount": int(summary.get("created_exploration_tasks") or 0),
        "createdForecastCount": int(summary.get("created_forecasts") or 0),
    }
    if failures:
        return _fail("research_institute.summary", "; ".join(failures), **data)
    return _pass("research_institute.summary", **data)


def _check_trace(run_dir: Path | None) -> dict[str, Any]:
    if run_dir is None:
        return _fail("research_institute.trace", "no run directory was found")
    path = run_dir / "research-institute-loop.jsonl"
    if not path.exists():
        return _fail("research_institute.trace", "research-institute-loop.jsonl is missing", path=str(path))
    rows = read_jsonl(path)
    portfolio_rows = [row for row in rows if row.get("event") == "research_institute.portfolio_item"]
    completed = [row for row in rows if row.get("event") == "research_institute.completed"]
    if not portfolio_rows:
        return _fail("research_institute.trace", "no portfolio item event was recorded", path=str(path))
    if not completed:
        return _fail("research_institute.trace", "completion event is missing", path=str(path))
    if completed[-1].get("status") != "pass":
        return _fail("research_institute.trace", "latest completion status is not pass", path=str(path))
    return _pass("research_institute.trace", path=str(path), portfolioEventCount=len(portfolio_rows), completedCount=len(completed))


def _sqlite_summary(db_path: Path) -> dict[str, Any]:
    if not db_path.exists():
        return {"exists": False, "error": "missing"}
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            cycle_count = conn.execute("SELECT COUNT(*) AS count FROM research_institute_cycles").fetchone()["count"]
            portfolio_count = conn.execute("SELECT COUNT(*) AS count FROM hypothesis_portfolio_items").fetchone()["count"]
            action_count = conn.execute("SELECT COUNT(*) AS count FROM research_action_items").fetchone()["count"]
            forecast_count = conn.execute("SELECT COUNT(*) AS count FROM forecast_items").fetchone()["count"]
            blueprint_count = conn.execute("SELECT COUNT(*) AS count FROM experiment_blueprints").fetchone()["count"]
            exploration_count = conn.execute(
                """
                SELECT COUNT(*) AS count
                FROM exploration_tasks
                WHERE task_json LIKE '%research_institute_loop%'
                   OR task_type = 'hypothesis_stress_test'
                """
            ).fetchone()["count"]
            portfolio_rows = [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT id, status, score, thesis, next_action_json
                    FROM hypothesis_portfolio_items
                    ORDER BY score DESC
                    LIMIT 5
                    """
                ).fetchall()
            ]
    except Exception as exc:
        return {"exists": True, "error": exc.__class__.__name__}
    return {
        "exists": True,
        "cycleCount": int(cycle_count),
        "portfolioCount": int(portfolio_count),
        "actionCount": int(action_count),
        "forecastCount": int(forecast_count),
        "blueprintCount": int(blueprint_count),
        "explorationTaskCount": int(exploration_count),
        "portfolioRows": portfolio_rows,
    }


def _check_sqlite(
    db_path: Path,
    summary: dict[str, Any],
    *,
    min_portfolio_items: int,
    min_actions: int,
) -> dict[str, Any]:
    if not summary.get("exists"):
        return _fail("research_institute.sqlite", "run.sqlite is missing", path=str(db_path))
    if summary.get("error"):
        return _fail("research_institute.sqlite", f"run.sqlite could not be inspected: {summary['error']}", path=str(db_path))
    failures: list[str] = []
    if int(summary.get("cycleCount") or 0) < 1:
        failures.append("research_institute_cycles is empty")
    if int(summary.get("portfolioCount") or 0) < min_portfolio_items:
        failures.append(f"hypothesis_portfolio_items below {min_portfolio_items}")
    if int(summary.get("actionCount") or 0) < min_actions:
        failures.append(f"research_action_items below {min_actions}")
    if int(summary.get("forecastCount") or 0) < 1:
        failures.append("forecast_items is empty")
    if int(summary.get("blueprintCount") or 0) < 1:
        failures.append("experiment_blueprints is empty")
    payload = {
        "path": str(db_path),
        "cycleCount": int(summary.get("cycleCount") or 0),
        "portfolioCount": int(summary.get("portfolioCount") or 0),
        "actionCount": int(summary.get("actionCount") or 0),
        "forecastCount": int(summary.get("forecastCount") or 0),
        "blueprintCount": int(summary.get("blueprintCount") or 0),
        "explorationTaskCount": int(summary.get("explorationTaskCount") or 0),
    }
    if failures:
        return _fail("research_institute.sqlite", "; ".join(failures), **payload)
    return _pass("research_institute.sqlite", **payload)


def _check_portfolio_quality(summary: dict[str, Any], *, min_score: float) -> dict[str, Any]:
    rows = summary.get("portfolioRows")
    if not isinstance(rows, list) or not rows:
        return _fail("research_institute.portfolio_quality", "no portfolio rows were found")
    failures: list[str] = []
    for row in rows:
        score = float(row.get("score") or 0)
        if score < min_score:
            failures.append(f"{row.get('id')} score below {min_score}")
        try:
            action = json.loads(str(row.get("next_action_json") or "{}"))
        except json.JSONDecodeError:
            action = {}
        if not action.get("type") or not action.get("target_ref_type"):
            failures.append(f"{row.get('id')} lacks executable next action")
    if failures:
        return _fail("research_institute.portfolio_quality", "; ".join(failures[:5]), checkedItems=len(rows))
    return _pass("research_institute.portfolio_quality", checkedItems=len(rows), minScore=min_score)


def run_research_institute_acceptance(
    *,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    run_id: str | None = None,
    timestamp: str | None = None,
    min_portfolio_items: int = 1,
    min_actions: int = 1,
    min_portfolio_score: float = 35.0,
) -> dict[str, Any]:
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo_root)
    created_at = timestamp or utc_now()
    run_dir = _latest_run_dir(profile.paths["artifacts"], run_id=run_id)
    cycle_path = run_dir / "research-institute-cycle.json" if run_dir is not None else None
    cycle_payload = _load_json(cycle_path)
    db_path = run_dir / "run.sqlite" if run_dir is not None else Path("__missing_run.sqlite")
    sqlite_summary = _sqlite_summary(db_path)
    checks = [
        _check_cycle_summary(
            cycle_payload,
            cycle_path,
            min_portfolio_items=min_portfolio_items,
            min_actions=min_actions,
        ),
        _check_trace(run_dir),
        _check_sqlite(
            db_path,
            sqlite_summary,
            min_portfolio_items=min_portfolio_items,
            min_actions=min_actions,
        ),
        _check_portfolio_quality(sqlite_summary, min_score=min_portfolio_score),
    ]
    artifact_path = profile.paths["home"] / "artifacts" / "deployment" / f"research-institute-acceptance-{_artifact_stamp(created_at)}.json"
    result = {
        "schemaVersion": 1,
        "status": _status(checks),
        "createdAt": created_at,
        "profile": profile.name,
        "runArtifactDir": str(run_dir) if run_dir else "",
        "checks": checks,
        "summary": {
            "portfolioItemCount": int(sqlite_summary.get("portfolioCount") or 0),
            "actionCount": int(sqlite_summary.get("actionCount") or 0),
            "forecastCount": int(sqlite_summary.get("forecastCount") or 0),
            "blueprintCount": int(sqlite_summary.get("blueprintCount") or 0),
            "explorationTaskCount": int(sqlite_summary.get("explorationTaskCount") or 0),
        },
        "artifactPath": str(artifact_path),
    }
    write_json(artifact_path, result)
    return result
