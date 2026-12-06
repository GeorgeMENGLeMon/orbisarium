"""Metadata-only measurements; this is not a retention manifest or delete plan."""

from __future__ import annotations

import os
import stat
import errno
from collections import defaultdict
from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.recovery_manifest import _is_secret, _retention_class


_OPAQUE_DIRECTORIES = frozenset({"secrets", ".secrets", "browser-profiles", "browser_profiles"})
_SECRET_FILENAMES = frozenset({"auth.json", "rclone.conf", "cookies", "cookies.sqlite", "Login Data"})


def _open_directory(root: Path) -> int:
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open(root.anchor, flags)
    try:
        for part in root.parts[1:]:
            child = os.open(part, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        return descriptor
    except OSError as exc:
        os.close(descriptor)
        if exc.errno in (errno.ELOOP, errno.ENOTDIR):
            raise ValueError("measurement root has a symlink or non-directory ancestor") from exc
        raise


def measure_roots(roots: Mapping[str, Path]) -> dict[str, Any]:
    """Measure explicit nonoverlapping roots without reading file contents."""
    if any(".." in path.expanduser().parts for path in roots.values()):
        raise ValueError("parent components are not allowed in measurement roots")
    normalized = {label: Path(os.path.abspath(path.expanduser())) for label, path in roots.items()}
    paths = list(normalized.values())
    for i, root in enumerate(paths):
        if any(root.is_relative_to(other) or other.is_relative_to(root) for other in paths[i + 1:]):
            raise ValueError("measurement roots overlap")

    files: list[dict[str, Any]] = []
    opaque: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    groups: dict[str, dict[str, int]] = defaultdict(
        lambda: {"logical_bytes": 0, "allocated_bytes": 0, "files": 0}
    )
    inodes: set[tuple[int, int]] = set()
    symlink_count = 0
    secret_count = 0
    for label, root in normalized.items():
        if any(part in _OPAQUE_DIRECTORIES for part in root.parts):
            opaque.append({"root": label, "path": "[protected_root]"})
            continue

        def onerror(exc: OSError) -> None:
            errors.append({"root": label, "reason": type(exc).__name__})

        try:
            root_fd = _open_directory(root)
        except FileNotFoundError:
            errors.append({"root": label, "reason": "missing_root"})
            continue
        except PermissionError as exc:
            onerror(exc)
            continue
        try:
            root_stat = os.fstat(root_fd)
            # Descriptor-anchored fwalk checks directory identity before descending.
            for current, dirs, names, current_fd in os.fwalk(
                ".", topdown=True, follow_symlinks=False, onerror=onerror, dir_fd=root_fd
            ):
                relative_dir = Path(current)
                retained = []
                for name in sorted(dirs):
                    try:
                        info = os.stat(name, dir_fd=current_fd, follow_symlinks=False)
                    except OSError as exc:
                        onerror(exc)
                        continue
                    if stat.S_ISLNK(info.st_mode):
                        symlink_count += 1
                    elif name in _OPAQUE_DIRECTORIES:
                        opaque.append({"root": label, "path": "[protected_directory]"})
                    else:
                        retained.append(name)
                dirs[:] = retained
                for name in sorted(names):
                    try:
                        info = os.stat(name, dir_fd=current_fd, follow_symlinks=False)
                    except OSError as exc:
                        onerror(exc)
                        continue
                    if stat.S_ISLNK(info.st_mode):
                        symlink_count += 1
                        continue
                    if not stat.S_ISREG(info.st_mode):
                        continue
                    relative = relative_dir / name
                    secret = _is_secret(relative) or name in _SECRET_FILENAMES
                    if secret:
                        secret_count += 1
                    inode = (info.st_dev, info.st_ino)
                    allocated = int(info.st_blocks) * 512
                    exclusive_accounting = allocated if inode not in inodes else 0
                    inodes.add(inode)
                    item = {
                        "root": label,
                        "path": f"[secret_excluded:{secret_count}]" if secret else relative.as_posix(),
                        "logical_bytes": info.st_size,
                        "allocated_bytes": exclusive_accounting,
                        "device": info.st_dev,
                        "inode": info.st_ino,
                        "links": info.st_nlink,
                        "mtime_ns": info.st_mtime_ns,
                        "retention_class": "secret_excluded" if secret else _retention_class(relative),
                    }
                    files.append(item)
                    key = f"{label}/[secret_excluded]" if secret else f"{label}/{'/'.join(relative.parts[:2])}"
                    groups[key]["logical_bytes"] += info.st_size
                    groups[key]["allocated_bytes"] += exclusive_accounting
                    groups[key]["files"] += 1
            try:
                check_fd = _open_directory(root)
                try:
                    check = os.fstat(check_fd)
                    if (check.st_dev, check.st_ino) != (root_stat.st_dev, root_stat.st_ino):
                        errors.append({"root": label, "reason": "root_changed_during_scan"})
                finally:
                    os.close(check_fd)
            except (OSError, ValueError):
                errors.append({"root": label, "reason": "root_changed_during_scan"})
        finally:
            os.close(root_fd)

    files.sort(key=lambda item: (item["root"], item["path"]))
    return {
        "schema_version": 1,
        "mode": "measurement_only",
        "status": "completed_with_gaps" if errors else "pass",
        "content_reads": 0,
        "deletion_authorized": False,
        "roots": {key: str(value) for key, value in normalized.items()},
        "summary": {
            "regular_file_count": len(files),
            "distinct_inode_count": len(inodes),
            "logical_bytes": sum(item["logical_bytes"] for item in files),
            "allocated_bytes": sum(item["allocated_bytes"] for item in files),
            "symlink_count": symlink_count,
            "opaque_directory_count": len(opaque),
            "secret_file_count": secret_count,
        },
        "measurement_limits": [
            "Opaque protected directories are not traversed or included in file totals.",
            "File blocks exclude directory metadata and do not measure exclusive APFS extents.",
            "Hardlinks are counted once physically; same-content files and APFS clones are not deduplicated.",
            "mtime is last modification, not proof of last use. No deletion safety is inferred.",
        ],
        "groups": dict(sorted(groups.items())),
        "files": files,
        "opaque_directories": opaque,
        "errors": errors,
    }
