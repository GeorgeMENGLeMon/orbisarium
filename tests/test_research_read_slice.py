from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from getinfo.research_slice.demo import open_slice, prepare_demo, run_demo
from getinfo.research_slice.assertions import adapt_profile_claim, temporal_status
from getinfo.research_slice.read import ReadModels
from getinfo.sources.models import ProfileClaim

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "docs/context/ui-grounded-fixtures/model-v0.1"
NOW = "2026-10-06T00:00:00Z"


@pytest.fixture
def demo(tmp_path):
    service = open_slice(tmp_path / "demo", "synthetic", clock=lambda: NOW)
    prepare_demo(service, FIXTURES / "synthetic.json")
    yield service
    service.journal.connection.close()


def test_complete_persisted_flow_and_linkage(tmp_path):
    result = run_demo(tmp_path, FIXTURES, clock=lambda: NOW)
    assert result["demo"]["EntitySnapshot"]["tracking"] == "active"
    assert {r["id"] for r in result["demo"]["EntitySnapshot"]["currentFactRefs"]} == {"fixture_affiliation_b"}
    assert result["demo"]["SignalView"][0]["state"] == "supported"
    assert result["demo"]["SignalView"][0]["questionIds"] == ["fixture_question_a"]
    assert len(result["demo"]["ResearchThreadView"][0]["objectLinks"]) > 1
    reopened = open_slice(tmp_path / "synthetic", "synthetic", clock=lambda: NOW)
    try:
        assert ReadModels(reopened).snapshot("fixture_person_a", NOW) == result["demo"]["EntitySnapshot"]
    finally:
        reopened.journal.connection.close()


def test_historical_and_unknown_end_are_not_current(demo):
    read = ReadModels(demo)
    assert read.snapshot("fixture_person_a", NOW)["currentFactRefs"] == []
    facts = read.assertions(NOW)
    assert next(a for a in facts if a["id"] == "fixture_affiliation_a")["freshness"] == "historical"
    candidate = next(a for a in facts if a["id"] == "fixture_affiliation_b")
    assert candidate["validTo"] is None
    # A supported legacy claim with no explicit current-source statement is still not current.
    legacy = adapt_profile_claim(ProfileClaim("legacy", "fixture_person_a", "affiliation", "Unknown Lab", "2025", None, 1, "verified", ()), NOW)
    assert legacy["object"] == {"kind": "value", "value": "Unknown Lab"}
    assert legacy["validFrom"] == {"value": "2025", "precision": "year"}
    assert legacy["freshness"] == "unknown"


def test_page_change_never_mutates_fact(demo):
    before = demo.journal.records("assertion")
    a = demo.capture("fixture_person_a", "before", "Fictional profile before change.")
    b = demo.capture("fixture_person_a", "after", "Fictional profile after change.")
    change = demo.compare(a["observationId"], b["observationId"], "role_changed")
    assert change["state"] == "unresolved"
    assert demo.journal.records("assertion") == before
    with pytest.raises(ValueError, match="verified Signal"):
        demo.revise_assertion("fixture_affiliation_b", "supersession", "not reviewed", signal_id=None)
    assert demo.journal.records("assertion") == before


def test_failed_capture_and_unchanged_page_stop_before_change(demo):
    a = demo.capture("fixture_person_a", "one", "Same fictional statement.")
    b = demo.capture("fixture_person_a", "two", "Same fictional statement.")
    assert demo.compare(a["observationId"], b["observationId"], "role_changed") is None


def test_blank_capture_is_failure(demo):
    failed = demo.capture("fixture_person_a", "blank", "")
    assert failed["state"] == "failed" and failed["observationId"] is None
    assert demo.journal.records("observation") == []


def test_correction_preserves_old_revision(demo):
    a = demo.journal.get("assertion", "fixture_affiliation_a@1")
    amended = copy.deepcopy(a)
    amended.update(revision=2, revisionAction="correction", revisionReason="Fictional boundary clarification", supersedes={"id": a["id"], "revision": 1})
    amended["qualifiers"]["boundaryNote"] = "Exact day unknown"
    demo.seed_assertion(amended)
    assert demo.journal.get("assertion", "fixture_affiliation_a@1") == a
    with pytest.raises(ValueError, match="immutable"):
        demo.seed_assertion({**a, "predicate": "invented"})


def test_unknown_valid_to_requires_explicit_fresh_current_basis(tmp_path):
    run_demo(tmp_path, FIXTURES, clock=lambda: NOW)
    s = open_slice(tmp_path / "synthetic", "synthetic", clock=lambda: NOW)
    try:
        old = s.journal.get("assertion", "fixture_affiliation_b@2")
        new = copy.deepcopy(old)
        new.update(revision=3, supersedes={"id": old["id"], "revision": 2}, revisionAction="correction", revisionReason="Withdraw unverified current wording")
        new["qualifiers"].pop("currentBasis")
        s.seed_assertion(new)
        assert ReadModels(s).snapshot("fixture_person_a", NOW)["currentFactRefs"] == []
    finally:
        s.journal.connection.close()


def test_retraction_never_revives_prior_fact(tmp_path):
    run_demo(tmp_path, FIXTURES, clock=lambda: NOW)
    s = open_slice(tmp_path / "synthetic", "synthetic", clock=lambda: NOW)
    try:
        old = s.journal.get("assertion", "fixture_affiliation_b@2")
        new = copy.deepcopy(old)
        new.update(revision=3, supersedes={"id": old["id"], "revision": 2}, revisionAction="retraction", revisionReason="Fictional reviewer withdraws statement")
        s.seed_assertion(new)
        assert ReadModels(s).snapshot("fixture_person_a", NOW)["currentFactRefs"] == []
        assert len([a for a in s.journal.records("assertion") if a["id"] == old["id"]]) == 3
    finally:
        s.journal.connection.close()


def test_exact_react_precedes_mentions_and_explains_match(tmp_path):
    s = open_slice(tmp_path / "grounded", "grounded", clock=lambda: NOW)
    try:
        s.import_bundle(json.loads((FIXTURES / "grounded.json").read_text()))
        result = ReadModels(s).search("ReAct", NOW)
        assert result["groups"]["matches"]["items"][0]["object"]["id"] == "fixture_concept_react"
        assert result["groups"]["mentioned_in"]["items"]
        assert all(i["matchReason"] and i["matchedField"] and i["action"] for g in result["groups"].values() for i in g["items"])
        assert ReadModels(s).search("ReAct", NOW, intent="graph_find")["groups"]["mentioned_in"]["items"] == []
    finally:
        s.journal.connection.close()


def test_default_neighborhood_excludes_weak_items(demo):
    graph = ReadModels(demo).neighborhood("fixture_person_b", NOW)
    assert len(graph["nodes"]) == 1
    candidate = demo.journal.get("assertion", "fixture_candidate_affiliation@1")
    assert candidate["epistemicCategory"] == "factual"
    assert candidate["verification"]["state"] == "candidate"


def test_history_neighborhood_has_per_relation_basis(demo):
    graph = ReadModels(demo).neighborhood("fixture_person_a", NOW, include_history=True)
    assert any("history" in n["memberships"] for n in graph["nodes"])
    context = next(n for n in graph["nodes"] if n["object"]["id"] == "fixture_lab_a")["relationContext"]
    assert all(c["assertion"] and c["evidenceIds"] and c["epistemicCategory"] == "factual" for c in context)


def test_question_revision_reframe_and_answer_evidence(demo):
    read = ReadModels(demo)
    q = read.question("fixture_question_a")
    assert q["currentRevision"] == 2
    assert q["revisionIds"] == ["fixture_question_a@1", "fixture_question_a@2"]
    answer = read.answers()[0]
    assert answer["question"] == {"id": q["id"], "revision": 2}
    assert any(u["target"]["kind"] == "answer" for e in read.evidence() for u in e["uses"])
    assert read.question("fixture_question_reframed")["reframes"][0]["questionId"] == q["id"]
    assert len(q["threadIds"]) == 2


def test_import_idempotent_and_datasets_separate(demo):
    bundle = json.loads((FIXTURES / "synthetic.json").read_text())
    with pytest.raises(ValueError, match="dataset"):
        demo.import_bundle(json.loads((FIXTURES / "grounded.json").read_text()))
    count = len(demo.journal.repository.list_events(demo.journal.id))
    prepare_demo(demo, FIXTURES / "synthetic.json")
    assert len(demo.journal.repository.list_events(demo.journal.id)) == count
    assert bundle["datasetClass"] == demo.journal.dataset


def test_command_retry_does_not_duplicate_records(demo):
    a = demo.capture("fixture_person_a", "one", "A fictional role statement.")
    assert demo.capture("fixture_person_a", "one", "A fictional role statement.") == a
    b = demo.capture("fixture_person_a", "two", "A changed fictional role statement.")
    c = demo.compare(a["observationId"], b["observationId"], "role_changed")
    assert demo.compare(a["observationId"], b["observationId"], "role_changed") == c


def test_partial_year_end_is_not_exact_midnight(demo):
    a = demo.journal.get("assertion", "fixture_affiliation_a@1")
    assert temporal_status(a, "2025-06-01T00:00:00Z") == "unknown"
    assert temporal_status(a, NOW) == "historical"


def test_half_open_does_not_invent_precision_for_year_boundary(demo):
    a = demo.journal.get("assertion", "fixture_affiliation_a@1")
    a["intervalConvention"] = "half_open"
    assert temporal_status(a, "2025-06-01T00:00:00Z") == "unknown"
    assert temporal_status(a, NOW) == "historical"


def test_evidence_from_wrong_observation_cannot_verify(demo):
    a = demo.capture("fixture_person_a", "before", "Fictional source version one.")
    b = demo.capture("fixture_person_a", "after", "Fictional source version two.")
    c = demo.compare(a["observationId"], b["observationId"], "role_changed")
    e = demo.observation_evidence(a["observationId"], "Fictional source version one.")
    with pytest.raises(ValueError, match="source version"):
        demo.verify_change(c["id"], e["id"], "Review mismatch", question_ids=[], thread_ids=[])
    assert demo.journal.records("signal") == []


def test_one_database_cannot_mix_dataset_journals(demo):
    from getinfo.research_slice.journal import Journal
    with pytest.raises(ValueError, match="separate database"):
        Journal(demo.journal.connection, "grounded", lambda: NOW)


def test_capture_receipt_precedes_observation_and_rejects_challenges(demo):
    capture = demo.capture("fixture_person_a", "one", "Fictional accepted local content.")
    events = demo.journal.repository.list_events(demo.journal.id)
    types = [e.event_type for e in events if e.payload["key"] in {capture["id"], capture["observationId"]}]
    assert types == ["read_slice.capture", "read_slice.observation"]
    failed = demo.capture("fixture_person_a", "challenge", "Verify you are human")
    assert failed["state"] == "failed" and failed["observationId"] is None
    assert len(demo.journal.records("observation")) == 1


def test_every_runtime_source_reference_resolves(tmp_path):
    from getinfo.research_slice.demo import validate_traceability
    result = run_demo(tmp_path, FIXTURES, clock=lambda: NOW)
    assert validate_traceability(result["demo"]) > 0
    assert validate_traceability(result["grounded"]) > 0


def test_unknown_identity_cannot_supply_current_facts(demo):
    obj = demo.snapshot_seed("fixture_person_b")
    obj["ref"]["id"] = "test_unresolved_identity"
    obj["identityState"] = "unresolved"
    demo.journal.append("snapshot", obj["ref"]["id"], obj)
    a = copy.deepcopy(demo.journal.get("assertion", "fixture_candidate_affiliation@1"))
    a.update(id="test_unresolved_fact", subject=obj["ref"])
    a["qualifiers"]["currentBasis"] = "Fictional current statement"
    a["observedAt"] = {"value": NOW, "precision": "timestamp"}
    a["verification"]["state"] = "supported"
    a["evidenceIds"] = ["fixture_evidence_fixture_affiliation_a_r1"]
    demo.journal.append("evidence_use", "identity-test", {"evidenceId": a["evidenceIds"][0], "use": {
        "target": {"id": a["id"], "revision": 1, "kind": "assertion"}, "polarity": "supports", "scope": "Fictional identity boundary test"}})
    demo.seed_assertion(a)
    assert ReadModels(demo).snapshot(obj["ref"]["id"], NOW)["currentFactRefs"] == []


def test_evidence_link_does_not_invent_support_polarity(demo):
    a = copy.deepcopy(demo.journal.get("assertion", "fixture_affiliation_a@1"))
    a.update(revision=2, supersedes={"id": a["id"], "revision": 1}, revisionAction="correction", revisionReason="Fictional correction")
    demo.seed_assertion(a)
    evidence = ReadModels(demo).evidence()
    assert not any(u["target"] == {"id": a["id"], "revision": 2, "kind": "assertion"} for e in evidence if e["id"] in a["evidenceIds"] for u in e["uses"])


def test_imported_signal_cannot_bypass_monitoring_review(demo):
    value = next(iter(json.loads((FIXTURES / "synthetic.json").read_text())["signals"].values()))
    demo.journal.append("signal", value["id"], value)
    with pytest.raises(ValueError, match="monitoring review"):
        demo.revise_assertion("fixture_affiliation_b", "supersession", "No review", signal_id=value["id"])


def test_superseded_current_revision_is_history(tmp_path):
    run_demo(tmp_path, FIXTURES, clock=lambda: NOW)
    s = open_slice(tmp_path / "synthetic", "synthetic", clock=lambda: NOW)
    try:
        a = copy.deepcopy(s.journal.get("assertion", "fixture_affiliation_b@2"))
        a.update(revision=3, supersedes={"id": a["id"], "revision": 2}, revisionAction="retraction", revisionReason="Fictional withdrawal")
        s.seed_assertion(a)
        graph = ReadModels(s).neighborhood("fixture_person_a", NOW, include_history=True)
        contexts = [c for n in graph["nodes"] for c in n["relationContext"] if c["assertion"]["id"] == a["id"]]
        assert contexts and all(c["temporalStatus"] == "historical" for c in contexts)
    finally:
        s.journal.connection.close()


def test_question_new_answer_criteria_requires_reframe(demo):
    old = demo.journal.get("question_revision", "fixture_question_a@2")
    new = copy.deepcopy(old)
    new.update(revision=3, supersedesRevision=2)
    new["scope"]["answerCriteria"] = "Entirely different causal outcome"
    with pytest.raises(ValueError, match="reframed"):
        demo.revise_question(new)


def test_review_must_bind_revision_not_only_entity(demo):
    a = demo.capture("fixture_person_a", "before", "Fictional current role pending.")
    b = demo.capture("fixture_person_a", "after", "Fictional current role confirmed.")
    change = demo.compare(a["observationId"], b["observationId"], "affiliation_changed")
    e = demo.observation_evidence(b["observationId"], "Fictional current role confirmed.")
    signal = demo.verify_change(change["id"], e["id"], "Signal only, no assertion approval", question_ids=[], thread_ids=[])
    with pytest.raises(ValueError, match="assertion scope"):
        demo.revise_assertion("fixture_affiliation_b", "supersession", "No bound approval", signal_id=signal["id"])


def test_local_attempt_limit_and_reverse_comparison(demo):
    a = demo.capture("fixture_person_a", "before", "Fictional before.")
    b = demo.capture("fixture_person_a", "after", "Fictional after.")
    with pytest.raises(ValueError, match="budget"):
        demo.capture("fixture_person_a", "extra", "Third attempt.")
    with pytest.raises(ValueError, match="ordered"):
        demo.compare(b["observationId"], a["observationId"], "role_changed")


def test_temporal_snapshot_expires_without_fresh_observation(tmp_path):
    result = run_demo(tmp_path, FIXTURES, clock=lambda: NOW)
    assert result["demo"]["EntitySnapshot"]["freshness"] == "recent_observation"
    service = open_slice(tmp_path / "synthetic", "synthetic", clock=lambda: NOW)
    try:
        snapshot = ReadModels(service).snapshot("fixture_person_a", "2026-12-01T00:00:00Z")
        assert snapshot["currentFactRefs"] == []
        assert snapshot["freshness"] == "unknown"
    finally:
        service.journal.connection.close()


def test_runner_exports_types_and_refuses_to_overwrite(tmp_path):
    root = tmp_path / "run"
    command = [sys.executable, str(ROOT / "scripts/research_read_slice.py"), "--run-root", str(root)]
    first = subprocess.run(command, capture_output=True, text=True)
    assert first.returncode == 0, first.stderr
    receipt = json.loads((root / "receipt.json").read_text())
    assert receipt["monitoringCounts"]["AssertionRevision"] == 1
    assert receipt["validatedSourcePointers"]["demo"] > 0
    types = (root / "read-models.typecheck.ts").read_text()
    assert "satisfies TemporalFactView[]" in types and "satisfies ResearchQuestionView[]" in types
    before = (root / "receipt.json").read_bytes()
    second = subprocess.run(command, capture_output=True, text=True)
    assert second.returncode != 0 and "never overwritten" in second.stderr
    assert (root / "receipt.json").read_bytes() == before


def test_export_evidence_uses_resolve_to_actual_revisions(tmp_path):
    result = run_demo(tmp_path, FIXTURES, clock=lambda: NOW)
    for dataset in ("grounded", "demo"):
        models = result[dataset]
        revisions = {f'{a["id"]}@{a["revision"]}' for a in models["AssertionView"]}
        answers = {f'{a["id"]}@{a["revision"]}' for a in models["CandidateAnswerView"]}
        for evidence in models["EvidenceReference"]:
            for use in evidence["uses"]:
                target = use["target"]
                assert f'{target["id"]}@{target["revision"]}' in (answers if target["kind"] == "answer" else revisions)


def test_bad_ref_type_and_catalogue_fact_rejected(demo):
    a = copy.deepcopy(demo.journal.get("assertion", "fixture_affiliation_a@1"))
    a.update(id="bad_type", revision=1)
    a["subject"]["kind"] = "lab"
    with pytest.raises(ValueError, match="typed object"):
        demo.seed_assertion(a)
    a["subject"]["kind"] = "person"
    a["verification"]["basis"] = "catalogue_assignment"
    with pytest.raises(ValueError, match="catalogue"):
        demo.seed_assertion(a)


def test_default_neighborhood_requires_revision_scoped_support(tmp_path):
    run_demo(tmp_path, FIXTURES, clock=lambda: NOW)
    service = open_slice(tmp_path / "synthetic", "synthetic", clock=lambda: NOW)
    try:
        a = copy.deepcopy(service.journal.get("assertion", "fixture_affiliation_b@2"))
        a.update(revision=3, supersedes={"id": a["id"], "revision": 2}, revisionAction="correction", revisionReason="No new scoped support")
        service.seed_assertion(a)
        graph = ReadModels(service).neighborhood("fixture_person_a", NOW)
        assert graph["relationIds"] == []
        facts = ReadModels(service).assertions(NOW)
        assert next(f for f in facts if f["id"] == a["id"] and f["revision"] == 2)["freshness"] == "historical"
    finally:
        service.journal.connection.close()


def test_recorded_day_precision_is_readable_and_conservative(demo):
    a = copy.deepcopy(demo.journal.get("assertion", "fixture_affiliation_a@1"))
    a.update(id="test_day_recorded", recordedAt={"value": "2026-10-05", "precision": "day"})
    demo.seed_assertion(a)
    read = ReadModels(demo)
    assert any(f["id"] == a["id"] for f in read.assertions(NOW))
    assert not any(f["id"] == a["id"] for f in read.assertions("2026-10-05T12:00:00Z"))


def test_new_reframe_is_visible_in_thread_membership(demo):
    q = copy.deepcopy(demo.journal.get("question", "fixture_question_reframed"))
    rev = copy.deepcopy(demo.journal.get("question_revision", "fixture_question_reframed@1"))
    q.update(id="test_new_reframe", revisionIds=["test_new_reframe@1"], threadIds=["fixture_thread_b"])
    rev["questionId"] = q["id"]
    demo.reframe_question(q, rev)
    assert q["id"] in ReadModels(demo).thread("fixture_thread_b")["questionIds"]
    assert q["id"] not in ReadModels(demo).thread("fixture_thread_a")["questionIds"]


def test_hypothesis_query_is_independent_of_identity_candidates(demo):
    read = ReadModels(demo)
    assert read.neighborhood("fixture_work_a", NOW)["relationIds"] == []
    graph = read.neighborhood("fixture_work_a", NOW, include_hypotheses=True)
    assert "relation_fixture_hypothesis_transfer_r1" in graph["relationIds"]
    assert graph["query"]["includeIdentityCandidates"] is False


def test_react_collision_respects_exact_case_and_type(tmp_path):
    s = open_slice(tmp_path / "grounded", "grounded", clock=lambda: NOW)
    try:
        s.import_bundle(json.loads((FIXTURES / "grounded.json").read_text()))
        framework = s.snapshot_seed("fixture_concept_react")
        framework.update(ref={"id": "test_aaa_framework", "kind": "project"}, displayName="React")
        s.journal.append("snapshot", framework["ref"]["id"], framework)
        response = ReadModels(s).search("ReAct", NOW)
        assert response["groups"]["matches"]["items"][0]["object"]["id"] == "fixture_concept_react"
        assert any(i["code"] == "case_type_collision" for i in response["issues"])
        assert ReadModels(s).search("React", NOW)["groups"]["matches"]["items"][0]["object"]["id"] == "test_aaa_framework"
    finally:
        s.journal.connection.close()
