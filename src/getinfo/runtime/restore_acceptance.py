from __future__ import annotations

import hashlib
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


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sqlite_runtime_summary(
    state_db: Path,
    *,
    object_root: Path,
) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "sqlite_integrity": "fail",
        "schema_status": "fail",
        "public_source_object_integrity": "fail",
        "dossier_count": 0,
        "dossier_evidence_count": 0,
        "source_document_count": 0,
        "exploration_task_count": 0,
        "public_source_object_count": 0,
        "issues": [],
    }
    if not state_db.is_file():
        summary["issues"].append("restored SQLite runtime state is missing")
        return summary
    required_tables = {
        "research_dossiers",
        "dossier_evidence",
        "source_document_records_v2",
        "source_document_versions_v2",
        "source_document_representations_v2",
        "exploration_tasks",
    }
    try:
        uri = f"file:{state_db.resolve().as_posix()}?mode=ro"
        with sqlite3.connect(uri, uri=True) as connection:
            integrity_rows = [
                str(row[0])
                for row in connection.execute("PRAGMA quick_check")
            ]
            if integrity_rows == ["ok"]:
                summary["sqlite_integrity"] = "pass"
            else:
                summary["issues"].append(
                    f"SQLite quick_check failed: {integrity_rows[:3]}"
                )
            tables = {
                str(row[0])
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            missing_tables = sorted(required_tables - tables)
            if missing_tables:
                summary["issues"].append(
                    "restored runtime schema is missing: "
                    + ", ".join(missing_tables)
                )
                return summary
            summary["schema_status"] = "pass"
            for key, table in (
                ("dossier_count", "research_dossiers"),
                ("dossier_evidence_count", "dossier_evidence"),
                ("source_document_count", "source_document_records_v2"),
                ("exploration_task_count", "exploration_tasks"),
            ):
                row = connection.execute(
                    f"SELECT COUNT(*) FROM {table}"
                ).fetchone()
                summary[key] = int(row[0] or 0) if row else 0
            object_rows = list(
                connection.execute(
                    """
                    SELECT object_path, content_sha256
                    FROM source_document_versions_v2
                    WHERE privacy_scope='public'
                    """
                )
            )
            object_rows.extend(
                connection.execute(
                    """
                    SELECT representation.object_path,
                           representation.representation_sha256
                    FROM source_document_representations_v2 AS representation
                    JOIN source_document_versions_v2 AS original
                      ON original.id=representation.original_version_id
                    WHERE original.privacy_scope='public'
                    """
                )
            )
    except sqlite3.Error as exc:
        summary["issues"].append(f"SQLite verification failed: {exc}")
        return summary

    verified_paths: set[str] = set()
    for object_path, expected_sha256 in object_rows:
        relative = Path(str(object_path))
        if relative.is_absolute() or ".." in relative.parts:
            summary["issues"].append(
                f"unsafe public source object path: {object_path}"
            )
            continue
        normalized = relative.as_posix()
        if normalized in verified_paths:
            continue
        verified_paths.add(normalized)
        path = (object_root / relative).resolve()
        if not path.is_relative_to(object_root.resolve()) or not path.is_file():
            summary["issues"].append(
                f"restored public source object is missing: {normalized}"
            )
            continue
        digest = _sha256_file(path)
        if digest != str(expected_sha256):
            summary["issues"].append(
                f"restored public source object hash mismatch: {normalized}"
            )
    summary["public_source_object_count"] = len(verified_paths)
    object_issues = [
        issue
        for issue in summary["issues"]
        if "source object" in issue
    ]
    summary["public_source_object_integrity"] = (
        "pass" if not object_issues else "fail"
    )
    return summary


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
        state_summary = _sqlite_runtime_summary(
            target_state,
            object_root=target_runtime / "data" / "source-objects",
        )
        task_count = int(state_summary["exploration_task_count"])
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
                "id": "restore.sqlite_integrity",
                "status": state_summary["sqlite_integrity"],
                "reason": (
                    ""
                    if state_summary["sqlite_integrity"] == "pass"
                    else "; ".join(state_summary["issues"])
                ),
            },
            {
                "id": "restore.runtime_schema",
                "status": state_summary["schema_status"],
                "reason": (
                    ""
                    if state_summary["schema_status"] == "pass"
                    else "; ".join(state_summary["issues"])
                ),
            },
            {
                "id": "restore.public_source_objects",
                "status": state_summary["public_source_object_integrity"],
                "reason": (
                    ""
                    if state_summary["public_source_object_integrity"] == "pass"
                    else "; ".join(state_summary["issues"])
                ),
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
        "restoredDossierCount": int(state_summary["dossier_count"]),
        "restoredDossierEvidenceCount": int(
            state_summary["dossier_evidence_count"]
        ),
        "restoredSourceDocumentCount": int(
            state_summary["source_document_count"]
        ),
        "restoredPublicSourceObjectCount": int(
            state_summary["public_source_object_count"]
        ),
        "sqliteIntegrity": state_summary["sqlite_integrity"],
        "runtimeSchema": state_summary["schema_status"],
        "publicSourceObjectIntegrity": state_summary[
            "public_source_object_integrity"
        ],
        "checks": checks,
        "artifactPath": str(artifact_path),
    }
    write_json(artifact_path, result)
    return result
