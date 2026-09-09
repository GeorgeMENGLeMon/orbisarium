from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import tarfile
import tempfile
from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.bootstrap import bootstrap_runtime
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.runtime.state import runtime_state_db_path
from getinfo.utils import utc_now

REPO_INCLUDE_DIRS = ("config", "contracts", "harness", "docs/architecture", "docs/operations", "systemd")
RUNTIME_INCLUDE_KEYS = ("artifacts", "reports")
RUNTIME_OPTIONAL_KEYS = ("cache",)
RUNTIME_EXTRA_RELS = (
    "artifacts/health",
    "artifacts/notifications",
    "artifacts/deployment",
    "artifacts/readiness",
    "artifacts/security",
)
EXCLUDED_KEYS = ("secrets", "browser_profiles")
EXCLUDED_RUNTIME_CLASSES = ("private_source_artifacts",)
NON_EXPORTABLE_ARTIFACT_DIRS = frozenset(
    {
        "agent-primary-results",
        "agent-critic-results",
        "agent-worker-results",
        "agent-shared-context",
        "agent-context-packs",
        "private-sources",
    }
)
CHECKSUM_MANIFEST = "checksums.json"
PRODUCTION_PROFILE_NAMES = frozenset({"vps_public", "vps_full"})


def _copy_tree(src: Path, dst: Path) -> int:
    if not src.exists():
        return 0
    if src.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        return 1
    count = 0
    for path in src.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(src)
        target = dst / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        count += 1
    return count


def _safe_rel(path: str) -> bool:
    candidate = Path(path)
    return not candidate.is_absolute() and ".." not in candidate.parts


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_checksum_manifest(stage: Path) -> Path:
    files: dict[str, dict[str, int | str]] = {}
    for path in sorted(stage.rglob("*")):
        if not path.is_file() or path.name == CHECKSUM_MANIFEST:
            continue
        rel = path.relative_to(stage).as_posix()
        files[rel] = {
            "sha256": _sha256_file(path),
            "sizeBytes": path.stat().st_size,
        }
    checksum_path = stage / CHECKSUM_MANIFEST
    checksum_path.write_text(
        json.dumps(
            {"schemaVersion": 1, "algorithm": "sha256", "files": files},
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    return checksum_path


def _validate_archive_members(archive: tarfile.TarFile) -> None:
    seen: set[str] = set()
    for member in archive.getmembers():
        if not _safe_rel(member.name):
            raise ValueError(f"Unsafe bundle member path: {member.name}")
        if member.name in seen:
            raise ValueError(f"Duplicate bundle member path: {member.name}")
        seen.add(member.name)
        if not (member.isfile() or member.isdir()):
            raise ValueError(f"Unsupported bundle member type: {member.name}")


def _verify_staged_checksums(stage: Path) -> dict[str, Any]:
    checksum_path = stage / CHECKSUM_MANIFEST
    if not checksum_path.is_file():
        raise ValueError("Runtime bundle has no checksums.json; legacy bundles are not recovery proof")
    payload = json.loads(checksum_path.read_text(encoding="utf-8"))
    if payload.get("algorithm") != "sha256" or not isinstance(payload.get("files"), dict):
        raise ValueError("Invalid runtime bundle checksum manifest")
    expected: dict[str, Any] = payload["files"]
    actual_paths = {
        path.relative_to(stage).as_posix()
        for path in stage.rglob("*")
        if path.is_file() and path.name != CHECKSUM_MANIFEST
    }
    if actual_paths != set(expected):
        missing = sorted(set(expected) - actual_paths)
        unexpected = sorted(actual_paths - set(expected))
        raise ValueError(
            f"Runtime bundle checksum coverage mismatch: missing={missing[:1]} unexpected={unexpected[:1]}"
        )
    verified_bytes = 0
    for rel in sorted(expected):
        record = expected[rel]
        path = stage / rel
        size = path.stat().st_size
        if int(record.get("sizeBytes", -1)) != size:
            raise ValueError(f"Runtime bundle checksum mismatch for {rel}: size changed")
        if record.get("sha256") != _sha256_file(path):
            raise ValueError(f"Runtime bundle checksum mismatch for {rel}: digest changed")
        verified_bytes += size
    return {
        "status": "pass",
        "verified_file_count": len(expected),
        "verified_bytes": verified_bytes,
        "checksum_manifest": CHECKSUM_MANIFEST,
    }


def verify_runtime_bundle_integrity(bundle_path: str | Path) -> dict[str, Any]:
    bundle = Path(bundle_path).expanduser().resolve()
    if not bundle.is_file():
        raise FileNotFoundError(bundle)
    with tempfile.TemporaryDirectory(prefix="getinfo-verify-") as tmp:
        stage = Path(tmp) / "stage"
        stage.mkdir()
        with tarfile.open(bundle, "r:gz") as archive:
            _validate_archive_members(archive)
            archive.extractall(stage, filter="data")
        result = _verify_staged_checksums(stage)
    return {
        **result,
        "bundle_path": str(bundle),
        "bundle_sha256": _sha256_file(bundle),
    }


def _pg_dump(database_url: str | None, output_path: Path) -> bool:
    if not database_url:
        raise RuntimeError(
            "PostgreSQL dump requested but database URL is not configured"
        )
    if shutil.which("pg_dump") is None:
        raise RuntimeError("PostgreSQL dump requested but pg_dump is not available")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            [
                "pg_dump",
                "--format=custom",
                "--file",
                str(output_path),
                database_url,
            ],
            check=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        output_path.unlink(missing_ok=True)
        raise RuntimeError("PostgreSQL pg_dump failed") from exc
    if not output_path.is_file() or output_path.stat().st_size == 0:
        output_path.unlink(missing_ok=True)
        raise RuntimeError("PostgreSQL pg_dump produced no dump data")
    return True


def _snapshot_sqlite(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    source_uri = f"file:{source.resolve().as_posix()}?mode=ro"
    with sqlite3.connect(source_uri, uri=True) as source_db, sqlite3.connect(destination) as target_db:
        source_db.backup(target_db)


def _portable_source_objects(
    *,
    object_root: Path,
    state_path: Path | None,
    verify_content: bool,
) -> tuple[dict[str, Path], dict[str, int]]:
    metadata = {
        "file_count": 0,
        "total_bytes": 0,
        "private_objects_excluded": 0,
        "unclassified_objects_excluded": 0,
    }
    if not object_root.exists():
        return {}, metadata

    all_objects = {
        path.relative_to(object_root).as_posix(): path
        for path in object_root.rglob("*")
        if path.is_file() and not path.is_symlink()
    }
    if not all_objects:
        return {}, metadata
    if state_path is None or not state_path.is_file():
        metadata["unclassified_objects_excluded"] = len(all_objects)
        return {}, metadata

    uri = f"file:{state_path.resolve().as_posix()}?mode=ro"
    with sqlite3.connect(uri, uri=True) as connection:
        tables = {
            str(row[0])
            for row in connection.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type='table'
                  AND name IN (
                    'source_document_versions_v2',
                    'source_document_representations_v2'
                  )
                """
            )
        }
        if "source_document_versions_v2" not in tables:
            metadata["unclassified_objects_excluded"] = len(all_objects)
            return {}, metadata
        rows = list(
            connection.execute(
                """
                SELECT object_path, content_sha256 AS expected_sha256, privacy_scope
                FROM source_document_versions_v2
                """
            )
        )
        if "source_document_representations_v2" in tables:
            rows.extend(
                connection.execute(
                    """
                    SELECT representation.object_path,
                           representation.representation_sha256 AS expected_sha256,
                           original.privacy_scope
                    FROM source_document_representations_v2 AS representation
                    JOIN source_document_versions_v2 AS original
                      ON original.id=representation.original_version_id
                    """
                )
            )

    public_rows: dict[str, str] = {}
    private_paths: set[str] = set()
    classified_paths: set[str] = set()
    for object_path, expected_sha256, privacy_scope in rows:
        relative = Path(str(object_path))
        if not _safe_rel(str(relative)):
            raise ValueError(f"Unsafe source object path in runtime state: {object_path}")
        normalized = relative.as_posix()
        classified_paths.add(normalized)
        if str(privacy_scope) == "public":
            previous = public_rows.get(normalized)
            if previous is not None and previous != str(expected_sha256):
                raise ValueError(
                    f"Conflicting public source object hashes for {normalized}"
                )
            public_rows[normalized] = str(expected_sha256)
        else:
            private_paths.add(normalized)

    portable: dict[str, Path] = {}
    for relative, expected_sha256 in sorted(public_rows.items()):
        if relative in private_paths:
            continue
        source = all_objects.get(relative)
        if source is None:
            raise FileNotFoundError(
                f"Public source object referenced by runtime state is missing: {relative}"
            )
        if verify_content and _sha256_file(source) != expected_sha256:
            raise ValueError(
                f"Public source object hash does not match runtime state: {relative}"
            )
        portable[f"runtime/data/source-objects/{relative}"] = source

    metadata["file_count"] = len(portable)
    metadata["total_bytes"] = sum(path.stat().st_size for path in portable.values())
    metadata["private_objects_excluded"] = len(
        set(all_objects).intersection(private_paths)
    )
    metadata["unclassified_objects_excluded"] = len(
        set(all_objects) - classified_paths
    )
    return portable, metadata


def _register_tree(
    source: Path,
    archive_prefix: Path,
    files: dict[str, Path],
) -> int:
    if not source.exists() or source.is_symlink():
        return 0
    candidates = [source] if source.is_file() else sorted(source.rglob("*"))
    count = 0
    for path in candidates:
        if not path.is_file() or path.is_symlink():
            continue
        rel = Path(path.name) if source.is_file() else path.relative_to(source)
        if any(part in NON_EXPORTABLE_ARTIFACT_DIRS for part in rel.parts):
            continue
        archive_name = (archive_prefix / rel).as_posix()
        existing = files.get(archive_name)
        if existing is not None and existing.resolve() != path.resolve():
            raise ValueError(f"Conflicting runtime bundle member: {archive_name}")
        if existing is None:
            files[archive_name] = path
            count += 1
    return count


def _profile_file_map(profile, *, include_cache: bool) -> tuple[dict[str, Path], dict[str, int]]:
    files: dict[str, Path] = {}
    copied: dict[str, int] = {}
    for rel in REPO_INCLUDE_DIRS:
        source = profile.paths["repo"] / rel
        copied[f"repo/{rel}"] = _register_tree(source, Path("repo") / rel, files)
    for key in RUNTIME_INCLUDE_KEYS:
        copied[f"runtime/{key}"] = _register_tree(
            profile.paths[key],
            Path("runtime") / _runtime_archive_rel(key),
            files,
        )
    for rel in RUNTIME_EXTRA_RELS:
        copied[f"runtime/{rel}"] = _register_tree(
            profile.paths["home"] / rel,
            Path("runtime") / rel,
            files,
        )
    if include_cache:
        for key in RUNTIME_OPTIONAL_KEYS:
            copied[f"runtime/{key}"] = _register_tree(
                profile.paths[key],
                Path("runtime") / _runtime_archive_rel(key),
                files,
            )
    return files, copied


def estimate_runtime_bundle_source_bytes(
    *,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    include_cache: bool = False,
) -> dict[str, int]:
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo_root)
    files, _ = _profile_file_map(profile, include_cache=include_cache)
    source_bytes = sum(path.stat(follow_symlinks=False).st_size for path in files.values())
    state_path = runtime_state_db_path(profile)
    if state_path is not None and state_path.is_file():
        source_bytes += state_path.stat().st_size
    source_objects, _ = _portable_source_objects(
        object_root=profile.paths["data"] / "source-objects",
        state_path=state_path,
        verify_content=False,
    )
    source_bytes += sum(path.stat().st_size for path in source_objects.values())
    return {
        "sourceBytes": source_bytes,
        "sourceFileCount": (
            len(files)
            + len(source_objects)
            + int(bool(state_path and state_path.is_file()))
        ),
    }


class _HashingReader:
    def __init__(self, handle) -> None:
        self._handle = handle
        self.digest = hashlib.sha256()

    def read(self, size: int = -1) -> bytes:
        data = self._handle.read(size)
        self.digest.update(data)
        return data


def _add_bytes(
    archive: tarfile.TarFile,
    archive_name: str,
    payload: bytes,
    checksums: dict[str, dict[str, int | str]] | None,
) -> None:
    info = tarfile.TarInfo(archive_name)
    info.size = len(payload)
    info.mode = 0o600
    info.mtime = 0
    archive.addfile(info, io.BytesIO(payload))
    if checksums is not None:
        checksums[archive_name] = {
            "sha256": hashlib.sha256(payload).hexdigest(),
            "sizeBytes": len(payload),
        }


def _add_streamed_file(
    archive: tarfile.TarFile,
    archive_name: str,
    source: Path,
) -> dict[str, int | str]:
    before = source.stat(follow_symlinks=False)
    if not stat.S_ISREG(before.st_mode):
        raise ValueError(f"Runtime bundle source is not a regular file: {source}")
    info = tarfile.TarInfo(archive_name)
    info.size = before.st_size
    info.mode = stat.S_IMODE(before.st_mode)
    info.mtime = int(before.st_mtime)
    with source.open("rb") as handle:
        reader = _HashingReader(handle)
        archive.addfile(info, reader)
    after = source.stat(follow_symlinks=False)
    if (
        before.st_dev != after.st_dev
        or before.st_ino != after.st_ino
        or before.st_size != after.st_size
        or before.st_mtime_ns != after.st_mtime_ns
    ):
        raise RuntimeError(f"Runtime bundle source changed while streaming: {archive_name}")
    return {"sha256": reader.digest.hexdigest(), "sizeBytes": before.st_size}


def _postgres_restore(database_url: str | None, database_dir: Path) -> bool:
    if not database_url:
        raise RuntimeError(
            "PostgreSQL restore requested but database URL is not configured"
        )
    custom_dump = database_dir / "postgres.dump"
    sql_dump = database_dir / "postgres.sql"
    if custom_dump.is_file():
        tool = "pg_restore"
        command = [
            tool,
            "--exit-on-error",
            "--dbname",
            database_url,
            str(custom_dump),
        ]
        run_kwargs: dict[str, Any] = {}
    elif sql_dump.is_file():
        tool = "psql"
        command = [
            tool,
            "--set",
            "ON_ERROR_STOP=1",
            "--dbname",
            database_url,
        ]
        run_kwargs = {"stdin": sql_dump.open("rb")}
    else:
        raise RuntimeError("PostgreSQL restore requested but the bundle has no dump")
    if shutil.which(tool) is None:
        stdin = run_kwargs.get("stdin")
        if stdin is not None:
            stdin.close()
        raise RuntimeError(
            f"PostgreSQL restore requested but {tool} is not available"
        )
    try:
        subprocess.run(command, check=True, **run_kwargs)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RuntimeError(f"PostgreSQL restore failed with {tool}") from exc
    finally:
        stdin = run_kwargs.get("stdin")
        if stdin is not None:
            stdin.close()
    return True


def _runtime_state_target(profile_paths: dict[str, Path], explicit_state_path: Path | None) -> Path:
    return explicit_state_path or (profile_paths["data"] / "runtime.sqlite")


def export_runtime_bundle(
    *,
    output_path: str | Path,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    include_cache: bool = False,
    include_postgres_dump: bool = True,
) -> dict[str, Any]:
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo_root)
    output = Path(output_path).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite existing runtime bundle: {output}")
    files, copied = _profile_file_map(profile, include_cache=include_cache)
    with tempfile.TemporaryDirectory(prefix="getinfo-bundle-") as tmp:
        sqlite_runtime_state_written = False
        state_path = runtime_state_db_path(profile)
        if state_path is not None and state_path.exists():
            target_state = Path(tmp) / "runtime.sqlite"
            _snapshot_sqlite(state_path, target_state)
            files["runtime/database/runtime.sqlite"] = target_state
            sqlite_runtime_state_written = True
        source_object_files, source_object_metadata = _portable_source_objects(
            object_root=profile.paths["data"] / "source-objects",
            state_path=(target_state if sqlite_runtime_state_written else None),
            verify_content=True,
        )
        files.update(source_object_files)
        copied["runtime/data/source-objects"] = len(source_object_files)
        pg_dump_written = False
        postgres_dump_requested = include_postgres_dump and (
            bool(profile.database_url) or profile.name in PRODUCTION_PROFILE_NAMES
        )
        if postgres_dump_requested:
            postgres_dump = Path(tmp) / "postgres.dump"
            pg_dump_written = _pg_dump(profile.database_url, postgres_dump)
            files["runtime/database/postgres.dump"] = postgres_dump
        manifest = {
            "schema_version": 2,
            "created_at": utc_now(),
            "profile": profile.name,
            "source_paths": {key: str(path) for key, path in profile.paths.items() if key not in EXCLUDED_KEYS},
            "included": sorted(key for key, count in copied.items() if count > 0),
            "copied_file_counts": copied,
            "postgres_dump": pg_dump_written,
            "postgres_dump_format": "custom" if pg_dump_written else None,
            "sqlite_runtime_state": sqlite_runtime_state_written,
            "public_source_objects": source_object_metadata,
            "excluded": [*EXCLUDED_KEYS, *EXCLUDED_RUNTIME_CLASSES],
            "checksum_manifest": CHECKSUM_MANIFEST,
            "restore_notes": [
                "Secrets, API keys, Codex auth, rclone config, and browser profiles are intentionally excluded.",
                "Private source artifacts stay on the local private-source host and are intentionally excluded.",
                "Run scripts/bootstrap_runtime.py on the target machine before or during import.",
            ],
        }
        manifest_bytes = (
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        ).encode("utf-8")
        temporary_output = output.with_name(f".{output.name}.tmp")
        checksums: dict[str, dict[str, int | str]] = {}
        try:
            with tarfile.open(temporary_output, "w:gz") as archive:
                _add_bytes(archive, "manifest.json", manifest_bytes, checksums)
                for archive_name, source in sorted(files.items()):
                    checksums[archive_name] = _add_streamed_file(
                        archive,
                        archive_name,
                        source,
                    )
                checksum_bytes = (
                    json.dumps(
                        {"schemaVersion": 1, "algorithm": "sha256", "files": checksums},
                        ensure_ascii=False,
                        indent=2,
                        sort_keys=True,
                    )
                    + "\n"
                ).encode("utf-8")
                _add_bytes(archive, CHECKSUM_MANIFEST, checksum_bytes, None)
            temporary_output.replace(output)
        except BaseException:
            temporary_output.unlink(missing_ok=True)
            raise
    return {
        "bundle_path": str(output),
        "profile": profile.name,
        "included": manifest["included"],
        "excluded": manifest["excluded"],
        "postgres_dump": pg_dump_written,
        "sqlite_runtime_state": sqlite_runtime_state_written,
    }


def _runtime_archive_rel(key: str) -> Path:
    if key == "artifacts":
        return Path("artifacts/runs")
    if key == "reports":
        return Path("artifacts/reports")
    if key == "cache":
        return Path("data/cache")
    return Path(key)


def _runtime_target_path(key_or_rel: Path, profile_paths: dict[str, Path]) -> Path:
    rel = str(key_or_rel)
    if rel.startswith("artifacts/runs"):
        return profile_paths["artifacts"] / Path(rel).relative_to("artifacts/runs")
    if rel.startswith("artifacts/reports"):
        return profile_paths["reports"] / Path(rel).relative_to("artifacts/reports")
    if rel.startswith("data/cache"):
        return profile_paths["cache"] / Path(rel).relative_to("data/cache")
    if rel.startswith("data/source-objects"):
        return (
            profile_paths["data"]
            / "source-objects"
            / Path(rel).relative_to("data/source-objects")
        )
    return profile_paths["home"] / rel


def import_runtime_bundle(
    bundle_path: str | Path,
    *,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    restore_postgres: bool = False,
) -> dict[str, Any]:
    bundle = Path(bundle_path).expanduser().resolve()
    if not bundle.exists():
        raise FileNotFoundError(bundle)
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo_root)
    bootstrap = bootstrap_runtime(profile_name=profile.name, env=env, repo_root=profile.paths["repo"])
    restored: list[str] = []
    with tempfile.TemporaryDirectory(prefix="getinfo-import-") as tmp:
        stage = Path(tmp) / "stage"
        stage.mkdir()
        with tarfile.open(bundle, "r:gz") as archive:
            _validate_archive_members(archive)
            archive.extractall(stage, filter="data")
        _verify_staged_checksums(stage)
        manifest_path = stage / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        _copy_tree(stage / "repo", profile.paths["repo"])
        restored.append("repo")
        runtime_root = stage / "runtime"
        if runtime_root.exists():
            for child in runtime_root.rglob("*"):
                if not child.is_file():
                    continue
                rel = child.relative_to(runtime_root)
                if rel.parts and rel.parts[0] in EXCLUDED_KEYS:
                    continue
                target = _runtime_target_path(rel, profile.paths)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(child, target)
            restored.append("runtime")
        postgres_restored = False
        sqlite_runtime_state_restored = False
        sqlite_state_dump = runtime_root / "database" / "runtime.sqlite"
        if sqlite_state_dump.exists():
            target_state = _runtime_state_target(profile.paths, runtime_state_db_path(profile))
            target_state.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(sqlite_state_dump, target_state)
            sqlite_runtime_state_restored = True
            restored.append("sqlite_runtime_state")
        if restore_postgres:
            postgres_restored = _postgres_restore(
                profile.database_url,
                runtime_root / "database",
            )
        target_manifest = profile.paths["home"] / "last-import-manifest.json"
        target_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    return {
        "profile": profile.name,
        "bundle_path": str(bundle),
        "manifest_path": str(target_manifest),
        "bootstrap": bootstrap,
        "restored": restored,
        "postgres_restored": postgres_restored,
        "sqlite_runtime_state_restored": sqlite_runtime_state_restored,
    }
