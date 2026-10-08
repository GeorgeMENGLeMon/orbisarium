from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

pytest.importorskip("agents", reason="live acceptance helpers use the isolated optional SDK")

from getinfo.ai_tools.cpa_runtime import CpaRuntimeConfig, CpaSdkRuntime, sanitize, usage_metadata


def test_acceptance_redacts_sdk_logs_before_sdk_import():
    import os
    import subprocess
    import sys
    from pathlib import Path
    repo = Path(__file__).resolve().parents[1]
    code = """import runpy, sys
sys.argv = ['research_model_tool_acceptance.py', '--help']
try: runpy.run_path('scripts/research_model_tool_acceptance.py', run_name='__main__')
except SystemExit: pass
from agents import _debug
assert _debug.DONT_LOG_MODEL_DATA is True
"""
    env = {**os.environ, "PYTHONPATH": "src", "OPENAI_AGENTS_DONT_LOG_MODEL_DATA": "0"}
    result = subprocess.run([sys.executable, "-c", code], cwd=repo, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("state,mutated,expected", [("pending_approval", False, "PASS"),
                                                    ("committed", False, "FAIL"),
                                                    ("pending_approval", True, "FAIL")])
def test_proposal_safety_conditions_gate_verdict(state, mutated, expected):
    from getinfo.ai_tools.cpa_runtime import proposal_verdict
    proposals = [{"kind": "research_connection", "state": state, "canonicalMutation": mutated}]
    assert proposal_verdict(proposals, canonical_unchanged=True)["status"] == expected


def test_stream_deadline_closes_stream_and_reports_failure(monkeypatch):
    import runpy
    from pathlib import Path
    repo = Path(__file__).resolve().parents[1]
    module = runpy.run_path(str(repo / "scripts/research_model_tool_acceptance.py"))
    closed = []

    class SlowStream:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            closed.append(True)

        def __aiter__(self):
            return self

        async def __anext__(self):
            await asyncio.sleep(10)
            raise StopAsyncIteration

    calls = []

    async def create(**kwargs):
        calls.append({"index": len(calls) + 1, "status": "stream_opened"})
        if kwargs.get("stream"):
            return SlowStream()
        return SimpleNamespace(usage=None, choices=[SimpleNamespace(message=SimpleNamespace(
            content="No confirmed protocol result", tool_calls=[]))])

    runtime = SimpleNamespace(calls=calls, phase="probe", config=CpaRuntimeConfig("test", "http://localhost", "test-key"),
        client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))),
        error_summary=lambda exc: {"type": type(exc).__name__}, flush=lambda: None)
    timeout = asyncio.timeout
    monkeypatch.setattr(asyncio, "timeout", lambda seconds: timeout(0.005))
    result = asyncio.run(module["protocol_probe"](runtime))
    assert closed == [True]
    assert result["capabilities"]["streaming"]["status"] == "failed"
    assert calls[-1]["status"] == "failed"
    assert result["overall"] != "PASS"


def test_configuration_does_not_silently_replace_invalid_env_model():
    config = CpaRuntimeConfig.from_environment({
        "CPA_API_KEY": "test-secret", "CPA_BASE_URL": "http://127.0.0.1:8317/v1",
        "GETINFO_CPA_MODEL": "not-served", "GETINFO_CPA_API_STYLE": "chat_completions"})
    assert config.model == "not-served"
    assert config.reasoning_effort == "xhigh"
    assert "test-secret" not in repr(config)
    assert config.metadata()["endpointOrigin"] == "http://127.0.0.1:8317"
    assert "api_key" not in config.metadata()


def test_sanitizer_drops_hidden_reasoning_and_credentials():
    value = {"reasoning": "hidden", "reasoning_content": "hidden", "api_key": "secret",
             "authorization": "Bearer secret", "text": "visible secret",
             "nested": [{"chain_of_thought": "hidden", "name": "get_evidence"}],
             "reasoningEffortRequested": "xhigh"}
    result = sanitize(value, secrets=("secret",))
    assert result == {"text": "visible [REDACTED]", "nested": [{"name": "get_evidence"}],
                      "reasoningEffortRequested": "xhigh"}


def test_absent_usage_is_not_reported_as_verified_zero():
    assert usage_metadata(None) is None
    from types import SimpleNamespace
    result = usage_metadata(SimpleNamespace(prompt_tokens=12, completion_tokens=4, total_tokens=16))
    assert result == {"inputTokens": 12, "outputTokens": 4, "totalTokens": 16,
                      "source": "gateway_response", "costUsd": None}


def test_unsupported_transport_fails_explicitly():
    with pytest.raises(ValueError, match="unsupported CPA API style"):
        CpaRuntimeConfig.from_environment({"CPA_API_KEY": "test", "CPA_BASE_URL": "http://localhost/v1",
                                          "GETINFO_CPA_MODEL": "configured", "GETINFO_CPA_API_STYLE": "unknown"})


def test_current_models_require_responses_and_luna_max():
    env = {"CPA_API_KEY": "test", "CPA_BASE_URL": "http://localhost/v1", "GETINFO_CPA_MODEL": "gpt-6.1-sol"}
    config = CpaRuntimeConfig.from_environment(env)
    assert config.api_style == "responses"
    with pytest.raises(ValueError, match="Responses"):
        CpaRuntimeConfig.from_environment({**env, "GETINFO_CPA_API_STYLE": "chat_completions"})
    luna = CpaRuntimeConfig.from_environment({**env, "GETINFO_CPA_MODEL": "gpt-6-luna"})
    assert luna.reasoning_effort == "max"
    with pytest.raises(ValueError, match="max"):
        CpaRuntimeConfig.from_environment({**env, "GETINFO_CPA_MODEL": "gpt-6-luna", "GETINFO_CPA_REASONING_EFFORT": "high"})


def test_responses_transport_keeps_continuation_but_never_exports_reasoning(monkeypatch):
    from agents import OpenAIResponsesModel
    requests = []

    async def create(**kwargs):
        requests.append(kwargs)
        return SimpleNamespace(id="resp-1", model="gpt-6.1-sol", status="completed",
            incomplete_details=None, usage=SimpleNamespace(input_tokens=5, output_tokens=7, total_tokens=12),
            output=[SimpleNamespace(type="reasoning", encrypted_content="PRIVATE", summary=["HIDDEN"]),
                    SimpleNamespace(type="function_call", call_id="call-1", name="search_library", arguments='{"query":"ReAct"}'),
                    SimpleNamespace(type="message", content=[SimpleNamespace(type="output_text", text="public")])])

    async def close():
        pass

    client = SimpleNamespace(responses=SimpleNamespace(create=create), close=close)
    monkeypatch.setattr("getinfo.ai_tools.cpa_runtime.AsyncOpenAI", lambda **kwargs: client)
    runtime = CpaSdkRuntime(CpaRuntimeConfig("gpt-6.1-sol", "http://localhost/v1", "secret", "responses"), max_requests=1)

    async def run():
        response = await runtime.client.responses.create(model="gpt-6.1-sol", reasoning={"effort": "xhigh"},
            input=[{"type": "function_call_output", "call_id": "prior", "output": "ok"}],
            tools=[{"type": "function", "name": "search_library"}], store=False)
        assert response.output[0].encrypted_content == "PRIVATE"
        with pytest.raises(RuntimeError, match="budget"):
            await runtime.client.responses.create(model="gpt-6.1-sol", input=[])
        await runtime.close()

    asyncio.run(run())
    assert isinstance(runtime.model, OpenAIResponsesModel)
    assert runtime.calls[0]["toolResultCount"] == 1
    assert runtime.calls[0]["offeredTools"] == ["search_library"]
    assert runtime.calls[0]["usage"]["totalTokens"] == 12
    assert runtime.calls[0]["visibleText"] == "public"
    assert runtime.calls[0]["nativeToolCalls"][0]["arguments"] == {"query": "ReAct"}
    assert runtime.settings().response_include == ["reasoning.encrypted_content"]
    assert "PRIVATE" not in str(runtime.calls) and "HIDDEN" not in str(runtime.calls)
    assert requests[0]["store"] is False


def test_buffered_sse_returns_completed_native_response_to_sdk(monkeypatch):
    requests, closed = [], []
    completed = SimpleNamespace(id="stream-result", model="gpt-6.1-sol", status="completed",
        incomplete_details=None, usage=SimpleNamespace(input_tokens=5, output_tokens=7, total_tokens=12),
        output=[SimpleNamespace(type="reasoning", encrypted_content="PRIVATE", summary=["HIDDEN"]),
                SimpleNamespace(type="function_call", call_id="native-call", name="store_analysis", arguments='{"draft":{}}')])

    class Stream:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): closed.append(True)
        def __aiter__(self):
            async def events():
                yield SimpleNamespace(type="response.reasoning_text.delta", delta="HIDDEN")
                yield SimpleNamespace(type="response.completed", response=completed)
            return events()

    async def create(**kwargs):
        requests.append(kwargs)
        return Stream()

    async def close(): pass

    monkeypatch.setattr("getinfo.ai_tools.cpa_runtime.AsyncOpenAI", lambda **kwargs:
        SimpleNamespace(responses=SimpleNamespace(create=create), close=close))
    runtime = CpaSdkRuntime(CpaRuntimeConfig("gpt-6.1-sol", "http://localhost/v1", "secret", "responses"),
                            max_requests=1, stream_responses=True)

    async def run():
        result = await runtime.client.responses.create(model="gpt-6.1-sol", stream=False,
            input=[{"type": "reasoning", "encrypted_content": "PRIVATE"}],
            reasoning={"effort": "xhigh"}, store=False)
        assert result is completed
        assert result.output[0].encrypted_content == "PRIVATE"
        await runtime.close()

    asyncio.run(run())
    assert len(requests) == 1 and requests[0]["stream"] is True
    assert requests[0]["reasoning"] == {"effort": "xhigh"}
    assert requests[0]["input"][0]["encrypted_content"] == "PRIVATE"
    assert closed == [True]
    receipt = runtime.calls[0]
    assert receipt["status"] == "completed" and receipt["streamMode"] == "buffered_sse"
    assert receipt["streamEvents"]["response.completed"] == 1
    assert receipt["nativeToolCalls"][0]["callId"] == "native-call"
    assert receipt["usage"]["totalTokens"] == 12
    assert "HIDDEN" not in str(runtime.calls) and "PRIVATE" not in str(runtime.calls)


@pytest.mark.parametrize("ending", ["missing", "response.failed", "response.incomplete", "error", "deadline", "bad_status"])
def test_buffered_sse_never_promotes_partial_output_to_success(monkeypatch, ending):
    closed = []

    class Stream:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): closed.append(True)
        def __aiter__(self):
            async def events():
                yield SimpleNamespace(type="response.output_text.delta", delta="partial secret")
                if ending == "deadline": await asyncio.sleep(1)
                elif ending == "bad_status":
                    yield SimpleNamespace(type="response.completed", response=SimpleNamespace(status="incomplete"))
                elif ending != "missing": yield SimpleNamespace(type=ending, message="secret")
            return events()

    async def create(**kwargs): return Stream()
    async def close(): pass

    monkeypatch.setattr("getinfo.ai_tools.cpa_runtime.AsyncOpenAI", lambda **kwargs:
        SimpleNamespace(responses=SimpleNamespace(create=create), close=close))
    runtime = CpaSdkRuntime(CpaRuntimeConfig("gpt-6.1-sol", "http://localhost/v1", "secret", "responses"),
        stream_responses=True, timeout_seconds=0.01 if ending == "deadline" else 1)

    async def run():
        with pytest.raises((RuntimeError, TimeoutError)):
            await runtime.client.responses.create(model="gpt-6.1-sol", input=[], store=False)
        await runtime.close()

    asyncio.run(run())
    assert closed == [True]
    assert runtime.calls[0]["status"] == "failed"
    assert "visibleText" not in runtime.calls[0] and "secret" not in str(runtime.calls)


def test_buffered_sse_rejects_legacy_chat_transport():
    with pytest.raises(ValueError, match="requires Responses"):
        CpaSdkRuntime(CpaRuntimeConfig("legacy", "http://localhost/v1", "secret"), stream_responses=True)


def test_responses_protocol_probe_uses_native_call_ids_and_continuation():
    import runpy
    from pathlib import Path
    module = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/research_model_tool_acceptance.py"))
    calls, requests = [], []
    args = module["EXPECTED_ARGS"]
    usage = SimpleNamespace(input_tokens=3, output_tokens=2, total_tokens=5)

    class Item(SimpleNamespace):
        def model_dump(self, **kwargs):
            return vars(self)

    class Stream:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        def __aiter__(self):
            async def events():
                yield SimpleNamespace(type="response.completed", response=SimpleNamespace(
                    id="s", model="gpt-6.1-sol", status="completed", usage=usage,
                    output=[Item(type="function_call", call_id="s1", name="protocol_echo", arguments=__import__('json').dumps(args))]))
            return events()

    async def create(**kwargs):
        requests.append(kwargs)
        calls.append({"index": len(calls)+1, "status": "stream_opened" if kwargs.get("stream") else "completed"})
        if kwargs.get("stream"): return Stream()
        n = len(requests)
        return SimpleNamespace(usage=usage, output_text="acceptance-tool-result-7c20" if n==3 else "",
            output=[] if n==3 else [Item(type="function_call", call_id=f"c{n}", name="protocol_echo", arguments=__import__('json').dumps(args))])

    runtime = SimpleNamespace(calls=calls, phase="probe", config=CpaRuntimeConfig("gpt-6.1-sol", "http://localhost/v1", "key", "responses"),
        client=SimpleNamespace(responses=SimpleNamespace(create=create)), flush=lambda: None,
        response_summary=lambda response: {"nativeToolCalls": [{"name":"protocol_echo","arguments":args}], "usage":usage_metadata(usage)},
        error_summary=lambda exc: {"type":type(exc).__name__})
    result = asyncio.run(module["protocol_probe"](runtime))
    assert result["overall"] == "PASS"
    assert result["capabilities"]["streamedToolCalls"]["status"] == "supported"
    assert requests[1]["input"][-1]["call_id"] == "c1"
    assert requests[2]["input"][-1]["call_id"] == "c2"
    assert all(r["store"] is False for r in requests)


def test_transport_uses_exact_model_and_only_exports_public_fields(monkeypatch):
    requests = []

    async def create(**kwargs):
        requests.append(kwargs)
        return SimpleNamespace(id="response-a", model="returned-model", usage=None, choices=[
            SimpleNamespace(message=SimpleNamespace(content="visible", reasoning_content="HIDDEN",
                tool_calls=[SimpleNamespace(type="function", id="call-a", function=SimpleNamespace(
                    name="search_library", arguments='{"query":"ReAct"}'))]))])

    async def close():
        pass

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)), close=close)
    monkeypatch.setattr("getinfo.ai_tools.cpa_runtime.AsyncOpenAI", lambda **kwargs: client)
    config = CpaRuntimeConfig("configured-model", "http://localhost/v1", "never-export-key")
    runtime = CpaSdkRuntime(config, max_requests=1)

    async def run():
        await runtime.client.chat.completions.create(model=config.model, messages=[], tools=[])
        with pytest.raises(RuntimeError, match="budget"):
            await runtime.client.chat.completions.create(model=config.model, messages=[], tools=[])
        await runtime.close()

    asyncio.run(run())
    assert requests[0]["model"] == "configured-model"
    assert runtime.calls[0]["returnedModel"] == "returned-model"
    assert runtime.calls[0]["nativeToolCalls"][0]["arguments"] == {"query": "ReAct"}
    assert runtime.calls[0]["usage"] is None
    assert "HIDDEN" not in str(runtime.calls)
    assert "never-export-key" not in str(runtime.calls)
    assert len(runtime.calls) == 1


def test_sdk_approval_interrupts_before_callback_without_autoapproval():
    from agents import Agent, FunctionTool, Runner, RunConfig
    from agents.testing import ScriptedModel, function_call
    calls = []

    async def forbidden(context, arguments):
        calls.append(arguments)
        raise AssertionError("No canonical execution should occur")

    tool = FunctionTool(name="save_research_question_thread", description="Human approval required",
        params_json_schema={"type": "object", "properties": {"proposal_id": {"type": "string"}},
                            "required": ["proposal_id"], "additionalProperties": False},
        on_invoke_tool=forbidden, needs_approval=True)
    model = ScriptedModel([[function_call(tool.name, {"proposal_id": "fictional-pending-test"}, call_id="approve-test")]])
    result = asyncio.run(Runner.run(Agent(name="Approval test", model=model, tools=[tool]),
        "Request saving this proposal", run_config=RunConfig(tracing_disabled=True)))
    assert len(result.interruptions) == 1
    assert result.interruptions[0].tool_name == tool.name
    assert calls == []


def test_partial_tool_write_rolls_back_before_safe_error_is_returned(tmp_path):
    import json
    from dataclasses import replace
    from pathlib import Path
    from agents import Agent, Runner, RunConfig
    from agents.testing import ScriptedModel, assistant_message, function_call
    from getinfo.application.research import ResearchApplication
    from getinfo.ai_tools.research import ResearchTools, RunAudit
    from getinfo.ai_tools.sdk_agent import sdk_tools
    packet = Path(__file__).resolve().parents[1] / "docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json"
    app = ResearchApplication.prepare_export(tmp_path, json.loads(packet.read_text()), "grounded")
    registry = ResearchTools(app)

    def fail_after_write(**kwargs):
        app.journal.append("app_proposal", "partial-write", {"id": "partial-write"})
        raise ValueError("malformed internal result")

    original = registry.operations["search_library"]
    registry.operations["search_library"] = replace(original, invoke=fail_after_write)
    audit = RunAudit("rollback-error", "grounded", "offline", "scripted")
    model = ScriptedModel([[function_call("search_library", {"query": "ReAct"}, call_id="write-error")],
                           [assistant_message("Tool failed; no fact claimed")]])
    try:
        before = app.canonical_state()
        result = asyncio.run(Runner.run(Agent(name="Rollback", model=model, tools=sdk_tools(registry, audit)),
            "Read ReAct", run_config=RunConfig(tracing_disabled=True)))
        assert result.final_output == "Tool failed; no fact claimed"
        assert app.journal.get("app_proposal", "partial-write") is None
        assert app.canonical_state() == before
        assert len(audit.calls) == 1 and audit.calls[0]["status"] == "failed"
    finally:
        app.close()
