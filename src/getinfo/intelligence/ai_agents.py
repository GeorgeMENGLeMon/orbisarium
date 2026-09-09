from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Mapping

from getinfo.harness.provider_errors import is_transient_provider_error
from getinfo.intelligence.agent_quality_loop import build_agent_shared_context, run_agent_quality_loop
from getinfo.intelligence.context_allocator import allocate_context_pack, write_context_pack
from getinfo.utils import append_jsonl, load_data, utc_now


_CODEX_READINESS_CACHE: dict[tuple[object, ...], tuple[float, dict[str, Any]]] = {}
_PROVIDER_PROBE_CACHE: dict[tuple[object, ...], tuple[float, bool]] = {}

PRIMARY_RESEARCH_PROMPT_VERSION = "2026-07-23.1"
SEMANTIC_CRITIC_PROMPT_VERSION = "2026-07-23.1"
SHARED_CONTEXT_WORKER_PROMPT_VERSION = "2026-07-18.1"
CHILD_WORKFLOW_PROMPT_VERSION = "2026-07-18.1"


def clear_provider_readiness_cache() -> None:
    _CODEX_READINESS_CACHE.clear()
    _PROVIDER_PROBE_CACHE.clear()


def _probe_cache_ttl(env: Mapping[str, str] | None = None) -> float:
    values = os.environ if env is None else env
    return max(0.0, float(values.get("GETINFO_PROVIDER_PROBE_CACHE_TTL", "30")))


def _extract_json_object(text: str) -> dict[str, Any]:
    stripped = text.strip()
    if not stripped:
        return {}
    try:
        value = json.loads(stripped)
        return value if isinstance(value, dict) else {}
    except json.JSONDecodeError:
        pass
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", stripped, re.DOTALL)
    if fenced:
        try:
            value = json.loads(fenced.group(1))
            return value if isinstance(value, dict) else {}
        except json.JSONDecodeError:
            pass
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            value = json.loads(stripped[start : end + 1])
            return value if isinstance(value, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def _openai_output_text(payload: dict[str, Any]) -> str:
    direct = payload.get("output_text")
    if isinstance(direct, str) and direct.strip():
        return direct
    parts: list[str] = []
    output = payload.get("output")
    if isinstance(output, list):
        for item in output:
            if not isinstance(item, dict):
                continue
            content = item.get("content")
            if not isinstance(content, list):
                continue
            for chunk in content:
                if not isinstance(chunk, dict):
                    continue
                text = chunk.get("text")
                if isinstance(text, str):
                    parts.append(text)
    return "\n".join(parts)


def _find_gcloud() -> str | None:
    return shutil.which("gcloud") or (
        str(Path.home() / "google-cloud-sdk/bin/gcloud")
        if (Path.home() / "google-cloud-sdk/bin/gcloud").exists()
        else None
    )


def _external_provider_probes_allowed(env: Mapping[str, str]) -> bool:
    """Keep test runs hermetic unless a provider test opts in explicitly."""

    runtime_environment = str(env.get("GETINFO_ENV") or "").strip().lower()
    if runtime_environment != "test":
        return True
    explicit = str(env.get("GETINFO_ALLOW_EXTERNAL_PROVIDER_PROBES") or "").strip().lower()
    return explicit in {"1", "true", "yes", "on"}


def _vertex_adc_available(env: dict[str, str] | None = None) -> bool:
    values = os.environ if env is None else env
    if not _external_provider_probes_allowed(values):
        return False
    gcloud = _find_gcloud()
    if not gcloud:
        return False
    timeout = float(values.get("GETINFO_VERTEX_ADC_CHECK_TIMEOUT", "1.5") or 1.5)
    probe_key = (
        "vertex_adc",
        gcloud,
        values.get("GOOGLE_APPLICATION_CREDENTIALS", ""),
        values.get("GCP_PROJECT_ID", ""),
        subprocess.run,
    )
    cached = _PROVIDER_PROBE_CACHE.get(probe_key)
    if cached and time.monotonic() - cached[0] <= _probe_cache_ttl(values):
        return cached[1]
    try:
        token_proc = subprocess.run(
            [gcloud, "auth", "application-default", "print-access-token"],
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except (subprocess.TimeoutExpired, Exception):
        _PROVIDER_PROBE_CACHE[probe_key] = (time.monotonic(), False)
        return False
    available = token_proc.returncode == 0 and bool(token_proc.stdout.strip())
    _PROVIDER_PROBE_CACHE[probe_key] = (time.monotonic(), available)
    return available


def _bool_env(name: str, default: bool = True, env: dict[str, str] | None = None) -> bool:
    raw = (os.environ if env is None else env).get(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off", "none"}


def _codex_cli_readiness(env: dict[str, str] | None = None) -> dict[str, Any]:
    """Check whether Codex CLI can run non-interactively.

    `command -v codex` alone is not enough for this system: an installed but
    unauthenticated CLI would make dynamic research appear ready and then fail
    inside Expert Lens. The smoke probe is intentionally tiny and caches by
    binary/model/smoke setting for the current process.
    """

    values = os.environ if env is None else env
    if not _external_provider_probes_allowed(values):
        return {
            "installed": False,
            "path": "",
            "smokeEnabled": False,
            "smokePassed": False,
            "available": False,
            "errorType": "external_provider_probes_disabled",
            "returncode": None,
        }
    path = shutil.which("codex")
    model = values.get("GETINFO_CODEX_MODEL") or values.get("CODEX_MODEL") or ""
    smoke_enabled = _bool_env("GETINFO_CODEX_READINESS_SMOKE", True, values)
    result: dict[str, Any] = {
        "installed": bool(path),
        "path": path or "",
        "smokeEnabled": smoke_enabled,
        "smokePassed": False,
        "available": False,
        "errorType": "",
        "returncode": None,
    }
    if not path:
        result["errorType"] = "missing_codex_cli"
        return result
    if not smoke_enabled:
        return {**result, "smokePassed": True, "available": True}
    cache_key = (path, model, "smoke", subprocess.run)
    cached = _CODEX_READINESS_CACHE.get(cache_key)
    if cached and time.monotonic() - cached[0] <= _probe_cache_ttl(values):
        return dict(cached[1])
    cmd = [path, "exec"]
    if _bool_env("GETINFO_CODEX_SKIP_GIT_CHECK", True, values):
        cmd.append("--skip-git-repo-check")
    if model:
        cmd.extend(["--model", model])
    cmd.append('Return exactly {"status":"ok"} as JSON. No Markdown.')
    try:
        proc = subprocess.run(
            cmd,
            text=True,
            capture_output=True,
            timeout=float(values.get("GETINFO_CODEX_READINESS_TIMEOUT", "20")),
            check=False,
        )
    except Exception as exc:
        result.update({"errorType": type(exc).__name__, "available": False, "smokePassed": False})
        _CODEX_READINESS_CACHE[cache_key] = (time.monotonic(), dict(result))
        return result
    parsed = _extract_json_object(proc.stdout or "")
    passed = proc.returncode == 0 and str(parsed.get("status") or "").lower() == "ok"
    result.update(
        {
            "returncode": proc.returncode,
            "smokePassed": passed,
            "available": passed,
            "errorType": "" if passed else "codex_exec_smoke_failed",
        }
    )
    _CODEX_READINESS_CACHE[cache_key] = (time.monotonic(), dict(result))
    return result


def _mode_enabled(mode: str | None, env: dict[str, str] | None = None) -> str:
    values = os.environ if env is None else env
    requested = (mode or values.get("GETINFO_AI_MODE") or "off").strip().lower()
    if requested in {"0", "false", "no", "off", "none"}:
        return "off"
    if requested in {"cpa", "cpa_chatgpt", "chatgpt_api", "openai_compatible"}:
        return "cpa_chatgpt" if _cpa_api_key(values) else "off"
    if requested in {"openai", "api"}:
        return "openai" if values.get("OPENAI_API_KEY") else "off"
    if requested in {"codex", "codex_high", "chatgpt_high"}:
        return "codex" if _codex_cli_readiness(values).get("available") else "off"
    if requested in {"vertex", "vertex_gemini", "vertex_ai_gemini", "gemini", "gemini_vertex"}:
        return "vertex_gemini" if _vertex_adc_available(values) else "off"
    if requested in {"gemini_api", "google_generative_ai", "generative_language"}:
        return "gemini_api_key" if _gemini_api_key(values) else "off"
    if requested == "auto":
        if _cpa_api_key(values):
            return "cpa_chatgpt"
        if values.get("OPENAI_API_KEY"):
            return "openai"
        if _codex_cli_readiness(values).get("available"):
            return "codex"
        if _gemini_api_key(values):
            return "gemini_api_key"
        if _vertex_adc_available(values):
            return "vertex_gemini"
        return "off"
    return requested


def _cpa_api_key(env: dict[str, str] | None = None) -> str | None:
    values = os.environ if env is None else env
    return values.get("GETINFO_CPA_API_KEY") or values.get("CPA_API_KEY")


def _gemini_api_key(env: dict[str, str] | None = None) -> str | None:
    values = os.environ if env is None else env
    return (
        values.get("GETINFO_GEMINI_API_KEY")
        or values.get("GEMINI_API_KEY")
        or values.get("GOOGLE_API_KEY")
        or values.get("GOOGLE_GENERATIVE_AI_API_KEY")
    )


def _normalize_api_style(
    value: object | None,
    env: Mapping[str, str] | None = None,
) -> str:
    values = os.environ if env is None else env
    explicit = str(value or "").strip().lower()
    env_value = str(values.get("GETINFO_CPA_API_STYLE") or values.get("CPA_API_STYLE") or "").strip().lower()
    raw = explicit if explicit and explicit != "auto" else (env_value or explicit or "auto")
    if raw in {"chat", "chat_completion", "chat_completions", "completions"}:
        return "chat_completions"
    if raw in {"response", "responses"}:
        return "responses"
    return "auto"


def _load_research_agent_config(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    values = os.environ if env is None else env
    config_path = values.get("GETINFO_RESEARCH_AGENTS_CONFIG", "config/research-agents.yaml")
    path = Path(config_path)
    if not path.exists():
        return {}
    try:
        return load_data(path)
    except Exception:
        return {}


def _agent_route(agent_id: str, env: Mapping[str, str] | None = None) -> dict[str, Any]:
    config = _load_research_agent_config(env)
    default = config.get("default") if isinstance(config.get("default"), dict) else {}
    agents = config.get("agents") if isinstance(config.get("agents"), dict) else {}
    specific = agents.get(agent_id) if isinstance(agents.get(agent_id), dict) else {}
    route = {**default, **specific}
    if specific.get("provider") and "provider_chain" not in specific:
        preferred = _normalize_provider(specific.get("provider"))
        inherited = _provider_chain(default) if default else []
        route["provider_chain"] = [
            preferred,
            *(provider for provider in inherited if provider != preferred),
        ]
    if not route:
        route = {"provider": "cpa_chatgpt"}
    return route


def _reasoning_timeout_floor(
    config: dict[str, Any],
    route: dict[str, Any],
) -> float:
    policy = config.get("model_usage_policy")
    if not isinstance(policy, dict):
        return 0.0
    timeout_policy = policy.get("reasoning_timeout_seconds")
    if not isinstance(timeout_policy, dict):
        return 0.0
    effort = str(route.get("reasoning_effort") or "").strip().lower()
    try:
        return max(0.0, float(timeout_policy.get(effort) or 0.0))
    except (TypeError, ValueError):
        return 0.0


def _normalize_provider(value: object | None) -> str:
    provider = str(value or "").strip().lower()
    if provider in {"cpa", "chatgpt_api", "openai_compatible"}:
        return "cpa_chatgpt"
    if provider in {"gemini_api", "google_generative_ai", "generative_language"}:
        return "gemini_api_key"
    if provider in {"vertex", "vertex_ai_gemini", "gemini", "gemini_vertex"}:
        return "vertex_gemini"
    if provider in {"codex_high", "chatgpt_high", "codex_chatgpt_account"}:
        return "codex"
    return provider or "off"


def _provider_available(provider: str, env: dict[str, str] | None = None) -> bool:
    values = os.environ if env is None else env
    if provider == "cpa_chatgpt":
        available = bool(_cpa_api_key(values))
    elif provider == "openai":
        available = bool(values.get("OPENAI_API_KEY"))
    elif provider == "codex":
        available = bool(_codex_cli_readiness(values).get("available"))
    elif provider == "gemini_api_key":
        available = bool(_gemini_api_key(values))
    elif provider == "vertex_gemini":
        available = _vertex_adc_available(values)
    else:
        available = provider not in {"off", ""}
    return available


def _provider_chain(route: dict[str, Any]) -> list[str]:
    raw = route.get("provider_chain")
    values = raw if isinstance(raw, list) else [route.get("provider") or route.get("mode") or "cpa_chatgpt"]
    chain = [_normalize_provider(value) for value in values]
    return list(dict.fromkeys(provider for provider in chain if provider))


def _route_model_for_provider(route: dict[str, Any], provider: str) -> Any:
    models = route.get("models") if isinstance(route.get("models"), dict) else {}
    return models.get(provider) or route.get("model")


def _infer_privacy_scope(payload: Any) -> str:
    """Find the most restrictive explicit privacy marker in an evidence pack."""

    markers: set[str] = set()
    routing_provider_maps = {
        "models",
        "provider_concurrency",
        "provider_concurrency_limits",
        "provider_capacity",
    }

    def carries_sensitive_material(key: str, value: Any) -> bool:
        """Distinguish secret payloads from harmless routing metadata.

        Provider identifiers such as ``gemini_api_key`` legitimately appear as
        numeric keys in concurrency maps.  A sensitive-looking name should
        therefore fail closed only when it actually carries string/byte data or
        a non-empty credential container, not when it is a boolean or number.
        """

        semantic_token_keys = {
            "required_target_tokens",
        }
        if key in semantic_token_keys:
            return False
        sensitive_substrings = (
            "secret",
            "credential",
            "cookie",
            "authorization",
            "access_token",
            "refresh_token",
            "password",
            "passwd",
            "private_key",
            "client_secret",
        )
        sensitive_exact = {
            "auth",
            "token",
            "tokens",
            "api_key",
            "api_keys",
            "cookies",
            "credentials",
            "secrets",
        }
        sensitive_suffixes = (
            "_auth",
            "_token",
            "_tokens",
            "_api_key",
            "_api_keys",
            "_password",
            "_private_key",
            "_client_secret",
        )
        sensitive_name = (
            any(token in key for token in sensitive_substrings)
            or key in sensitive_exact
            or key.endswith(sensitive_suffixes)
        )
        if not sensitive_name:
            return False
        if isinstance(value, (str, bytes, bytearray)):
            return bool(value.strip() if isinstance(value, str) else value)
        if isinstance(value, (dict, list, tuple, set)):
            return bool(value)
        return False

    def walk(value: Any, *, parent_key: str = "") -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                normalized_key = str(key).strip().lower()
                item_present = item not in {None, False, "", 0} if not isinstance(
                    item, (dict, list, tuple, set)
                ) else bool(item)
                if normalized_key in {
                    "privacy_scope",
                    "privacy_level",
                    "access_scope",
                }:
                    markers.add(str(item).strip().lower())
                elif item_present and (
                    normalized_key == "private"
                    or normalized_key.startswith("private_")
                    or normalized_key.startswith("is_private")
                ):
                    markers.add("private_personalized")
                elif (
                    parent_key not in routing_provider_maps
                    and carries_sensitive_material(normalized_key, item)
                ):
                    markers.add("restricted")
                walk(item, parent_key=normalized_key)
        elif isinstance(value, (list, tuple, set)):
            for item in value:
                walk(item, parent_key=parent_key)

    walk(payload)
    if any(
        marker in {"secret", "restricted", "credential", "credentials"}
        for marker in markers
    ):
        return "restricted"
    if any(
        marker.startswith("private")
        or marker in {"local_only", "private_prior", "personal"}
        for marker in markers
    ):
        return "private_personalized"
    return "public"


def _egress_provider_chain(
    config: dict[str, Any],
    *,
    privacy_scope: str,
    requested_chain: tuple[str, ...],
) -> tuple[str, ...]:
    """Apply provider egress policy before any prompt leaves the process."""

    policy_root = config.get("egress_policy", {})
    scope_policy = (
        policy_root.get(privacy_scope)
        if isinstance(policy_root, dict)
        else None
    )
    if not isinstance(scope_policy, dict):
        if privacy_scope == "restricted":
            return ()
        if privacy_scope == "private_personalized":
            return requested_chain[:1]
        return requested_chain

    allowed_raw = scope_policy.get("allowed_providers", [])
    allowed = {
        _normalize_provider(provider)
        for provider in allowed_raw
        if str(provider).strip()
    }
    eligible = tuple(
        provider for provider in requested_chain if provider in allowed
    )
    if not scope_policy.get("allow_cross_provider_fallback", False):
        return eligible[:1]
    return eligible


def _allow_unverified_provider(env: Mapping[str, str]) -> bool:
    return (
        env.get("GETINFO_ENV", "").strip().lower() == "test"
        and env.get("GETINFO_ALLOW_UNVERIFIED_PROVIDER", "").strip().lower()
        in {"1", "true", "yes", "on"}
    )


def _resolve_provider_mode(
    agent_id: str,
    mode: str | None,
    timeout: float,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    values = os.environ if env is None else env
    requested = (mode or values.get("GETINFO_AI_MODE") or "off").strip().lower()
    if requested == "dynamic":
        config = _load_research_agent_config(values)
        route = _agent_route(agent_id, values)
        chain = _provider_chain(route)
        configured_timeout = float(route.get("timeout") or timeout)
        effective_timeout = max(
            configured_timeout,
            _reasoning_timeout_floor(config, route),
        )
        return {
            "provider": "dynamic",
            "model": None,
            "api_style": _normalize_api_style(route.get("api_style"), values),
            "timeout": effective_timeout,
            "reasoning_effort": route.get("reasoning_effort"),
            "route_id": route.get("route_id") or agent_id,
            "capability_route": route.get("capability_route") or "basic_json",
            "provider_chain": chain,
            "models": dict(route.get("models") or {}),
            "route": route,
        }
    provider = _mode_enabled(mode, values)
    return {
        "provider": provider,
        "model": None,
        "api_style": _normalize_api_style(None, values),
        "timeout": timeout,
        "route_id": requested or provider,
    }


def _build_prompt(*, agent_id: str, task: str, evidence_pack: dict[str, Any], output_contract: dict[str, Any]) -> str:
    return "\n".join(
        [
            "You are a GetInformation deep research agent.",
            "Use only the provided evidence pack. Do not invent sources.",
            "Separate fact, commentary, inference, and forecast.",
            "Return exactly one JSON object. No Markdown.",
            "",
            f"Agent ID: {agent_id}",
            "",
            "Task:",
            task,
            "",
            "Required JSON shape:",
            json.dumps(output_contract, ensure_ascii=False, indent=2, sort_keys=True),
            "",
            "Evidence pack:",
            json.dumps(evidence_pack, ensure_ascii=False, indent=2, sort_keys=True),
        ]
    )


def _call_openai(
    prompt: str,
    *,
    timeout: float,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    values = os.environ if env is None else env
    api_key = values.get("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set")
    model = values.get("GETINFO_AI_MODEL", "gpt-5-mini")
    body = json.dumps({"model": model, "input": prompt}).encode("utf-8")
    request = urllib.request.Request(
        "https://api.openai.com/v1/responses",
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8", errors="ignore"))
    text = _openai_output_text(payload)
    return {"provider": "openai", "model": model, "raw_text": text, "json": _extract_json_object(text)}


def _cpa_model(
    model: object | None = None,
    env: Mapping[str, str] | None = None,
) -> str:
    values = os.environ if env is None else env
    return str(
        model
        or values.get("GETINFO_CPA_MODEL")
        or values.get("CPA_MODEL")
        or "gpt-5.6-sol"
    )


def _cpa_model_aliases(env: Mapping[str, str] | None = None) -> dict[str, str]:
    values = os.environ if env is None else env
    aliases = {
        "gpt-5.5-xhigh": "gpt-5.5",
        "gpt-5.5-high": "gpt-5.5",
        "gpt-5.5-mid": "gpt-5.4-mini",
        "gpt-5.4-high": "gpt-5.4",
        "gpt-5.4-mid": "gpt-5.4-mini",
    }
    raw = values.get("GETINFO_CPA_MODEL_ALIASES") or values.get("CPA_MODEL_ALIASES") or ""
    for part in raw.split(","):
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        key = key.strip()
        value = value.strip()
        if key and value:
            aliases[key] = value
    return aliases


def _resolve_cpa_model(
    model: object | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[str, str]:
    requested = _cpa_model(model, env)
    return requested, _cpa_model_aliases(env).get(requested, requested)


def _with_hard_timeout(label: str, timeout: float, fn: Any) -> Any:
    """Run a blocking provider call with a Unix wall-clock deadline.

    urllib timeouts are socket-idle timeouts, not full request deadlines. A slow
    model stream can otherwise keep a contract alive far longer than the agent
    lane budget. Always isolate the provider call in a daemon thread: a Unix
    signal injected into the main thread can be caught by an HTTP compatibility
    layer, after which the one-shot timer no longer protects the contract.
    """

    if timeout <= 0:
        return fn()
    completed = threading.Event()
    outcome: list[tuple[bool, Any]] = []

    def invoke() -> None:
        try:
            outcome.append((True, fn()))
        except BaseException as exc:
            outcome.append((False, exc))
        finally:
            completed.set()

    provider_thread = threading.Thread(
        target=invoke,
        name=f"getinfo-provider-{label}",
        daemon=True,
    )
    provider_thread.start()
    if not completed.wait(timeout=timeout):
        raise TimeoutError(f"{label} exceeded {timeout:.1f}s hard timeout")
    succeeded, value = outcome[0]
    if succeeded:
        return value
    raise value


def _gemini_api_model(
    model: object | None = None,
    env: Mapping[str, str] | None = None,
) -> str:
    values = os.environ if env is None else env
    return str(
        model
        or values.get("GETINFO_GEMINI_API_MODEL")
        or values.get("GEMINI_API_MODEL")
        or values.get("GOOGLE_GENERATIVE_AI_MODEL")
        or "gemini-2.5-flash"
    )


# Compatibility transport names retained for existing contracts. Provider I/O
# now lives under getinfo.harness.adapters so new and legacy entry points share
# one implementation.
def _call_cpa_chatgpt(
    prompt: str,
    *,
    timeout: float,
    model: object | None = None,
    api_style: str = "auto",
    reasoning_effort: str | None = None,
    output_schema: dict[str, Any] | None = None,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    from getinfo.harness.adapters.cpa import call_cpa_transport

    requested_model, resolved_model = _resolve_cpa_model(model, env)
    response = call_cpa_transport(
        prompt,
        timeout=timeout,
        model=resolved_model,
        api_style=api_style,
        reasoning_effort=reasoning_effort,
        output_schema=output_schema,
        env=env,
    )
    response["requested_model"] = requested_model
    return response


def _call_vertex_gemini(
    prompt: str,
    *,
    timeout: float,
    model: object | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    from getinfo.harness.adapters.gemini import call_gemini_transport

    values = os.environ if env is None else env
    resolved_model = str(
        model
        or values.get("GETINFO_VERTEX_GEMINI_MODEL")
        or values.get("GEMINI_VERTEX_MODEL")
        or "gemini-3.5-flash"
    )
    return call_gemini_transport(
        "vertex_gemini",
        prompt,
        timeout=timeout,
        model=resolved_model,
        env=values,
    )


def _call_codex(
    prompt: str,
    *,
    timeout: float,
    model: object | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    from getinfo.harness.adapters.codex_cli import call_codex_transport

    values = os.environ if env is None else env
    resolved_model = str(
        model
        or values.get("GETINFO_CODEX_MODEL")
        or values.get("CODEX_MODEL")
        or "gpt-5.6-sol"
    )
    return call_codex_transport(
        prompt,
        timeout=timeout,
        model=resolved_model,
        output_schema={"type": "object"},
        reasoning_tier="high",
        image_paths=(),
        env=values,
    )


def _call_gemini_api_key(
    prompt: str,
    *,
    timeout: float,
    model: object | None = None,
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    from getinfo.harness.adapters.gemini import call_gemini_transport

    values = os.environ if env is None else env
    return call_gemini_transport(
        "gemini_api_key",
        prompt,
        timeout=timeout,
        model=_gemini_api_model(model, values),
        env=values,
    )


def _contract_required_fields(output_contract: dict[str, Any]) -> list[str]:
    required = output_contract.get("required_fields")
    if isinstance(required, list) and required:
        return list(dict.fromkeys(str(item) for item in required))
    properties = output_contract.get("properties")
    if isinstance(properties, dict) and properties:
        return [str(key) for key in properties]
    return [str(key) for key in output_contract if not str(key).startswith("_")]


def _normalize_json_schema(schema: Any) -> Any:
    if isinstance(schema, dict):
        normalized = {
            str(key): _normalize_json_schema(value)
            for key, value in schema.items()
        }
        required = normalized.get("required")
        if isinstance(required, list):
            normalized["required"] = list(dict.fromkeys(str(item) for item in required))
        return normalized
    if isinstance(schema, list):
        return [_normalize_json_schema(item) for item in schema]
    return schema


_JSON_SCHEMA_TYPES = {
    "array",
    "boolean",
    "integer",
    "null",
    "number",
    "object",
    "string",
}


def _looks_like_json_schema(value: dict[str, Any]) -> bool:
    schema_type = value.get("type")
    if isinstance(schema_type, str) and schema_type in _JSON_SCHEMA_TYPES:
        return True
    if isinstance(schema_type, list) and schema_type and all(
        isinstance(item, str) and item in _JSON_SCHEMA_TYPES for item in schema_type
    ):
        return True
    return any(
        key in value
        for key in ("$schema", "$ref", "allOf", "anyOf", "oneOf", "enum", "const")
    )


def _schema_from_legacy_expectation(expectation: Any) -> dict[str, Any]:
    if expectation is None:
        return {}
    if isinstance(expectation, dict):
        if _looks_like_json_schema(expectation):
            return _normalize_json_schema(dict(expectation))
        properties = {
            str(field): _schema_from_legacy_expectation(value)
            for field, value in expectation.items()
        }
        return {
            "type": "object",
            "required": list(properties),
            "properties": properties,
            "additionalProperties": False,
        }
    if isinstance(expectation, (list, tuple)):
        item_schema = (
            _schema_from_legacy_expectation(expectation[0])
            if expectation
            else {"type": "string"}
        )
        return {"type": "array", "items": item_schema}
    if isinstance(expectation, bool):
        return {"type": "boolean"}
    if isinstance(expectation, int):
        return {"type": "integer"}
    if isinstance(expectation, float):
        return {"type": "number"}
    if isinstance(expectation, str):
        return {
            "type": expectation if expectation in _JSON_SCHEMA_TYPES else "string"
        }
    return {}


def _unwrap_payload_container(payload: dict[str, Any], output_contract: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    required = set(_contract_required_fields(output_contract))
    if not required:
        return payload, None
    if required & set(payload):
        return payload, None
    for key in (
        "record_insight",
        "analysis_artifact",
        "artifact",
        "result",
        "output",
        "payload",
        "data",
        "response",
    ):
        value = payload.get(key)
        if isinstance(value, dict) and (required & set(value)):
            return value, f"unwrap:{key}"
    dict_values = [(key, value) for key, value in payload.items() if isinstance(value, dict)]
    if len(dict_values) == 1:
        key, value = dict_values[0]
        if required & set(value):
            return value, f"unwrap:{key}"
    return payload, None


def _legacy_contract_error(
    payload: dict[str, Any],
    output_contract: dict[str, Any],
) -> str | None:
    required = _contract_required_fields(output_contract)
    missing = [field for field in required if field not in payload]
    if missing:
        return "missing_required_fields:" + ",".join(sorted(missing))
    expected_types = {
        "string": str,
        "number": (int, float),
        "integer": int,
        "array": list,
        "object": dict,
        "boolean": bool,
    }
    properties = output_contract.get("properties")
    if output_contract.get("type") == "object" or "$schema" in output_contract:
        expectations: dict[str, Any] = {}
    else:
        expectations = {
            str(field): expectation
            for field, expectation in output_contract.items()
            if not str(field).startswith("_")
            and field not in {"required_fields", "properties"}
        }
    if isinstance(properties, dict):
        expectations.update({str(field): value for field, value in properties.items()})
    for field, expectation in expectations.items():
        if isinstance(expectation, dict):
            expectation = expectation.get("type")
        if isinstance(expectation, str) and expectation in expected_types:
            if not isinstance(payload.get(field), expected_types[expectation]):
                return f"invalid_field_type:{field}"
    return None


def _legacy_contract_json_schema(output_contract: dict[str, Any]) -> dict[str, Any]:
    if output_contract.get("type") == "object" or "$schema" in output_contract:
        return _normalize_json_schema(output_contract)
    required = _contract_required_fields(output_contract)
    type_map = {
        "string": "string",
        "number": "number",
        "integer": "integer",
        "array": "array",
        "object": "object",
        "boolean": "boolean",
    }
    declared_properties = output_contract.get("properties")
    field_names = list(required)
    if isinstance(declared_properties, dict):
        field_names.extend(
            str(field) for field in declared_properties if str(field) not in field_names
        )
    properties: dict[str, Any] = {}
    for field in field_names:
        expectation = (
            declared_properties.get(field)
            if isinstance(declared_properties, dict) and field in declared_properties
            else output_contract.get(field)
        )
        if isinstance(expectation, str) and expectation in type_map:
            properties[field] = {"type": type_map[expectation]}
        else:
            properties[field] = _schema_from_legacy_expectation(expectation)
    return _normalize_json_schema({
        "type": "object",
        "required": required,
        "properties": properties,
        "additionalProperties": True,
    })


def _safe_trace_error_reason(error: str) -> str | None:
    """Return only non-content diagnostic codes safe for no-content traces."""

    normalized = str(error or "").strip()
    safe_prefixes = (
        "AI response failed output contract:",
        "all_compatible_models_failed:",
        "model_route_blocked:",
    )
    if normalized.startswith(safe_prefixes):
        return normalized[:240]
    if normalized in {
        "invalid_structured_output",
        "privacy_egress_blocked",
        "timeout",
    }:
        return normalized
    return None


def _strict_compatibility_driver(
    *,
    provider: str,
    route: dict[str, Any],
    output_contract: dict[str, Any],
    runtime_env: dict[str, str],
) -> Any:
    from getinfo.harness.adapters.codex_cli import CodexCliDriver
    from getinfo.harness.adapters.cpa import CpaDriver
    from getinfo.harness.adapters.gemini import GeminiDriver
    from getinfo.harness.traces import ProviderHealthReceiptStore

    health_path = runtime_env.get("GETINFO_MODEL_HEALTH_FILE")
    health_store = ProviderHealthReceiptStore(health_path) if health_path else None
    requested_model = str(route.get("model") or "")
    reasoning_tier = (
        "xhigh"
        if "xhigh" in requested_model or requested_model.endswith("-sol")
        else "high"
    )

    def normalize_transport_response(response: dict[str, Any]) -> dict[str, Any]:
        normalized = dict(response)
        payload = normalized.get("json")
        if isinstance(payload, dict):
            unwrapped, repair = _unwrap_payload_container(payload, output_contract)
            normalized["json"] = unwrapped
            normalized["compatibility_repair"] = repair
        return normalized

    if provider == "cpa_chatgpt":
        def cpa_transport(*args: Any, **kwargs: Any) -> dict[str, Any]:
            # The legacy compatibility transport is text-only. Strict drivers
            # carry image paths, but this bridge must never claim vision.
            kwargs.pop("image_paths", None)
            return normalize_transport_response(_call_cpa_chatgpt(*args, **kwargs))

        return CpaDriver(
            model=requested_model or _cpa_model(None, runtime_env),
            api_style=str(route.get("api_style") or "auto"),
            reasoning_tier=reasoning_tier,
            reasoning_effort=str(route.get("reasoning_effort") or reasoning_tier),
            env=runtime_env,
            transport=cpa_transport,
            health_store=health_store,
            pricing={
                "billing_mode": "chatgpt_subscription_capacity",
                "incremental_cost_usd": 0.0,
            },
        )
    if provider in {"vertex_gemini", "gemini_api_key"}:
        def gemini_transport(*args: Any, **kwargs: Any) -> dict[str, Any]:
            kwargs.pop("image_paths", None)
            call = (
                _call_vertex_gemini
                if provider == "vertex_gemini"
                else _call_gemini_api_key
            )
            return normalize_transport_response(call(*args, **kwargs))

        resolved_gemini_model = requested_model
        if not resolved_gemini_model and provider == "vertex_gemini":
            resolved_gemini_model = (
                runtime_env.get("GETINFO_VERTEX_GEMINI_MODEL")
                or runtime_env.get("GEMINI_VERTEX_MODEL")
                or "gemini-3.5-flash"
            )
        if not resolved_gemini_model:
            resolved_gemini_model = _gemini_api_model(None, runtime_env)
        return GeminiDriver(
            provider=provider,
            model=resolved_gemini_model,
            reasoning_tier=reasoning_tier,
            env=runtime_env,
            transport=gemini_transport,
            vision_input=False,
            health_store=health_store,
        )
    if provider == "codex":
        return CodexCliDriver(
            model=requested_model
            or runtime_env.get("GETINFO_CODEX_MODEL")
            or "gpt-5.6-sol",
            reasoning_tier=reasoning_tier,
            env=runtime_env,
            health_store=health_store,
            pricing={
                "billing_mode": "chatgpt_subscription_capacity",
                "incremental_cost_usd": 0.0,
            },
        )
    return None


def _dynamic_registry_and_requirements(
    *,
    agent_id: str,
    route: dict[str, Any],
    output_contract: dict[str, Any],
    runtime_env: dict[str, str],
    privacy_scope: str,
) -> tuple[Any, Any, tuple[str, ...]]:
    """Build one cross-provider registry for a dynamic research call.

    Current production config uses declarative drivers. Older test and local
    configs are still accepted by synthesizing strict compatibility drivers,
    but provider selection always happens once through the same capability
    router rather than recursively preselecting whichever credential exists.
    """

    from getinfo.harness.capabilities import CapabilityRequirements
    from getinfo.harness.drivers import ModelRegistry, load_capability_route

    config_path = Path(
        runtime_env.get(
            "GETINFO_RESEARCH_AGENTS_CONFIG",
            "config/research-agents.yaml",
        )
    )
    config = load_data(config_path) if config_path.exists() else {}
    if isinstance(config.get("model_drivers"), dict):
        registry = ModelRegistry.from_config(
            config_path,
            env=runtime_env,
            agent_id=agent_id,
        )
    else:
        compatibility_drivers = []
        merged_route = route.get("route")
        merged_route = merged_route if isinstance(merged_route, dict) else route
        for provider in route.get("provider_chain", []):
            provider_route = {
                **merged_route,
                "provider": provider,
                "model": _route_model_for_provider(merged_route, provider),
            }
            driver = _strict_compatibility_driver(
                provider=provider,
                route=provider_route,
                output_contract=output_contract,
                runtime_env=runtime_env,
            )
            if driver is not None:
                compatibility_drivers.append(driver)
        registry = ModelRegistry(tuple(compatibility_drivers))

    capability_route = str(route.get("capability_route") or "basic_json")
    try:
        requirements = load_capability_route(config_path, capability_route)
    except (KeyError, OSError, ValueError):
        requirements = CapabilityRequirements(
            minimum_reasoning_tier="high",
            requires_structured_output=True,
        )
    requested_chain = tuple(route.get("provider_chain", []))
    allowed_chain = _egress_provider_chain(
        config,
        privacy_scope=privacy_scope,
        requested_chain=requested_chain,
    )
    return registry, requirements, allowed_chain


def _execute_model_registry(
    *,
    registry: Any,
    requirements: Any,
    preferred_providers: tuple[str, ...],
    model_request: Any,
    effective_timeout: float,
    agent_id: str,
    run_id: str,
    trace_path: Path,
    runtime_env: dict[str, str],
    failure_sink: list[dict[str, str]],
) -> Any:
    from getinfo.harness.capabilities import RoutingPolicy
    from getinfo.harness.drivers import ModelRegistry

    if not preferred_providers:
        raise RuntimeError("privacy_egress_blocked")
    deadline = (
        time.monotonic() + effective_timeout
        if effective_timeout > 0
        else None
    )

    def remaining_timeout() -> float:
        if deadline is None:
            return effective_timeout
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(
                f"{agent_id}:model_route exceeded {effective_timeout:.1f}s total hard timeout"
            )
        return remaining

    allowed = set(preferred_providers)
    remaining = [
        driver
        for driver in registry.drivers
        if driver.capabilities().provider in allowed
    ]
    blockers: set[str] = set()
    configured_budget = runtime_env.get("GETINFO_MODEL_MAX_COST_USD")
    try:
        max_transient_retries = max(
            0,
            int(runtime_env.get("GETINFO_MODEL_TRANSIENT_RETRIES", "3")),
        )
    except ValueError:
        max_transient_retries = 3
    try:
        retry_backoff_seconds = max(
            0.0,
            float(
                runtime_env.get(
                    "GETINFO_MODEL_RETRY_BACKOFF_SECONDS",
                    "2",
                )
            ),
        )
    except ValueError:
        retry_backoff_seconds = 2.0
    try:
        rate_limit_backoff_seconds = max(
            0.0,
            float(runtime_env.get("GETINFO_MODEL_RATE_LIMIT_BACKOFF_SECONDS", "60")),
        )
    except ValueError:
        rate_limit_backoff_seconds = 60.0
    try:
        unavailable_backoff_seconds = max(
            0.0,
            float(runtime_env.get("GETINFO_MODEL_UNAVAILABLE_BACKOFF_SECONDS", "30")),
        )
    except ValueError:
        unavailable_backoff_seconds = 30.0
    while remaining:
        selected = ModelRegistry(tuple(remaining)).select(
            requirements,
            RoutingPolicy(
                preferred_providers=preferred_providers,
                allow_configured_health=_allow_unverified_provider(
                    runtime_env
                ),
                allow_degraded_health=False,
                max_estimated_cost_usd=(
                    float(configured_budget) if configured_budget else None
                ),
                allow_escalation=False,
                allow_unknown_cost=False,
            ),
            request=model_request,
        )
        blockers.update(selected.blockers)
        if selected.driver is None and "provider_unavailable" in selected.blockers:
            half_open_route = ModelRegistry(tuple(remaining)).select(
                requirements,
                RoutingPolicy(
                    preferred_providers=preferred_providers,
                    allow_configured_health=False,
                    allow_degraded_health=True,
                    max_estimated_cost_usd=(
                        float(configured_budget) if configured_budget else None
                    ),
                    allow_escalation=False,
                    allow_unknown_cost=False,
                ),
                request=model_request,
            )
            if (
                half_open_route.driver is not None
                and half_open_route.health is not None
                and half_open_route.health.status == "degraded"
            ):
                from getinfo.pipeline.preflight import _half_open_probe_state

                half_open_state = _half_open_probe_state(
                    half_open_route.health,
                    runtime_env,
                )
                if half_open_state.get("status") == "probe_due":
                    selected = half_open_route
                    append_jsonl(
                        trace_path,
                        {
                            "event": "ai_agent.provider_half_open",
                            "agent_id": agent_id,
                            "run_id": run_id,
                            "provider": selected.capabilities.provider,
                            "model": selected.capabilities.model,
                            "error_type": half_open_state.get("error_type"),
                            "consecutive_failures": half_open_state.get(
                                "consecutive_failures"
                            ),
                            "at": utc_now(),
                        },
                    )
        if selected.driver is None:
            break
        driver = selected.driver
        transient_retry_count = 0
        transient_retry_count_by_error: dict[str, int] = {}
        while True:
            response = _with_hard_timeout(
                f"{agent_id}:{driver.capabilities().provider}",
                remaining_timeout(),
                lambda: driver.generate_json(model_request),
            )
            record_health = getattr(driver, "record_health", None)
            if callable(record_health):
                record_health(response)
            if response.status == "completed":
                return response
            normalized_error = str(response.error_type or "").strip().lower()
            retryable_error = is_transient_provider_error(response.error_type) or (
                response.provider == "codex" and normalized_error == "runtimeerror"
            )
            if (
                not retryable_error
                or transient_retry_count >= max_transient_retries
            ):
                break
            transient_retry_count += 1
            transient_retry_count_by_error[normalized_error] = (
                transient_retry_count_by_error.get(normalized_error, 0) + 1
            )
            if normalized_error == "http_429":
                base_backoff_seconds = rate_limit_backoff_seconds
            elif normalized_error in {"http_503", "http_504"}:
                base_backoff_seconds = unavailable_backoff_seconds
            else:
                base_backoff_seconds = retry_backoff_seconds
            backoff_seconds = base_backoff_seconds * (
                2 ** (transient_retry_count_by_error[normalized_error] - 1)
            )
            append_jsonl(
                trace_path,
                {
                    "event": "ai_agent.provider_transient_retry",
                    "agent_id": agent_id,
                    "run_id": run_id,
                    "provider": response.provider,
                    "error_type": response.error_type,
                    "retry_attempt": transient_retry_count,
                    "max_retries": max_transient_retries,
                    "backoff_seconds": backoff_seconds,
                    "at": utc_now(),
                },
            )
            if backoff_seconds:
                if deadline is not None and backoff_seconds >= remaining_timeout():
                    raise TimeoutError(
                        f"{agent_id}:model_route retry backoff exceeds total hard timeout"
                    )
                time.sleep(backoff_seconds)
        failure = {
            "provider": response.provider,
            "error_type": str(response.error_type or response.status),
            "error": "",
        }
        failure_sink.append(failure)
        remaining = [candidate for candidate in remaining if candidate is not driver]
        append_jsonl(
            trace_path,
            {
                "event": "ai_agent.provider_retry",
                "agent_id": agent_id,
                "run_id": run_id,
                "failed_provider": response.provider,
                "error_type": response.error_type,
                "at": utc_now(),
            },
        )
    if failure_sink:
        raise RuntimeError(
            "all_compatible_models_failed:"
            + ",".join(item["error_type"] for item in failure_sink)
        )
    raise RuntimeError(
        "model_route_blocked:" + ",".join(sorted(blockers or {"no_compatible_model"}))
    )


def run_ai_json_agent(
    *,
    agent_id: str,
    task: str,
    evidence_pack: dict[str, Any],
    output_contract: dict[str, Any],
    artifact_dir: Path,
    run_id: str,
    mode: str | None = None,
    fallback: dict[str, Any] | None = None,
    timeout: float = 120.0,
    env: Mapping[str, str] | None = None,
    privacy_provenance_pack: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run an optional AI reasoning lane and return validated JSON-ish output.

    Python remains the runtime: it builds the evidence pack, invokes the model,
    parses JSON, records trace, and falls back deterministically if credentials
    or model execution are unavailable.
    """

    trace_path = artifact_dir / "ai-agents.jsonl"
    runtime_env = dict(os.environ if env is None else env)
    if not runtime_env.get("GETINFO_MODEL_HEALTH_FILE"):
        if runtime_env.get("GETINFO_ENV", "").strip().lower() == "test":
            runtime_env["GETINFO_MODEL_HEALTH_FILE"] = str(
                artifact_dir / "model-provider-health.json"
            )
        else:
            from getinfo.runtime.profile import resolve_runtime_profile

            runtime_profile = resolve_runtime_profile(
                profile_name=runtime_env.get("GETINFO_RUNTIME_PROFILE"),
                env=runtime_env,
                repo_root=Path(__file__).resolve().parents[3],
                load_secret_env=False,
            )
            runtime_env["GETINFO_MODEL_HEALTH_FILE"] = str(
                runtime_profile.paths["data"] / "model-provider-health.json"
            )
    fallback_payload = dict(fallback or {})
    route = _resolve_provider_mode(agent_id, mode, timeout, runtime_env)
    provider = str(route["provider"])
    effective_timeout = float(route["timeout"])
    # A critic may review model-generated content whose schema labels mention
    # credentials or tokens without carrying credential material.  In that
    # case the generated payload has exactly the same information provenance as
    # the already-audited source context.  Callers may provide that source-only
    # pack so generated field names cannot spuriously tighten the egress scope.
    privacy_scope = _infer_privacy_scope(
        privacy_provenance_pack
        if privacy_provenance_pack is not None
        else evidence_pack
    )
    routing_config = _load_research_agent_config(runtime_env)
    requested_egress_chain = (
        tuple(route.get("provider_chain", []))
        if provider == "dynamic"
        else ((provider,) if provider not in {"off", ""} else ())
    )
    allowed_egress_chain = _egress_provider_chain(
        routing_config,
        privacy_scope=privacy_scope,
        requested_chain=requested_egress_chain,
    )
    egress_blocked = bool(
        requested_egress_chain
        and (
            not allowed_egress_chain
            or (
                provider != "dynamic"
                and provider not in allowed_egress_chain
            )
        )
    )
    prompt = _build_prompt(agent_id=agent_id, task=task, evidence_pack=evidence_pack, output_contract=output_contract)
    started_at = utc_now()
    chain_failures: list[dict[str, str]] = []
    if provider == "cpa_chatgpt" and not _cpa_api_key(runtime_env):
        result = {
            **fallback_payload,
            "_ai": {
                "status": "skipped_missing_credentials",
                "provider": "cpa_chatgpt",
                "model": route.get("model") or _cpa_model(None, runtime_env),
                "api_style": route.get("api_style"),
                "reasoning_effort": route.get("reasoning_effort"),
                "agent_id": agent_id,
            },
        }
        append_jsonl(
            trace_path,
            {
                "event": "ai_agent.skipped_missing_credentials",
                "agent_id": agent_id,
                "run_id": run_id,
                "provider": "cpa_chatgpt",
                "model": route.get("model") or _cpa_model(None, runtime_env),
                "api_style": route.get("api_style"),
                "reasoning_effort": route.get("reasoning_effort"),
                "at": started_at,
            },
        )
        return result

    if provider == "off":
        result = {**fallback_payload, "_ai": {"status": "skipped", "provider": "off", "agent_id": agent_id}}
        append_jsonl(trace_path, {"event": "ai_agent.skipped", "agent_id": agent_id, "run_id": run_id, "at": started_at})
        return result
    requested_model = route.get("model")
    if provider == "cpa_chatgpt":
        requested_model = _cpa_model(requested_model, runtime_env)
    append_jsonl(
        trace_path,
        {
            "event": "ai_agent.started",
            "agent_id": agent_id,
            "run_id": run_id,
            "provider": provider,
            "requested_model": requested_model,
            "api_style": route.get("api_style"),
            "reasoning_effort": route.get("reasoning_effort"),
            "timeout": effective_timeout,
            "privacy_scope": privacy_scope,
            "allowed_egress_providers": list(allowed_egress_chain),
            "at": started_at,
        },
    )
    try:
        from getinfo.harness.adapters.common import validate_structured_output
        from getinfo.harness.capabilities import (
            CapabilityRequirements,
            ModelRequest,
            RoutingPolicy,
        )
        from getinfo.harness.drivers import ModelRegistry

        if egress_blocked:
            raise RuntimeError("privacy_egress_blocked")

        schema = _legacy_contract_json_schema(output_contract)
        model_request = ModelRequest(
            request_id=f"{run_id}:{agent_id}",
            agent_id=agent_id,
            prompt=prompt,
            output_schema=schema,
            timeout_seconds=effective_timeout,
            no_content_log=True,
            metadata={"privacy_scope": privacy_scope},
        )
        repair: str | None = None
        if provider == "dynamic":
            registry, requirements, permitted_chain = _dynamic_registry_and_requirements(
                agent_id=agent_id,
                route=route,
                output_contract=output_contract,
                runtime_env=runtime_env,
                privacy_scope=privacy_scope,
            )
            model_response = _execute_model_registry(
                registry=registry,
                requirements=requirements,
                preferred_providers=permitted_chain,
                model_request=model_request,
                effective_timeout=effective_timeout,
                agent_id=agent_id,
                run_id=run_id,
                trace_path=trace_path,
                runtime_env=runtime_env,
                failure_sink=chain_failures,
            )
            parsed = dict(model_response.output or {})
            repair = model_response.metadata.get("compatibility_repair")
            response = {
                "provider": model_response.provider,
                "model": model_response.model,
                "requested_model": model_response.metadata.get("requested_model"),
                "api_style": model_response.metadata.get("api_style"),
                "reasoning_effort": model_response.metadata.get("reasoning_effort"),
            }
        else:
            driver = _strict_compatibility_driver(
                provider=provider,
                route=route,
                output_contract=output_contract,
                runtime_env=runtime_env,
            )
        if provider != "dynamic" and driver is not None:
            configured_budget = runtime_env.get("GETINFO_MODEL_MAX_COST_USD")
            selected = ModelRegistry((driver,)).select(
                CapabilityRequirements(
                    minimum_reasoning_tier="high",
                    requires_structured_output=True,
                ),
                RoutingPolicy(
                    preferred_providers=(provider,),
                    allow_configured_health=_allow_unverified_provider(
                        runtime_env
                    ),
                    allow_degraded_health=True,
                    max_estimated_cost_usd=(
                        float(configured_budget) if configured_budget else None
                    ),
                    allow_escalation=False,
                    allow_unknown_cost=False,
                ),
                request=model_request,
            )
            if selected.driver is None:
                raise RuntimeError(
                    "model_route_blocked:" + ",".join(selected.blockers)
                )
            model_response = _with_hard_timeout(
                f"{agent_id}:{provider}",
                effective_timeout,
                lambda: selected.driver.generate_json(model_request),
            )
            selected.driver.record_health(model_response)
            if model_response.status != "completed":
                raise RuntimeError(
                    model_response.error_type or "model_driver_not_completed"
                )
            parsed = dict(model_response.output or {})
            repair = model_response.metadata.get("compatibility_repair")
            response = {
                "provider": model_response.provider,
                "model": model_response.model,
                "requested_model": model_response.metadata.get("requested_model"),
                "api_style": model_response.metadata.get("api_style"),
                "reasoning_effort": model_response.metadata.get("reasoning_effort"),
            }
        elif provider != "dynamic" and provider == "openai":
            response = _with_hard_timeout(
                f"{agent_id}:{provider}",
                effective_timeout,
                lambda: _call_openai(
                    prompt,
                    timeout=effective_timeout,
                    env=runtime_env,
                ),
            )
            parsed, repair = _unwrap_payload_container(
                response.get("json") or {},
                output_contract,
            )
            if validate_structured_output(parsed, schema) is None:
                raise RuntimeError("invalid_structured_output")
        elif provider != "dynamic":
            raise RuntimeError(f"unsupported AI provider mode: {provider}")
        parsed, unwrap_repair = _unwrap_payload_container(parsed, output_contract)
        if unwrap_repair:
            repair = f"{repair}+{unwrap_repair}" if repair else unwrap_repair
        contract_error = _legacy_contract_error(parsed, output_contract)
        if contract_error:
            raise RuntimeError(f"AI response failed output contract: {contract_error}")
        parsed["_ai"] = {
            "status": "pass",
            "provider": response["provider"],
            "requested_model": response.get("requested_model") or response.get("model"),
            "model": response.get("model"),
            "api_style": response.get("api_style"),
            "reasoning_effort": response.get("reasoning_effort"),
            "agent_id": agent_id,
            "started_at": started_at,
            "finished_at": utc_now(),
        }
        if repair:
            parsed["_ai"]["repair"] = repair
        append_jsonl(
            trace_path,
            {
                "event": "ai_agent.completed",
                "agent_id": agent_id,
                "run_id": run_id,
                "provider": response["provider"],
                "requested_model": response.get("requested_model") or response.get("model"),
                "model": response.get("model"),
                "api_style": response.get("api_style"),
                "reasoning_effort": response.get("reasoning_effort"),
                "at": utc_now(),
            },
        )
        return parsed
    except Exception as exc:
        safe_error = "timeout" if isinstance(exc, TimeoutError) else str(exc)
        safe_error_type = "timeout" if isinstance(exc, TimeoutError) else exc.__class__.__name__
        if provider != "dynamic":
            chain_failures.append(
                {
                    "provider": provider,
                    "error_type": safe_error_type,
                    "error": safe_error[:240],
                }
            )
        requested_mode = (mode or runtime_env.get("GETINFO_AI_MODE") or "off").strip().lower()
        if requested_mode == "dynamic" and not chain_failures:
            configured = [
                candidate
                for candidate in route.get("provider_chain", [])
                if _provider_available(candidate, runtime_env)
            ]
            if not configured:
                status = (
                    "skipped_missing_credentials"
                    if route.get("provider_chain") == ["cpa_chatgpt"]
                    else "skipped"
                )
                unavailable_provider = (
                    "cpa_chatgpt"
                    if route.get("provider_chain") == ["cpa_chatgpt"]
                    else "dynamic"
                )
                result = {
                    **fallback_payload,
                    "_ai": {
                        "status": status,
                        "provider": unavailable_provider,
                        "model": None,
                        "agent_id": agent_id,
                        "error": safe_error,
                    },
                }
                append_jsonl(
                    trace_path,
                    {
                        "event": f"ai_agent.{status}",
                        "agent_id": agent_id,
                        "run_id": run_id,
                        "provider": "dynamic",
                        "error_type": safe_error_type,
                        "at": utc_now(),
                    },
                )
                return result
        result = {
            **fallback_payload,
            "_ai": {
                "status": "fallback",
                "provider": provider,
                "model": route.get("model"),
                "api_style": route.get("api_style"),
                "agent_id": agent_id,
                "error": safe_error,
                "provider_chain_failures": chain_failures,
                "started_at": started_at,
                "finished_at": utc_now(),
            },
        }
        append_jsonl(
            trace_path,
            {
                "event": "ai_agent.failed_fallback",
                "agent_id": agent_id,
                "run_id": run_id,
                "provider": provider,
                "model": route.get("model"),
                "api_style": route.get("api_style"),
                "error_type": safe_error_type,
                **(
                    {"error_reason": trace_error_reason}
                    if (trace_error_reason := _safe_trace_error_reason(safe_error))
                    else {}
                ),
                "at": utc_now(),
            },
        )
        return result


def _required_fields_from_contract(output_contract: dict[str, Any]) -> list[str]:
    required = output_contract.get("required_fields")
    if isinstance(required, list) and required:
        return [str(item) for item in required]
    properties = output_contract.get("properties")
    if isinstance(properties, dict) and properties:
        return [str(key) for key in properties][:8]
    keys = [str(key) for key in output_contract if not str(key).startswith("_")]
    return keys[:8] or ["summary"]


def _semantic_critic_enabled(env: Mapping[str, str] | None = None) -> bool:
    values = os.environ if env is None else env
    raw = values.get("GETINFO_ENABLE_SEMANTIC_CRITIC", "1").strip().lower()
    return raw not in {"0", "false", "no", "off", "none"}


def _semantic_review_profile(
    *,
    agent_id: str,
    task: str,
    required_fields: list[str],
) -> dict[str, Any]:
    normalized = agent_id.lower()
    if normalized == "skeptical_qa_agent":
        return {
            "profile": "epistemic_quality_gate",
            "agent_id": agent_id,
            "task": task,
            "required_fields": required_fields,
            "applicable_dimensions": [
                "task_fulfillment",
                "required_field_completeness",
                "claim_layer_separation",
                "blocker_scope_accuracy",
                "evidence_boundary",
                "uncertainty_calibration",
                "resolution_stage_specificity",
                "drift_risk",
            ],
            "deferred_dimensions": [
                "domain_depth",
                "mechanism_specificity",
                "research_depth",
                "hidden_connection_mining",
                "hypothesis_quality",
                "experiment_specificity",
                "method_transfer",
                "personal_research_fit",
            ],
            "review_guidance": (
                "Judge this lane as an epistemic gate, not as the domain researcher. Require an "
                "explicit audit of fact, commentary, inference, hypothesis, and forecast layers; "
                "evidence-bounded unsupported-claim records; correct artifact-wide versus claim-local "
                "blocker scope; and executable resolution stages. Do not penalize it for deferring new "
                "mechanisms, hypotheses, or experiments to the corresponding research lanes."
            ),
        }
    if normalized == "research_do_orchestrator_agent":
        return {
            "profile": "research_action_orchestrator",
            "agent_id": agent_id,
            "task": task,
            "required_fields": required_fields,
            "applicable_dimensions": [
                "task_fulfillment",
                "required_field_completeness",
                "candidate_registry_consistency",
                "portfolio_coherence",
                "evidence_boundary",
                "stop_condition_specificity",
                "drift_risk",
            ],
            "deferred_dimensions": [
                "research_depth",
                "hidden_connection_mining",
                "hypothesis_quality",
                "experiment_specificity",
                "method_transfer",
                "personal_research_fit",
            ],
            "review_guidance": (
                "Judge selection against verification_context.candidate_registry. Candidate-level "
                "evidence bindings and the evidence registry are sufficient provenance for this planner; "
                "do not require the planner output to duplicate source URLs or produce end-product analysis."
            ),
        }
    if normalized == "synthesis_forecast_agent":
        return {
            "profile": "forecast_synthesis_lane",
            "agent_id": agent_id,
            "task": task,
            "required_fields": required_fields,
            "applicable_dimensions": [
                "task_fulfillment",
                "required_field_completeness",
                "research_depth",
                "hidden_connection_mining",
                "evidence_grounding",
                "forecast_falsifiability",
                "drift_risk",
            ],
            "deferred_dimensions": [
                "experiment_specificity",
                "method_transfer",
                "personal_research_fit",
            ],
        }
    full_artifact = any(
        token in normalized
        for token in (
            "synthesis",
            "research_invention",
            "experiment_designer",
            "final_report",
        )
    )
    contract_lane = any(
        token in normalized
        for token in (
            "gate",
            "planner",
            "critique",
            "source_coverage",
        )
    )
    if full_artifact:
        return {
            "profile": "full_analysis_artifact",
            "agent_id": agent_id,
            "task": task,
            "required_fields": required_fields,
            "applicable_dimensions": [
                "research_depth",
                "hidden_connection_mining",
                "hypothesis_quality",
                "experiment_specificity",
                "method_transfer",
                "evidence_grounding",
                "personal_research_fit",
                "drift_risk",
            ],
            "deferred_dimensions": [],
        }
    if contract_lane:
        return {
            "profile": "lane_contract",
            "agent_id": agent_id,
            "task": task,
            "required_fields": required_fields,
            "applicable_dimensions": [
                "task_fulfillment",
                "required_field_completeness",
                "evidence_grounding",
                "gap_specificity",
                "next_action_executability",
                "drift_risk",
            ],
            "deferred_dimensions": [
                "hidden_connection_mining",
                "hypothesis_quality",
                "experiment_specificity",
                "method_transfer",
                "personal_research_fit",
            ],
        }
    return {
        "profile": "specialist_lane",
        "agent_id": agent_id,
        "task": task,
        "required_fields": required_fields,
        "applicable_dimensions": [
            "task_fulfillment",
            "required_field_completeness",
            "domain_depth",
            "mechanism_specificity",
            "evidence_grounding",
            "drift_risk",
        ],
        "deferred_dimensions": [
            "cross_lane_synthesis",
            "personal_research_fit",
        ],
    }


def _ai_runtime_requested(
    mode: str | None,
    env: Mapping[str, str] | None = None,
) -> bool:
    values = os.environ if env is None else env
    requested = (mode or values.get("GETINFO_AI_MODE") or "off").strip().lower()
    return requested not in {"0", "false", "no", "off", "none"}


def _semantic_critic_contract(*, allow_dispatch: bool = True) -> dict[str, Any]:
    status_values = (
        "pass | semantic_fail | needs_dispatch | blocked"
        if allow_dispatch
        else "pass | semantic_fail | blocked"
    )
    dispatch_tasks: Any = (
        [
            {
                "task_id": "stable task id",
                "worker_agent_id": "configured worker agent id",
                "model_tier": "xhigh | high | mid | gemini",
                "objective": "specific worker objective",
                "input_refs": ["evidence ids from shared context"],
                "required_output_fields": ["field names required in worker output"],
                "scope_limits": ["what this worker may use"],
                "non_goals": ["what this worker must not do"],
                "success_criteria": ["concrete criteria for a useful output"],
            }
        ]
        if allow_dispatch
        else []
    )
    properties: dict[str, Any] = {
        "status": status_values,
        "semantic_score": "number between 0 and 1",
        "critic_findings": ["specific strengths, weaknesses, drift risks, and missing depth"],
        "blockers": ["machine-readable blocker strings"],
        "detail_requests": ["specific revision instructions"],
        "dispatch_tasks": dispatch_tasks,
    }
    if allow_dispatch:
        properties["workflow_plan"] = {
            "workflow_id": "stable workflow id",
            "description": "why this workflow is needed",
            "phases": [
                {
                    "phase_id": "stable phase id",
                    "description": "phase objective",
                    "tasks": ["AgentTaskPacket objects"],
                }
            ],
        }
    return {
        "required_fields": ["status", "semantic_score", "critic_findings", "dispatch_tasks"],
        "properties": properties,
    }


def _child_workflow_orchestrator_contract() -> dict[str, Any]:
    return {
        "required_fields": ["status", "reason"],
        "properties": {
            "status": "approved | approved_rewritten | rejected | blocked",
            "reason": "why the worker child workflow is approved, rewritten, or rejected",
            "workflow_plan": {
                "workflow_id": "approved child workflow id",
                "description": "what the approved child workflow will do",
                "phases": [
                    {
                        "phase_id": "phase id",
                        "tasks": [
                            {
                                "task_id": "stable task id",
                                "worker_agent_id": "configured worker agent id",
                                "model_tier": "xhigh | high | mid | gemini",
                                "objective": "specific worker objective",
                                "input_refs": ["evidence ids from shared context"],
                                "required_output_fields": ["field names required in worker output"],
                                "scope_limits": ["what this worker may use"],
                                "non_goals": ["what this worker must not do"],
                                "success_criteria": ["concrete criteria for a useful output"],
                            }
                        ],
                    }
                ],
            },
            "blockers": ["machine-readable blocker strings if rejected"],
        },
    }


def _worker_output_contract(task_packet: dict[str, Any]) -> dict[str, Any]:
    required = ["context_id", "task_id", "evidence_ids", "claim_type", "uncertainty"]
    if task_packet.get("require_context_receipt"):
        required.append("context_receipt")
    required.extend(str(field) for field in task_packet.get("required_output_fields") or [])
    return {
        "required_fields": required,
        "properties": {
            "context_id": "must equal shared context id",
            "task_id": "must equal task packet id",
            "evidence_ids": ["ids from the shared context only"],
            "claim_type": "fact | commentary | inference | forecast | private_prior | analysis",
            "uncertainty": "specific uncertainty statement",
            "findings": "worker's concrete output for the assigned objective",
            "needs_more_context": "optional boolean",
            "context_request": "required when needs_more_context is true; describes missing evidence or search needed",
            "context_receipt": "required when task packet has require_context_receipt=true; must cite context_pack_id, used_evidence_ids, used_chunk_ids, and missing_context",
            "child_workflow_request": "optional bounded child workflow when the assigned research slice must continue before synthesis",
            "proposed_child_tasks": "optional flat child task list; every task must be an AgentTaskPacket sharing the same context",
        },
    }


def _worker_registry_from_config(config: dict[str, Any]) -> dict[str, Any]:
    agents = config.get("agents") if isinstance(config.get("agents"), dict) else {}
    default_route = config.get("default") if isinstance(config.get("default"), dict) else {}
    registry = config.get("worker_registry")
    if isinstance(registry, dict) and registry:
        enriched: dict[str, Any] = {}
        for worker_id, raw_spec in registry.items():
            if not isinstance(raw_spec, dict):
                continue
            route = agents.get(worker_id) if isinstance(agents.get(worker_id), dict) else {}
            provider = _normalize_provider(
                route.get("provider") or default_route.get("provider")
            )
            enriched[str(worker_id)] = {
                **raw_spec,
                "capacity_pool": raw_spec.get("capacity_pool") or provider,
            }
        return enriched
    derived: dict[str, Any] = {}
    for agent_id, route in agents.items():
        if not isinstance(route, dict):
            continue
        if str(agent_id).endswith("_critic") or str(agent_id) in {"agent_output_quality_critic", "final_synthesis_critic"}:
            continue
        derived[str(agent_id)] = {
            "model_tier": route.get("model_tier") or ("gemini" if route.get("provider") == "vertex_gemini" else "high"),
            "allowed_tools": route.get("allowed_tools") or ["read"],
            "description": route.get("description") or "",
            "capacity_pool": _normalize_provider(
                route.get("provider") or default_route.get("provider")
            ),
        }
    return derived


def _workflow_policy_from_config(config: dict[str, Any]) -> dict[str, Any]:
    policy = config.get("workflow_policy")
    if isinstance(policy, dict) and policy:
        return policy
    return {
        "max_dispatch_tasks": 16,
        "max_phases": 8,
        "max_concurrent_workers": 1,
        "provider_concurrency": {},
        "max_child_depth": 2,
        "max_child_tasks_per_worker": 4,
        "allow_worker_child_workflows": True,
        "require_child_workflow_orchestrator": True,
        "execution": "sequential",
    }


def _stable_sha256(value: Any) -> str:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _agent_code_revision(runtime_env: Mapping[str, str]) -> str:
    configured = str(runtime_env.get("GETINFO_AGENT_CODE_REVISION") or "").strip()
    if configured:
        return configured
    digest = hashlib.sha256()
    for path in sorted(
        {
            Path(__file__).resolve(),
            Path(__file__).with_name("agent_quality_loop.py").resolve(),
            Path(__file__).with_name("context_allocator.py").resolve(),
        }
    ):
        digest.update(path.name.encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _build_agent_execution_signature(
    *,
    agent_id: str,
    task: str,
    evidence_pack: dict[str, Any],
    output_contract: dict[str, Any],
    artifact_dir: Path,
    run_id: str,
    mode: str | None,
    timeout: float,
    allow_dispatch: bool,
    runtime_env: Mapping[str, str],
) -> dict[str, Any]:
    """Bind resumable model work to its exact route, prompt, schema, and code."""

    route = _resolve_provider_mode(agent_id, mode, timeout, runtime_env)
    config = _load_research_agent_config(runtime_env)
    workflow_policy = _workflow_policy_from_config(config)
    safe_route = {
        key: route.get(key)
        for key in (
            "provider",
            "provider_chain",
            "model",
            "models",
            "api_style",
            "reasoning_effort",
            "model_tier",
            "timeout",
        )
        if route.get(key) is not None
    }
    primary_prompt = _build_prompt(
        agent_id=agent_id,
        task=task,
        evidence_pack=evidence_pack,
        output_contract=output_contract,
    )
    return {
        "schema_version": 1,
        "agent_id": agent_id,
        "run_id": run_id,
        "contract_id": evidence_pack.get("contract_id")
        or evidence_pack.get("_contract_id"),
        "step_id": evidence_pack.get("step_id") or evidence_pack.get("_step_id"),
        "resume_scope": workflow_policy.get("resume_scope")
        or "same_contract_artifacts",
        "artifact_scope_sha256": _stable_sha256(str(artifact_dir.resolve())),
        "generation_epoch": str(
            runtime_env.get("GETINFO_AI_RECEIPT_EPOCH")
            or workflow_policy.get("receipt_generation_epoch")
            or "1"
        ),
        "resolved_route": safe_route,
        "output_schema_sha256": _stable_sha256(
            _legacy_contract_json_schema(output_contract)
        ),
        "primary_prompt_sha256": hashlib.sha256(
            primary_prompt.encode("utf-8")
        ).hexdigest(),
        "semantic_critic_prompt_sha256": hashlib.sha256(
            _semantic_critic_task(
                agent_id=agent_id,
                allow_dispatch=allow_dispatch,
            ).encode("utf-8")
        ).hexdigest(),
        "semantic_critic_dispatch_policy": (
            "shared_context_workers_allowed" if allow_dispatch else "in_place_only"
        ),
        "prompt_versions": {
            "primary": PRIMARY_RESEARCH_PROMPT_VERSION,
            "semantic_critic": SEMANTIC_CRITIC_PROMPT_VERSION,
            "worker": SHARED_CONTEXT_WORKER_PROMPT_VERSION,
            "child_workflow": CHILD_WORKFLOW_PROMPT_VERSION,
        },
        "research_agent_config_sha256": _stable_sha256(config),
        "code_revision": _agent_code_revision(runtime_env),
    }


_PRIMARY_CHUNK_KEYS = {
    "chunks",
    "document_chunks",
    "source_chunks",
    "source_document_chunks",
}
_PRIMARY_CHUNK_KEY_ORDER = (
    "document_chunks",
    "source_document_chunks",
    "source_chunks",
    "chunks",
)
_PRIMARY_OWNER_ONLY_SOURCE_KEYS = _PRIMARY_CHUNK_KEYS | {
    "source_documents",
    "raw_events",
    "normalized_events",
}


def _record_event_id(record_item: dict[str, Any]) -> str:
    record = record_item.get("record")
    if not isinstance(record, dict):
        record = {}
    return str(
        record.get("normalized_event_id")
        or record_item.get("normalized_event_id")
        or ""
    ).strip()


def _record_chunk_candidates(record_item: dict[str, Any]) -> list[dict[str, Any]]:
    """Return one canonical nested chunk collection without merging aliases."""

    for key in _PRIMARY_CHUNK_KEY_ORDER:
        candidate = record_item.get(key)
        if isinstance(candidate, list) and candidate:
            return [item for item in candidate if isinstance(item, dict)]
    return []


def _record_scoped_document_chunks(
    evidence_pack: dict[str, Any],
) -> list[dict[str, Any]] | None:
    records = evidence_pack.get("records")
    allowed_record_ids = evidence_pack.get("allowed_record_ids")
    if not isinstance(records, list) or not isinstance(allowed_record_ids, list):
        return None

    allowed = {
        str(item).strip()
        for item in allowed_record_ids
        if str(item).strip()
    }
    if not allowed:
        return None

    scoped_chunks: list[dict[str, Any]] = []
    for record_item in records:
        if not isinstance(record_item, dict):
            continue
        record_id = _record_event_id(record_item)
        if not record_id or record_id not in allowed:
            continue
        for raw_chunk in _record_chunk_candidates(record_item):
            chunk = dict(raw_chunk)
            # The record boundary owns provenance for this batch. Nested source
            # metadata may contain broader ids, but it cannot authorize a
            # record to borrow evidence from an adjacent record.
            chunk["record_id"] = record_id
            chunk["normalized_event_id"] = record_id
            chunk["evidence_ids"] = [record_id]
            scoped_chunks.append(chunk)
    return scoped_chunks


def _strip_nested_record_chunks(
    records: list[Any],
    *,
    allowed_record_ids: set[str],
) -> list[Any]:
    stripped: list[Any] = []
    for record_item in records:
        if not isinstance(record_item, dict):
            continue
        if _record_event_id(record_item) not in allowed_record_ids:
            continue
        stripped.append(
            {
                key: value
                for key, value in record_item.items()
                if key not in _PRIMARY_CHUNK_KEYS
            }
        )
    return stripped


def _enrich_evidence_pack_for_shared_context(evidence_pack: dict[str, Any]) -> dict[str, Any]:
    config = _load_research_agent_config()
    enriched = dict(evidence_pack)
    scoped_chunks = _record_scoped_document_chunks(enriched)
    if scoped_chunks is not None:
        enriched["document_chunks"] = scoped_chunks
        records = enriched.get("records")
        allowed_record_ids = {
            str(item).strip()
            for item in enriched.get("allowed_record_ids") or []
            if str(item).strip()
        }
        if isinstance(records, list) and allowed_record_ids:
            enriched["records"] = _strip_nested_record_chunks(
                records,
                allowed_record_ids=allowed_record_ids,
            )
    elif not enriched.get("document_chunks"):
        for alias in ("source_document_chunks", "source_chunks", "chunks"):
            candidate = enriched.get(alias)
            if isinstance(candidate, list) and candidate:
                enriched["document_chunks"] = candidate
                break
    enriched.setdefault("worker_registry", _worker_registry_from_config(config))
    enriched.setdefault("workflow_policy", _workflow_policy_from_config(config))
    return enriched


def _primary_context_task_packet(
    *,
    agent_id: str,
    task: str,
    required_fields: list[str],
    shared_context: dict[str, Any],
) -> dict[str, Any]:
    non_goals = shared_context.get("non_goals") or []
    if not isinstance(non_goals, list):
        non_goals = [str(non_goals)]
    scope_limits = shared_context.get("allowed_scope") or []
    if not isinstance(scope_limits, list):
        scope_limits = [str(scope_limits)]
    return {
        "task_id": f"primary_{agent_id}",
        "worker_agent_id": agent_id,
        "model_tier": "primary",
        "objective": task,
        # The allocator discovers exact evidence ids from selected chunks. Passing
        # the full dossier inventory here would make every chunk look mandatory.
        "input_refs": [],
        "required_output_fields": required_fields,
        "scope_limits": scope_limits,
        "non_goals": non_goals,
        "success_criteria": [
            f"Return a grounded, non-empty {field}." for field in required_fields
        ],
    }


def _primary_context_model_view(context_pack: dict[str, Any]) -> dict[str, Any]:
    """Remove runtime identity fields while retaining the auditable evidence slice."""

    return {
        key: value
        for key, value in context_pack.items()
        if key not in {"context_pack_id", "context_id", "task_id", "worker_agent_id"}
    }


def _source_document_inventory(evidence_pack: dict[str, Any]) -> list[dict[str, Any]]:
    rows = evidence_pack.get("source_documents")
    if not isinstance(rows, list):
        return []
    allowed_fields = (
        "id",
        "document_id",
        "normalized_event_id",
        "title",
        "url",
        "source_url",
        "source_type",
        "privacy_scope",
        "extraction_method",
    )
    return [
        {
            key: row.get(key)
            for key in allowed_fields
            if row.get(key) not in (None, "", [], {})
        }
        for row in rows[:80]
        if isinstance(row, dict)
    ]


def _bounded_record_views(
    *,
    evidence_pack: dict[str, Any],
    context_pack: dict[str, Any],
) -> list[dict[str, Any]] | None:
    records = evidence_pack.get("records")
    allowed_record_ids = evidence_pack.get("allowed_record_ids")
    if not isinstance(records, list) or not isinstance(allowed_record_ids, list):
        return None
    allowed = {
        str(item).strip()
        for item in allowed_record_ids
        if str(item).strip()
    }
    if not allowed:
        return None

    selected_by_record: dict[str, list[dict[str, Any]]] = {}
    for chunk in context_pack.get("included_chunks") or []:
        if not isinstance(chunk, dict):
            continue
        record_id = str(chunk.get("record_id") or "").strip()
        chunk_id = str(chunk.get("chunk_id") or "").strip()
        if not record_id or not chunk_id:
            continue
        selected_by_record.setdefault(record_id, []).append(
            {
                "chunk_id": chunk_id,
                "evidence_ids": [
                    str(item)
                    for item in chunk.get("evidence_ids") or []
                    if str(item).strip()
                ],
            }
        )

    bounded_records: list[dict[str, Any]] = []
    for record_item in records:
        if not isinstance(record_item, dict):
            continue
        record_id = _record_event_id(record_item)
        if record_id not in allowed:
            continue
        bounded_record = {
            key: value
            for key, value in record_item.items()
            if key not in _PRIMARY_CHUNK_KEYS
        }
        bounded_record["selected_source_chunks"] = list(
            selected_by_record.get(record_id) or []
        )
        bounded_records.append(bounded_record)
    return bounded_records


def _build_primary_model_evidence_pack(
    *,
    evidence_pack: dict[str, Any],
    shared_context: dict[str, Any],
    context_pack: dict[str, Any],
) -> dict[str, Any]:
    """Build the provider payload from a bounded retrieval window.

    The full evidence inventory remains in the owner-only shared-context
    artifact. The provider receives selected chunks plus compact source/index
    metadata, preventing context amplification from duplicated evidence ids.
    """

    def strip_owner_only_source_collections(value: Any) -> Any:
        if isinstance(value, dict):
            return {
                key: strip_owner_only_source_collections(item)
                for key, item in value.items()
                if key not in _PRIMARY_OWNER_ONLY_SOURCE_KEYS
            }
        if isinstance(value, list):
            return [strip_owner_only_source_collections(item) for item in value]
        return value

    bounded = {
        key: strip_owner_only_source_collections(value)
        for key, value in evidence_pack.items()
        if key not in _PRIMARY_OWNER_ONLY_SOURCE_KEYS | {"evidence_ids"}
    }
    bounded_records = _bounded_record_views(
        evidence_pack=evidence_pack,
        context_pack=context_pack,
    )
    if bounded_records is not None:
        bounded["records"] = bounded_records
    source_inventory = _source_document_inventory(evidence_pack)
    if source_inventory:
        bounded["source_document_inventory"] = source_inventory
    selected_evidence_ids = list(context_pack.get("included_evidence_ids") or [])
    if not selected_evidence_ids:
        selected_evidence_ids = list(shared_context.get("evidence_ids") or [])[:32]
    total_evidence_count = len(shared_context.get("evidence_ids") or [])
    bounded["evidence_inventory"] = {
        "selected_evidence_ids": selected_evidence_ids,
        "selected_count": len(selected_evidence_ids),
        "total_count": total_evidence_count,
        "omitted_count": max(0, total_evidence_count - len(selected_evidence_ids)),
    }
    bounded["primary_context_pack"] = _primary_context_model_view(context_pack)
    return bounded


def _compact_shared_context_for_model(
    *,
    shared_context: dict[str, Any],
    context_pack: dict[str, Any],
) -> dict[str, Any]:
    selected_evidence_ids = list(context_pack.get("included_evidence_ids") or [])
    verification_evidence_ids = list(
        shared_context.get("verification_evidence_ids") or []
    )
    known_evidence_ids = list(shared_context.get("evidence_ids") or [])
    selected_evidence_ids = list(
        dict.fromkeys(
            [
                *selected_evidence_ids,
                *verification_evidence_ids,
                *known_evidence_ids[:512],
            ]
        )
    )
    if not selected_evidence_ids:
        selected_evidence_ids = list(shared_context.get("evidence_ids") or [])[:32]
    return {
        "context_id": shared_context.get("context_id"),
        "topic": shared_context.get("topic") or {},
        "rubric": shared_context.get("rubric") or {},
        "non_goals": shared_context.get("non_goals") or [],
        "allowed_scope": shared_context.get("allowed_scope") or [],
        "privacy_scope": shared_context.get("privacy_scope") or "restricted",
        "worker_registry": shared_context.get("worker_registry") or {},
        "workflow_policy": shared_context.get("workflow_policy") or {},
        "verification_context": shared_context.get("verification_context") or {},
        "review_profile": shared_context.get("review_profile") or {},
        "derived_worker_outputs": shared_context.get("derived_worker_outputs") or [],
        "specialist_lane_outputs": shared_context.get("specialist_lane_outputs") or {},
        "evidence_ids": selected_evidence_ids,
        "evidence_inventory": {
            "selected_count": len(selected_evidence_ids),
            "total_count": len(shared_context.get("evidence_ids") or []),
        },
        "primary_context_pack": _primary_context_model_view(context_pack),
    }


def _semantic_critic_task(*, agent_id: str, allow_dispatch: bool = True) -> str:
    instructions = [
        "Act as the GetInformation semantic critic-orchestrator.",
        "Evaluate whether the candidate output fulfils its assigned lane contract and is fit to feed the next pipeline stage.",
        "Use evidence_pack.review_profile as the binding review scope. Apply only applicable_dimensions and do not demand deferred_dimensions from a gate, planner, critique, or specialist lane.",
        "Only a full_analysis_artifact profile must satisfy every end-product dimension such as hypotheses, experiments, method transfer, and personal research fit.",
        "Do not rewrite the final answer yourself unless the output already passes.",
        "When review_profile.profile is research_action_orchestrator, verify selections against "
        "shared_context.verification_context. Do not require duplicated source URLs, full report prose, "
        "or end-product research dimensions from a bounded planner output.",
        "Score research depth, hidden connection mining, hypothesis quality, experiment specificity, method transfer, evidence grounding, personal research fit, and drift risk.",
        "If the output is shallow, generic, poorly grounded, or misses latent connections, return semantic_fail with concrete detail_requests.",
        f"Primary agent under review: {agent_id}",
    ]
    if allow_dispatch:
        instructions.extend(
            [
                "When candidate_payload contains _dispatch, this is a post-dispatch review: inspect every worker output, its evidence_ids, uncertainty, required fields, and the combined research gain. Do not repeat the original workflow or pass merely because workers returned JSON.",
                "In post-dispatch review, pass only when the original semantic gaps are materially repaired. Otherwise return semantic_fail or a narrowly bounded new workflow with explicit remaining blockers.",
                "If targeted worker tasks can repair the gap, return needs_dispatch and include a workflow_plan when multiple phases are useful, or dispatch_tasks for one simple repair phase.",
                "Use shared_context.worker_registry to select worker_agent_id and allowed_tools. Use shared_context.workflow_policy to stay inside task and phase limits.",
                "Assume workers may receive allocated context packs. Worker outputs must include context_receipt when require_context_receipt is true.",
                "Every dispatch task must include task_id, worker_agent_id, model_tier, objective, input_refs, required_output_fields, scope_limits, non_goals, and success_criteria.",
                "Workers must share the same context. Do not create independent subagent sessions.",
                "A worker may request continuation of its assigned research slice only by returning child_workflow_request or proposed_child_tasks. Those child tasks are not automatically trusted: a central child-workflow orchestrator must approve, rewrite, or reject them before execution when workflow_policy.require_child_workflow_orchestrator is true.",
                "Prefer a workflow_plan for Claude Code style dynamic agent workflows: source coverage first, then deepening workers, then synthesis/QA repair.",
            ]
        )
    else:
        instructions.extend(
            [
                "Dispatch is disabled for this lane. Review and score the candidate strictly as an in-place synthesis or QA result over the existing evidence.",
                "For this review, dispatch_tasks must be an empty list and workflow_plan must be omitted. Never return needs_dispatch.",
                "If the candidate already satisfies its review_profile, return pass even when an optional follow-up search could improve future work.",
                "If it is not sufficient, return semantic_fail with precise detail_requests that the primary lane can address in place. When genuinely new evidence is required, name the evidence gap as a blocker for exploration.execute without constructing worker tasks.",
            ]
        )
    return "\n".join(instructions)


def _child_workflow_orchestrator_task() -> str:
    return "\n".join(
        [
            "Act as the GetInformation child-workflow orchestrator.",
            "A shared-context worker requested a bounded child workflow. Do not assume it is safe or useful.",
            "Approve only if it stays inside the same context_id, uses known evidence ids, obeys worker_registry, obeys workflow_policy limits, and materially deepens the current research slice.",
            "Rewrite the workflow_plan if the worker request is vague, under-scoped, over-broad, missing required fields, or uses the wrong evidence refs.",
            "Reject it if it would create independent subagent context, invent sources, exceed scope_limits/non_goals, use disallowed tools, or add busywork.",
            "Return exactly one JSON object. No Markdown.",
        ]
    )


def _worker_task(task_packet: dict[str, Any]) -> str:
    context_rule = (
        "Use the allocated context_pack in the task packet as your working context. "
        "Return context_receipt with context_pack_id, used_evidence_ids, used_chunk_ids, and missing_context."
        if task_packet.get("context_pack")
        else "Use only the shared_context and input_refs provided in the evidence pack."
    )
    return "\n".join(
        [
            "You are a GetInformation shared-context worker.",
            "Complete the assigned task packet inside the shared context. Do not create independent context.",
            context_rule,
            "If the task requires deeper investigation inside the same research slice, you may request child_workflow_request or proposed_child_tasks. This is only a request; a central orchestrator may approve, rewrite, or reject it before execution.",
            "Requested child tasks must stay inside the same shared_context, cite known evidence ids, obey scope_limits/non_goals, and fit shared_context.workflow_policy.",
            "If the task needs evidence that is not available, set needs_more_context=true and include a precise context_request. Pair it with a child workflow only when the missing work can be performed inside the current shared context.",
            "Return exactly one JSON object. Include context_id, task_id, evidence_ids, claim_type, uncertainty, every required_output_field, and optional child workflow fields.",
            "",
            "Task packet:",
            json.dumps(task_packet, ensure_ascii=False, indent=2, sort_keys=True),
        ]
    )


def run_quality_checked_ai_agent(
    *,
    agent_id: str,
    task: str,
    evidence_pack: dict[str, Any],
    output_contract: dict[str, Any],
    artifact_dir: Path,
    run_id: str,
    mode: str | None = None,
    fallback: dict[str, Any] | None = None,
    timeout: float = 120.0,
    max_attempts: int = 3,
    min_total_text_chars: int = 500,
    semantic_review: bool = True,
    allow_dispatch: bool = True,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Run an AI lane through deterministic and semantic evaluator-optimizer retries."""

    runtime_env = dict(os.environ if env is None else env)
    required_fields = _required_fields_from_contract(output_contract)
    allow_empty_fields = [
        str(field)
        for field in output_contract.get("_allow_empty_fields") or []
        if field
    ]
    semantic_review_profile = _semantic_review_profile(
        agent_id=agent_id,
        task=task,
        required_fields=required_fields,
    )
    strict_research_quality = bool(
        agent_id in {"record_research_invention_agent", "research_invention_agent", "experiment_designer_agent"}
        or {
            "invention_hypotheses",
            "method_transfer_candidates",
            "source_document_reading",
        }
        & set(required_fields)
    )
    shared_context_pack = _enrich_evidence_pack_for_shared_context(evidence_pack)
    shared_context_pack["privacy_scope"] = _infer_privacy_scope(evidence_pack)
    shared_context_pack["dispatch_policy"] = {
        "allow_dispatch": allow_dispatch,
        "repair_mode": "shared_context_workers" if allow_dispatch else "in_place_only",
    }
    shared_context_pack["review_profile"] = semantic_review_profile
    workflow_policy = dict(shared_context_pack.get("workflow_policy") or {})
    resume_scope = str(
        workflow_policy.get("resume_scope") or "same_contract_artifacts"
    ).strip()
    force_refresh = str(
        runtime_env.get("GETINFO_AI_FORCE_REFRESH_RECEIPTS") or ""
    ).strip().lower() in {"1", "true", "yes", "on"}
    if force_refresh or resume_scope != "same_contract_artifacts":
        workflow_policy.update(
            {
                "resume_worker_outputs": False,
                "resume_primary_agent_outputs": False,
                "resume_semantic_critic_outputs": False,
            }
        )
    shared_context_pack["workflow_policy"] = workflow_policy
    shared_context_pack["execution_signature"] = _build_agent_execution_signature(
        agent_id=agent_id,
        task=task,
        evidence_pack=evidence_pack,
        output_contract=output_contract,
        artifact_dir=artifact_dir,
        run_id=run_id,
        mode=mode,
        timeout=timeout,
        allow_dispatch=allow_dispatch,
        runtime_env=runtime_env,
    )
    provisional_shared_context = build_agent_shared_context(
        agent_id=agent_id,
        task=task,
        run_id=run_id,
        evidence_pack=shared_context_pack,
        output_contract=output_contract,
    )
    context_allocation = workflow_policy.get("context_allocation")
    allocation_enabled = bool(
        isinstance(context_allocation, dict) and context_allocation.get("enabled")
    )
    primary_context_pack: dict[str, Any] | None = None
    if allocation_enabled:
        primary_task_packet = _primary_context_task_packet(
            agent_id=agent_id,
            task=task,
            required_fields=required_fields,
            shared_context=provisional_shared_context,
        )
        provisional_context_pack = allocate_context_pack(
            shared_context=provisional_shared_context,
            task_packet=primary_task_packet,
            policy=context_allocation,
        )
        provisional_model_pack = _build_primary_model_evidence_pack(
            evidence_pack=evidence_pack,
            shared_context=provisional_shared_context,
            context_pack=provisional_context_pack,
        )
        shared_context_pack["execution_signature"] = _build_agent_execution_signature(
            agent_id=agent_id,
            task=task,
            evidence_pack=provisional_model_pack,
            output_contract=output_contract,
            artifact_dir=artifact_dir,
            run_id=run_id,
            mode=mode,
            timeout=timeout,
            allow_dispatch=allow_dispatch,
            runtime_env=runtime_env,
        )
        shared_context = build_agent_shared_context(
            agent_id=agent_id,
            task=task,
            run_id=run_id,
            evidence_pack=shared_context_pack,
            output_contract=output_contract,
        )
        primary_task_packet = _primary_context_task_packet(
            agent_id=agent_id,
            task=task,
            required_fields=required_fields,
            shared_context=shared_context,
        )
        primary_context_pack = allocate_context_pack(
            shared_context=shared_context,
            task_packet=primary_task_packet,
            policy=context_allocation,
        )
        primary_model_evidence_pack = _build_primary_model_evidence_pack(
            evidence_pack=evidence_pack,
            shared_context=shared_context,
            context_pack=primary_context_pack,
        )
        write_context_pack(artifact_dir, primary_context_pack)
        shared_context["primary_context_pack_id"] = primary_context_pack["context_pack_id"]
        shared_context["primary_context_budget"] = primary_context_pack["budget"]
        shared_context["primary_model_evidence_sha256"] = _stable_sha256(
            primary_model_evidence_pack
        )
        append_jsonl(
            artifact_dir / "agent-quality-loop.jsonl",
            {
                "event": "agent_quality_loop.primary_context_allocated",
                "agent_id": agent_id,
                "run_id": run_id,
                "context_id": shared_context["context_id"],
                "context_pack_id": primary_context_pack["context_pack_id"],
                "budget": primary_context_pack["budget"],
                "selected_evidence_count": len(
                    primary_context_pack.get("included_evidence_ids") or []
                ),
                "total_evidence_count": len(shared_context.get("evidence_ids") or []),
                "at": utc_now(),
            },
        )
    else:
        shared_context = provisional_shared_context
        primary_model_evidence_pack = evidence_pack
    def generate(*, task: str, feedback: dict[str, Any] | None, attempt: int) -> dict[str, Any]:
        retry_pack = dict(primary_model_evidence_pack)
        if feedback:
            retry_pack["quality_feedback"] = {
                "attempt": attempt,
                "blockers": feedback.get("blockers", []),
                "detail_requests": feedback.get("detail_requests", []),
            }
            if feedback.get("dispatch_worker_outputs"):
                retry_pack["dispatch_worker_outputs"] = list(
                    feedback.get("dispatch_worker_outputs") or []
                )
        return run_ai_json_agent(
            agent_id=agent_id,
            task=task,
            evidence_pack=retry_pack,
            output_contract=output_contract,
            artifact_dir=artifact_dir,
            run_id=run_id,
            mode=mode,
            fallback=fallback,
            timeout=timeout,
            env=env,
        )

    def semantic_critic(
        *,
        payload: dict[str, Any],
        shared_context: dict[str, Any],
        deterministic_quality: dict[str, Any],
        attempt: int,
    ) -> dict[str, Any]:
        fallback_score = min(0.49, float(deterministic_quality.get("score", 0.49) or 0.49))
        critic_shared_context = (
            _compact_shared_context_for_model(
                shared_context=shared_context,
                context_pack=primary_context_pack,
            )
            if primary_context_pack is not None
            else dict(shared_context)
        )
        if payload.get("worker_outputs"):
            critic_shared_context["derived_worker_outputs"] = list(
                payload.get("worker_outputs") or []
            )
        critic_result = run_ai_json_agent(
            agent_id="agent_output_quality_critic",
            task=_semantic_critic_task(
                agent_id=agent_id,
                allow_dispatch=allow_dispatch,
            ),
            evidence_pack={
                "shared_context": critic_shared_context,
                "candidate_agent_id": agent_id,
                "candidate_payload": payload,
                "deterministic_quality": deterministic_quality,
                "attempt": attempt,
                "dispatch_policy": {
                    "allow_dispatch": allow_dispatch,
                    "repair_mode": "shared_context_workers" if allow_dispatch else "in_place_only",
                },
                "review_profile": semantic_review_profile,
                "rubric": {
                    "research_depth": "Does it explain mechanism, background, and research implications?",
                    "hidden_connection_mining": "Does it connect papers, labs, people, markets, policy, and methods?",
                    "hypothesis_quality": "Are hypotheses concrete, falsifiable, and useful?",
                    "experiment_specificity": "Are experiments actionable with data/code/model/metric details?",
                    "method_transfer": "Does it identify reusable methods across domains?",
                    "evidence_grounding": "Are claims tied to evidence ids and source links?",
                    "personal_research_fit": "Does it explain what the user can learn, build, reproduce, or extend?",
                    "drift_risk": "Does it stay inside the shared context and avoid generic filler?",
                },
            },
            output_contract=_semantic_critic_contract(allow_dispatch=allow_dispatch),
            artifact_dir=artifact_dir,
            run_id=run_id,
            mode=mode or "dynamic",
            fallback={
                "status": "semantic_fail",
                "semantic_score": fallback_score,
                "critic_findings": [
                    "Semantic critic unavailable; do not promote deterministic fallback as completed research."
                ],
                "blockers": ["semantic_critic_unavailable"],
                "detail_requests": [
                    "Rerun with CPA/ChatGPT/Gemini critic available, or keep this item in repair/watchlist."
                ],
                "dispatch_tasks": [],
            },
            timeout=timeout,
            env=env,
            privacy_provenance_pack={"shared_context": critic_shared_context},
        )
        if allow_dispatch or not (
            critic_result.get("dispatch_tasks") or critic_result.get("workflow_plan")
        ):
            return critic_result

        result = dict(critic_result)
        result["status"] = "semantic_fail"
        result["dispatch_tasks"] = []
        result.pop("workflow_plan", None)
        result["blockers"] = sorted(
            {
                *(str(item) for item in result.get("blockers") or [] if item),
                "dispatch_disabled_for_lane",
            }
        )
        result["detail_requests"] = [
            *(str(item) for item in result.get("detail_requests") or [] if item),
            (
                "Revise this lane in place using existing evidence, or emit a precise exploration gap for "
                "exploration.execute; model-only workers cannot acquire new evidence."
            ),
        ]
        return result

    def worker_generate(
        *,
        task_packet: dict[str, Any],
        shared_context: dict[str, Any],
        attempt: int,
    ) -> dict[str, Any]:
        worker_id = str(task_packet.get("worker_agent_id") or "mid_extraction_worker")
        input_refs = [str(item) for item in task_packet.get("input_refs") or []]
        fallback: dict[str, Any] = {
            "context_id": shared_context["context_id"],
            "task_id": task_packet.get("task_id"),
            "evidence_ids": input_refs[:1] or (shared_context.get("evidence_ids") or [])[:1],
            "claim_type": "analysis",
            "uncertainty": "Worker model unavailable; this fallback output must be rejected by worker validation.",
        }
        for field in task_packet.get("required_output_fields") or []:
            fallback[str(field)] = ""
        worker_context = {
            "context_id": shared_context["context_id"],
            "topic": shared_context.get("topic") or {},
            "rubric": shared_context.get("rubric") or {},
            "non_goals": shared_context.get("non_goals") or [],
            "allowed_scope": shared_context.get("allowed_scope") or [],
            "workflow_policy": shared_context.get("workflow_policy") or {},
            "available_evidence_ids": shared_context.get("evidence_ids") or [],
            "verification_context": shared_context.get("verification_context") or {},
            "verification_evidence_ids": shared_context.get("verification_evidence_ids") or [],
            "review_profile": shared_context.get("review_profile") or {},
            "candidate_payload": shared_context.get("dispatch_candidate_payload") or {},
            "prior_analysis": shared_context.get("prior_analysis") or {},
            "derived_worker_outputs": shared_context.get("derived_worker_outputs") or [],
        }
        if task_packet.get("context_pack"):
            worker_context["context_pack_id"] = task_packet["context_pack_id"]
            worker_context["allocated_context_pack"] = task_packet["context_pack"]
        return run_ai_json_agent(
            agent_id=worker_id,
            task=_worker_task(task_packet),
            evidence_pack={
                "shared_context": worker_context,
                "task_packet": task_packet,
                "attempt": attempt,
            },
            output_contract=_worker_output_contract(task_packet),
            artifact_dir=artifact_dir,
            run_id=run_id,
            mode=mode or "dynamic",
            fallback=fallback,
            timeout=timeout,
            env=env,
        )

    def child_workflow_orchestrator(
        *,
        child_workflow: dict[str, Any],
        worker_output: dict[str, Any],
        shared_context: dict[str, Any],
        task_packet: dict[str, Any],
        attempt: int,
    ) -> dict[str, Any]:
        return run_ai_json_agent(
            agent_id="child_workflow_orchestrator",
            task=_child_workflow_orchestrator_task(),
            evidence_pack={
                "shared_context": {
                    "context_id": shared_context["context_id"],
                    "evidence_ids": shared_context.get("evidence_ids") or [],
                    "worker_registry": shared_context.get("worker_registry") or {},
                    "workflow_policy": shared_context.get("workflow_policy") or {},
                    "non_goals": shared_context.get("non_goals") or [],
                    "allowed_scope": shared_context.get("allowed_scope") or [],
                    "verification_context": shared_context.get("verification_context") or {},
                    "review_profile": shared_context.get("review_profile") or {},
                    "candidate_payload": shared_context.get("dispatch_candidate_payload") or {},
                    "derived_worker_outputs": shared_context.get("derived_worker_outputs") or [],
                },
                "parent_task_packet": task_packet,
                "worker_output": worker_output,
                "requested_child_workflow": child_workflow,
                "attempt": attempt,
            },
            output_contract=_child_workflow_orchestrator_contract(),
            artifact_dir=artifact_dir,
            run_id=run_id,
            mode=mode or "dynamic",
            fallback={
                "status": "rejected",
                "reason": "Child workflow orchestrator unavailable; refusing worker-requested continuation.",
                "blockers": ["child_workflow_orchestrator_unavailable"],
            },
            timeout=timeout,
            env=env,
        )

    semantic_enabled = (
        semantic_review
        and _semantic_critic_enabled(env)
        and _ai_runtime_requested(mode, env)
    )
    require_live_ai = _ai_runtime_requested(mode, env)
    return run_agent_quality_loop(
        agent_id=agent_id,
        task=task,
        required_fields=required_fields,
        allow_empty_fields=allow_empty_fields,
        artifact_dir=artifact_dir,
        run_id=run_id,
        generate=generate,
        max_attempts=max_attempts,
        min_total_text_chars=min_total_text_chars,
        shared_context=shared_context,
        semantic_critic=semantic_critic if semantic_enabled else None,
        worker_generate=worker_generate,
        child_workflow_orchestrator=child_workflow_orchestrator if semantic_enabled else None,
        strict_research_quality=strict_research_quality,
        require_live_ai=require_live_ai,
        require_post_dispatch_review=require_live_ai and semantic_enabled,
    )
