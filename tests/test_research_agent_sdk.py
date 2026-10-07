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
    model = ScriptedModel([*steps, ModelStep.respond(answer)])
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
