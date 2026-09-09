from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable


RUNTIME_DIRECTORIES = (
    "config",
    "contracts",
    "docs/ui-previews-v2",
    "harness",
    "infra",
    "launchd",
    "scripts",
    "src",
    "systemd",
)
RUNTIME_ROOT_FILES = (
    "docker-compose.yml",
    "package-lock.json",
    "package.json",
    "pyproject.toml",
)
IGNORED_PARTS = {".DS_Store", ".pytest_cache", "__pycache__"}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _runtime_files(repo_root: Path) -> Iterable[Path]:
    for root_name in RUNTIME_DIRECTORIES:
        root = repo_root / root_name
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*")):
            if path.is_symlink():
                raise ValueError(f"runtime release does not accept symlinks: {path.relative_to(repo_root)}")
            if not path.is_file():
                continue
            relative = path.relative_to(repo_root)
            if any(part in IGNORED_PARTS for part in relative.parts) or path.suffix == ".pyc":
                continue
            yield path
    for name in RUNTIME_ROOT_FILES:
        path = repo_root / name
        if path.is_file():
            yield path


def _git_source_commit(repo_root: Path) -> str | None:
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    value = commit.stdout.strip().lower()
    if (
        commit.returncode != 0
        or len(value) not in {40, 64}
        or any(character not in "0123456789abcdef" for character in value)
    ):
        return None
    status = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all", "--"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if status.returncode != 0 or status.stdout.strip():
        return None
    return value


def build_runtime_release(
    repo_root: str | Path,
    output_dir: str | Path,
    *,
    release_id: str,
) -> dict[str, Any]:
    source = Path(repo_root).expanduser().resolve()
    output = Path(output_dir).expanduser().resolve()
    if output.exists():
        raise FileExistsError(f"refusing to overwrite runtime release: {output}")
    if not source.is_dir():
        raise FileNotFoundError(f"repository root does not exist: {source}")
    normalized_release_id = release_id.strip()
    if not normalized_release_id or any(part in normalized_release_id for part in ("/", "\\", "..")):
        raise ValueError("release_id must be a non-empty path-safe label")

    output.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{output.name}.", dir=output.parent))
    records: dict[str, dict[str, int | str]] = {}
    try:
        for path in _runtime_files(source):
            relative = path.relative_to(source)
            target = staging / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
            records[relative.as_posix()] = {
                "sha256": _sha256(target),
                "sizeBytes": target.stat().st_size,
            }
        if not any(path.startswith("src/") for path in records):
            raise ValueError("runtime release has no source files")
        snapshot_sha256 = hashlib.sha256(
            json.dumps(records, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        git_commit = _git_source_commit(source)
        source_commit = git_commit or snapshot_sha256
        source_commit_kind = "git_commit" if git_commit else "runtime_tree_sha256"
        release_commit = staging / "RELEASE_COMMIT"
        release_commit.write_text(f"{source_commit}\n", encoding="utf-8")
        records["RELEASE_COMMIT"] = {
            "sha256": _sha256(release_commit),
            "sizeBytes": release_commit.stat().st_size,
        }
        tree_sha256 = hashlib.sha256(
            json.dumps(records, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        manifest = {
            "schemaVersion": 1,
            "status": "pass",
            "releaseId": normalized_release_id,
            "createdAt": datetime.now(UTC).isoformat(),
            "sourceCommit": source_commit,
            "sourceCommitKind": source_commit_kind,
            "treeSha256": tree_sha256,
            "fileCount": len(records),
            "files": records,
            "excludedClasses": ["artifacts", "browser_profiles", "cache", "output", "secrets", "tests", "tmp"],
        }
        (staging / "release-manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        staging.replace(output)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return {
        "status": "pass",
        "releaseId": normalized_release_id,
        "releasePath": str(output),
        "treeSha256": tree_sha256,
        "fileCount": len(records),
        "manifestPath": str(output / "release-manifest.json"),
    }


def verify_runtime_release(
    release_dir: str | Path,
    *,
    allowed_extra_paths: tuple[str, ...] = (),
) -> dict[str, Any]:
    root = Path(release_dir).expanduser().resolve()
    manifest_path = root / "release-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    records = manifest.get("files")
    if not isinstance(records, dict) or not records:
        raise ValueError("runtime release manifest has no files")
    expected = set(records)
    actual: set[str] = set()
    allowed = set(allowed_extra_paths)
    for path in root.rglob("*"):
        relative = path.relative_to(root).as_posix()
        if relative == "release-manifest.json" or relative in allowed:
            continue
        if any(part in IGNORED_PARTS for part in path.relative_to(root).parts) or path.suffix == ".pyc":
            continue
        if path.is_symlink():
            raise ValueError(f"runtime release contains undeclared symlink: {relative}")
        if path.is_file():
            actual.add(relative)
    extras = sorted(actual - expected)
    missing = sorted(expected - actual)
    if extras:
        raise ValueError(f"runtime release contains undeclared files: {extras[:10]}")
    if missing:
        raise ValueError(f"runtime release is missing declared files: {missing[:10]}")
    for relative, record in records.items():
        path = root / relative
        if _sha256(path) != str(record.get("sha256") or ""):
            raise ValueError(f"runtime release checksum mismatch: {relative}")
        if path.stat().st_size != int(record.get("sizeBytes") or -1):
            raise ValueError(f"runtime release size mismatch: {relative}")
    tree_sha256 = hashlib.sha256(
        json.dumps(records, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    if tree_sha256 != manifest.get("treeSha256"):
        raise ValueError("runtime release tree hash mismatch")
    return {
        "status": "pass",
        "releaseId": manifest.get("releaseId"),
        "treeSha256": tree_sha256,
        "verifiedFileCount": len(records),
    }


def activate_runtime_release(
    release_dir: str | Path,
    *,
    runtime_link: str | Path,
    shared_venv: str | Path,
) -> dict[str, Any]:
    """Wire an immutable release to shared dependencies and switch atomically."""

    release = Path(release_dir).expanduser().resolve()
    venv = Path(shared_venv).expanduser().resolve()
    python = venv / "bin/python"
    if not python.is_file() or not os.access(python, os.X_OK):
        raise FileNotFoundError(f"shared runtime Python is not executable: {python}")

    venv_link = release / ".venv"
    has_venv_link = os.path.lexists(venv_link)
    verify_runtime_release(
        release,
        allowed_extra_paths=(".venv",) if has_venv_link else (),
    )
    if has_venv_link:
        if not venv_link.is_symlink() or venv_link.resolve() != venv:
            raise ValueError(f"release has an unexpected .venv binding: {venv_link}")
    else:
        venv_link.symlink_to(venv, target_is_directory=True)
    verification = verify_runtime_release(release, allowed_extra_paths=(".venv",))

    runtime = Path(runtime_link).expanduser().absolute()
    runtime.parent.mkdir(parents=True, exist_ok=True)
    if os.path.lexists(runtime) and not runtime.is_symlink():
        raise ValueError(f"runtime pointer is not a symlink: {runtime}")
    previous_target = str(runtime.resolve()) if runtime.is_symlink() else None
    temporary = runtime.with_name(f".{runtime.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.symlink_to(release, target_is_directory=True)
        os.replace(temporary, runtime)
    finally:
        temporary.unlink(missing_ok=True)
    return {
        **verification,
        "runtimeLink": str(runtime),
        "sharedVenv": str(venv),
        "previousTarget": previous_target,
        "activeTarget": str(release),
    }


def archive_runtime_release(
    release_dir: str | Path,
    output_path: str | Path,
) -> dict[str, Any]:
    root = Path(release_dir).expanduser().resolve()
    output = Path(output_path).expanduser().resolve()
    if output.exists():
        raise FileExistsError(f"refusing to overwrite runtime release archive: {output}")
    verification = verify_runtime_release(root)
    manifest = json.loads((root / "release-manifest.json").read_text(encoding="utf-8"))
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.tmp")
    try:
        with tarfile.open(temporary, "w:gz", format=tarfile.PAX_FORMAT) as archive:
            for relative in ["release-manifest.json", *sorted(manifest["files"])]:
                archive.add(
                    root / relative,
                    arcname=f"{root.name}/{relative}",
                    recursive=False,
                )
        temporary.replace(output)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return {
        **verification,
        "archivePath": str(output),
        "archiveSizeBytes": output.stat().st_size,
        "archiveSha256": _sha256(output),
    }
