from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import tempfile
import uuid
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return dt.datetime.now(dt.UTC).isoformat()


def new_run_id(prefix: str = "run") -> str:
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{prefix}_{stamp}_{uuid.uuid4().hex[:8]}"


def load_data(path: str | Path) -> dict[str, Any]:
    """Load JSON-compatible YAML without requiring PyYAML.

    The initial repo configs are written as JSON documents with `.yaml` extensions. If PyYAML is
    installed later, this function also accepts ordinary YAML.
    """

    p = Path(path)
    text = p.read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as json_error:
        try:
            import yaml  # type: ignore
        except ImportError:
            raise json_error
        data = yaml.safe_load(text)
    if not isinstance(data, dict):
        raise ValueError(f"{p} must contain a mapping")
    return data


def write_json(path: str | Path, payload: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    mode = p.stat().st_mode & 0o777 if p.exists() else 0o644
    fd, temporary_name = tempfile.mkstemp(dir=p.parent, prefix=f".{p.name}.", suffix=".tmp")
    temporary = Path(temporary_name)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, p)
    finally:
        if temporary.exists():
            temporary.unlink()


def file_integrity_receipt(path: str | Path) -> dict[str, Any]:
    target = Path(path)
    digest = hashlib.sha256()
    size_bytes = 0
    with target.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
            size_bytes += len(chunk)
    return {
        "path": str(target),
        "sha256": digest.hexdigest(),
        "size_bytes": size_bytes,
    }


def secure_atomic_write_json(
    path: str | Path,
    payload: Any,
    *,
    file_mode: int = 0o600,
    directory_mode: int = 0o700,
) -> None:
    """Atomically write sensitive JSON with owner-only permissions.

    A unique temporary file prevents concurrent writers from truncating each
    other's work.  Flushing both file content and the containing directory
    makes a completed receipt durable across abrupt process interruption.
    """

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(target.parent, directory_mode)
    fd, temporary_name = tempfile.mkstemp(
        dir=target.parent,
        prefix=f".{target.name}.",
        suffix=".tmp",
    )
    temporary = Path(temporary_name)
    try:
        os.fchmod(fd, file_mode)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
        os.chmod(target, file_mode)
        try:
            directory_fd = os.open(target.parent, os.O_RDONLY)
        except OSError:
            directory_fd = None
        if directory_fd is not None:
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
    finally:
        if temporary.exists():
            temporary.unlink()


def append_jsonl(path: str | Path, payload: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    p = Path(path)
    if not p.exists():
        return []
    rows: list[dict[str, Any]] = []
    with p.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def artifact_root() -> Path:
    return Path(os.environ.get("GETINFO_ARTIFACT_ROOT", "artifacts/runs"))


def run_dir(run_id: str, root: str | Path | None = None) -> Path:
    base = Path(root) if root is not None else artifact_root()
    if base.is_dir():
        existing = sorted(
            candidate / run_id
            for candidate in base.iterdir()
            if candidate.is_dir()
            and re.fullmatch(r"\d{4}-\d{2}-\d{2}", candidate.name)
            and (candidate / run_id).is_dir()
        )
        if existing:
            return existing[0]
    date = dt.datetime.now(dt.UTC).strftime("%Y-%m-%d")
    return base / date / run_id
