from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from getinfo.api.app import create_app
from getinfo.application.research import ResearchApplication

ROOT = Path(__file__).resolve().parents[2]
PACKET = ROOT / "docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json"


@pytest.fixture
def prepared(tmp_path):
    packet = json.loads(PACKET.read_text())
    for dataset in ("grounded", "synthetic"):
        service = ResearchApplication.prepare_export(tmp_path / dataset, packet, dataset)
        service.close()
    factories = {d: (lambda dataset=d: ResearchApplication.connect(tmp_path / dataset, dataset))
                 for d in ("grounded", "synthetic")}
    with TestClient(create_app(research_services=factories)) as client:
        yield client, tmp_path


def test_read_endpoints_match_shared_service(prepared):
    client, root = prepared
    with ResearchApplication.connect(root / "grounded", "grounded") as app:
        pairs = {
            "/search?query=ReAct": app.search_library("ReAct"),
            "/entities/fixture_concept_react/snapshot": app.get_entity_snapshot("fixture_concept_react"),
            "/entities/fixture_concept_react/neighborhood": app.get_local_neighborhood("fixture_concept_react"),
            "/signals": app.get_signals(),
            "/questions?entity_id=fixture_concept_react": [],
            "/evidence/fixture_evidence_react_method": app.get_evidence("fixture_evidence_react_method")}
        for path, expected in pairs.items():
            result = client.get("/api/v1/research/grounded" + path)
            assert result.status_code == 200, result.json()
            assert result.json() == expected
            assert result.headers["x-research-dataset"] == "grounded"
            assert result.headers["x-read-contract"] == "ui-read.v0.1"
            assert result.headers["x-request-id"]


def test_synthetic_questions_threads_and_temporal_history(prepared):
    client, _ = prepared
    base = "/api/v1/research/synthetic"
    assert client.get(base + "/questions/fixture_question_a").json()["currentRevision"] == 2
    assert client.get(base + "/threads/fixture_thread_a").json()["questionIds"]
    graph = client.get(base + "/entities/fixture_person_a/neighborhood?include_history=true").json()
    assert any("history" in n["memberships"] for n in graph["nodes"])
    assert client.get("/api/v1/research/grounded/questions/fixture_question_a").status_code == 404


def test_invalid_missing_and_unconfigured_are_explicit(prepared):
    client, _ = prepared
    assert client.get("/api/v1/research/grounded/search?query=ReAct&intent=semantic").status_code == 422
    assert client.get("/api/v1/research/grounded/search?query=%20").status_code == 400
    assert client.get("/api/v1/research/grounded/entities/nope/snapshot").status_code == 404
    assert client.get("/api/v1/research/mixed/search?query=ReAct").status_code == 422
    with TestClient(create_app(research_services={})) as unavailable:
        assert unavailable.get("/api/v1/research/grounded/search?query=ReAct").status_code == 503


def test_api_has_no_commands_and_does_not_write(prepared):
    client, root = prepared
    db = root / "grounded/data/slice.sqlite"
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    for _ in range(2):
        assert client.get("/api/v1/research/grounded/search?query=ReAct").status_code == 200
    assert client.post("/api/v1/research/grounded/search", json={"query": "ReAct"}).status_code == 405
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before


def test_source_pointer_resolves_only_stored_provenance(prepared):
    client, root = prepared
    db = root / "grounded/data/slice.sqlite"
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    base = "/api/v1/research/grounded"
    pointer = client.get(base + "/repository-documents/fixture_document_react_guide").json()
    response = client.get(base + "/sources/resolve", params=pointer)
    assert response.status_code == 200
    assert "ReAct" in response.json()["value"]
    assert response.json()["ref"] == pointer
    assert client.get(base + "/sources/resolve", params={"record": "/etc/passwd"}).status_code == 404
    assert client.get(base + "/sources/resolve", params={"record": pointer["record"], "path": "../../secret"}).status_code == 400
    assert client.get(base + "/sources/resolve", params={"record": pointer["record"], "path": "/absent"}).status_code == 404
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before
