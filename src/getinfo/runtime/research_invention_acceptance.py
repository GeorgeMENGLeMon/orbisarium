from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import read_jsonl, utc_now, write_json


REQUIRED_IDEA_FIELDS = (
    "research_problem_reframe",
    "novelty_gap_map",
    "method_transfer_candidates",
    "invention_hypotheses",
    "experiment_blueprints",
    "implementation_architecture",
    "personal_research_fit",
    "failure_modes",
    "next_build_tasks",
)


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _status(checks: list[dict[str, Any]]) -> str:
    return "fail" if any(check.get("status") == "fail" for check in checks) else "pass"


def _pass(check_id: str, **payload: Any) -> dict[str, Any]:
    return {"id": check_id, "status": "pass", **payload}


def _fail(check_id: str, reason: str, **payload: Any) -> dict[str, Any]:
    return {"id": check_id, "status": "fail", "reason": reason, **payload}


def _load_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"_load_error": exc.__class__.__name__}
    return payload if isinstance(payload, dict) else {"_load_error": "not_object"}


def _run_dir_candidates(artifact_root: Path, *, run_id: str | None = None) -> list[Path]:
    if not artifact_root.exists():
        return []
    dirs = [path.parent for path in artifact_root.glob("*/*/research-invention.json")]
    if run_id:
        dirs = [path for path in dirs if path.name == run_id]
    return sorted(dirs, key=lambda path: (path / "research-invention.json").stat().st_mtime, reverse=True)


def _latest_run_dir(artifact_root: Path, *, run_id: str | None = None) -> Path | None:
    candidates = _run_dir_candidates(artifact_root, run_id=run_id)
    return candidates[0] if candidates else None


def _check_summary(payload: dict[str, Any], path: Path | None, *, min_ideas: int, min_blueprints: int, min_method_patterns: int) -> dict[str, Any]:
    if path is None or not path.exists():
        return _fail("research_invention.summary", "research-invention.json is missing")
    if payload.get("_load_error"):
        return _fail("research_invention.summary", f"summary could not be loaded: {payload['_load_error']}", path=str(path))
    failures: list[str] = []
    if payload.get("status") != "pass":
        failures.append("status is not pass")
    if int(payload.get("research_idea_count") or 0) < min_ideas:
        failures.append(f"research_idea_count below {min_ideas}")
    if int(payload.get("experiment_blueprint_count") or 0) < min_blueprints:
        failures.append(f"experiment_blueprint_count below {min_blueprints}")
    if int(payload.get("method_pattern_count") or 0) < min_method_patterns:
        failures.append(f"method_pattern_count below {min_method_patterns}")
    data = {
        "path": str(path),
        "researchIdeaCount": int(payload.get("research_idea_count") or 0),
        "experimentBlueprintCount": int(payload.get("experiment_blueprint_count") or 0),
        "methodPatternCount": int(payload.get("method_pattern_count") or 0),
        "roundCount": int(payload.get("round_count") or 0),
    }
    if failures:
        return _fail("research_invention.summary", "; ".join(failures), **data)
    return _pass("research_invention.summary", **data)


def _check_trace(run_dir: Path | None) -> dict[str, Any]:
    if run_dir is None:
        return _fail("research_invention.trace", "no run directory was found")
    trace_path = run_dir / "research-invention.jsonl"
    if not trace_path.exists():
        return _fail("research_invention.trace", "research-invention.jsonl is missing", path=str(trace_path))
    rows = read_jsonl(trace_path)
    topic_rows = [row for row in rows if row.get("event") == "research_invention.topic_completed"]
    completed = [row for row in rows if row.get("event") == "research_invention.completed"]
    if not topic_rows:
        return _fail("research_invention.trace", "no completed topic event was recorded", path=str(trace_path))
    if not completed:
        return _fail("research_invention.trace", "completion event is missing", path=str(trace_path))
    if completed[-1].get("status") != "pass":
        return _fail("research_invention.trace", "latest completion status is not pass", path=str(trace_path))
    return _pass("research_invention.trace", path=str(trace_path), topicCompletedCount=len(topic_rows), completedCount=len(completed))


def _sqlite_summary(db_path: Path) -> dict[str, Any]:
    if not db_path.exists():
        return {"exists": False, "error": "missing", "ideas": [], "blueprints": []}
    try:
        with sqlite3.connect(db_path) as conn:
            conn.row_factory = sqlite3.Row
            ideas = [dict(row) for row in conn.execute("SELECT id, topic_id, innovation_score, idea_json FROM research_ideas").fetchall()]
            blueprints = [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT id, topic_id, research_idea_id, tier, title, dataset, code_plan,
                           compute_estimate, evaluation_metric, falsification_criteria, blueprint_json
                    FROM experiment_blueprints
                    ORDER BY tier, id
                    """
                ).fetchall()
            ]
            pattern_count = conn.execute("SELECT COUNT(*) AS count FROM method_patterns").fetchone()["count"]
            edge_count = conn.execute("SELECT COUNT(*) AS count FROM idea_edges").fetchone()["count"]
    except Exception as exc:
        return {"exists": True, "error": exc.__class__.__name__, "ideas": [], "blueprints": []}
    return {
        "exists": True,
        "ideaCount": len(ideas),
        "blueprintCount": len(blueprints),
        "methodPatternCount": int(pattern_count),
        "ideaEdgeCount": int(edge_count),
        "ideas": ideas,
        "blueprints": blueprints,
    }


def _check_sqlite(db_path: Path, summary: dict[str, Any], *, min_ideas: int, min_blueprints: int, min_method_patterns: int) -> dict[str, Any]:
    if not summary.get("exists"):
        return _fail("research_invention.sqlite", "run.sqlite is missing", path=str(db_path))
    if summary.get("error"):
        return _fail("research_invention.sqlite", f"run.sqlite could not be inspected: {summary['error']}", path=str(db_path))
    failures: list[str] = []
    if int(summary.get("ideaCount") or 0) < min_ideas:
        failures.append(f"research_ideas below {min_ideas}")
    if int(summary.get("blueprintCount") or 0) < min_blueprints:
        failures.append(f"experiment_blueprints below {min_blueprints}")
    if int(summary.get("methodPatternCount") or 0) < min_method_patterns:
        failures.append(f"method_patterns below {min_method_patterns}")
    payload = {
        "path": str(db_path),
        "researchIdeaCount": int(summary.get("ideaCount") or 0),
        "experimentBlueprintCount": int(summary.get("blueprintCount") or 0),
        "methodPatternCount": int(summary.get("methodPatternCount") or 0),
    }
    if failures:
        return _fail("research_invention.sqlite", "; ".join(failures), **payload)
    return _pass("research_invention.sqlite", **payload)


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _check_idea_depth(summary: dict[str, Any], *, min_hypotheses: int = 3) -> dict[str, Any]:
    failures: list[str] = []
    checked = 0
    for row in _as_list(summary.get("ideas")):
        idea_id = str(row.get("id") or "unknown")
        idea = _load_embedded_json(row.get("idea_json"))
        missing = [field for field in REQUIRED_IDEA_FIELDS if not idea.get(field)]
        hypotheses = _as_list(idea.get("invention_hypotheses"))
        blueprints = _as_list(idea.get("experiment_blueprints"))
        if missing:
            failures.append(f"{idea_id} missing invention fields: {', '.join(missing)}")
        if len(hypotheses) < min_hypotheses:
            failures.append(f"{idea_id} has fewer than {min_hypotheses} invention hypotheses")
        if len(blueprints) < 2:
            failures.append(f"{idea_id} has fewer than 2 experiment blueprints")
        if not _nested_text(idea.get("implementation_architecture"), "build_path"):
            failures.append(f"{idea_id} lacks implementation build_path")
        if not _nested_text(idea.get("personal_research_fit"), "why_it_matters_for_user"):
            failures.append(f"{idea_id} lacks personal research fit")
        checked += 1
    if failures:
        return _fail("research_invention.idea_depth", "; ".join(failures[:5]), checkedIdeas=checked)
    if checked == 0:
        return _fail("research_invention.idea_depth", "no research ideas were found")
    return _pass("research_invention.idea_depth", checkedIdeas=checked)


def _load_embedded_json(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if not isinstance(value, str):
        return {}
    try:
        payload = json.loads(value)
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _nested_text(value: Any, key: str) -> bool:
    if not isinstance(value, dict):
        return False
    item = value.get(key)
    if isinstance(item, str):
        return bool(item.strip())
    if isinstance(item, list):
        return bool(item)
    return bool(item)


def _check_blueprint_specificity(summary: dict[str, Any]) -> dict[str, Any]:
    failures: list[str] = []
    checked = 0
    tiers: set[str] = set()
    for blueprint in _as_list(summary.get("blueprints")):
        blueprint_id = str(blueprint.get("id") or "unknown")
        tiers.add(str(blueprint.get("tier") or ""))
        required = ["dataset", "code_plan", "compute_estimate", "evaluation_metric", "falsification_criteria"]
        missing = [field for field in required if not str(blueprint.get(field) or "").strip()]
        if missing:
            failures.append(f"{blueprint_id} missing {', '.join(missing)}")
        checked += 1
    if len(tiers - {""}) < 2:
        failures.append("blueprints do not cover at least two tiers")
    if failures:
        return _fail("research_invention.blueprint_specificity", "; ".join(failures[:5]), checkedBlueprints=checked)
    if checked == 0:
        return _fail("research_invention.blueprint_specificity", "no experiment blueprints were found")
    return _pass("research_invention.blueprint_specificity", checkedBlueprints=checked, tiers=sorted(tiers - {""}))


def _check_count(check_id: str, summary: dict[str, Any], key: str, *, minimum: int) -> dict[str, Any]:
    count = int(summary.get(key) or 0)
    if count < minimum:
        return _fail(check_id, f"{key} below {minimum}", count=count)
    return _pass(check_id, count=count)


def run_research_invention_acceptance(
    *,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    run_id: str | None = None,
    timestamp: str | None = None,
    min_ideas: int = 1,
    min_blueprints: int = 2,
    min_method_patterns: int = 1,
) -> dict[str, Any]:
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo)
    created_at = timestamp or utc_now()
    run_dir = _latest_run_dir(profile.paths["artifacts"], run_id=run_id)
    summary_path = run_dir / "research-invention.json" if run_dir else None
    summary_payload = _load_json(summary_path) if summary_path else {}
    db_path = run_dir / "run.sqlite" if run_dir else Path("run.sqlite")
    sqlite_summary = _sqlite_summary(db_path)
    checks = [
        _check_summary(
            summary_payload,
            summary_path,
            min_ideas=min_ideas,
            min_blueprints=min_blueprints,
            min_method_patterns=min_method_patterns,
        ),
        _check_trace(run_dir),
        _check_sqlite(
            db_path,
            sqlite_summary,
            min_ideas=min_ideas,
            min_blueprints=min_blueprints,
            min_method_patterns=min_method_patterns,
        ),
        _check_idea_depth(sqlite_summary),
        _check_blueprint_specificity(sqlite_summary),
        _check_count("research_invention.method_patterns", sqlite_summary, "methodPatternCount", minimum=min_method_patterns),
        _check_count("research_invention.idea_edges", sqlite_summary, "ideaEdgeCount", minimum=1),
    ]
    artifact_path = (
        profile.paths["home"]
        / "artifacts"
        / "deployment"
        / f"research-invention-acceptance-{_artifact_stamp(created_at)}.json"
    )
    result = {
        "schemaVersion": 1,
        "status": _status(checks),
        "createdAt": created_at,
        "profile": profile.name,
        "repo": str(repo),
        "home": str(profile.paths["home"]),
        "requestedRunId": run_id,
        "runArtifactDir": str(run_dir) if run_dir else "",
        "checks": checks,
        "summary": {
            "researchIdeaCount": int(sqlite_summary.get("ideaCount") or 0),
            "experimentBlueprintCount": int(sqlite_summary.get("blueprintCount") or 0),
            "methodPatternCount": int(sqlite_summary.get("methodPatternCount") or 0),
            "ideaEdgeCount": int(sqlite_summary.get("ideaEdgeCount") or 0),
        },
        "artifactPath": str(artifact_path),
    }
    write_json(artifact_path, result)
    return result
