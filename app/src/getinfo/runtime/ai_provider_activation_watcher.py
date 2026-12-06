from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable, Mapping

from getinfo.runtime.ai_provider_activation import activate_ai_provider_after_auth
from getinfo.runtime.ai_provider_blocker_task import persist_ai_provider_blocker_task
from getinfo.runtime.ai_provider_handoff import create_ai_provider_handoff
from getinfo.runtime.ai_provider_readiness import run_ai_provider_readiness
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import utc_now, write_json


ReadinessRunner = Callable[..., dict[str, Any]]
ActivationRunner = Callable[..., dict[str, Any]]
HandoffRunner = Callable[..., dict[str, Any]]


def _stamp(value: str) -> str:
    return re.sub(r"[-:]", "", value).replace("+00:00", "Z").replace(".", "")


def _latest_activation(deployment_dir: Path) -> dict[str, Any] | None:
    candidates = sorted(
        deployment_dir.glob("ai-provider-activation-[0-9]*.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    for path in candidates:
        try:
            import json

            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(raw, dict):
            raw["_path"] = str(path)
            return raw
    return None


WATCHED_ACTIVATION_INPUTS = [
    "contracts/daily-heavy-intelligence.yaml",
    "config/research-agents.yaml",
    "config/expert-lens-profiles.yaml",
    "config/expert-lens-depth-rubric.yaml",
    "src/getinfo/intelligence/ai_agents.py",
    "src/getinfo/intelligence/daily_heavy.py",
    "src/getinfo/intelligence/expert_lens_depth_runner.py",
    "src/getinfo/intelligence/expert_lens_rag.py",
    "src/getinfo/runtime/ai_provider_activation.py",
    "src/getinfo/runtime/ai_provider_readiness.py",
    "scripts/activate_ai_provider_after_auth.py",
    "scripts/ai_provider_readiness.py",
    "scripts/run_contract.py",
    "scripts/expert_lens_acceptance.py",
]


def _activation_staleness(repo: Path, latest_activation: dict[str, Any] | None) -> dict[str, Any]:
    if not latest_activation or not latest_activation.get("_path"):
        return {"stale": False, "reason": "", "newerInputs": []}
    activation_path = Path(str(latest_activation["_path"]))
    try:
        activation_mtime = activation_path.stat().st_mtime
    except OSError:
        return {"stale": True, "reason": "activation_artifact_missing", "newerInputs": []}
    newer: list[dict[str, Any]] = []
    for relative in WATCHED_ACTIVATION_INPUTS:
        path = repo / relative
        if not path.exists():
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if mtime > activation_mtime:
            newer.append({"path": relative, "mtime": mtime})
    return {
        "stale": bool(newer),
        "reason": "watched_inputs_newer_than_activation" if newer else "",
        "newerInputs": newer,
    }


def run_ai_provider_activation_watcher(
    *,
    repo_root: str | Path,
    profile_name: str | None = None,
    timestamp: str | None = None,
    execute: bool = True,
    force: bool = False,
    skip_daily_heavy: bool = False,
    skip_expert_lens: bool = False,
    timeout_seconds: int = 900,
    source_env: Mapping[str, str] | None = None,
    readiness_runner: ReadinessRunner = run_ai_provider_readiness,
    activation_runner: ActivationRunner = activate_ai_provider_after_auth,
    handoff_runner: HandoffRunner = create_ai_provider_handoff,
) -> dict[str, Any]:
    """Watch AI-provider readiness and resume activation automatically.

    This is the missing "after manual auth, keep going" layer. It never stores
    credentials and never treats missing credentials as success. It simply
    records readiness, writes a handoff while blocked, and runs the existing
    activation chain once a provider becomes available.
    """

    repo = Path(repo_root).expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=source_env, repo_root=repo)
    created_at = timestamp or utc_now()
    deployment_dir = profile.paths["home"] / "artifacts" / "deployment"
    deployment_dir.mkdir(parents=True, exist_ok=True)
    artifact_path = deployment_dir / f"ai-provider-activation-watcher-{_stamp(created_at)}.json"

    readiness = readiness_runner(
        profile_name=profile.name,
        repo_root=repo,
        env=source_env,
        timestamp=created_at,
        write_artifact=True,
    )
    readiness_status = str(readiness.get("status") or "unknown")
    latest_activation = _latest_activation(deployment_dir)
    already_activated = (
        latest_activation is not None
        and str(latest_activation.get("status") or "") == "pass"
        and str(latest_activation.get("profile") or "") == profile.name
    )
    activation_staleness = _activation_staleness(repo, latest_activation)
    activation_fresh = already_activated and not activation_staleness["stale"]

    activation: dict[str, Any] | None = None
    handoff: dict[str, Any] | None = None
    action = ""
    status = "unknown"
    if readiness_status != "pass":
        action = "handoff_blocked"
        status = "blocked"
        handoff = handoff_runner(
            profile_name=profile.name,
            env=source_env,
            repo_root=repo,
            timestamp=created_at,
            write_artifact=True,
        )
        blocker_task = persist_ai_provider_blocker_task(
            profile_name=profile.name,
            repo_root=repo,
            env=source_env,
            readiness=readiness,
            handoff=handoff,
            timestamp=created_at,
            write_artifact=True,
        )
    elif activation_fresh and not force:
        action = "idle_already_activated"
        status = "pass"
        blocker_task = None
    elif not execute:
        action = "activation_planned"
        status = "planned"
        blocker_task = None
        activation = activation_runner(
            profile_name=profile.name,
            repo_root=repo,
            execute=False,
            skip_daily_heavy=skip_daily_heavy,
            skip_expert_lens=skip_expert_lens,
            timestamp=created_at,
            timeout_seconds=timeout_seconds,
            source_env=source_env,
        )
    else:
        action = "activation_executed"
        blocker_task = None
        activation = activation_runner(
            profile_name=profile.name,
            repo_root=repo,
            execute=True,
            skip_daily_heavy=skip_daily_heavy,
            skip_expert_lens=skip_expert_lens,
            timestamp=created_at,
            timeout_seconds=timeout_seconds,
            source_env=source_env,
        )
        status = "pass" if activation.get("status") == "pass" else "fail"

    result = {
        "schemaVersion": 1,
        "status": status,
        "createdAt": created_at,
        "profile": profile.name,
        "repo": str(repo),
        "home": str(profile.paths["home"]),
        "execute": execute,
        "force": force,
        "action": action,
        "readinessStatus": readiness_status,
        "readinessArtifactPath": str(readiness.get("artifactPath") or ""),
        "latestActivationPath": str(latest_activation.get("_path") if latest_activation else ""),
        "alreadyActivated": already_activated,
        "activationFresh": activation_fresh,
        "activationStaleness": activation_staleness,
        "activationStatus": str(activation.get("status") if activation else ""),
        "activationArtifactPath": str(activation.get("artifactPath") if activation else ""),
        "handoffStatus": str(handoff.get("status") if handoff else ""),
        "handoffJsonPath": str(handoff.get("jsonPath") if handoff else ""),
        "handoffMarkdownPath": str(handoff.get("markdownPath") if handoff else ""),
        "blockerTaskStatus": str(blocker_task.get("status") if blocker_task else ""),
        "blockerTaskArtifactPath": str(blocker_task.get("artifactPath") if blocker_task else ""),
        "blockerTaskId": str((blocker_task.get("task") or {}).get("id") if blocker_task else ""),
        "nextAction": ""
        if status == "pass"
        else "Complete the recommended AI-provider handoff, then this watcher will resume activation automatically.",
        "artifactPath": str(artifact_path),
    }
    write_json(artifact_path, result)
    return result
