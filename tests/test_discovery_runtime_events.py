import pytest


def test_runtime_rejects_native_execution_and_never_exports_reasoning():
    from getinfo.discovery.codex_runtime import public_event

    assert public_event("item/reasoning/textDelta", {"delta": "hidden reasoning"}) is None
    assert public_event("item/completed", {"item": {"type": "reasoning", "text": "hidden"}}) is None
    for kind in ("commandExecution", "fileChange", "dynamicToolCall", "collabAgentToolCall"):
        with pytest.raises(PermissionError):
            public_event("item/started", {"item": {"type": kind}})
    event = public_event("item/completed", {"item": {"type": "mcpToolCall", "server": "getinformation",
                                                    "tool": "search_library", "arguments": {"query": "memory"},
                                                    "result": {"raw": "must not leak"}}})
    assert event == {"type": "mcpToolCall", "tool": "search_library", "phase": "completed"}


def test_unknown_external_mcp_is_rejected_not_treated_as_application_tool():
    from getinfo.discovery.codex_runtime import public_event

    with pytest.raises(PermissionError):
        public_event("item/started", {"item": {"type": "mcpToolCall", "server": "other", "tool": "execute_sql"}})


def test_mcp_gate_rejects_empty_or_failed_catalog_before_model_turn():
    from getinfo.discovery.codex_runtime import check_catalog

    expected = {"getinformation": {"enabled_tools": ["search_library", "get_investigation_context"]}}
    ready = {"data": [{"name": "getinformation", "tools": {"search_library": {}, "get_investigation_context": {}}, "toolsError": None}]}
    assert check_catalog(ready, expected) == {"getinformation": 2}
    with pytest.raises(PermissionError):
        check_catalog({"data": []}, expected)
    with pytest.raises(PermissionError):
        check_catalog({"data": [{"name": "getinformation", "tools": {}, "toolsError": "startup failed"}]}, expected)
    with pytest.raises(PermissionError):
        check_catalog({"data": [{"name": "getinformation", "tools": {"execute_sql": {}}}]}, expected)


def test_nested_mcp_tool_policy_is_serialized_as_real_toml_fields(monkeypatch, tmp_path):
    import tomllib
    from getinfo.discovery.codex_runtime import _overrides
    from getinfo.discovery.codex_policy import runtime_config

    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    policy = runtime_config()
    policy["mcp_servers"] = {"getinformation": {"tools": {"search_library": {"approval_mode": "approve"}}}}
    values = _overrides(policy)
    wire = [v for v in values if v.startswith("mcp_servers.")]
    parsed = tomllib.loads("\n".join(wire))
    assert parsed["mcp_servers"]["getinformation"]["tools"]["search_library"]["approval_mode"] == "approve"


def test_usage_receipt_retains_counts_without_extra_provider_payload():
    from getinfo.discovery.codex_runtime import public_event
    event = public_event("thread/tokenUsage/updated", {"tokenUsage": {"total": {
        "inputTokens": 130, "outputTokens": 20, "totalTokens": 150,
        "reasoningOutputTokens": 10, "unrelatedText": "private payload"}}})
    assert event == {"type": "usage", "scope": "native_thread_cumulative", "reported": {"inputTokens": 130, "outputTokens": 20,
                     "totalTokens": 150, "reasoningOutputTokens": 10}, "costUsd": None}


def test_runtime_thread_acknowledgement_must_match_model_provider_and_sandbox():
    from getinfo.discovery.codex_runtime import check_thread
    good = {"model": "gpt-6.1-sol", "modelProvider": "openai", "approvalPolicy": "never", "sandbox": {"type": "readOnly"}}
    check_thread(good)
    for key, value in (("model", "other"), ("modelProvider", "other"),
                       ("approvalPolicy", "on-request"), ("sandbox", {"type": "dangerFullAccess"})):
        with pytest.raises(PermissionError):
            check_thread({**good, key: value})
