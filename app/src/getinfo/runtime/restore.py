from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.bundle import import_runtime_bundle
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import utc_now, write_json


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def run_runtime_restore(
    *,
    bundle_path: str | Path,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    restore_postgres: bool = False,
    timestamp: str | None = None,
) -> dict[str, Any]:
    """Restore a portable GetInformation runtime bundle.

    This is a small named runner around `import_runtime_bundle` so operators and
    system docs have a symmetric backup/restore interface. The importer
    bootstraps safe non-secret env files and intentionally does not restore API
    keys, Codex auth, browser cookies, or other machine-local secrets.
    """

    bundle = Path(bundle_path).expanduser().resolve()
    created_at = timestamp or utc_now()
    result = import_runtime_bundle(
        bundle,
        profile_name=profile_name,
        env=env,
        repo_root=repo_root,
        restore_postgres=restore_postgres,
    )
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo_root)
    artifact_path = profile.paths["home"] / "artifacts" / "deployment" / f"restore-acceptance-{_artifact_stamp(created_at)}.json"
    restored = {
        **result,
        "status": "pass",
        "createdAt": created_at,
        "profile": profile.name,
        "restore_mode": "portable_runtime_bundle",
        "restoreMode": "portable_runtime_bundle",
        "sqliteRuntimeStateRestored": bool(result.get("sqlite_runtime_state_restored")),
        "artifactPath": str(artifact_path),
    }
    write_json(artifact_path, restored)
    return restored
