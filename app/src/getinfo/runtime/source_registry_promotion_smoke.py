from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from getinfo.collectors.source_coverage import collect_source_coverage
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.state import runtime_state_db_path
from getinfo.storage.sqlite_capsule import init_sqlite
from getinfo.utils import utc_now, write_json


def _stamp(value: str) -> str:
    return value.replace("-", "").replace(":", "").replace("+00:00", "Z").replace(".", "")


def _latest_proposal(home: Path) -> Path | None:
    root = home / "artifacts" / "evolution" / "source-registry-promotions"
    if not root.exists():
        return None
    paths = sorted(root.glob("*.json"), key=lambda path: path.stat().st_mtime)
    return paths[-1] if paths else None


def _load_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def _candidate_entries(proposal: dict[str, Any], *, limit: int) -> list[dict[str, Any]]:
    entries = proposal.get("candidateEntries") if isinstance(proposal.get("candidateEntries"), list) else []
    return [entry for entry in entries[:limit] if isinstance(entry, dict) and entry.get("id")]


def run_source_registry_promotion_smoke(
    *,
    repo_root: str | Path,
    profile_name: str | None = None,
    proposal_path: str | Path | None = None,
    run_id: str | None = None,
    timestamp: str | None = None,
    limit: int = 5,
    execute: bool = False,
    min_sources: int = 1,
) -> dict[str, Any]:
    """Smoke-test the latest source-registry promotion proposal without activating sources."""

    repo = Path(repo_root).expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, repo_root=repo)
    created_at = timestamp or utc_now()
    safe_stamp = _stamp(created_at)
    effective_run_id = run_id or f"source_registry_promotion_smoke_{safe_stamp}"
    db_path = runtime_state_db_path(profile)
    if db_path is None:
        raise RuntimeError("Runtime state DB is disabled; source registry promotion smoke needs runtime sources.")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    init_sqlite(db_path)

    selected_proposal = Path(proposal_path).expanduser() if proposal_path is not None else _latest_proposal(profile.paths["home"])
    if selected_proposal is None or not selected_proposal.exists():
        result = {
            "schemaVersion": 1,
            "status": "blocked",
            "createdAt": created_at,
            "runId": effective_run_id,
            "profile": profile.name,
            "repo": str(repo),
            "reason": "missing_source_registry_promotion_proposal",
            "proposalPath": str(selected_proposal or ""),
            "checks": {"proposal_available": False},
        }
        out = profile.paths["home"] / "artifacts" / "deployment" / f"source-registry-promotion-smoke-{safe_stamp}.json"
        write_json(out, result | {"artifactPath": str(out)})
        return result | {"artifactPath": str(out)}

    proposal = _load_json(selected_proposal)
    entries = _candidate_entries(proposal, limit=limit)
    source_ids = tuple(str(entry["id"]) for entry in entries)
    source_types = tuple(dict.fromkeys(str(entry.get("type") or "") for entry in entries if entry.get("type")))
    run_artifact_dir = profile.paths["artifacts"] / created_at[:10] / effective_run_id
    deployment_dir = profile.paths["home"] / "artifacts" / "deployment"
    run_artifact_dir.mkdir(parents=True, exist_ok=True)
    deployment_dir.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        coverage = collect_source_coverage(
            conn,
            artifact_dir=run_artifact_dir,
            source_types=source_types or ("developer_platform", "developer_events", "official_blog", "research_page"),
            source_ids=source_ids,
            limit_per_source=1,
            dry_run=not execute,
            run_id=effective_run_id,
        )
        if source_ids:
            found_rows = conn.execute(
                f"SELECT id FROM sources WHERE id IN ({','.join('?' for _ in source_ids)})",
                source_ids,
            ).fetchall()
        else:
            found_rows = []
    runtime_found_ids = {str(row["id"]) for row in found_rows}
    missing_runtime_ids = [source_id for source_id in source_ids if source_id not in runtime_found_ids]
    checks = {
        "proposal_available": True,
        "candidate_entries_present": len(entries) >= 1,
        "runtime_sources_found": int(coverage.get("source_count") or 0) >= min_sources,
        "no_source_failures": int(coverage.get("failed_source_count") or 0) == 0,
        "activation_not_allowed": proposal.get("activationAllowed") is False,
        "requires_human_approval": proposal.get("requiresHumanApproval") is True,
    }
    status = "pass" if all(checks.values()) else "fail"
    result = {
        "schemaVersion": 1,
        "status": status,
        "createdAt": created_at,
        "runId": effective_run_id,
        "profile": profile.name,
        "repo": str(repo),
        "proposalPath": str(selected_proposal),
        "proposalId": str(proposal.get("proposalId") or selected_proposal.stem),
        "dryRun": not execute,
        "runArtifactDir": str(run_artifact_dir),
        "sourceIds": list(source_ids),
        "runtimeFoundSourceIds": sorted(runtime_found_ids),
        "sourceTypes": list(source_types),
        "missingRuntimeSourceIds": missing_runtime_ids,
        "coverage": coverage,
        "checks": checks,
    }
    artifact_path = deployment_dir / f"source-registry-promotion-smoke-{safe_stamp}.json"
    result["artifactPath"] = str(artifact_path)
    write_json(artifact_path, result)
    return result
