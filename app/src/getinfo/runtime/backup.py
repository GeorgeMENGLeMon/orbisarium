from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.bundle import estimate_runtime_bundle_source_bytes, export_runtime_bundle
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import utc_now


class BackupCapacityError(RuntimeError):
    pass


def _backup_timestamp(timestamp: str | None = None) -> str:
    value = (timestamp or utc_now()).strip()
    return value.replace("-", "").replace(":", "").replace("+00:00", "Z")


def _remote_target(remote: str) -> str:
    return remote.rstrip("/") + "/runtime-bundles"


def _copy_to_remote(bundle_path: Path, remote: str | None) -> dict[str, Any]:
    if not remote:
        return {"status": "skipped_no_remote"}
    if shutil.which("rclone") is None:
        return {"status": "skipped_missing_rclone", "remote": _remote_target(remote)}
    target = _remote_target(remote)
    subprocess.run(["rclone", "copy", str(bundle_path), target], check=True)
    return {"status": "copied", "remote": target}


def run_runtime_backup(
    *,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    output_dir: str | Path | None = None,
    include_cache: bool = False,
    include_postgres_dump: bool = True,
    rclone_remote: str | None = None,
    timestamp: str | None = None,
) -> dict[str, Any]:
    """Create a portable backup bundle and optionally copy it to rclone storage.

    The backup format intentionally reuses the runtime bundle exporter so a
    VPS/PC restore path exercises the same migratable artifact used for manual
    exports. Secrets, browser profiles, and Codex auth are excluded by the
    exporter.
    """

    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo_root)
    stamp = _backup_timestamp(timestamp)
    destination = Path(output_dir).expanduser().resolve() if output_dir else profile.paths["backups"] / "runtime-bundles"
    destination.mkdir(parents=True, exist_ok=True)
    estimate = estimate_runtime_bundle_source_bytes(
        profile_name=profile.name,
        env=env,
        repo_root=profile.paths["repo"],
        include_cache=include_cache,
    )
    configured_minimum = int(
        (env or os.environ).get("GETINFO_BACKUP_MIN_FREE_BYTES", 512 * 1024 * 1024)
    )
    required_free = max(configured_minimum, int(estimate["sourceBytes"] * 1.05) + 64 * 1024 * 1024)
    available_free = shutil.disk_usage(destination).free
    if available_free < required_free:
        raise BackupCapacityError(
            f"insufficient free space for streamed backup: available={available_free} required={required_free}"
        )
    preflight = {
        "status": "pass",
        "sourceBytes": estimate["sourceBytes"],
        "sourceFileCount": estimate["sourceFileCount"],
        "availableBytes": available_free,
        "requiredBytes": required_free,
    }
    bundle_path = destination / f"getinformation-runtime-{stamp}.tar.gz"
    bundle = export_runtime_bundle(
        output_path=bundle_path,
        profile_name=profile.name,
        env=env,
        repo_root=profile.paths["repo"],
        include_cache=include_cache,
        include_postgres_dump=include_postgres_dump,
    )
    remote = rclone_remote if rclone_remote is not None else profile.rclone_remote
    remote_copy = _copy_to_remote(Path(bundle["bundle_path"]), remote)
    return {
        **bundle,
        "backup_timestamp": stamp,
        "output_dir": str(destination),
        "capacity_preflight": preflight,
        "remote_copy": remote_copy,
    }
