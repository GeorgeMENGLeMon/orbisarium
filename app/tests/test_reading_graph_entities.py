from copy import deepcopy

from fastapi.testclient import TestClient
import pytest

from getinfo.workbench.demo_launcher import create_demo_app
from getinfo.workbench.reading_graph_entities import edition_entity_graph


PREFIX = "/api/v1/workbench/reading-stream"


@pytest.fixture
def client(tmp_path):
    with TestClient(create_demo_app(tmp_path / "edition"), base_url="http://127.0.0.1") as client:
        yield client


def test_edition_graph_preserves_quoted_evidence_and_rebinds_after_revision(client):
    def read_graph():
        graph = client.get(PREFIX + "/entity-graph").json()
        items = {item["id"]: item for item in client.get(PREFIX).json()["items"]}
        topic_ids = {node["id"] for node in graph["nodes"] if node["kind"] in {"technology", "concept"}}
        assert topic_ids == {
            "technology_codex", "concept_change_approval", "concept_recovery_verification",
            "technology_azure_cobalt_200", "technology_workspace_models",
        }
        new_edges = [edge for edge in graph["edges"] if edge["target"] in topic_ids]
        assert len(new_edges) == len(topic_ids) == 5
        assert {e["target"] for e in new_edges} == topic_ids
        adjacent = {e["target"] for e in new_edges if e["source"] == graph["defaultCenterId"]}
        assert adjacent == {"technology_codex", "concept_change_approval", "concept_recovery_verification"}
        assert len({edge["id"] for edge in graph["edges"]}) == len(graph["edges"])
        for edge in new_edges:
            source = edge["citation"]
            article = items[source["itemId"]]
            assert source["versionId"] == article["versionId"]
            assert edge["epistemic"] == "supported"
            section = next(s for s in article["sections"] if s["id"] == source["sectionId"])
            assert source["quote"] in section["body"]
            topic = next(n for n in graph["nodes"] if n["id"] == edge["target"])
            assert source in topic["citations"]
        workspace = next(n for n in graph["nodes"] if n["id"] == "technology_workspace_models")
        assert [items[c["itemId"]]["publisher"] for c in workspace["citations"]] == ["arXiv", "MIT News"]
        for e in new_edges:
            if e["kind"] == "discusses":
                assert e["source"] == e["citation"]["itemId"]
        cobalt = next(e["citation"] for e in new_edges if e["target"] == "technology_azure_cobalt_200")
        return cobalt

    before = read_graph()
    token = client.get("/api/v1/workbench/session").json()["token"]
    headers = {"Origin": "http://127.0.0.1", "X-Workbench-Token": token}
    change = client.post(PREFIX + "/demo/revision", headers=headers,
                         json={"action": "simulate", "itemId": before["itemId"]})
    assert change.status_code == 200
    after = read_graph()
    assert after["itemId"] == before["itemId"]
    assert after["versionId"] != before["versionId"]


def test_topic_disappears_when_primary_passage_is_missing_or_ambiguous(client):
    paper = next(item for item in client.get(PREFIX).json()["items"] if item["kind"] == "paper")
    sources = {"paper": deepcopy(paper)}
    nodes, edges = edition_entity_graph(sources, {})
    assert list(nodes) == ["technology_workspace_models"]
    quote = edges[0]["citation"]["quote"]
    section = next(s for s in sources["paper"]["sections"] if quote in s["body"])
    section["body"] += " " + quote
    assert edition_entity_graph(sources, {}) == ({}, [])
    section["body"] = section["body"].replace(quote, "")
    assert edition_entity_graph(sources, {}) == ({}, [])
