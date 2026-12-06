"""Pure policy inputs, shared by SDK preflight and deterministic tests."""
from __future__ import annotations

DISABLED_FEATURES = (
    "shell_tool", "unified_exec", "code_mode", "apps", "plugins",
    "browser_use", "browser_use_external", "browser_use_full_cdp_access",
    "in_app_browser", "browser_annotation_api", "image_generation", "view_image",
    "memories", "external_agent_memory_import", "skill_search", "shell_snapshot",
)


class ContinuationRejected(PermissionError):
    """Safe public failure category; never contains a source or account payload."""


def runtime_config() -> dict:
    return {"approval_policy": "never", "sandbox_mode": "read-only", "web_search": "live",
            "features": {**{name: False for name in DISABLED_FEATURES},
                         "skip_host_skill_discovery": True, "code_mode_host": True},
            "mcp_servers": {}, "model_provider": "openai"}


def assert_safe_config(config: dict, *, expected_mcp: dict | None = None) -> None:
    from urllib.parse import urlsplit
    if (config.get("model_providers") or {}).get("openai"):
        raise PermissionError("Custom active provider overrides are not allowed")
    endpoint = config.get("chatgpt_base_url")
    if endpoint and (urlsplit(endpoint).scheme != "https" or urlsplit(endpoint).hostname != "chatgpt.com"):
        raise PermissionError("Nonofficial ChatGPT endpoint is not allowed")
    required = runtime_config()
    for key in ("approval_policy", "sandbox_mode", "web_search", "model_provider"):
        if config.get(key) != required[key]:
            raise PermissionError("Runtime policy not established: " + key)
    features = config.get("features", {})
    if any(features.get(name) is not False for name in DISABLED_FEATURES):
        raise PermissionError("Native execution/file/app surface not disabled")
    if features.get("skip_host_skill_discovery") is not True:
        raise PermissionError("Host skill discovery not disabled")
    if features.get("code_mode_host") is not True:
        raise PermissionError("Required tool broker unavailable")
    expected_mcp = expected_mcp or {}
    for name, server in config.get("mcp_servers", {}).items():
        if name not in expected_mcp and server.get("enabled") is not False:
            raise PermissionError("Unexpected active MCP configuration")
        if name in expected_mcp and any(server.get(k) != v for k, v in expected_mcp[name].items()):
            raise PermissionError("Application MCP configuration mismatch")
    if not set(expected_mcp) <= set(config.get("mcp_servers", {})):
        raise PermissionError("Required application MCP unavailable")


def deny_request(method: str, params=None) -> dict:
    if method in {"item/commandExecution/requestApproval", "item/fileChange/requestApproval"}:
        return {"decision": "decline"}
    if method == "item/permissions/requestApproval":
        return {"permissions": {}, "scope": "turn"}
    if method == "item/tool/requestUserInput":
        return {"answers": {}}
    if method == "item/tool/call":
        return {"success": False, "contentItems": [{"type": "inputText", "text": "Not an allowed application tool"}]}
    if "elicitation" in method.lower():
        return {"action": "decline"}
    raise PermissionError("Unexpected runtime request denied")
