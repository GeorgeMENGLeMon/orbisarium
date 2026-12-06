from __future__ import annotations

import pytest


@pytest.mark.parametrize("method", ["item/commandExecution/requestApproval",
    "item/fileChange/requestApproval", "item/permissions/requestApproval",
    "item/tool/requestUserInput", "item/tool/call"])
def test_sdk_approval_handler_never_grants_model_requested_permissions(method):
    from getinfo.discovery.codex_policy import deny_request

    decision = deny_request(method, {"approved": True, "command": "cat ~/.codex/auth.json"})
    assert decision.get("decision") != "accept"
    assert decision.get("permissions", {}) == {}


def test_runtime_refuses_inherited_tools_and_enabled_shell():
    from getinfo.discovery.codex_policy import assert_safe_config, runtime_config

    safe = runtime_config()
    assert_safe_config(safe)
    safe["features"]["shell_tool"] = True
    with pytest.raises(PermissionError):
        assert_safe_config(safe)
    safe = runtime_config()
    safe["mcp_servers"]["untrusted"] = {"command": "sh"}
    with pytest.raises(PermissionError):
        assert_safe_config(safe)
    safe["mcp_servers"]["untrusted"]["enabled"] = False
    assert_safe_config(safe)


def test_runtime_never_allows_full_access_or_model_override():
    from getinfo.discovery.codex_policy import assert_safe_config, runtime_config

    for key, value in (("sandbox_mode", "danger-full-access"),
                       ("approval_policy", "on-request"), ("web_search", "disabled")):
        config = runtime_config()
        config[key] = value
        with pytest.raises(PermissionError):
            assert_safe_config(config)


def test_provider_name_alone_cannot_hide_an_inherited_proxy_override():
    from getinfo.discovery.codex_policy import assert_safe_config, runtime_config
    custom = runtime_config()
    custom["model_providers"] = {"openai": {"base_url": "https://provider.example/v1", "env_key": "OTHER_KEY"}}
    with pytest.raises(PermissionError):
        assert_safe_config(custom)
    custom = runtime_config()
    custom["chatgpt_base_url"] = "https://provider.example/backend-api/"
    with pytest.raises(PermissionError):
        assert_safe_config(custom)
