from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Mapping

from getinfo.intelligence import ai_agents
from getinfo.runtime.env import read_runtime_env_files
from getinfo.runtime.profile import resolve_runtime_profile
from getinfo.utils import utc_now, write_json


DEFAULT_AGENT_IDS = [
    "neutral_frontier_researcher_baseline",
    "expert_lens_worker",
    "expert_lens_cross_debate_critic",
]

def _artifact_stamp(timestamp: str) -> str:
    return re.sub(r"[-:]", "", timestamp).replace("+00:00", "Z").replace(".", "")


def _env_file(profile_paths: dict[str, Path]) -> Path:
    return profile_paths["secrets"] / "env" / "getinformation.env"


def _safe_env_markers(
    env_path: Path,
    env: Mapping[str, str] | None = None,
) -> dict[str, bool]:
    keys = {
        "CPA_API_KEY",
        "GETINFO_CPA_API_KEY",
        "GEMINI_API_KEY",
        "GETINFO_GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "GOOGLE_GENERATIVE_AI_API_KEY",
        "OPENAI_API_KEY",
        "GCP_PROJECT_ID",
        "GCP_LOCATION",
    }
    values = os.environ if env is None else env
    markers = {key: bool(values.get(key)) for key in sorted(keys)}
    if not env_path.exists():
        return markers
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return markers
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key = stripped.split("=", 1)[0].strip()
        if key in markers:
            markers[key] = True
    return markers


def _remediation(env_path: Path, diagnostics: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    diagnostics = diagnostics or {}
    vertex = diagnostics.get("vertexGemini") if isinstance(diagnostics.get("vertexGemini"), dict) else {}
    remediation: list[dict[str, Any]] = [
        {
            "id": "configure_cpa_chatgpt",
            "title": "Configure CPA / ChatGPT-compatible provider",
            "env_file": str(env_path),
            "required_env": ["CPA_API_KEY"],
            "optional_env": ["CPA_BASE_URL", "GETINFO_CPA_MODEL", "GETINFO_CPA_API_STYLE"],
            "command": "python3 scripts/ai_provider_bootstrap.py --profile vps_public --host info --provider cpa --include-secrets",
            "env_file_command": "python3 scripts/ai_provider_bootstrap.py --profile vps_public --host info --provider cpa --include-secrets --env-file /path/to/provider.env",
            "json_file_command": "python3 scripts/ai_provider_bootstrap.py --profile vps_public --host info --provider cpa --include-secrets --json-file /path/to/cpa-provider.json",
            "verification": "python3 scripts/ai_provider_readiness.py --profile vps_public",
            "post_auth_activation": "python3 scripts/activate_ai_provider_after_auth.py --profile vps_public --execute",
        },
        {
            "id": "configure_gemini_api_key",
            "title": "Configure Gemini API-key provider",
            "env_file": str(env_path),
            "required_env": ["GEMINI_API_KEY"],
            "optional_env": ["GETINFO_GEMINI_API_MODEL"],
            "command": "python3 scripts/ai_provider_bootstrap.py --profile vps_public --host info --provider gemini --include-secrets",
            "env_file_command": "python3 scripts/ai_provider_bootstrap.py --profile vps_public --host info --provider gemini --include-secrets --env-file /path/to/provider.env",
            "verification": "python3 scripts/ai_provider_readiness.py --profile vps_public",
            "post_auth_activation": "python3 scripts/activate_ai_provider_after_auth.py --profile vps_public --execute",
        },
        {
            "id": "configure_codex_cli",
            "title": "Install and authenticate Codex CLI fallback provider",
            "required_command": "codex exec",
            "optional_env": ["GETINFO_CODEX_MODEL"],
            "verification": "command -v codex && GETINFO_CODEX_READINESS_SMOKE=1 python3 scripts/ai_provider_readiness.py --profile vps_public",
            "post_auth_activation": "python3 scripts/activate_ai_provider_after_auth.py --profile vps_public --execute",
        },
    ]
    if not bool(vertex.get("gcloudAvailable")):
        remediation.insert(
            2,
            {
                "id": "install_vertex_gcloud_cli",
                "title": "Install Google Cloud CLI for Vertex Gemini",
                "env_file": str(env_path),
                "command": "sudo GETINFO_HOME=/opt/getinformation .venv/bin/python scripts/install_ai_provider_tool.py --tool gcloud --profile vps_public --execute",
                "verification": "command -v gcloud && python3 scripts/ai_provider_readiness.py --profile vps_public",
                "post_auth_activation": "python3 scripts/activate_ai_provider_after_auth.py --profile vps_public --execute",
            },
        )
    elif not bool(vertex.get("adcTokenAvailable")):
        remediation.insert(
            2,
            {
                "id": "vertex_adc_login_required",
                "title": "Authorize Vertex Gemini application-default credentials",
                "env_file": str(env_path),
                "required_command": "gcloud auth application-default login --no-launch-browser",
                "ssh_command": "ssh info 'gcloud auth application-default login --no-launch-browser'",
                "verification": "gcloud auth application-default print-access-token >/dev/null && python3 scripts/ai_provider_readiness.py --profile vps_public",
                "post_auth_activation": "python3 scripts/activate_ai_provider_after_auth.py --profile vps_public --execute",
                "notes": "This step requires an interactive Google login code. It is intentionally not automated with stored credentials.",
            },
        )
    return remediation


def _agent_status(agent_id: str, env: dict[str, str]) -> dict[str, Any]:
    route = ai_agents._agent_route(
        agent_id,
        env,
    )  # stable internal routing primitive for readiness inspection
    chain = ai_agents._provider_chain(route)
    reasoning_effort = str(
        route.get("reasoning_effort") or route.get("reasoning_tier") or ""
    ).strip().lower()
    providers = [
        {
            "provider": provider,
            "available": ai_agents._provider_available(provider, env),
            "model": ai_agents._route_model_for_provider(route, provider),
            "reasoning_effort": reasoning_effort,
        }
        for provider in chain
    ]
    selected = next((item for item in providers if item["available"]), None)
    return {
        "agent_id": agent_id,
        "route_id": route.get("route_id") or agent_id,
        "provider_chain": providers,
        "selected_provider": selected["provider"] if selected else "",
        "selected_model": selected.get("model") if selected else "",
        "status": "pass" if selected else "fail",
    }


def _provider_diagnostics(env_path: Path, env: dict[str, str]) -> dict[str, Any]:
    markers = _safe_env_markers(env_path, env)
    gcloud = ai_agents._find_gcloud()
    codex_readiness = ai_agents._codex_cli_readiness(env)
    return {
        "cpaChatgpt": {
            "configured": bool(markers.get("CPA_API_KEY") or markers.get("GETINFO_CPA_API_KEY")),
        },
        "geminiApiKey": {
            "configured": bool(
                markers.get("GEMINI_API_KEY")
                or markers.get("GETINFO_GEMINI_API_KEY")
                or markers.get("GOOGLE_API_KEY")
                or markers.get("GOOGLE_GENERATIVE_AI_API_KEY")
            ),
        },
        "vertexGemini": {
            "gcloudAvailable": bool(gcloud),
            "gcloudPath": gcloud or "",
            "projectConfigured": bool(markers.get("GCP_PROJECT_ID")),
            "locationConfigured": bool(markers.get("GCP_LOCATION")),
            "adcTokenAvailable": ai_agents._vertex_adc_available(env),
        },
        "codexCli": {
            "installed": bool(codex_readiness.get("installed")),
            "path": codex_readiness.get("path") or "",
            "smokeEnabled": bool(codex_readiness.get("smokeEnabled")),
            "smokePassed": bool(codex_readiness.get("smokePassed")),
            "available": bool(codex_readiness.get("available")),
            "errorType": codex_readiness.get("errorType") or "",
            "returncode": codex_readiness.get("returncode"),
        },
    }


def _model_reasoning_tier(
    model: object | None,
    reasoning_effort: object | None = None,
) -> str:
    effort = str(reasoning_effort or "").strip().lower()
    if effort in {"high", "xhigh", "max"}:
        return "high"
    if effort in {"minimal", "low", "medium", "mid"}:
        return "mid"
    raw = str(model or "").lower()
    if any(token in raw for token in ("xhigh", "5.5", "5.4", "pro", "opus", "reason")):
        return "high"
    if any(token in raw for token in ("flash", "mini", "haiku", "cheap")):
        return "mid"
    return "unknown"


def _provider_missing_reasons(provider: str, diagnostics: dict[str, Any]) -> list[str]:
    if provider == "cpa_chatgpt":
        cpa = diagnostics.get("cpaChatgpt") if isinstance(diagnostics.get("cpaChatgpt"), dict) else {}
        return [] if cpa.get("configured") else ["missing_cpa_api_key"]
    if provider == "gemini_api_key":
        gemini = diagnostics.get("geminiApiKey") if isinstance(diagnostics.get("geminiApiKey"), dict) else {}
        return [] if gemini.get("configured") else ["missing_gemini_api_key"]
    if provider == "vertex_gemini":
        vertex = diagnostics.get("vertexGemini") if isinstance(diagnostics.get("vertexGemini"), dict) else {}
        reasons: list[str] = []
        if not vertex.get("gcloudAvailable"):
            reasons.append("missing_gcloud_cli")
        if not vertex.get("projectConfigured"):
            reasons.append("missing_gcp_project_id")
        if not vertex.get("locationConfigured"):
            reasons.append("missing_gcp_location")
        if not vertex.get("adcTokenAvailable"):
            reasons.append("missing_vertex_adc_token")
        return reasons
    if provider == "codex":
        codex = diagnostics.get("codexCli") if isinstance(diagnostics.get("codexCli"), dict) else {}
        if codex.get("available"):
            return []
        if not codex.get("installed"):
            return ["missing_codex_cli"]
        return ["codex_cli_not_authenticated_or_exec_failed"]
    if provider == "openai":
        return [] if os.environ.get("OPENAI_API_KEY") else ["missing_openai_api_key"]
    if provider in {"", "off"}:
        return ["provider_disabled"]
    return []


def _provider_remediation_id(provider: str, diagnostics: dict[str, Any]) -> str:
    if provider == "cpa_chatgpt":
        return "configure_cpa_chatgpt"
    if provider == "gemini_api_key":
        return "configure_gemini_api_key"
    if provider == "vertex_gemini":
        vertex = diagnostics.get("vertexGemini") if isinstance(diagnostics.get("vertexGemini"), dict) else {}
        if not vertex.get("gcloudAvailable"):
            return "install_vertex_gcloud_cli"
        return "vertex_adc_login_required"
    if provider == "codex":
        return "configure_codex_cli"
    if provider == "openai":
        return "configure_openai_api_key"
    return "inspect_provider_configuration"


def _provider_readiness_matrix(agents: list[dict[str, Any]], diagnostics: dict[str, Any]) -> list[dict[str, Any]]:
    matrix: list[dict[str, Any]] = []
    for agent in agents:
        for rank, item in enumerate(agent.get("provider_chain") or [], start=1):
            if not isinstance(item, dict):
                continue
            provider = str(item.get("provider") or "")
            model = item.get("model")
            reasoning_effort = str(item.get("reasoning_effort") or "").strip().lower()
            reasoning_tier = _model_reasoning_tier(model, reasoning_effort)
            available = bool(item.get("available"))
            missing = [] if available else _provider_missing_reasons(provider, diagnostics)
            matrix.append(
                {
                    "agentId": agent.get("agent_id"),
                    "routeId": agent.get("route_id"),
                    "provider": provider,
                    "rank": rank,
                    "model": model,
                    "reasoningEffort": reasoning_effort,
                    "reasoningTier": reasoning_tier,
                    "available": available,
                    "selected": provider == agent.get("selected_provider"),
                    "missingReasons": missing,
                    "remediationId": "" if available else _provider_remediation_id(provider, diagnostics),
                    "supportsDynamicResearch": provider not in {"", "off"} and reasoning_tier in {"high", "mid", "unknown"},
                    "supportsHighReasoning": reasoning_tier == "high",
                }
            )
    return matrix


def _live_expert_lens_readiness(agents: list[dict[str, Any]], provider_matrix: list[dict[str, Any]]) -> dict[str, Any]:
    required = set(DEFAULT_AGENT_IDS)
    agent_status = {str(agent.get("agent_id")): str(agent.get("status")) for agent in agents}
    missing_agents = sorted(agent_id for agent_id in required if agent_status.get(agent_id) != "pass")
    selected = [item for item in provider_matrix if item.get("selected")]
    high_selected = [item for item in selected if item.get("supportsHighReasoning")]
    blocked_by_agent = [
        {
            "agentId": agent_id,
            "providerCandidates": [
                {
                    "provider": item.get("provider"),
                    "model": item.get("model"),
                    "missingReasons": item.get("missingReasons"),
                    "remediationId": item.get("remediationId"),
                }
                for item in provider_matrix
                if item.get("agentId") == agent_id
            ],
        }
        for agent_id in missing_agents
    ]
    return {
        "status": "pass" if not missing_agents and len(high_selected) >= len(required) else "fail",
        "requiredAgentIds": sorted(required),
        "readyAgentIds": sorted(agent_id for agent_id, status in agent_status.items() if agent_id in required and status == "pass"),
        "missingAgentIds": missing_agents,
        "selectedHighReasoningCount": len(high_selected),
        "blockedByAgent": blocked_by_agent,
        "nextAction": "run_live_expert_lens_pass" if not missing_agents else "complete_provider_remediation_then_rerun_readiness",
    }


def _fallback_artifact_path(repo: Path, created_at: str) -> Path:
    return repo / "artifacts" / "deployment" / f"ai-provider-readiness-{_artifact_stamp(created_at)}.json"


def _write_readiness_artifact(preferred_path: Path, fallback_path: Path, result: dict[str, Any]) -> Path:
    try:
        write_json(preferred_path, result)
        return preferred_path
    except OSError as exc:
        fallback_result = {
            **result,
            "status": "fail",
            "providerStatusBeforeArtifactWrite": result.get("status"),
            "preferredArtifactPath": str(preferred_path),
            "artifactPath": str(fallback_path),
            "artifactWriteStatus": "fallback",
            "artifactWriteError": f"{type(exc).__name__}: {exc}",
            "artifactAuthority": "local_fallback_not_authoritative_for_remote_profile",
        }
        write_json(fallback_path, fallback_result)
        result.update(
            {
                "status": "fail",
                "providerStatusBeforeArtifactWrite": result.get("status"),
                "preferredArtifactPath": str(preferred_path),
                "artifactPath": str(fallback_path),
                "artifactWriteStatus": "fallback",
                "artifactWriteError": f"{type(exc).__name__}: {exc}",
                "artifactAuthority": "local_fallback_not_authoritative_for_remote_profile",
            }
        )
        return fallback_path


def run_ai_provider_readiness(
    *,
    profile_name: str | None = None,
    env: Mapping[str, str] | None = None,
    repo_root: str | Path | None = None,
    agent_ids: list[str] | None = None,
    timestamp: str | None = None,
    write_artifact: bool = True,
) -> dict[str, Any]:
    repo = Path(repo_root or ".").expanduser().resolve()
    profile = resolve_runtime_profile(profile_name=profile_name, env=env, repo_root=repo)
    env_path = _env_file(profile.paths)
    source_env = dict(os.environ if env is None else env)
    source_env.setdefault("GETINFO_ENV_FILE", str(env_path))
    source_env.setdefault("GETINFO_HOME", str(profile.paths["home"]))
    source_env.setdefault("GETINFO_SECRET_ROOT", str(profile.paths["secrets"]))
    runtime_env = read_runtime_env_files(
        repo_root=repo,
        base_env=source_env,
    )["environment"]
    agents = [
        _agent_status(agent_id, runtime_env)
        for agent_id in (agent_ids or DEFAULT_AGENT_IDS)
    ]

    status = "pass" if agents and all(item["status"] == "pass" for item in agents) else "fail"
    created_at = timestamp or utc_now()
    artifact_path = profile.paths["home"] / "artifacts" / "deployment" / f"ai-provider-readiness-{_artifact_stamp(created_at)}.json"
    fallback_artifact_path = _fallback_artifact_path(repo, created_at)
    diagnostics = _provider_diagnostics(env_path, runtime_env)
    provider_matrix = _provider_readiness_matrix(agents, diagnostics)
    live_expert_lens = _live_expert_lens_readiness(agents, provider_matrix)
    result = {
        "schemaVersion": 1,
        "status": status,
        "createdAt": created_at,
        "profile": profile.name,
        "repo": str(repo),
        "home": str(profile.paths["home"]),
        "envFile": str(env_path),
        "envMarkers": _safe_env_markers(env_path, runtime_env),
        "providerDiagnostics": diagnostics,
        "providerReadinessMatrix": provider_matrix,
        "liveExpertLensReadiness": live_expert_lens,
        "agents": agents,
        "remediation": [] if status == "pass" else _remediation(env_path, diagnostics),
        "artifactPath": str(artifact_path),
        "artifactWriteStatus": "preferred",
    }
    if write_artifact:
        _write_readiness_artifact(artifact_path, fallback_artifact_path, result)
    return result
