from __future__ import annotations

import json
from pathlib import Path

import pytest

from getinfo.application.research import ResearchApplication
from getinfo.source_documents.versioning import CapturedPage

ROOT = Path(__file__).resolve().parents[1]
NOW = "2026-10-12T00:00:00+00:00"
URL = "https://ysymyth.github.io/"


@pytest.fixture
def app(tmp_path):
    packet = json.loads((ROOT/"docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json").read_text())
    application = ResearchApplication.prepare_export(tmp_path, packet, "grounded", clock=lambda: NOW)
    yield application
    application.close()


def version(app, text="A publicly reported publication update.", url=URL):
    return app.slice.documents.store_capture(CapturedPage.from_text(
        source_url=url, title="Homepage observation", text=text, content_type="text/plain",
        privacy_scope="public", rights_basis="public_source_personal_research", capture_method="manual_source_expansion_v02",
        author=None, publisher=None, captured_at=NOW, raw={"access_status": "usable", "datasetClass": "grounded"}))


def bridge(app):
    from getinfo.application.collector_bridge import CollectorObservationBridge
    return CollectorObservationBridge(app, {"person_shunyu_yao": [URL]}, allow_identity_candidates=True)


def test_public_observation_uses_actual_version_and_initial_candidate_does_not_change_facts(app):
    b = bridge(app)
    before = app.canonical_state()
    captured = version(app)
    observation = b.observe("person_shunyu_yao", captured.id, "one")
    proposal = b.candidate_signal(observation["id"], title="Review the newly observed publication", publication_date=None)
    assert observation["versionId"] == captured.id and observation["contentHash"] == captured.content_sha256
    assert proposal["view"]["state"] == "candidate"
    assert proposal["review_state"] == "pending_approval"
    assert proposal["history_state"] == "insufficient_history"
    assert any(gap["code"] == "identity_pending" for gap in proposal["view"]["gaps"])
    assert app.journal.get("tracked", "person_shunyu_yao") is None
    assert proposal["view"]["occurredAt"] is None
    assert app.canonical_state() == before
    assert not any(row["id"] == proposal["view"]["id"] for row in app.get_signals())
    assert b.observe("person_shunyu_yao", captured.id, "one") == observation
    assert b.candidate_signal(observation["id"], title="Review the newly observed publication", publication_date=None) == proposal


def test_source_content_change_can_be_compared_but_cannot_revise_affiliation(app):
    b = bridge(app)
    before = app.canonical_state()
    a = b.observe("person_shunyu_yao", version(app,"Previous public statement").id,"before")
    c = b.observe("person_shunyu_yao", version(app,"Different public statement").id,"after")
    change = app.compare_source_versions(a["id"],c["id"],"source_content_changed")
    assert change["state"] == "unresolved"
    assert app.canonical_state() == before
    assert app.journal.records("change_review") == []


def test_unknown_target_unapproved_url_and_immutable_request_conflict_are_rejected(app):
    b = bridge(app)
    captured = version(app)
    with pytest.raises((ValueError,LookupError,PermissionError)):
        b.observe("new_unregistered_identity", captured.id,"one")
    with pytest.raises(PermissionError):
        b.observe("person_shunyu_yao", version(app,url="https://unapproved.example/another").id,"one")
    b.observe("person_shunyu_yao", captured.id,"one")
    with pytest.raises(ValueError,match="conflict"):
        b.observe("person_shunyu_yao", version(app,"Different content").id,"one")


def test_no_network_capture_or_promotion_tool_is_added(app):
    from getinfo.ai_tools.research import ResearchTools
    inventory = ResearchTools(app).inventory()
    bridge(app).observe("person_shunyu_yao", version(app).id,"one")
    assert ResearchTools(app).inventory() == inventory
    agent_names = {item["name"] for item in inventory if item["agentExposed"]}
    assert not agent_names & {"observe_public_version", "candidate_signal", "verify_candidate_change", "commit_proposal"}


def test_identity_candidates_require_explicit_host_scope_and_never_become_resolved(app):
    from getinfo.application.collector_bridge import CollectorObservationBridge
    with pytest.raises(ValueError, match="Resolved"):
        CollectorObservationBridge(app, {"person_shunyu_yao": [URL]})
    b = bridge(app)
    b.observe("person_shunyu_yao", version(app).id, "one")
    assert app.get_entity_snapshot("person_shunyu_yao")["identityState"] == "candidate"
    assert app.journal.get("tracked", "person_shunyu_yao") is None


def test_synthetic_version_cannot_enter_grounded_observation_bridge(app):
    b=bridge(app)
    captured=app.slice.documents.store_capture(CapturedPage.from_text(source_url=URL,title="Fictional material",text="Fictional input",
        content_type="text/plain",privacy_scope="public",rights_basis="local_fixture",capture_method="deterministic_local",
        author=None,publisher=None,captured_at=NOW,raw={"access_status":"usable","datasetClass":"synthetic"}))
    with pytest.raises(ValueError,match="dataset"):
        b.observe("person_shunyu_yao",captured.id,"one")
