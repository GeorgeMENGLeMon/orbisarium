from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

pytest.importorskip("agents", reason="SDK spike runs in its isolated optional environment")

from getinfo.application.research import ResearchApplication
from getinfo.ai_tools.research import ResearchTools
from getinfo.ai_tools.sdk_agent import run_research_agent, deterministic_react_model

ROOT = Path(__file__).resolve().parents[1]
PACKET = ROOT / "docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json"


def test_sdk_executes_actual_tools_and_persists_proposal(tmp_path, monkeypatch):
    import socket
    monkeypatch.setattr(socket.socket, "connect", lambda *a: pytest.fail("offline spike made a network request"))
    app = ResearchApplication.prepare_export(tmp_path, json.loads(PACKET.read_text()), "grounded")
    try:
        before = app.canonical_state()
        model = deterministic_react_model()
        result = asyncio.run(run_research_agent(ResearchTools(app), model=model, provider="offline", model_name="scripted-model", run_id="react-test"))
        model.assert_complete()
        answer, audit = result["answer"], result["audit"]
        names = [c["name"] for c in audit["toolCalls"]]
        assert names == ["search_library", "get_entity_snapshot", "get_analysis_material", "get_evidence",
                         "list_research_questions", "store_analysis", "propose_research_question"]
        assert answer["datasetClass"] == "grounded"
        assert answer["existingQuestionIds"] == []
        assert answer["proposalIds"] == audit["proposalIds"]
        assert audit["approvalState"] == "pending_approval"
        proposal = app.get_proposal(answer["proposalIds"][0])
        assert set(proposal["evidenceIds"]) <= set(audit["evidenceRefsAccessed"])
        assert app.canonical_state() == before
        assert app.journal.connection.execute("SELECT status FROM analysis_artifacts").fetchone()[0] == "draft"
        assert all("reasoning" not in c for c in audit["toolCalls"])
    finally:
        app.close()


def test_answer_comes_from_tool_data_not_fixed_fixture_text(tmp_path):
    packet = json.loads(PACKET.read_text())
    entity = packet["datasets"]["grounded"]["models"]["entities"]["fixture_work_arxiv_2210_03629"]
    entity["displayName"] = "ReAct: altered local title for orchestration testing"
    app = ResearchApplication.prepare_export(tmp_path, packet, "grounded")
    try:
        result = asyncio.run(run_research_agent(ResearchTools(app), model=deterministic_react_model(), provider="offline", model_name="scripted-model", run_id="altered-test"))
        assert entity["displayName"] in result["answer"]["text"]
    finally:
        app.close()


def test_model_failure_is_audited_without_truth_corruption(tmp_path):
    from agents.testing import ScriptedModel, ModelStep
    app = ResearchApplication.prepare_export(tmp_path, json.loads(PACKET.read_text()), "grounded")
    try:
        before = app.canonical_state()
        model = ScriptedModel([ModelStep.raise_error(RuntimeError("controlled model failure"))])
        with pytest.raises(RuntimeError):
            asyncio.run(run_research_agent(ResearchTools(app), model=model, provider="offline", model_name="scripted-model", run_id="failure-test"))
        assert app.get_audit("failure-test")["status"] == "failed"
        assert app.canonical_state() == before
    finally:
        app.close()


def test_expected_tool_error_can_be_recovered_without_leaking_details(tmp_path):
    from dataclasses import replace
    from agents import Agent, Runner, RunConfig
    from agents.testing import ScriptedModel, ModelStep, assistant_message, function_call
    from getinfo.ai_tools.research import RunAudit
    from getinfo.ai_tools.sdk_agent import sdk_tools

    app = ResearchApplication.prepare_export(tmp_path, json.loads(PACKET.read_text()), "grounded")
    registry = ResearchTools(app)
    original = registry.operations["search_library"]
    attempts = []

    def flaky(**kwargs):
        attempts.append(kwargs)
        if len(attempts) == 1:
            raise TimeoutError("sensitive provider credential must never be returned")
        return original.invoke(**kwargs)

    registry.operations["search_library"] = replace(original, invoke=flaky)
    audit = RunAudit("recover-test", "grounded", "offline", "scripted")

    def retry(call):
        from getinfo.ai_tools.sdk_agent import _results
        error = _results(call)[0]
        assert error == {"ok": False, "error": {"type": "TimeoutError", "retryable": True}}
        return [function_call("search_library", {"query": "ReAct"}, call_id="retry")]

    model = ScriptedModel([
        [function_call("search_library", {"query": "ReAct"}, call_id="first")],
        ModelStep.respond(retry), [assistant_message("Recovered")]])
    try:
        before = app.canonical_state()
        result = asyncio.run(Runner.run(Agent(name="Recovery", model=model,
                                             tools=sdk_tools(registry, audit)), "Search ReAct",
                                        run_config=RunConfig(tracing_disabled=True)))
        assert result.final_output == "Recovered"
        assert [c["status"] for c in audit.calls] == ["failed", "completed"]
        assert "sensitive provider" not in json.dumps(audit.calls)
        assert app.canonical_state() == before
        assert app.list_proposals() == []
    finally:
        app.close()


def test_live_settings_can_be_injected_without_provider_discovery(tmp_path):
    from agents import ModelSettings
    from openai.types.shared import Reasoning
    app = ResearchApplication.prepare_export(tmp_path, json.loads(PACKET.read_text()), "grounded")
    model = deterministic_react_model()
    try:
        result = asyncio.run(run_research_agent(
            ResearchTools(app), model=model, provider="offline", model_name="scripted",
            run_id="explicit-settings", model_settings=ModelSettings(
                parallel_tool_calls=False, reasoning=Reasoning(effort="xhigh"), max_tokens=4000)))
        assert result["audit"]["status"] == "completed"
        assert model.calls[0].model_settings.reasoning.effort == "xhigh"
        assert result["audit"]["usage"]["providerUsageVerified"] is False
    finally:
        app.close()


def test_cancelled_model_run_still_has_a_failure_audit(tmp_path, monkeypatch):
    app = ResearchApplication.prepare_export(tmp_path, json.loads(PACKET.read_text()), "grounded")
    try:
        model = deterministic_react_model()

        async def cancel(*args, **kwargs):
            raise asyncio.CancelledError()

        monkeypatch.setattr(model, "get_response", cancel)
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(run_research_agent(ResearchTools(app), model=model, provider="offline",
                model_name="scripted", run_id="cancelled-test"))
        assert app.get_audit("cancelled-test")["errors"] == [{"type": "CancelledError"}]
    finally:
        app.close()


@pytest.mark.parametrize("case", ["missing_text", "unread_question", "read_question"])
def test_final_answer_requires_complete_schema_and_accessed_questions(tmp_path, case):
    from agents.testing import ScriptedModel, ModelStep, assistant_message, function_call
    app = ResearchApplication.prepare_export(tmp_path, json.loads(PACKET.read_text()), "synthetic")
    entity = app.get_entity_snapshot("fixture_person_a")
    evidence = app.read.evidence()[0]
    draft = {"text": "A bounded interpretation", "objectRefs": [entity["ref"]],
             "evidenceIds": [evidence["id"]], "sourceRefs": evidence["provenance"].get("/", [])}

    def answer(call):
        from getinfo.ai_tools.sdk_agent import _results
        analysis = _results(call)[2]
        data = {"datasetClass": "synthetic", "text": draft["text"], "evidenceIds": draft["evidenceIds"],
                "sourceRefs": draft["sourceRefs"], "existingQuestionIds": [], "proposalIds": [],
                "analysisArtifactId": analysis["id"], "limitations": ["Synthetic test"]}
        if case == "missing_text":
            data.pop("text")
        else:
            data["existingQuestionIds"] = ["fixture_question_a"]
        return [assistant_message(json.dumps(data))]

    steps = [
        [function_call("get_entity_snapshot", {"entity_id": entity["ref"]["id"]}, call_id="snapshot")],
        [function_call("get_evidence", {"evidence_id": evidence["id"]}, call_id="evidence")],
        [function_call("store_analysis", {"draft": draft}, call_id="analysis")]]
    if case == "read_question":
        steps.append([function_call("get_research_question", {"question_id": "fixture_question_a"}, call_id="question")])
    model = ScriptedModel([*steps, ModelStep.respond(answer), *([ModelStep.respond(answer)] if case != "read_question" else [])])
    try:
        before = app.canonical_state()
        if case == "read_question":
            result = asyncio.run(run_research_agent(ResearchTools(app), model=model, provider="offline", model_name="scripted", run_id=case))
            assert result["audit"]["questionIdsAccessed"] == ["fixture_question_a"]
            assert result["answer"]["existingQuestionIds"] == ["fixture_question_a"]
        else:
            with pytest.raises(ValueError):
                asyncio.run(run_research_agent(ResearchTools(app), model=model, provider="offline", model_name="scripted",
                                               run_id=case))
            assert app.get_audit(case)["status"] == "failed"
        assert app.canonical_state() == before
    finally:
        app.close()


def test_source_pointer_error_identifies_missing_transform_without_weakening_gate(tmp_path):
    from getinfo.ai_tools.research import RunAudit
    from getinfo.ai_tools.sdk_agent import sdk_tools
    app = ResearchApplication.prepare_export(tmp_path, json.loads(PACKET.read_text()), "grounded")
    registry = ResearchTools(app)
    audit = RunAudit("pointer-error", "grounded", "offline", "scripted")
    exact = {"record": "already-read", "path": "/submittedOn", "transform": "day_date"}
    audit.accessed(exact)
    obj = {"id": "fixture_work_arxiv_2210_03629", "kind": "work"}
    audit.accessed(obj)
    tool = next(t for t in sdk_tools(registry, audit) if t.name == "store_analysis")
    draft = {"text": "No fabricated refs", "objectRefs": [obj], "evidenceIds": [],
             "sourceRefs": [{"record": "already-read", "path": "/submittedOn"}]}
    try:
        before = app.canonical_state()
        value = json.loads(asyncio.run(tool.on_invoke_tool(None, json.dumps({"draft": draft}))))
        assert value["error"]["type"] == "PermissionError"
        assert value["error"]["issues"] == [{"code": "unaccessed_source_ref", "field": "draft.sourceRefs[0]",
                                             "hint": "Copy the complete source pointer from a successful tool result, including transform when present."}]
        assert audit.analysis_ids == []
        assert app.canonical_state() == before
        assert app.journal.connection.execute("SELECT COUNT(*) FROM analysis_artifacts").fetchone()[0] == 0
    finally:
        app.close()


def test_invalid_final_answer_can_be_repaired_once_from_tool_history(tmp_path):
    from agents.testing import ModelStep, assistant_message
    app = ResearchApplication.prepare_export(tmp_path, json.loads(PACKET.read_text()), "grounded")
    model = deterministic_react_model()
    # Wrap the real deterministic model: the first final answer is malformed,
    # then the model uses the retained successful tool results to repair it.
    original = model.get_response
    damaged = []

    async def corrupt_once(*args, **kwargs):
        response = await original(*args, **kwargs)
        if response.output and response.output[0].type == "message" and not damaged:
            damaged.append(True)
            valid = response.output
            model.enqueue(ModelStep.respond(lambda call: valid))
            response.output = [assistant_message('{"analysisArtifactId":null}')]
        return response

    model.get_response = corrupt_once
    try:
        result = asyncio.run(run_research_agent(ResearchTools(app), model=model, provider="offline", model_name="scripted", run_id="repair-final"))
        assert damaged == [True]
        assert result["audit"]["status"] == "completed"
        assert len(result["audit"]["analysisArtifactIds"]) == 1
        assert result["answer"]["analysisArtifactId"] == result["audit"]["analysisArtifactIds"][0]
        assert result["validationRepairs"] == 1
    finally:
        app.close()
