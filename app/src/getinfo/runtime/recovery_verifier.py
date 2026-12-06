from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
import tarfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from getinfo.runtime.bundle import (
    CHECKSUM_MANIFEST,
    _sha256_file,
    _validate_archive_members,
    _verify_staged_checksums,
)
from getinfo.runtime.retention import canonical_payload_sha256


def _load_verified_plan(plan_path: Path) -> dict[str, Any]:
    payload = json.loads(plan_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Retention plan must be a JSON object")
    calculated = canonical_payload_sha256(payload, omit="planSha256")
    if payload.get("planSha256") != calculated:
        raise ValueError("Retention plan hash mismatch")
    if not payload.get("manifestSha256"):
        raise ValueError("Retention plan has no recovery manifest hash")
    return payload


def _sqlite_integrity(path: Path) -> str:
    if not path.is_file():
        return "not_present"
    uri = f"file:{path.as_posix()}?mode=ro"
    with sqlite3.connect(uri, uri=True) as connection:
        rows = [row[0] for row in connection.execute("PRAGMA quick_check")]
    if rows != ["ok"]:
        raise ValueError(f"SQLite integrity check failed: {rows[:3]}")
    return "pass"


def _restore_postgres(dump_path: Path, database_url: str | None) -> str:
    if not dump_path.is_file():
        return "blocked_missing_dump"
    if not database_url:
        return "blocked_missing_restore_database"
    if shutil.which("psql") is None:
        return "blocked_missing_psql"
    with dump_path.open("rb") as handle:
        completed = subprocess.run(
            ["psql", "--set", "ON_ERROR_STOP=1", database_url],
            stdin=handle,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            check=False,
        )
    if completed.returncode != 0:
        return "blocked_restore_failed"
    return "pass"


def _blocked_proof(
    *,
    plan: dict[str, Any],
    bundle: Path,
    reason: str,
    integrity: dict[str, Any] | None = None,
    restore_target: str | None = None,
    sqlite_status: str = "not_run",
    postgres_status: str = "not_run",
) -> dict[str, Any]:
    return {
        "schemaVersion": 1,
        "status": "blocked",
        "createdAt": datetime.now(UTC).isoformat(),
        "planSha256": plan.get("planSha256"),
        "manifestSha256": plan.get("manifestSha256"),
        "bundlePath": str(bundle),
        "integrity": integrity or {"status": "blocked"},
        "restoreTest": {
            "status": "blocked",
            "target": restore_target,
            "sqliteIntegrity": sqlite_status,
            "postgresRestore": postgres_status,
        },
        "blockedReason": reason,
    }


def _inspect_bundle_index(bundle: Path) -> dict[str, Any]:
    with tarfile.open(bundle, "r:gz") as archive:
        _validate_archive_members(archive)
        try:
            checksum_member = archive.getmember(CHECKSUM_MANIFEST)
        except KeyError as exc:
            raise ValueError(
                "Runtime bundle has no checksums.json; legacy bundles are not recovery proof"
            ) from exc
        handle = archive.extractfile(checksum_member)
        if handle is None:
            raise ValueError("Runtime bundle checksum manifest is not readable")
        payload = json.load(handle)
        if payload.get("algorithm") != "sha256" or not isinstance(payload.get("files"), dict):
            raise ValueError("Invalid runtime bundle checksum manifest")
        expected = payload["files"]
        archive_files = {
            member.name
            for member in archive.getmembers()
            if member.isfile() and member.name != CHECKSUM_MANIFEST
        }
        if archive_files != set(expected):
            raise ValueError("Runtime bundle checksum coverage does not match archive members")
        indexed_bytes = sum(int(record.get("sizeBytes", -1)) for record in expected.values())
        if indexed_bytes < 0:
            raise ValueError("Runtime bundle checksum manifest has invalid sizes")
    return {
        "status": "indexed",
        "verified_file_count": len(expected),
        "verified_bytes": indexed_bytes,
        "checksum_manifest": CHECKSUM_MANIFEST,
        "bundle_path": str(bundle),
        "bundle_sha256": _sha256_file(bundle),
    }


def verify_recovery_bundle(
    bundle_path: str | Path,
    plan_path: str | Path,
    *,
    restore_target: str | Path,
    require_postgres: bool = True,
    postgres_restore_url: str | None = None,
) -> dict[str, Any]:
    """Fully verify and restore a runtime bundle without mutating production state."""

    bundle = Path(bundle_path).expanduser().resolve()
    plan_file = Path(plan_path).expanduser().resolve()
    plan = _load_verified_plan(plan_file)
    try:
        integrity = _inspect_bundle_index(bundle)
    except (OSError, ValueError, tarfile.TarError, json.JSONDecodeError) as exc:
        return _blocked_proof(plan=plan, bundle=bundle, reason=str(exc))

    target_root = Path(restore_target).expanduser().resolve()
    target_root.mkdir(parents=True, exist_ok=True)
    required = int(integrity.get("verified_bytes", 0) * 1.10)
    free = shutil.disk_usage(target_root).free
    if free < required:
        return _blocked_proof(
            plan=plan,
            bundle=bundle,
            reason=f"restore target has {free} bytes free but requires at least {required}",
            integrity=integrity,
            restore_target=str(target_root),
        )
    restore_dir = target_root / f"getinformation-restore-proof-{integrity['bundle_sha256'][:12]}"
    if restore_dir.exists():
        return _blocked_proof(
            plan=plan,
            bundle=bundle,
            reason=f"restore proof target already exists: {restore_dir}",
            integrity=integrity,
            restore_target=str(restore_dir),
        )

    sqlite_status = "not_present"
    postgres_status = "skipped_not_required"
    try:
        restore_dir.mkdir()
        with tarfile.open(bundle, "r:gz") as archive:
            _validate_archive_members(archive)
            archive.extractall(restore_dir, filter="data")
        verified = _verify_staged_checksums(restore_dir)
        integrity = {
            **verified,
            "bundle_path": str(bundle),
            "bundle_sha256": integrity["bundle_sha256"],
        }
        manifest = json.loads((restore_dir / "manifest.json").read_text(encoding="utf-8"))
        sqlite_status = _sqlite_integrity(restore_dir / "runtime/database/runtime.sqlite")
        if require_postgres:
            if manifest.get("postgres_dump") is not True:
                postgres_status = "blocked_missing_dump"
            else:
                postgres_status = _restore_postgres(
                    restore_dir / "runtime/database/postgres.sql",
                    postgres_restore_url,
                )
        if require_postgres and postgres_status != "pass":
            reason = f"PostgreSQL recovery proof incomplete: {postgres_status}"
            shutil.rmtree(restore_dir, ignore_errors=True)
            return _blocked_proof(
                plan=plan,
                bundle=bundle,
                reason=reason,
                integrity=integrity,
                restore_target=str(restore_dir),
                sqlite_status=sqlite_status,
                postgres_status=postgres_status,
            )
    except (OSError, ValueError, tarfile.TarError, sqlite3.DatabaseError, json.JSONDecodeError) as exc:
        shutil.rmtree(restore_dir, ignore_errors=True)
        return _blocked_proof(
            plan=plan,
            bundle=bundle,
            reason=str(exc),
            integrity=integrity,
            restore_target=str(restore_dir),
            sqlite_status=sqlite_status,
            postgres_status=postgres_status,
        )

    return {
        "schemaVersion": 1,
        "status": "pass",
        "createdAt": datetime.now(UTC).isoformat(),
        "planSha256": plan["planSha256"],
        "manifestSha256": plan["manifestSha256"],
        "bundlePath": str(bundle),
        "bundleSha256": integrity["bundle_sha256"],
        "integrity": integrity,
        "restoreTest": {
            "status": "pass",
            "target": str(restore_dir),
            "sqliteIntegrity": sqlite_status,
            "postgresRestore": postgres_status,
        },
    }
