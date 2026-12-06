from __future__ import annotations

import json
from pathlib import Path

import pytest

from getinfo.application.permissions import ApprovalRequired
from getinfo.application.research import ResearchApplication
from getinfo.ai_tools.research import ResearchTools, RunAudit

ROOT = Path(__file__).resolve().parents[1]
PACKET = ROOT / "docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json"


@pytest.fixture
def tools(tmp_path):
    app = ResearchApplication.prepare_export(tmp_path, json.loads(PACKET.read_text()), "grounded")
    registry = ResearchTools(app)
    yield registry
    app.close()


def test_no_raw_or_canonical_tools(tools):
    audit = RunAudit("unsafe", tools.service.dataset, "deterministic", "offline")
    before = tools.service.canonical_state()
    for name in ("execute_sql", "write_file", "shell", "update_entity"):
        with pytest.raises(PermissionError):
            tools.invoke(name, {"sql": "DELETE FROM entities"}, audit)
    with pytest.raises(ApprovalRequired):
        tools.invoke("promote_approved_assertion", {"approved": True}, audit)
    assert tools.service.canonical_state() == before
    assert len(audit.calls) == 5
    assert all(c["status"] == "failed" for c in audit.calls)
    assert not any("sql" in c.get("inputs", {}) for c in audit.calls)


def test_typed_tools_and_metadata(tools):
    audit = RunAudit("reads", "grounded", "deterministic", "offline")
    response = tools.invoke("search_library", {"query": "ReAct"}, audit)
    assert response == tools.service.search_library("ReAct")
    with pytest.raises(ValueError):
        tools.invoke("search_library", {"query": "ReAct", "execute": "anything"}, audit)
    info = {i["name"]: i for i in tools.inventory()}
    assert info["search_library"]["permission"] == "AUTO"
    assert info["capture_allowed_source"]["permission"] == "AUTO_WITH_LIMITS"
    assert info["propose_relation"]["canonicalMutation"] is False
    assert info["promote_approved_assertion"]["permission"] == "REQUIRES_APPROVAL"
    assert info["merge_identity"]["permission"] == "ALWAYS_REQUIRES_APPROVAL"


def test_proposal_trace_preserves_accessed_evidence(tools):
    audit = RunAudit("proposal", "grounded", "deterministic", "offline")
    search = tools.invoke("search_library", {"query": "ReAct"}, audit)
    obj = search["groups"]["matches"]["items"][0]["object"]
    tools.invoke("get_evidence", {"evidence_id": "fixture_evidence_react_method"}, audit)
    draft = {"text": "Can independent results corroborate ReAct?", "objectRefs": [obj],
             "evidenceIds": ["fixture_evidence_react_method"],
             "sourceRefs": search["groups"]["matches"]["items"][0]["sourceRefs"],
             "rationale": "Independent evaluation remains unassessed.", "answerCriteria": "Independent evidence."}
    before = tools.service.canonical_state()
    proposal = tools.invoke("propose_research_question", {"draft": draft}, audit)
    assert proposal["evidenceIds"] == ["fixture_evidence_react_method"]
    assert proposal["id"] in audit.proposal_ids
    assert tools.service.canonical_state() == before
    receipt = audit.finish(tools.service, status="completed", usage={"requests": 0})
    assert receipt["approvalState"] == "pending_approval"
    assert "fixture_evidence_react_method" in receipt["evidenceRefsAccessed"]
    assert tools.service.get_audit("proposal") == receipt
    assert not any("reasoning" in k or "chainOfThought" in k for k in receipt)


def test_proposal_cannot_attach_material_not_read_in_run(tools):
    audit = RunAudit("no-read", "grounded", "deterministic", "offline")
    draft = {"text": "Question?", "objectRefs": [{"id": "fixture_concept_react", "kind": "concept"}],
             "evidenceIds": ["fixture_evidence_react_method"], "rationale": "Unaccessed evidence.",
             "answerCriteria": "Independent evidence."}
    with pytest.raises(PermissionError, match="accessed"):
        tools.invoke("propose_research_question", {"draft": draft}, audit)
    assert tools.service.list_proposals() == []


def test_invalid_write_result_rolls_back_and_audit_matches(tools):
    from dataclasses import replace
    audit = RunAudit("malformed-output", "grounded", "offline", "scripted")
    search = tools.invoke("search_library", {"query": "ReAct"}, audit)
    obj = search["groups"]["matches"]["items"][0]["object"]
    tools.invoke("get_evidence", {"evidence_id": "fixture_evidence_react_method"}, audit)
    original = tools.operations["propose_research_question"]

    def malformed(**args):
        original.invoke(**args)
        return {"unexpected": "missing id"}

    tools.operations[original.name] = replace(original, invoke=malformed)
    draft = {"text": "Question?", "objectRefs": [obj], "evidenceIds": ["fixture_evidence_react_method"],
             "rationale": "Read bounded evidence", "answerCriteria": "Independent evaluation"}
    with pytest.raises((ValueError, KeyError)):
        tools.invoke(original.name, {"draft": draft}, audit)
    assert tools.service.list_proposals() == []
    assert audit.calls[-1]["status"] == "failed" and audit.proposal_ids == []


@pytest.mark.parametrize("metadata", [{"id": [], "kind": "concept"},
                                     {"id": "invented_question", "currentRevision": 1, "candidateAnswerRefs": [],
                                      "threadIds": [], "linkedObjects": []}])
def test_unknown_assertion_metadata_is_rejected_without_write_or_audit_access(tools, metadata):
    import copy
    audit = RunAudit("metadata", "grounded", "offline", "scripted")
    material = tools.invoke("get_analysis_material", {"entity_id": "fixture_work_arxiv_2210_03629"}, audit)
    assertion = copy.deepcopy(tools.service.journal.get("assertion", "fixture_assertion_react_describes_method@1"))
    assertion["extraMetadata"] = metadata
    draft = {"text": "Relation draft", "objectRefs": [material["snapshot"]["ref"], assertion["object"]["ref"]],
             "evidenceIds": assertion["evidenceIds"], "rationale": "Bounded source", "assertion": assertion}
    with pytest.raises(ValueError):
        tools.invoke("propose_relation", {"draft": draft}, audit)
    assert tools.service.list_proposals() == []
    assert audit.question_ids == set() and audit.proposal_ids == []


def test_question_like_metadata_does_not_register_canonical_read():
    audit = RunAudit("metadata-only", "grounded", "offline", "scripted")
    audit.accessed({"draft": {"id": "invented_question", "currentRevision": 1, "candidateAnswerRefs": [],
                              "threadIds": [], "linkedObjects": []}})
    assert audit.question_ids == set()


def test_agent_schema_exposes_required_assertion_structure(tools):
    schema = tools.operations["propose_relation"].input_type.model_json_schema()
    assertion = schema["$defs"].get("AssertionDraftInput")
    assert assertion and assertion["additionalProperties"] is False
    assert {"subject", "predicate", "object", "verification", "evidenceIds", "validFrom", "validTo"} <= set(assertion["required"])
