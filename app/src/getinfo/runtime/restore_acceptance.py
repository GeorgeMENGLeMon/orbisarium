from __future__ import annotations

import re
import sqlite3
import tempfile
from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.restore import run_runtime_restore
from getinfo.utils import utc_now, write_json


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _count_reports(runtime_home: Path) -> int:
    reports_root = runtime_home / "artifacts" / "reports"
    if not reports_root.exists():
        return 0
    return sum(1 for path in reports_root.rglob("*.md") if path.is_file())


def _count_exploration_tasks(state_db: Path) -> int:
    if not state_db.exists():
        return 0
    try:
        with sqlite3.connect(state_db) as conn:
            row = conn.execute("SELECT COUNT(*) FROM exploration_tasks").fetchone()
    except sqlite3.Error:
        return 0
    return int(row[0] or 0) if row else 0


def run_restore_acceptance(
    *,
    bundle_path: str | Path,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    """Verify a runtime bundle by restoring it into a temporary runtime.

    This runner proves portability without mutating the current repo/runtime. It
    restores the bundle into an ephemeral target, checks that reports and runtime
    state survived, then writes the production gate artifact into the current
    runtime's deployment artifact directory.
    """

    created_at = timestamp or utc_now()
    current_profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo_root)
    bundle = Path(bundle_path).expanduser().resolve()
    with tempfile.TemporaryDirectory(prefix="getinfo-restore-acceptance-") as tmp:
        temp_root = Path(tmp)
        target_repo = temp_root / "repo"
        target_runtime = temp_root / "runtime"
        target_state = target_runtime / "data" / "runtime.sqlite"
        restore = run_runtime_restore(
            bundle_path=bundle,
            profile_name=current_profile.name,
            env={
                "GETINFO_HOME": str(target_runtime),
                "GETINFO_RUNTIME_PROFILE": current_profile.name,
                "GETINFO_RUNTIME_STATE_DB": str(target_state),
            },
            repo_root=target_repo,
            timestamp=created_at,
        )
        report_count = _count_reports(target_runtime)
        task_count = _count_exploration_tasks(target_state)
        checks = [
            {
                "id": "restore.runtime",
                "status": "pass" if "runtime" in restore.get("restored", []) else "fail",
                "reason": "" if "runtime" in restore.get("restored", []) else "runtime payload was not restored",
            },
            {
                "id": "restore.sqlite_runtime_state",
                "status": "pass" if bool(restore.get("sqliteRuntimeStateRestored")) else "fail",
                "reason": "" if bool(restore.get("sqliteRuntimeStateRestored")) else "SQLite runtime state was not restored",
            },
            {
                "id": "restore.reports",
                "status": "pass" if report_count > 0 else "fail",
                "reason": "" if report_count > 0 else "no report markdown files restored",
            },
        ]
    status = "pass" if all(check["status"] == "pass" for check in checks) else "fail"
    artifact_path = (
        current_profile.paths["home"]
        / "artifacts"
        / "deployment"
        / f"restore-acceptance-{_artifact_stamp(created_at)}.json"
    )
    result = {
        "schemaVersion": 1,
        "status": status,
        "createdAt": created_at,
        "profile": current_profile.name,
        "bundlePath": str(bundle),
        "restoreMode": "portable_runtime_bundle",
        "ephemeralRestore": True,
        "sqliteRuntimeStateRestored": bool(restore.get("sqliteRuntimeStateRestored")),
        "restored": restore.get("restored", []),
        "restoredReportCount": report_count,
        "restoredExplorationTaskCount": task_count,
        "checks": checks,
        "artifactPath": str(artifact_path),
    }
    write_json(artifact_path, result)
    return result
