from __future__ import annotations

import re
import json
from pathlib import Path
from typing import Any, Mapping

from getinfo.runtime.ai_provider_readiness import run_ai_provider_readiness
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import utc_now, write_json


def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _status_from_readiness(readiness: dict[str, Any]) -> str:
    return "ready" if readiness.get("status") == "pass" else "blocked"


def _load_json(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _latest_json(root: Path, pattern: str) -> Path | None:
    if not root.exists():
        return None
    matches = [path for path in root.glob(pattern) if path.is_file()]
    if not matches:
        return None
    matches.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return matches[0]


def _provider_waiting_progress(home: Path) -> dict[str, Any]:
    deployment = home / "artifacts" / "deployment"
    bridge_path = _latest_json(deployment, "expert-lens-backlog-bridge-*.json")
    executor_path = _latest_json(deployment, "expert-lens-backlog-executor-*.json")
    bridge = _load_json(bridge_path)
    executor = _load_json(executor_path)
    after = executor.get("after") if isinstance(executor.get("after"), dict) else {}
    status_counts = after.get("statusCounts") if isinstance(after.get("statusCounts"), dict) else {}
    task_counts = after.get("taskCounts") if isinstance(after.get("taskCounts"), dict) else {}
    return {
        "bridgeStatus": str(bridge.get("status") or ""),
        "executorStatus": str(executor.get("status") or ""),
        "bridgeArtifact": str(bridge_path or ""),
        "executorArtifact": str(executor_path or ""),
        "insertedTaskCount": int(bridge.get("insertedTaskCount") or 0),
        "candidateTaskCount": int(bridge.get("candidateTaskCount") or 0),
        "manualBlockedTaskCount": int(bridge.get("manualBlockedTaskCount") or 0),
        "completedTaskCount": int(status_counts.get("completed") or 0),
        "blockedTaskCount": int(status_counts.get("blocked") or 0),
        "taskTypeCounts": {str(key): int(value or 0) for key, value in task_counts.items()},
        "expertCorpusDocumentCount": int(after.get("expertCorpusDocumentCount") or 0),
        "expertIdeaSignatureCount": int(after.get("expertIdeaSignatureCount") or 0),
        "sourceDocumentCount": int(after.get("sourceDocumentCount") or 0),
        "documentChunkCount": int(after.get("documentChunkCount") or 0),
    }


def _provider_path(
    *,
    provider_id: str,
    title: str,
    status: str,
    setup: list[str],
    verify: str,
    activate: str,
    notes: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "id": provider_id,
        "title": title,
        "status": status,
        "setupCommands": setup,
        "verificationCommand": verify,
        "activationCommand": activate,
        "notes": notes or [],
    }


def _provider_paths(readiness: dict[str, Any], *, repo: Path, profile_name: str) -> list[dict[str, Any]]:
    diagnostics = readiness.get("providerDiagnostics") if isinstance(readiness.get("providerDiagnostics"), dict) else {}
    cpa = diagnostics.get("cpaChatgpt") if isinstance(diagnostics.get("cpaChatgpt"), dict) else {}
    gemini = diagnostics.get("geminiApiKey") if isinstance(diagnostics.get("geminiApiKey"), dict) else {}
    vertex = diagnostics.get("vertexGemini") if isinstance(diagnostics.get("vertexGemini"), dict) else {}
    codex = diagnostics.get("codexCli") if isinstance(diagnostics.get("codexCli"), dict) else {}
    activation = f"cd {repo} && sudo GETINFO_HOME=/opt/getinformation .venv/bin/python scripts/activate_ai_provider_after_auth.py --profile {profile_name} --execute"
    return [
        _provider_path(
            provider_id="cpa_chatgpt",
            title="CPA / ChatGPT-compatible high-reasoning provider",
            status="configured" if cpa.get("configured") else "needs_secret",
            setup=[
                "export CPA_API_KEY='<paste key in local trusted shell>'",
                "export CPA_BASE_URL='<optional OpenAI-compatible base URL>'",
                f"python3 scripts/ai_provider_bootstrap.py --profile {profile_name} --host info --provider cpa --include-secrets",
                f"python3 scripts/ai_provider_bootstrap.py --profile {profile_name} --host info --provider cpa --include-secrets --env-file /path/to/provider.env",
                f"python3 scripts/ai_provider_bootstrap.py --profile {profile_name} --host info --provider cpa --include-secrets --json-file /path/to/cpa-provider.json",
            ],
            verify=f"ssh info 'cd {repo} && sudo GETINFO_HOME=/opt/getinformation .venv/bin/python scripts/ai_provider_readiness.py --profile {profile_name}'",
            activate=f"ssh info '{activation}'",
            notes=["Preferred for ChatGPT high/xhigh critic and synthesis lanes when available."],
        ),
        _provider_path(
            provider_id="gemini_api_key",
            title="Gemini API-key provider",
            status="configured" if gemini.get("configured") else "needs_secret",
            setup=[
                "export GEMINI_API_KEY='<paste key in local trusted shell>'",
                "export GETINFO_GEMINI_API_MODEL='gemini-2.5-pro'",
                f"python3 scripts/ai_provider_bootstrap.py --profile {profile_name} --host info --provider gemini --include-secrets",
                f"python3 scripts/ai_provider_bootstrap.py --profile {profile_name} --host info --provider gemini --include-secrets --env-file /path/to/provider.env",
            ],
            verify=f"ssh info 'cd {repo} && sudo GETINFO_HOME=/opt/getinformation .venv/bin/python scripts/ai_provider_readiness.py --profile {profile_name}'",
            activate=f"ssh info '{activation}'",
            notes=["Good fallback/reviewer route when CPA is unavailable."],
        ),
        _provider_path(
            provider_id="vertex_gemini",
            title="Vertex Gemini via Google Cloud ADC",
            status=(
                "ready"
                if vertex.get("gcloudAvailable") and vertex.get("projectConfigured") and vertex.get("locationConfigured") and vertex.get("adcTokenAvailable")
                else "needs_adc_login"
                if vertex.get("gcloudAvailable") and vertex.get("projectConfigured") and vertex.get("locationConfigured")
                else "needs_gcloud_or_project_config"
            ),
            setup=[
                "ssh info 'gcloud auth application-default login --no-launch-browser'",
                f"ssh info 'cd {repo} && sudo GETINFO_HOME=/opt/getinformation .venv/bin/python scripts/ai_provider_readiness.py --profile {profile_name}'",
            ],
            verify=f"ssh info 'gcloud auth application-default print-access-token >/dev/null && cd {repo} && sudo GETINFO_HOME=/opt/getinformation .venv/bin/python scripts/ai_provider_readiness.py --profile {profile_name}'",
            activate=f"ssh info '{activation}'",
            notes=[
                "The VPS already has gcloud/project/location when status is needs_adc_login.",
                "ADC login is intentionally manual and should not be hidden in unattended scripts.",
            ],
        ),
        _provider_path(
            provider_id="codex_cli",
            title="Codex CLI fallback provider",
            status="available" if codex.get("available") else "needs_cli_auth",
            setup=[
                "Install Codex CLI on the VPS service account.",
                "Authenticate Codex CLI so `codex exec` can run non-interactively.",
            ],
            verify=f"ssh info 'command -v codex && cd {repo} && sudo GETINFO_HOME=/opt/getinformation GETINFO_CODEX_READINESS_SMOKE=1 .venv/bin/python scripts/ai_provider_readiness.py --profile {profile_name}'",
            activate=f"ssh info '{activation}'",
            notes=["Useful as a fallback, but it is counted ready only after a non-interactive `codex exec` smoke probe passes."],
        ),
    ]


def _post_auth_recovery_plan(*, repo: Path, profile_name: str) -> dict[str, Any]:
    watcher_command = (
        f"ssh info 'cd {repo} && sudo GETINFO_HOME=/opt/getinformation "
        f".venv/bin/python scripts/ai_provider_activation_watcher.py --repo-root {repo} --profile {profile_name} --execute --force'"
    )
    activation_command = (
        f"ssh info 'cd {repo} && sudo GETINFO_HOME=/opt/getinformation "
        f".venv/bin/python scripts/activate_ai_provider_after_auth.py --profile {profile_name} --execute'"
    )
    return {
        "watcherCommand": watcher_command,
        "directActivationCommand": activation_command,
        "automaticWhenSystemdTimerActive": True,
        "chain": [
            "ai_provider_readiness",
            "daily_heavy_dynamic_contract",
            "expert_lens_acceptance",
            "goal_loop_status",
        ],
        "expectedArtifacts": [
            "artifacts/deployment/ai-provider-readiness-*.json",
            "artifacts/deployment/ai-provider-activation-*.json",
            "artifacts/runs/*/*/expert-lens-debate.json",
            "artifacts/deployment/expert-lens-acceptance-*.json",
            "artifacts/goals/*/progress.json",
        ],
        "successCriteria": [
            "ai-provider-readiness status is pass for vps_public",
            "activation status is pass",
            "expert-lens acceptance status is pass",
            "goal-loop no longer reports ai_provider_readiness as a known blocker",
        ],
    }


def _recommended_path(paths: list[dict[str, Any]]) -> dict[str, Any]:
    ready = next((item for item in paths if item["status"] in {"ready", "configured", "available"}), None)
    if ready:
        return {"provider": ready["id"], "reason": "This route is already configured or available; run verification and post-auth activation."}
    vertex = next((item for item in paths if item["id"] == "vertex_gemini" and item["status"] == "needs_adc_login"), None)
    if vertex:
        return {"provider": "vertex_gemini", "reason": "GCloud, project, and location are already configured; only ADC login is missing."}
    return {"provider": "cpa_chatgpt", "reason": "CPA/ChatGPT-compatible key is the most direct route for high-reasoning critic/orchestrator lanes."}


def _markdown(result: dict[str, Any]) -> str:
    lines = [
        "# GetInformation AI Provider Handoff",
        "",
        f"- Status: `{result['status']}`",
        f"- Profile: `{result['profile']}`",
        f"- Repo: `{result['repo']}`",
        f"- Env file: `{result['envFile']}`",
        f"- Recommended path: `{result['recommendedPath']['provider']}`",
        f"- Reason: {result['recommendedPath']['reason']}",
        "",
        "## Current Blocker",
        "",
    ]
    blockers = result.get("blockers") or []
    lines.extend([f"- {item}" for item in blockers] or ["- None"])
    progress = result.get("providerWaitingProgress") if isinstance(result.get("providerWaitingProgress"), dict) else {}
    if progress:
        lines.extend(
            [
                "",
                "## Provider-Waiting Progress",
                "",
                f"- bridge: `{progress.get('bridgeStatus') or 'unknown'}`",
                f"- executor: `{progress.get('executorStatus') or 'unknown'}`",
                f"- inserted expert-lens tasks: `{progress.get('insertedTaskCount', 0)}`",
                f"- completed bridge tasks: `{progress.get('completedTaskCount', 0)}`",
                f"- manual blocked tasks: `{progress.get('manualBlockedTaskCount', 0)}`",
                f"- expert corpus documents: `{progress.get('expertCorpusDocumentCount', 0)}`",
                f"- expert idea signatures: `{progress.get('expertIdeaSignatureCount', 0)}`",
                f"- source documents: `{progress.get('sourceDocumentCount', 0)}`",
                f"- document chunks: `{progress.get('documentChunkCount', 0)}`",
                f"- latest bridge artifact: `{progress.get('bridgeArtifact') or ''}`",
                f"- latest executor artifact: `{progress.get('executorArtifact') or ''}`",
            ]
        )
    lines.extend(["", "## Provider Paths", ""])
    for path in result.get("providerPaths", []):
        lines.extend(
            [
                f"### {path['title']}",
                "",
                f"- id: `{path['id']}`",
                f"- status: `{path['status']}`",
                "",
                "Setup:",
            ]
        )
        lines.extend([f"```bash\n{command}\n```" for command in path.get("setupCommands", [])])
        lines.extend(
            [
                "Verify:",
                f"```bash\n{path['verificationCommand']}\n```",
                "Activate after auth:",
                f"```bash\n{path['activationCommand']}\n```",
                "",
            ]
        )
        if path.get("notes"):
            lines.append("Notes:")
            lines.extend([f"- {note}" for note in path["notes"]])
            lines.append("")
    recovery = result.get("postAuthRecovery") if isinstance(result.get("postAuthRecovery"), dict) else {}
    if recovery:
        lines.extend(
            [
                "## After Auth: Resume The Research Loop",
                "",
                "If the systemd watcher is active, it will retry automatically. To force the full recovery chain immediately:",
                "```bash",
                str(recovery.get("watcherCommand") or ""),
                "```",
                "",
                "Recovery chain:",
            ]
        )
        lines.extend([f"- `{step}`" for step in recovery.get("chain", [])])
        lines.extend(["", "Success criteria:"])
        lines.extend([f"- {item}" for item in recovery.get("successCriteria", [])])
    lines.extend(
        [
            "## Secret Safety",
            "",
            "- This handoff does not include API keys or OAuth tokens.",
            "- Bootstrap commands copy secrets only from your current trusted shell when `--include-secrets` is explicit.",
            "- Activation artifacts redact known secret values from stdout/stderr.",
        ]
    )
    return "\n".join(lines).rstrip() + "\n"


def create_ai_provider_handoff(
    *,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    timestamp: str | None = None,
    write_artifact: bool = True,
) -> dict[str, Any]:
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo)
    created_at = timestamp or utc_now()
    readiness = run_ai_provider_readiness(
        profile_name=profile.name,
        env=env,
        repo_root=repo,
        timestamp=created_at,
        write_artifact=write_artifact,
    )
    env_file = profile.paths["secrets"] / "env" / "getinformation.env"
    paths = _provider_paths(readiness, repo=repo, profile_name=profile.name)
    blockers: list[str] = []
    if readiness.get("status") != "pass":
        blockers.append("No high-reasoning provider is currently selectable for dynamic research agents.")
    vertex = readiness.get("providerDiagnostics", {}).get("vertexGemini", {}) if isinstance(readiness.get("providerDiagnostics"), dict) else {}
    if vertex.get("gcloudAvailable") and vertex.get("projectConfigured") and vertex.get("locationConfigured") and not vertex.get("adcTokenAvailable"):
        blockers.append("Vertex Gemini is closest to ready, but application-default credentials are missing.")
    result = {
        "schemaVersion": 1,
        "status": _status_from_readiness(readiness),
        "createdAt": created_at,
        "profile": profile.name,
        "repo": str(repo),
        "home": str(profile.paths["home"]),
        "envFile": str(env_file),
        "readinessArtifact": readiness.get("artifactPath", ""),
        "readinessStatus": readiness.get("status"),
        "providerWaitingProgress": _provider_waiting_progress(profile.paths["home"]),
        "recommendedPath": _recommended_path(paths),
        "blockers": blockers,
        "providerPaths": paths,
        "postAuthRecovery": _post_auth_recovery_plan(repo=repo, profile_name=profile.name),
    }
    if write_artifact:
        deployment_dir = profile.paths["home"] / "artifacts" / "deployment"
        stamp = _artifact_stamp(created_at)
        json_path = deployment_dir / f"ai-provider-handoff-{stamp}.json"
        md_path = deployment_dir / f"ai-provider-handoff-{stamp}.md"
        result["jsonPath"] = str(json_path)
        result["markdownPath"] = str(md_path)
        write_json(json_path, result)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(_markdown(result), encoding="utf-8")
    return result
