from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from copy import deepcopy
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterator


_SECRET_PARTS = frozenset({".secrets", "secrets", "browser-profiles"})
_EPHEMERAL_PARTS = frozenset({".pytest_cache", "__pycache__", "node_modules"})
_IMMUTABLE_CAPTURE_PARTS = frozenset(
    {
        "evidence",
        "private-snapshots",
        "private-social-full-crawl",
        "personal-feeds",
        "source_documents",
    }
)
_PRUNED_ROOT_PARTS = frozenset({".git", ".worktrees", "worktrees", ".superpowers"})


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_secret(relative_path: Path) -> bool:
    parts = set(relative_path.parts)
    if parts & _SECRET_PARTS:
        return True
    name = relative_path.name
    return name == ".env" or (name.startswith(".env.") and name != ".env.example")


def _retention_class(relative_path: Path) -> str:
    parts = set(relative_path.parts)
    path_text = relative_path.as_posix()
    if _is_secret(relative_path):
        return "secret_excluded"
    if parts & _IMMUTABLE_CAPTURE_PARTS:
        return "immutable_evidence"
    if "reports" in parts:
        return "active_research"
    test_run = "runs" in parts and any(
        part.startswith("test_") or part.endswith("_test") or "_test_" in part
        for part in relative_path.parts
    )
    if parts & _EPHEMERAL_PARTS or "pytest-" in path_text or test_run:
        return "ephemeral"
    if "runs" in parts:
        return "reproducible_run"
    if "backups" in parts:
        return "retained_backup"
    if "data" in parts or relative_path.suffix.lower() in {".sqlite", ".sqlite3", ".db", ".dump"}:
        return "runtime_state"
    if "artifacts" in parts:
        return "artifact_unreviewed"
    return "source_or_configuration"


def _walk_files(
    root: Path,
    *,
    root_label: str,
    root_errors: list[dict[str, str]],
) -> Iterator[tuple[Path, Path]]:
    def record_error(exc: OSError) -> None:
        root_errors.append(
            {
                "source_root": root_label,
                "error_type": exc.__class__.__name__,
                "reason": "traversal_error",
            }
        )

    for current, dir_names, file_names in os.walk(
        root,
        topdown=True,
        onerror=record_error,
        followlinks=False,
    ):
        current_path = Path(current)
        symlink_dirs: list[str] = []
        retained_dirs: list[str] = []
        for name in sorted(dir_names):
            candidate = current_path / name
            relative_candidate = candidate.relative_to(root)
            if name in _PRUNED_ROOT_PARTS or relative_candidate.parts[:2] == (
                "artifacts",
                "recovery",
            ):
                continue
            if candidate.is_symlink():
                symlink_dirs.append(name)
            else:
                retained_dirs.append(name)
        dir_names[:] = retained_dirs
        for name in symlink_dirs:
            path = current_path / name
            yield path, path.relative_to(root)
        for name in sorted(file_names):
            path = current_path / name
            yield path, path.relative_to(root)


def _root_specs(repo_root: Path, runtime_root: Path) -> list[tuple[str, Path]]:
    # Preserve the lexical root so a caller cannot hide a sensitive root name
    # (for example, browser-profiles) behind a symlink before classification.
    repo = Path(os.path.abspath(os.fspath(repo_root.expanduser())))
    runtime = Path(os.path.abspath(os.fspath(runtime_root.expanduser())))
    if repo == runtime:
        return [("repo", repo)]
    return [("repo", repo), ("runtime", runtime)]


def build_recovery_manifest(repo_root: Path, runtime_root: Path) -> dict[str, Any]:
    """Inventory recoverable files without following links or reading secret content."""

    raw_entries: list[tuple[str, Path, Path]] = []
    root_errors: list[dict[str, str]] = []
    secret_roots: set[str] = set()
    for root_label, root in _root_specs(Path(repo_root), Path(runtime_root)):
        if set(root.parts) & _SECRET_PARTS:
            secret_roots.add(root_label)
        if root.is_symlink():
            raw_entries.append((root_label, root, Path(".")))
            continue
        if not root.exists():
            root_errors.append(
                {
                    "source_root": root_label,
                    "error_type": "FileNotFoundError",
                    "reason": "missing_root",
                }
            )
            continue
        raw_entries.extend(
            (root_label, path, relative)
            for path, relative in _walk_files(
                root,
                root_label=root_label,
                root_errors=root_errors,
            )
        )

    relative_counts = Counter(relative.as_posix() for _, _, relative in raw_entries)
    items: list[dict[str, Any]] = []
    class_counts: defaultdict[str, int] = defaultdict(int)
    class_bytes: defaultdict[str, int] = defaultdict(int)
    error_count = len(root_errors)

    for root_label, path, relative in raw_entries:
        relative_text = relative.as_posix()
        display_path = f"{root_label}/{relative_text}" if relative_counts[relative_text] > 1 else relative_text
        retention_class = (
            "secret_excluded" if root_label in secret_roots else _retention_class(relative)
        )
        item: dict[str, Any] = {
            "path": display_path,
            "source_root": root_label,
            "retention_class": retention_class,
            "kind": "file",
            "size_bytes": 0,
            "mtime_ns": None,
            "sha256": None,
            "link_target": None,
            "error_type": None,
        }
        try:
            stat_before = path.lstat()
            item["size_bytes"] = int(stat_before.st_size)
            item["mtime_ns"] = int(stat_before.st_mtime_ns)
            if path.is_symlink():
                item["kind"] = "symlink"
                item["link_target"] = os.readlink(path)
            elif retention_class != "secret_excluded":
                digest = _sha256(path)
                stat_after = path.lstat()
                stable = (
                    stat_before.st_size == stat_after.st_size
                    and stat_before.st_mtime_ns == stat_after.st_mtime_ns
                    and stat_before.st_ino == stat_after.st_ino
                )
                if stable:
                    item["sha256"] = digest
                else:
                    item["error_type"] = "changed_during_scan"
                    error_count += 1
        except OSError as exc:
            item["error_type"] = exc.__class__.__name__
            error_count += 1
        items.append(item)
        class_counts[retention_class] += 1
        class_bytes[retention_class] += int(item["size_bytes"])

    items.sort(key=lambda item: str(item["path"]))
    created_at = datetime.now(UTC).isoformat()
    return {
        "schema_version": 1,
        "status": "pass" if error_count == 0 else "completed_with_gaps",
        "created_at": created_at,
        "roots": {label: str(path) for label, path in _root_specs(Path(repo_root), Path(runtime_root))},
        "root_errors": root_errors,
        "summary": {
            "item_count": len(items),
            "error_count": error_count,
            "secret_content_field_count": 0,
            "counts_by_retention_class": dict(sorted(class_counts.items())),
            "bytes_by_retention_class": dict(sorted(class_bytes.items())),
        },
        "items": items,
    }


def redact_manifest_for_output(manifest: dict[str, Any]) -> dict[str, Any]:
    """Return an artifact-safe copy with secret paths and targets anonymized."""

    redacted = deepcopy(manifest)
    secret_index = 0
    for item in redacted.get("items", []):
        if item.get("kind") == "symlink":
            item["link_target"] = None
        if item.get("retention_class") != "secret_excluded":
            continue
        secret_index += 1
        item["path"] = f"[secret_excluded:{secret_index:06d}]"
    redacted.setdefault("summary", {})["redacted_secret_path_count"] = secret_index
    return redacted


def _markdown_summary(manifest: dict[str, Any]) -> str:
    summary = manifest.get("summary", {})
    lines = [
        "# GetInformation Recovery Manifest",
        "",
        f"- Status: `{manifest.get('status', 'unknown')}`",
        f"- Created: `{manifest.get('created_at', 'unknown')}`",
        f"- Items: `{int(summary.get('item_count', 0))}`",
        f"- Scan errors: `{int(summary.get('error_count', 0))}`",
        f"- Redacted secret paths: `{int(summary.get('redacted_secret_path_count', 0))}`",
        "",
        "## Retention Classes",
        "",
        "| Class | Files | Bytes |",
        "| --- | ---: | ---: |",
    ]
    counts = summary.get("counts_by_retention_class", {})
    sizes = summary.get("bytes_by_retention_class", {})
    for name in sorted(set(counts) | set(sizes)):
        lines.append(f"| `{name}` | {int(counts.get(name, 0))} | {int(sizes.get(name, 0))} |")

    visible_items = [
        item for item in manifest.get("items", []) if item.get("retention_class") != "secret_excluded"
    ]
    visible_items.sort(key=lambda item: (-int(item.get("size_bytes", 0)), str(item.get("path", ""))))
    lines.extend(["", "## Largest Non-Secret Files", ""])
    for item in visible_items[:50]:
        lines.append(
            f"- `{item.get('path')}`: {int(item.get('size_bytes', 0))} bytes "
            f"(`{item.get('retention_class')}`)"
        )
    lines.extend(
        [
            "",
            "## Safety",
            "",
            "Secret and browser-profile contents were not read or hashed. Their paths are anonymized ",
            "in artifact outputs. This manifest is an inventory only and authorizes no deletion.",
            "",
        ]
    )
    return "\n".join(lines)


def write_recovery_manifest(
    manifest: dict[str, Any],
    output_root: Path,
    *,
    timestamp: str | None = None,
) -> dict[str, Path]:
    """Write redacted JSON and Markdown recovery artifacts atomically."""

    stamp = timestamp or datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    parent = Path(output_root).expanduser().resolve()
    parent.mkdir(parents=True, exist_ok=True)
    output_dir = parent / stamp
    if output_dir.exists():
        raise FileExistsError(output_dir)
    safe_manifest = redact_manifest_for_output(manifest)
    stage = Path(tempfile.mkdtemp(prefix=f".{stamp}.", dir=parent))
    try:
        staged_json = stage / "manifest.json"
        staged_markdown = stage / "manifest.md"
        staged_sha256 = stage / "manifest.json.sha256"
        staged_json.write_text(
            json.dumps(safe_manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        staged_markdown.write_text(_markdown_summary(safe_manifest), encoding="utf-8")
        digest = hashlib.sha256(staged_json.read_bytes()).hexdigest()
        staged_sha256.write_text(f"{digest}  {staged_json.name}\n", encoding="ascii")
        stage.replace(output_dir)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    json_path = output_dir / "manifest.json"
    sha256_path = output_dir / "manifest.json.sha256"
    markdown_path = output_dir / "manifest.md"
    return {
        "output_dir": output_dir,
        "json_path": json_path,
        "markdown_path": markdown_path,
        "sha256_path": sha256_path,
    }
