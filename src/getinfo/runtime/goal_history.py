from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import re
import tarfile
import tempfile
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any


_DATE_DIRECTORY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MANIFEST_MEMBER = "_goal_history_manifest.json"


class GoalHistoryArchiveError(RuntimeError):
    pass


def _canonical_json(value: object) -> bytes:
    return (
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        + "\n"
    ).encode("utf-8")


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(
        dir=path.parent,
        prefix=f".{path.name}.",
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _archive_candidates(repo_root: Path, before_date: date) -> tuple[Path, ...]:
    goals_root = repo_root / "artifacts" / "goals"
    if not goals_root.is_dir():
        return ()
    selected: list[Path] = []
    for candidate in sorted(goals_root.iterdir()):
        if not candidate.is_dir() or candidate.is_symlink():
            continue
        if not _DATE_DIRECTORY.fullmatch(candidate.name):
            continue
        try:
            candidate_date = date.fromisoformat(candidate.name)
        except ValueError:
            continue
        if candidate_date < before_date:
            selected.append(candidate)
    return tuple(selected)


def _inventory(
    repo_root: Path,
    source_directories: tuple[Path, ...],
) -> tuple[dict[str, Any], ...]:
    entries: list[dict[str, Any]] = []
    for source_directory in source_directories:
        for candidate in sorted(source_directory.rglob("*")):
            if candidate.is_symlink():
                raise GoalHistoryArchiveError(
                    f"goal history symlink is not archivable: {candidate}"
                )
            if candidate.is_dir():
                continue
            if not candidate.is_file():
                raise GoalHistoryArchiveError(
                    f"goal history contains a non-regular file: {candidate}"
                )
            stat_before = candidate.stat()
            digest = _sha256_file(candidate)
            stat_after = candidate.stat()
            if (
                stat_before.st_size != stat_after.st_size
                or stat_before.st_mtime_ns != stat_after.st_mtime_ns
                or stat_before.st_ino != stat_after.st_ino
            ):
                raise GoalHistoryArchiveError(
                    f"goal history source changed during inventory: {candidate}"
                )
            entries.append(
                {
                    "path": candidate.relative_to(repo_root).as_posix(),
                    "sizeBytes": stat_after.st_size,
                    "mtimeNs": stat_after.st_mtime_ns,
                    "sha256": digest,
                }
            )
    return tuple(entries)


def _normalized_tar_info(name: str, size: int) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name=name)
    info.size = size
    info.mode = 0o600
    info.mtime = 0
    info.uid = 0
    info.gid = 0
    info.uname = ""
    info.gname = ""
    return info


def build_goal_history_archive(
    *,
    repo_root: str | Path,
    output_dir: str | Path,
    before_date: date,
    timestamp: str | None = None,
) -> Path:
    repo = Path(repo_root).expanduser().resolve()
    output = Path(output_dir).expanduser().resolve()
    source_directories = _archive_candidates(repo, before_date)
    if not source_directories:
        raise GoalHistoryArchiveError("no goal history directories match the cutoff")
    entries = _inventory(repo, source_directories)
    if not entries:
        raise GoalHistoryArchiveError("selected goal history contains no files")

    stamp = timestamp or datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    first_day = source_directories[0].name.replace("-", "")
    last_day = source_directories[-1].name.replace("-", "")
    stem = f"getinformation-goals-{first_day}-{last_day}-{stamp}"
    archive_path = output / f"{stem}.tar.gz"
    summary_path = output / f"{stem}.summary.json"
    if archive_path.exists() or summary_path.exists():
        raise FileExistsError(archive_path if archive_path.exists() else summary_path)
    output.mkdir(parents=True, exist_ok=True)

    manifest = {
        "schemaVersion": 1,
        "repoRoot": str(repo),
        "beforeDate": before_date.isoformat(),
        "sourceDirectories": [
            directory.relative_to(repo).as_posix()
            for directory in source_directories
        ],
        "fileCount": len(entries),
        "sourceBytes": sum(int(entry["sizeBytes"]) for entry in entries),
        "files": list(entries),
    }
    manifest_bytes = _canonical_json(manifest)
    fd, temporary_name = tempfile.mkstemp(
        dir=output,
        prefix=f".{archive_path.name}.",
    )
    os.close(fd)
    temporary = Path(temporary_name)
    try:
        with temporary.open("wb") as raw:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as compressed:
                with tarfile.open(mode="w", fileobj=compressed) as archive:
                    archive.addfile(
                        _normalized_tar_info(_MANIFEST_MEMBER, len(manifest_bytes)),
                        io.BytesIO(manifest_bytes),
                    )
                    for entry in entries:
                        source = repo / str(entry["path"])
                        with source.open("rb") as handle:
                            archive.addfile(
                                _normalized_tar_info(
                                    str(entry["path"]),
                                    int(entry["sizeBytes"]),
                                ),
                                handle,
                            )
        temporary.replace(archive_path)
    finally:
        temporary.unlink(missing_ok=True)

    summary = {
        "schemaVersion": 1,
        "status": "pass",
        "createdAt": datetime.now(UTC).isoformat(),
        "repoRoot": str(repo),
        "beforeDate": before_date.isoformat(),
        "archive": str(archive_path),
        "archiveBytes": archive_path.stat().st_size,
        "archiveSha256": _sha256_file(archive_path),
        "manifestSha256": _sha256_bytes(manifest_bytes),
        "fileCount": manifest["fileCount"],
        "sourceBytes": manifest["sourceBytes"],
        "sourceDirectories": manifest["sourceDirectories"],
        "sourcesRemoved": False,
    }
    _write_json_atomic(summary_path, summary)
    verify_goal_history_archive(summary_path)
    return summary_path


def _load_summary(summary_path: str | Path) -> tuple[Path, dict[str, Any], Path]:
    path = Path(summary_path).expanduser().resolve()
    try:
        summary = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError) as exc:
        raise GoalHistoryArchiveError("goal history summary is unreadable") from exc
    if not isinstance(summary, dict) or summary.get("status") != "pass":
        raise GoalHistoryArchiveError("goal history summary is not a passing receipt")
    archive_path = Path(str(summary.get("archive") or "")).expanduser().resolve()
    if not archive_path.is_file():
        raise GoalHistoryArchiveError("goal history archive is missing")
    if _sha256_file(archive_path) != summary.get("archiveSha256"):
        raise GoalHistoryArchiveError("goal history archive hash mismatch")
    return path, summary, archive_path


def _read_verified_manifest(
    summary: dict[str, Any],
    archive_path: Path,
) -> dict[str, Any]:
    try:
        with tarfile.open(archive_path, mode="r:gz") as archive:
            members = archive.getmembers()
            names = [member.name for member in members]
            if len(names) != len(set(names)):
                raise GoalHistoryArchiveError("goal history archive has duplicate members")
            if _MANIFEST_MEMBER not in names:
                raise GoalHistoryArchiveError("goal history archive manifest is missing")
            manifest_member = archive.getmember(_MANIFEST_MEMBER)
            manifest_handle = archive.extractfile(manifest_member)
            if manifest_handle is None:
                raise GoalHistoryArchiveError("goal history archive manifest is unreadable")
            manifest_bytes = manifest_handle.read()
            if _sha256_bytes(manifest_bytes) != summary.get("manifestSha256"):
                raise GoalHistoryArchiveError("goal history manifest hash mismatch")
            manifest = json.loads(manifest_bytes)
            expected_files = {
                str(entry["path"]): entry for entry in manifest.get("files", [])
            }
            if set(names) != {_MANIFEST_MEMBER, *expected_files}:
                raise GoalHistoryArchiveError("goal history archive member set mismatch")
            for member in members:
                if member.name == _MANIFEST_MEMBER:
                    continue
                member_path = Path(member.name)
                if member_path.is_absolute() or ".." in member_path.parts:
                    raise GoalHistoryArchiveError("unsafe goal history archive path")
                if not member.isfile():
                    raise GoalHistoryArchiveError("goal history archive member is not regular")
                handle = archive.extractfile(member)
                if handle is None:
                    raise GoalHistoryArchiveError("goal history archive member is unreadable")
                content = handle.read()
                expected = expected_files[member.name]
                if len(content) != int(expected["sizeBytes"]):
                    raise GoalHistoryArchiveError("goal history archive member size mismatch")
                if _sha256_bytes(content) != expected["sha256"]:
                    raise GoalHistoryArchiveError("goal history archive member hash mismatch")
    except (OSError, tarfile.TarError, ValueError, KeyError, TypeError) as exc:
        if isinstance(exc, GoalHistoryArchiveError):
            raise
        raise GoalHistoryArchiveError("goal history archive verification failed") from exc
    if not isinstance(manifest, dict):
        raise GoalHistoryArchiveError("goal history archive manifest is invalid")
    return manifest


def verify_goal_history_archive(summary_path: str | Path) -> dict[str, Any]:
    _, summary, archive_path = _load_summary(summary_path)
    manifest = _read_verified_manifest(summary, archive_path)
    if str(manifest.get("repoRoot")) != str(summary.get("repoRoot")):
        raise GoalHistoryArchiveError("goal history archive repo binding mismatch")
    if manifest.get("beforeDate") != summary.get("beforeDate"):
        raise GoalHistoryArchiveError("goal history archive cutoff mismatch")
    if int(manifest.get("fileCount", -1)) != int(summary.get("fileCount", -2)):
        raise GoalHistoryArchiveError("goal history archive file count mismatch")
    if int(manifest.get("sourceBytes", -1)) != int(summary.get("sourceBytes", -2)):
        raise GoalHistoryArchiveError("goal history archive byte count mismatch")
    return {
        "status": "pass",
        "archive": str(archive_path),
        "archiveSha256": summary["archiveSha256"],
        "fileCount": int(manifest["fileCount"]),
        "sourceBytes": int(manifest["sourceBytes"]),
        "sourceDirectories": list(manifest["sourceDirectories"]),
    }


def execute_goal_history_archive(summary_path: str | Path) -> dict[str, Any]:
    path, summary, archive_path = _load_summary(summary_path)
    manifest = _read_verified_manifest(summary, archive_path)
    repo = Path(str(summary["repoRoot"])).expanduser().resolve()
    expected_paths = {
        str(entry["path"]): entry for entry in manifest.get("files", [])
    }
    source_directories = tuple(
        repo / str(relative) for relative in manifest.get("sourceDirectories", [])
    )

    current_paths: set[str] = set()
    for directory in source_directories:
        if not directory.is_dir() or directory.is_symlink():
            raise GoalHistoryArchiveError("goal history source changed before execution")
        for candidate in directory.rglob("*"):
            if candidate.is_symlink() or (not candidate.is_dir() and not candidate.is_file()):
                raise GoalHistoryArchiveError("goal history source changed before execution")
            if candidate.is_file():
                current_paths.add(candidate.relative_to(repo).as_posix())
    if current_paths != set(expected_paths):
        raise GoalHistoryArchiveError("goal history source changed before execution")

    for relative_path, expected in expected_paths.items():
        candidate = repo / relative_path
        stat = candidate.stat()
        if (
            stat.st_size != int(expected["sizeBytes"])
            or stat.st_mtime_ns != int(expected["mtimeNs"])
            or _sha256_file(candidate) != expected["sha256"]
        ):
            raise GoalHistoryArchiveError(
                f"goal history source changed before execution: {relative_path}"
            )

    reclaimed_bytes = sum(int(entry["sizeBytes"]) for entry in expected_paths.values())
    for relative_path in sorted(expected_paths):
        (repo / relative_path).unlink()
    for directory in sorted(source_directories, key=lambda item: len(item.parts), reverse=True):
        for nested in sorted(
            (item for item in directory.rglob("*") if item.is_dir()),
            key=lambda item: len(item.parts),
            reverse=True,
        ):
            nested.rmdir()
        directory.rmdir()

    receipt = {
        **summary,
        "status": "pass",
        "executedAt": datetime.now(UTC).isoformat(),
        "sourcesRemoved": True,
        "removedFileCount": len(expected_paths),
        "reclaimedBytes": reclaimed_bytes,
    }
    execution_path = path.with_name(path.name.replace(".summary.json", ".execution.json"))
    _write_json_atomic(execution_path, receipt)
    receipt["executionReceipt"] = str(execution_path)
    return receipt


__all__ = [
    "GoalHistoryArchiveError",
    "build_goal_history_archive",
    "execute_goal_history_archive",
    "verify_goal_history_archive",
]
