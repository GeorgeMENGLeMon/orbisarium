from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from getinfo.workbench.app import create_workbench_app

ORIGIN = "http://127.0.0.1:5173"
BASE = "/api/v1/workbench"


def headers(client):
    return {"Origin": ORIGIN, "X-Workbench-Token": client.get(BASE+"/session").json()["token"]}


def test_discovery_disabled_by_default_and_commands_require_session(tmp_path):
    with TestClient(create_workbench_app(tmp_path, start_worker=False), base_url=ORIGIN) as client:
        assert client.get(BASE+"/investigations/capabilities").json()["enabled"] is False
        assert client.post(BASE+"/investigations", json={"question": "Research Agent Memory"}).status_code == 403
        result = client.post(BASE+"/investigations", headers=headers(client), json={"question": "Research Agent Memory"})
        assert result.status_code == 503
        assert client.get(BASE+"/jobs").json()["items"] == []


def test_local_investigation_commands_persist_and_cannot_choose_executable(tmp_path):
    app = create_workbench_app(tmp_path, start_worker=False, discovery_worker_python=Path("/host/only/python"))
    with TestClient(app, base_url=ORIGIN) as client:
        auth = headers(client)
        payload = {"question": "Investigate Agent Memory correction"}
        a = client.post(BASE+"/investigations", headers=auth, json=payload)
        assert a.status_code == 202
        run_id = a.json()["id"]
        assert client.post(BASE+"/investigations", headers=auth, json=payload).json()["id"] == run_id
        assert client.post(BASE+"/investigations", headers=auth,
                           json={**payload, "workerCommand": "sh"}).status_code == 422
        assert client.post(BASE+"/investigations/"+run_id+"/cancel", headers={**auth, "Origin": "https://evil.example"}).status_code == 403
        assert client.post(BASE+"/investigations/"+run_id+"/cancel", headers=auth).status_code == 200
        assert client.get(BASE+"/investigations/"+run_id).json()["status"] == "interrupted"
        assert client.post(BASE+"/jobs/"+run_id+"/retry", headers=auth).status_code == 202


def test_wire_aliases_preserve_requested_window_and_continuation(tmp_path):
    app = create_workbench_app(tmp_path, start_worker=False, discovery_worker_python=Path("/host/only/python"))
    with TestClient(app, base_url=ORIGIN) as client:
        auth = headers(client)
        first = client.post(BASE+"/investigations", headers=auth,
                            json={"question": "Investigate memory correction", "windowDays": 7}).json()
        assert first["payload"]["windowDays"] == 7
        client.post(BASE+"/investigations/"+first["id"]+"/cancel", headers=auth)
        second = client.post(BASE+"/investigations", headers=auth,
                             json={"question": "Continue correction research", "windowDays": 14, "previousRunId": first["id"]})
        assert second.status_code == 202
        assert second.json()["payload"]["previousRunId"] == first["id"]
        assert second.json()["payload"]["windowDays"] == 14


def test_cited_material_reads_immutable_clean_version_and_rejects_unbound_version(tmp_path):
    from getinfo.discovery.investigations import Investigations
    from getinfo.workbench.ingest import Article

    app = create_workbench_app(tmp_path, start_worker=False, discovery_worker_python=Path("/host/only/python"))
    jobs = Investigations(app.state.workbench)
    task = jobs.enqueue("Investigate memory provenance")
    url = "https://example.org/public-source"
    body = "Old source content with evidence to preserve. " * 20
    old = jobs.research.save_material(Article(url, "Public source", body, ("<article>"+body+"</article>").encode(), "text/html"), run_id=task["id"])
    jobs.store.save_article(Article(url, "Changed title", "New source content. " * 30, b"<article>new text</article>", "text/html"), origin="import")
    with TestClient(app, base_url=ORIGIN) as client:
        endpoint = BASE+"/investigations/"+task["id"]+"/materials/"
        response = client.get(endpoint+old["documentVersionId"])
        assert response.status_code == 200
        assert response.json()["text"] == body
        assert response.json()["versionId"] == old["documentVersionId"]
        assert response.json()["title"] == "Public source"
        assert client.get(BASE+"/investigations/"+task["id"]).json()["materials"][0]["title"] == "Public source"
        assert client.get(endpoint+"unknown-version").status_code == 404
        assert client.get(endpoint+old["documentVersionId"]+"?offset=-1").status_code == 422


def test_review_requires_exact_hash_and_duplicate_does_not_mutate(tmp_path):
    from getinfo.discovery.investigations import Investigations
    from getinfo.application.permissions import digest

    app = create_workbench_app(tmp_path, start_worker=False, discovery_worker_python=Path("/host/only/python"))
    jobs = Investigations(app.state.workbench)
    packet = json.loads((Path(__file__).resolve().parents[1] / "docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json").read_text())
    jobs.research.seed(packet)
    with jobs.research.application() as service:
        obj = service.get_entity_snapshot("fixture_concept_react")["ref"]
        evidence = service.get_evidence("fixture_evidence_react_method")
        draft = {"text": "What would independently validate this mechanism?", "objectRefs": [obj],
                 "evidenceIds": [evidence["id"]], "sourceRefs": [ref for refs in evidence["provenance"].values() for ref in refs],
                 "rationale": "Primary evidence is not independent verification.",
                 "answerCriteria": "Find independently sourced evaluation and counterevidence.",
                 "nextInvestigation": "Check an independent reproduction."}
        proposal = service.propose("research_question", draft)
    with TestClient(app, base_url=ORIGIN) as client:
        auth = headers(client)
        endpoint = BASE+"/research-proposals/"+proposal["id"]+"/decision"
        assert client.post(endpoint, headers=auth, json={"decision": "approve", "reviewHash": "0"*64}).status_code == 409
        running = jobs.enqueue("Investigate without concurrent canonical mutations")
        response = client.post(endpoint, headers=auth, json={"decision": "approve", "reviewHash": digest(proposal)})
        assert response.status_code == 409
        with jobs.research.application() as service:
            assert service.list_research_questions() == []
        jobs.cancel(running["id"])
        response = client.post(endpoint, headers=auth, json={"decision": "approve", "reviewHash": digest(proposal)})
        assert response.status_code == 200
        assert response.json()["state"] == "approved"
        assert response.json()["result"]["question"]["status"] == "open"
        assert client.post(endpoint, headers=auth, json={"decision": "approve", "reviewHash": digest(proposal)}).status_code == 409
    with jobs.research.application() as service:
        assert len(service.list_research_questions()) == 1


def test_continuation_opens_only_cited_ancestor_versions(tmp_path):
    from getinfo.discovery.investigations import Investigations
    from getinfo.workbench.ingest import Article

    app = create_workbench_app(tmp_path, start_worker=False, discovery_worker_python=Path("/host/only/python"))
    jobs = Investigations(app.state.workbench)
    first = jobs.enqueue("Investigate source version provenance")
    body = "Historical version evidence remains available for exact audit. " * 20
    def save(url):
        return jobs.research.save_material(Article(url, "Source version", body, body.encode(), "text/html"), run_id=first["id"])
    cited = save("https://example.org/cited")
    unrelated = save("https://example.org/uncited")
    evidence = jobs.research.quote_evidence(cited["documentVersionId"], "Historical version evidence remains available for exact audit.")
    jobs.store.update_job(first["id"], "success", [])
    child = jobs.enqueue("Continue auditing the cited version", previous_run_id=first["id"])
    with jobs.research.application() as service:
        service.store_analysis(child["id"], "Retain the exact historical quote, not its current replacement.",
                               [cited["object"]], [evidence["id"]], [])
    with TestClient(app, base_url=ORIGIN) as client:
        endpoint = BASE+"/investigations/"+child["id"]
        result = client.get(endpoint).json()
        assert [m["documentVersionId"] for m in result["materials"]] == [cited["documentVersionId"]]
        assert result["materials"][0]["inheritedFromRunId"] == first["id"]
        assert client.get(endpoint+"/materials/"+cited["documentVersionId"]).json()["text"] == body
        assert client.get(endpoint+"/materials/"+unrelated["documentVersionId"]).status_code == 404
