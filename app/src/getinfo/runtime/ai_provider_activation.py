from __future__ import annotations

import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from getinfo.runtime.ai_provider_handoff import create_ai_provider_handoff
from getinfo.runtime.profile import RuntimeProfile, resolve_runtime_profile
from getinfo.utils import utc_now, write_json


CommandRunner = Callable[..., subprocess.CompletedProcess[str]]

SECRET_KEYS = {
    "CPA_API_KEY",
    "GETINFO_CPA_API_KEY",
    "CPA_BASE_URL",
    "GETINFO_CPA_BASE_URL",
    "GEMINI_API_KEY",
    "GETINFO_GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "GOOGLE_GENERATIVE_AI_API_KEY",
    "OPENAI_API_KEY",
    "CODEX_API_KEY",
}


@dataclass(frozen=True)
class ActivationStep:
    id: str
    title: str
    command: list[str]
    required: bool = True
    run_after_readiness: bool = True


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _env_file(profile: RuntimeProfile) -> Path:
    return profile.paths["secrets"] / "env" / "getinformation.env"


def _known_secret_values(env: Mapping[str, str], env_file: Path) -> list[str]:
    values: list[str] = []
    for key in SECRET_KEYS:
        value = str(env.get(key) or "").strip()
        if len(value) >= 4:
            values.append(value)
    if env_file.exists():
        try:
            for line in env_file.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#") or "=" not in stripped:
                    continue
                key, value = stripped.split("=", 1)
                if key.strip() in SECRET_KEYS and len(value.strip()) >= 4:
                    values.append(value.strip())
        except OSError:
            pass
    return sorted(set(values), key=len, reverse=True)


def _redact_text(text: str, secret_values: Sequence[str], *, limit: int = 2000) -> str:
    redacted = text or ""
    for value in secret_values:
        redacted = redacted.replace(value, "<redacted>")
    if len(redacted) > limit:
        return redacted[:limit] + "...<truncated>"
    return redacted


def _command_label(command: Sequence[str]) -> str:
    return " ".join(command)


def build_activation_steps(
    *,
    python_executable: str,
    profile_name: str | None,
    repo: Path,
    artifact_root: Path | None = None,
    timestamp: str | None = None,
    skip_daily_heavy: bool = False,
    skip_expert_lens: bool = False,
) -> list[ActivationStep]:
    profile_arg = profile_name or ""
    readiness_command = [
        python_executable,
        "scripts/ai_provider_readiness.py",
        "--repo-root",
        str(repo),
    ]
    if profile_arg:
        readiness_command.extend(["--profile", profile_arg])
    expert_command = [
        python_executable,
        "scripts/expert_lens_acceptance.py",
        "--repo-root",
        str(repo),
    ]
    if profile_arg:
        expert_command.extend(["--profile", profile_arg])
    steps = [
        ActivationStep(
            id="ai_provider_readiness",
            title="Verify at least one high-reasoning AI provider is available",
            command=readiness_command,
            required=True,
            run_after_readiness=False,
        )
    ]
    if not skip_daily_heavy:
        steps.append(
            ActivationStep(
                id="daily_heavy_dynamic_contract",
                title="Run the dynamic daily-heavy contract to exercise research agents",
                command=[
                    python_executable,
                    "scripts/run_contract.py",
                    "--contract",
                    "contracts/daily-heavy-intelligence.yaml",
                    "--project-root",
                    str(repo),
                ],
                required=True,
            )
        )
    elif not skip_expert_lens:
        stamp = _artifact_stamp(timestamp or utc_now())
        date_dir = (timestamp or utc_now())[:10]
        live_run_id = f"expert_lens_activation_{stamp}"
        live_artifact_dir = (artifact_root or (repo / "artifacts" / "runs")) / date_dir / live_run_id
        steps.append(
            ActivationStep(
                id="expert_lens_live_iteration",
                title="Generate a fresh closed-loop Expert Lens RAG + Debate artifact",
                command=[
                    python_executable,
                    "scripts/run_expert_lens_depth_iteration.py",
                    "--artifact-dir",
                    str(live_artifact_dir),
                    "--run-id",
                    live_run_id,
                    "--iteration-id",
                    live_run_id,
                    "--mode",
                    "dynamic",
                    "--timeout",
                    "120",
                    "--min-lenses",
                    "3",
                    "--max-lenses",
                    "3",
                    "--loop-iterations",
                    "4",
                    "--collect-expert-corpus",
                    "--max-corpus-sources",
                    "32",
                    "--expand-openalex-papers",
                    "--max-papers-per-lens",
                    "5",
                ],
                required=True,
            )
        )
    if not skip_expert_lens:
        steps.append(
            ActivationStep(
                id="expert_lens_acceptance",
                title="Validate Expert Lens RAG + Debate live artifact quality",
                command=expert_command,
                required=True,
            )
        )
    steps.append(
        ActivationStep(
            id="goal_loop_status",
            title="Refresh the private research OS goal-loop scoreboard",
            command=[python_executable, "scripts/goal_loop_status.py", "--repo-root", str(repo)],
            required=False,
            run_after_readiness=False,
        )
    )
    return steps


def _activation_env(profile: RuntimeProfile, source_env: Mapping[str, str], env_file: Path) -> dict[str, str]:
    env = dict(source_env)
    env.update(profile.safe_env())
    env.setdefault("GETINFO_ENV_FILE", str(env_file))
    env.setdefault("GETINFO_HOME", str(profile.paths["home"]))
    env.setdefault("GETINFO_SECRET_ROOT", str(profile.paths["secrets"]))
    return env


def _default_runner(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
    return subprocess.run(*args, **kwargs)


def _planned_step(step: ActivationStep) -> dict[str, Any]:
    return {
        "id": step.id,
        "title": step.title,
        "command": step.command,
        "shell": _command_label(step.command),
        "required": step.required,
        "status": "planned",
    }


def _skipped_step(step: ActivationStep, reason: str) -> dict[str, Any]:
    return {
        "id": step.id,
        "title": step.title,
        "command": step.command,
        "shell": _command_label(step.command),
        "required": step.required,
        "status": "skipped",
        "reason": reason,
    }


def _run_step(
    step: ActivationStep,
    *,
    repo: Path,
    env: Mapping[str, str],
    runner: CommandRunner,
    secret_values: Sequence[str],
    timeout_seconds: int,
) -> dict[str, Any]:
    try:
        completed = runner(
            step.command,
            cwd=str(repo),
            env=dict(env),
            text=True,
            capture_output=True,
            check=False,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        return {
            "id": step.id,
            "title": step.title,
            "command": step.command,
            "shell": _command_label(step.command),
            "required": step.required,
            "status": "fail",
            "returncode": None,
            "errorType": "TimeoutExpired",
            "stdoutTail": _redact_text(exc.stdout or "", secret_values),
            "stderrTail": _redact_text(exc.stderr or "", secret_values),
        }
    status = "pass" if completed.returncode == 0 else "fail"
    return {
        "id": step.id,
        "title": step.title,
        "command": step.command,
        "shell": _command_label(step.command),
        "required": step.required,
        "status": status,
        "returncode": completed.returncode,
        "stdoutTail": _redact_text(completed.stdout or "", secret_values),
        "stderrTail": _redact_text(completed.stderr or "", secret_values),
    }


def _refresh_handoff(
    *,
    profile_name: str,
    repo: Path,
    env: Mapping[str, str],
    timestamp: str,
    write_artifact: bool,
) -> dict[str, Any]:
    try:
        handoff = create_ai_provider_handoff(
            profile_name=profile_name,
            env=env,
            repo_root=repo,
            timestamp=timestamp,
            write_artifact=write_artifact,
        )
    except Exception as exc:  # pragma: no cover - defensive runtime guard
        return {
            "status": "fail",
            "errorType": exc.__class__.__name__,
            "reason": str(exc),
        }
    return {
        "status": "pass",
        "handoffStatus": handoff.get("status"),
        "recommendedProvider": (handoff.get("recommendedPath") or {}).get("provider")
        if isinstance(handoff.get("recommendedPath"), dict)
        else "",
        "recommendedReason": (handoff.get("recommendedPath") or {}).get("reason")
        if isinstance(handoff.get("recommendedPath"), dict)
        else "",
        "jsonPath": handoff.get("jsonPath", ""),
        "markdownPath": handoff.get("markdownPath", ""),
        "blockerCount": len(handoff.get("blockers") or []) if isinstance(handoff.get("blockers"), list) else 0,
    }


def _overall_status(*, execute: bool, step_results: list[dict[str, Any]]) -> str:
    if not execute:
        return "planned"
    required = [step for step in step_results if step.get("required")]
    if any(step.get("status") == "fail" for step in required):
        return "fail"
    if any(step.get("status") == "skipped" for step in required):
        return "fail"
    if any(step.get("status") == "skipped" for step in step_results):
        return "partial"
    if required and all(step.get("status") == "pass" for step in required):
        return "pass"
    return "partial"


def activate_ai_provider_after_auth(
    *,
    profile_name: str | None = None,
    repo_root: str | Path | None = None,
    execute: bool = False,
    skip_daily_heavy: bool = False,
    skip_expert_lens: bool = False,
    python_executable: str | None = None,
    timestamp: str | None = None,
    command_runner: CommandRunner | None = None,
    timeout_seconds: int = 900,
    source_env: Mapping[str, str] | None = None,
    write_artifact: bool = True,
    refresh_handoff: bool = True,
) -> dict[str, Any]:
    repo = Path(repo_root or ".").expanduser().resolve()
    source = source_env if source_env is not None else os.environ
    profile = resolve_runtime_profile(profile_name=profile_name, env=source, repo_root=repo)
    env_file = _env_file(profile)
    created_at = timestamp or utc_now()
    artifact_path = (
        profile.paths["home"]
        / "artifacts"
        / "deployment"
        / f"ai-provider-activation-{_artifact_stamp(created_at)}.json"
    )
    python = python_executable or sys.executable
    steps = build_activation_steps(
        python_executable=python,
        profile_name=profile.name,
        repo=repo,
        artifact_root=profile.paths["artifacts"],
        timestamp=created_at,
        skip_daily_heavy=skip_daily_heavy,
        skip_expert_lens=skip_expert_lens,
    )
    env = _activation_env(profile, source, env_file)
    secret_values = _known_secret_values(env, env_file)
    runner = command_runner or _default_runner
    step_results: list[dict[str, Any]] = []
    readiness_passed = False
    prior_required_failed = False

    if not execute:
        step_results = [_planned_step(step) for step in steps]
    else:
        for step in steps:
            if step.run_after_readiness and not readiness_passed:
                step_results.append(_skipped_step(step, "skipped_readiness_failed"))
                if step.required:
                    prior_required_failed = True
                continue
            if prior_required_failed and step.required:
                step_results.append(_skipped_step(step, "skipped_prior_required_failed"))
                continue
            result = _run_step(
                step,
                repo=repo,
                env=env,
                runner=runner,
                secret_values=secret_values,
                timeout_seconds=timeout_seconds,
            )
            step_results.append(result)
            if step.id == "ai_provider_readiness":
                readiness_passed = result["status"] == "pass"
                prior_required_failed = not readiness_passed
            elif step.required and result["status"] != "pass":
                prior_required_failed = True

    handoff_refresh = (
        _refresh_handoff(
            profile_name=profile.name,
            repo=repo,
            env=env,
            timestamp=created_at,
            write_artifact=write_artifact,
        )
        if refresh_handoff
        else {"status": "skipped", "reason": "refresh_handoff_disabled"}
    )

    result = {
        "schemaVersion": 1,
        "status": _overall_status(execute=execute, step_results=step_results),
        "createdAt": created_at,
        "profile": profile.name,
        "repo": str(repo),
        "home": str(profile.paths["home"]),
        "envFile": str(env_file),
        "execute": execute,
        "skipDailyHeavy": skip_daily_heavy,
        "skipExpertLens": skip_expert_lens,
        "steps": step_results,
        "handoffRefresh": handoff_refresh,
        "nextManualAction": ""
        if execute and handoff_refresh.get("handoffStatus") == "ready"
        else "Complete the recommended provider handoff action, then rerun this command with --execute.",
        "artifactPath": str(artifact_path),
    }
    if write_artifact:
        write_json(artifact_path, result)
    return result
