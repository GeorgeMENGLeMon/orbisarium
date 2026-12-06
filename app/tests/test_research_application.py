from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from getinfo.application.research import ResearchApplication, AllowedSource
from getinfo.application.permissions import ApprovalAuthority, ApprovalRequired

ROOT = Path(__file__).resolve().parents[1]
PACKET = ROOT / "docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json"
NOW = "2026-10-06T00:00:00Z"


@pytest.fixture
def app_service(tmp_path):
    app = ResearchApplication.prepare_export(tmp_path, json.loads(PACKET.read_text()), "grounded", clock=lambda: NOW)
    yield app
    app.close()


def test_shared_reads_and_provenance(app_service):
    result = app_service.search_library("ReAct")
    assert [result["groups"][g]["total"] for g in ("matches", "related", "mentioned_in")] == [2, 2, 2]
    assert result["groups"]["matches"]["items"][0]["matchKind"] == "exact"
    assert result["groups"]["mentioned_in"]["items"][0]["snippet"]["text"]
    center = result["groups"]["matches"]["items"][0]["object"]["id"]
    assert app_service.get_entity_snapshot(center)["ref"]["id"] == center
    assert app_service.get_local_neighborhood(center)["center"]["id"] == center
    assert app_service.list_research_questions(center) == []
    assert app_service.get_evidence("fixture_evidence_react_method")["provenance"]


def test_read_results_are_detached(app_service):
    value = app_service.get_entity_snapshot("fixture_concept_react")
    value["displayName"] = "tampered"
    assert app_service.get_entity_snapshot("fixture_concept_react")["displayName"] == "ReAct"


def question_draft(app):
    search = app.search_library("ReAct")
    obj = search["groups"]["matches"]["items"][0]["object"]
    evidence = next(iter(app.read.evidence()))
    return {"text": "Which ReAct connections have independent corroboration?",
            "objectRefs": [obj], "evidenceIds": [evidence["id"]],
            "sourceRefs": search["groups"]["matches"]["items"][0]["sourceRefs"],
            "rationale": "Primary-source evidence does not establish independent replication.",
            "answerCriteria": "Compare primary and independent results.",
            "nextInvestigation": "Find an independent replication with scoped evidence."}


def test_proposals_preserve_provenance_and_canonical_truth(app_service):
    before = copy.deepcopy(app_service.canonical_state())
    proposal = app_service.propose("research_question", question_draft(app_service))
    assert proposal["state"] == "pending_approval"
    assert proposal["datasetClass"] == "grounded"
    assert proposal["evidenceIds"] and proposal["sourceRefs"]
    assert app_service.canonical_state() == before
    assert app_service.get_proposal(proposal["id"]) == proposal
    assert app_service.propose("research_question", question_draft(app_service)) == proposal


def test_canonical_commit_needs_bound_host_approval(app_service):
    proposal = app_service.propose("research_question", question_draft(app_service))
    with pytest.raises(ApprovalRequired):
        app_service.commit_proposal(proposal["id"], approval=None)
    authority = app_service.approvals
    foreign = ApprovalAuthority().grant(proposal, reviewer="human")
    with pytest.raises(ApprovalRequired):
        app_service.commit_proposal(proposal["id"], approval=foreign)
    approval = authority.grant(proposal, reviewer="human")
    result = app_service.commit_proposal(proposal["id"], approval=approval)
    assert result["question"]["status"] == "open"
    assert result["question"]["nextInvestigationStep"]
    assert app_service.get_research_thread(result["thread"]["id"])["questionIds"] == [result["question"]["id"]]
    assert app_service.get_research_question(result["question"]["id"]) == result["question"]


def test_tool_failure_rolls_back(app_service):
    before = app_service.canonical_state()
    draft = question_draft(app_service)
    draft["evidenceIds"] = ["does-not-exist"]
    with pytest.raises(LookupError):
        app_service.propose("research_question", draft)
    assert app_service.canonical_state() == before
    assert app_service.list_proposals() == []


def test_collection_only_registered_inputs_and_budget(app_service):
    app_service.configure_source(AllowedSource("local", "fixture_concept_react", "https://example.invalid/react", ("Version one", "Version two")))
    before = app_service.canonical_state()
    with pytest.raises(PermissionError):
        app_service.capture_allowed_source("https://arbitrary.invalid", "one")
    first = app_service.capture_allowed_source("local", "one")
    assert app_service.capture_allowed_source("local", "one") == first
    second = app_service.capture_allowed_source("local", "two")
    candidate = app_service.compare_source_versions(first["observationId"], second["observationId"], "content_changed")
    assert candidate["state"] == "unresolved"
    assert app_service.list_candidate_changes() == [candidate]
    with pytest.raises(ValueError, match="budget"):
        app_service.capture_allowed_source("local", "three")
    assert app_service.canonical_state() == before


def test_analysis_is_versioned_draft_not_formal_report(app_service):
    draft = question_draft(app_service)
    a = app_service.store_analysis("run-a", "First bounded interpretation", draft["objectRefs"], draft["evidenceIds"], draft["sourceRefs"])
    b = app_service.store_analysis("run-a", "Revised bounded interpretation", draft["objectRefs"], draft["evidenceIds"], draft["sourceRefs"])
    assert (a["revision"], b["revision"]) == (1, 2)
    assert a["status"] == b["status"] == "draft"
    assert app_service.get_analysis(a["id"]) == a
    assert app_service.get_analysis(b["id"]) == b


def test_explicit_dataset_separation(app_service):
    with pytest.raises(LookupError):
        app_service.get_entity_snapshot("fixture_person_a")


def test_export_import_does_not_hide_facts_after_projection_cutoff(tmp_path):
    app = ResearchApplication.prepare_export(tmp_path, json.loads(PACKET.read_text()), "grounded",
                                             clock=lambda: "2026-10-06T23:00:00Z")
    try:
        graph = app.get_local_neighborhood("fixture_work_arxiv_2210_03629")
        assert len(graph["relationIds"]) == 1
        assert len(graph["nodes"]) == 2
        assert app.analysis_material("fixture_work_arxiv_2210_03629")["evidence"]
    finally:
        app.close()


def test_historical_fact_and_unknown_end_not_current(tmp_path):
    app = ResearchApplication.prepare_export(tmp_path, json.loads(PACKET.read_text()), "synthetic", clock=lambda: NOW)
    try:
        snapshot = app.get_entity_snapshot("fixture_person_a")
        ids = {ref["id"] for ref in snapshot["currentFactRefs"]}
        assert "fixture_affiliation_a" not in ids
        assert "fixture_affiliation_b" not in ids
        graph = app.get_local_neighborhood("fixture_person_a")
        assert all(c["verification"]["state"] == "supported" for n in graph["nodes"] for c in n["relationContext"])
        assert not any("history" in n["memberships"] for n in graph["nodes"])
    finally:
        app.close()


def test_approved_historical_assertion_stays_historical(tmp_path):
    app = ResearchApplication.prepare_export(tmp_path, json.loads(PACKET.read_text()), "synthetic", clock=lambda: NOW)
    try:
        original_revision = app.journal.get("assertion", "fixture_affiliation_a@1")
        old = app.journal.get("assertion", "fixture_affiliation_a@2")
        assertion = copy.deepcopy(old)
        assertion.update(id="approved_old_affiliation", revision=1, supersedes=None,
                         revisionAction="assertion", revisionReason=None)
        draft = {"text": "Historical affiliation only", "objectRefs": [assertion["subject"], assertion["object"]["ref"]],
                 "evidenceIds": assertion["evidenceIds"], "rationale": "Preserve the recorded past interval.",
                 "assertion": assertion}
        proposal = app.propose("temporal_fact", draft)
        assert proposal["draft"]["assertion"]["verification"]["state"] == "candidate"
        grant = app.approvals.grant(proposal, reviewer="human")
        promoted = app.commit_proposal(proposal["id"], approval=grant)["assertion"]
        assert promoted["epistemicCategory"] == "factual"
        assert "approved_old_affiliation" not in {a["id"] for a in app.get_entity_snapshot("fixture_person_a")["currentFactRefs"]}
        assert app.journal.get("assertion", "fixture_affiliation_a@1") == original_revision
    finally:
        app.close()


def test_assertion_promotion_cannot_accept_model_current_basis(tmp_path):
    app = ResearchApplication.prepare_export(tmp_path, json.loads(PACKET.read_text()), "synthetic", clock=lambda: NOW)
    try:
        a = copy.deepcopy(app.journal.get("assertion", "fixture_affiliation_b@1"))
        a.update(id="fake_current", supersedes=None, revisionAction="assertion", revisionReason=None)
        a["qualifiers"]["currentBasis"] = "model claims current"
        proposal = app.propose("temporal_fact", {"text": "Current appointment?", "objectRefs": [a["subject"], a["object"]["ref"]],
                                               "evidenceIds": a["evidenceIds"], "rationale": "Needs verified monitoring review.", "assertion": a})
        grant = app.approvals.grant(proposal, reviewer="human")
        before = app.canonical_state()
        with pytest.raises(ValueError, match="verified monitoring"):
            app.commit_proposal(proposal["id"], approval=grant)
        assert app.canonical_state() == before
    finally:
        app.close()


def reviewed_change(app):
    app.configure_source(AllowedSource("review", "fixture_concept_react", "https://example.invalid/review",
                                       ("Original method", "Revised method")))
    first = app.capture_allowed_source("review", "first")
    second = app.capture_allowed_source("review", "second")
    change = app.compare_source_versions(first["observationId"], second["observationId"], "method_changed")
    evidence = app.slice.observation_evidence(second["observationId"], "Revised method")
    assertion = copy.deepcopy(app.journal.get("assertion", "fixture_assertion_react_describes_method@1"))
    assertion["subject"] = {"id": "fixture_concept_react", "kind": "concept"}
    assertion["evidenceIds"] = [evidence["id"]]
    assertion.update(id="reviewed_method", revision=1, supersedes=None)
    app.slice.seed_assertion(assertion)
    draft = {"text": "Review this source change", "objectRefs": [assertion["subject"]],
             "evidenceIds": [evidence["id"]], "rationale": "Exact-version review", "assertion": assertion}
    proposal = app.propose("temporal_fact", draft)
    context = {"changeId": change["id"], "evidenceId": evidence["id"], "reason": "Exact-version review",
               "questionIds": [], "threadIds": [], "assertionRefs": [{"id": assertion["id"], "revision": 1}]}
    return proposal, context


def verify_with_context(app, proposal, context, grant):
    return app.verify_candidate_change(context["changeId"], context["evidenceId"], context["reason"],
                                       proposal_id=proposal["id"], approval=grant,
                                       question_ids=context["questionIds"], thread_ids=context["threadIds"],
                                       assertion_refs=context["assertionRefs"])


def test_change_review_requires_operation_and_full_payload_approval(app_service):
    proposal, context = reviewed_change(app_service)
    grant = app_service.approvals.grant(proposal, reviewer="human")
    before = app_service.canonical_state()
    with pytest.raises(ApprovalRequired):
        verify_with_context(app_service, proposal, context, grant)
    assert app_service.canonical_state() == before
    grant = app_service.approvals.grant(proposal, reviewer="human", operation="verify_candidate_change", context=context)
    changed = {**context, "reason": "An unapproved reason"}
    with pytest.raises(ApprovalRequired):
        verify_with_context(app_service, proposal, changed, grant)
    signal = verify_with_context(app_service, proposal, context, grant)
    receipt = app_service.journal.get("app_commit", proposal["id"])
    assert receipt["operation"] == "verify_candidate_change"
    assert receipt["reviewer"] == "human" and receipt["review"] == context
    assert receipt["result"]["signal"]["id"] == signal["id"]
    with pytest.raises(ApprovalRequired):
        verify_with_context(app_service, proposal, context, grant)
    another = app_service.approvals.grant(proposal, reviewer="human")
    with pytest.raises(ApprovalRequired):
        app_service.commit_proposal(proposal["id"], approval=another)


def test_question_proposal_cannot_smuggle_assertion_payload(app_service):
    draft = question_draft(app_service)
    draft["assertion"] = app_service.journal.get("assertion", "fixture_assertion_react_describes_method@1")
    with pytest.raises(ValueError, match="assertion"):
        app_service.propose("research_question", draft)


def test_assertion_endpoints_cannot_be_omitted_or_candidate_identity_promoted(app_service):
    assertion = copy.deepcopy(app_service.journal.get("assertion", "fixture_assertion_react_describes_method@1"))
    assertion.update(id="candidate_endpoint", revision=1, supersedes=None)
    assertion["object"] = {"kind": "reference", "ref": {"id": "person_shunyu_yao", "kind": "person"}}
    draft = {"text": "Proposed relation", "objectRefs": [assertion["subject"]], "evidenceIds": assertion["evidenceIds"],
             "rationale": "Candidate identity still unresolved", "assertion": assertion}
    with pytest.raises(ValueError, match="endpoint"):
        app_service.propose("relation", draft)
    draft["objectRefs"].append(assertion["object"]["ref"])
    proposal = app_service.propose("relation", draft)
    grant = app_service.approvals.grant(proposal, reviewer="human")
    before = app_service.canonical_state()
    with pytest.raises(ValueError, match="resolved identities"):
        app_service.commit_proposal(proposal["id"], approval=grant)
    assert app_service.canonical_state() == before


def test_assertion_after_fixed_cutoff_is_explicitly_missing(app_service):
    assertion = copy.deepcopy(app_service.journal.get("assertion", "fixture_assertion_react_describes_method@1"))
    assertion.update(id="after_cutoff", recordedAt={"value": "2026-10-07T00:00:00Z", "precision": "timestamp"})
    app_service.slice.seed_assertion(assertion)
    with pytest.raises(LookupError, match="projection"):
        app_service.get_assertion("after_cutoff", 1)


def test_review_binds_saved_assertion_semantics_not_only_revision_id(app_service):
    proposal, context = reviewed_change(app_service)
    draft = copy.deepcopy(proposal["draft"])
    draft["assertion"]["predicate"] = "authored"
    draft["assertion"]["object"] = {"kind": "reference", "ref": {"id": "fixture_work_arxiv_2210_03629", "kind": "work"}}
    draft["objectRefs"].append(draft["assertion"]["object"]["ref"])
    different = app_service.propose("relation", draft)
    grant = app_service.approvals.grant(different, reviewer="human", operation="verify_candidate_change", context=context)
    before = app_service.canonical_state()
    with pytest.raises(ValueError, match="semantic"):
        verify_with_context(app_service, different, context, grant)
    assert app_service.canonical_state() == before


@pytest.mark.parametrize("field", ["object", "qualifiers"])
def test_review_semantics_distinguish_json_boolean_from_number(app_service, field):
    proposal, context = reviewed_change(app_service)
    saved = copy.deepcopy(app_service.journal.get("assertion", "reviewed_method@1"))
    saved.update(id="json_typed_review")
    saved[field] = {"kind": "value", "value": 0} if field == "object" else {"count": 0}
    app_service.slice.seed_assertion(saved)
    draft = copy.deepcopy(proposal["draft"])
    draft["assertion"] = copy.deepcopy(saved)
    draft["assertion"][field] = {"kind": "value", "value": False} if field == "object" else {"count": False}
    candidate = app_service.propose("temporal_fact", draft)
    context["assertionRefs"] = [{"id": saved["id"], "revision": 1}]
    grant = app_service.approvals.grant(candidate, reviewer="human", operation="verify_candidate_change", context=context)
    with pytest.raises(ValueError, match="semantic"):
        verify_with_context(app_service, candidate, context, grant)
