import copy
import hashlib
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from getinfo.application.research import ResearchApplication
from getinfo.discovery.materials import WorkspaceResearch
from getinfo.research_slice.journal import Journal
from getinfo.workbench.app import create_workbench_app
from getinfo.workbench.ingest import Article


BASE = "/api/v1/workbench/research/grounded"
NOW = "2026-01-03T00:00:00Z"
BODY = "A saved public article with an exact source-bound quotation."


def save(store, name="one", *, body=BODY, privacy="public"):
    article = Article(f"https://example.org/{name}", f"Article {name}", body,
                      body.encode(), "text/markdown")
    result = store.save_article(article, privacy_scope=privacy, captured_at=NOW)
    return store.reader(result["id"])


def fingerprint(store):
    paths = [store.db, *sorted(store.objects.rglob("*"))]
    return {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in paths if path.is_file()}


def link(store, left, right, *, evidence_source=None, name="citation"):
    workspace = WorkspaceResearch(store, clock=lambda: NOW)
    source = evidence_source or left
    evidence = workspace.quote_evidence(source["versionId"], BODY)
    with workspace.application() as app:
        assertion = {
            "id": name, "revision": 1,
            "subject": {"id": left["documentId"], "kind": "document"},
            "predicate": "cites", "object": {"kind": "reference", "ref": {
                "id": right["documentId"], "kind": "document"}},
            "qualifiers": {}, "epistemicCategory": "factual",
            "validFrom": None, "validTo": None, "intervalConvention": "not_applicable",
            "publishedAt": None, "observedAt": None,
            "recordedAt": {"value": NOW, "precision": "timestamp"},
            "evidenceIds": [evidence["id"]], "verification": {
                "state": "supported", "basis": "source_bound", "rationale": "Recorded citation",
                "assessedOn": None, "independentCorroboration": "not_assessed"},
            "supersedes": None, "revisionAction": "assertion", "revisionReason": None,
            "asOf": None, "freshness": "unknown", **app.slice.trace(name, {
                "versionId": source["versionId"], "documentId": source["documentId"]})}
        app.journal.append("assertion", name + "@1", assertion)
        app.journal.append("evidence_use", evidence["id"] + ":" + name, {
            "evidenceId": evidence["id"], "use": {
                "target": {"id": name, "revision": 1, "kind": "assertion"},
                "polarity": "supports", "scope": "Exact source quotation"}})
    return "relation_" + name + "_r1", evidence


@pytest.mark.parametrize("local_workpad", [False, True])
def test_reader_document_has_center_only_graph_without_initializing_journal(tmp_path, local_workpad):
    app = create_workbench_app(tmp_path, start_worker=False, local_workpad=local_workpad)
    store = app.state.workbench
    article = save(store)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        before = fingerprint(store)
        reader = client.get("/api/v1/workbench/events/" + article["id"]).json()
        doc = reader["documentId"]
        response = client.get(BASE + f"/entities/{doc}/snapshot")
        assert response.status_code == 200
        snapshot = response.json()
        assert snapshot["ref"] == {"id": doc, "kind": "document"}
        assert snapshot["displayName"] == "Article one"
        assert snapshot["currentFactRefs"] == []
        assert snapshot["tracking"] == "not_tracked"
        assert response.headers["x-research-store"] == "workbench"
        assert response.headers["x-research-dataset"] == "grounded"
        assert response.headers["x-read-contract"] == "ui-read.v0.1"
        graph = client.get(BASE + f"/entities/{doc}/neighborhood").json()
        assert graph["center"] == snapshot["ref"]
        assert [node["object"] for node in graph["nodes"]] == [snapshot["ref"]]
        assert graph["relationIds"] == []
        assert graph["truncated"] is False
        assert fingerprint(store) == before
    with store.connection() as conn:
        assert conn.execute("SELECT count(*) FROM research_dossiers WHERE slug=?",
                            ("read_slice_journal_grounded",)).fetchone()[0] == 0


def test_local_version_is_reader_version_not_prepared_export_and_retains_history(tmp_path):
    prepared_root = tmp_path / "prepared"
    packet = json.loads((Path(__file__).resolve().parents[1] /
        "docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json").read_text())
    ResearchApplication.prepare_export(prepared_root, packet, "grounded").close()
    app = create_workbench_app(tmp_path / "workbench", start_worker=False, research_services={
        "grounded": lambda: ResearchApplication.connect(prepared_root, "grounded")})
    store = app.state.workbench
    old = save(store)
    current = save(store, body="Changed public article.")
    with TestClient(app, base_url="http://127.0.0.1") as client:
        before = fingerprint(store)
        assert client.get("/api/v1/research/grounded/search?query=ReAct").status_code == 200
        assert client.get(BASE + "/entities/fixture_concept_react/snapshot").status_code == 404
        for article, body in [(old, BODY), (current, "Changed public article.")]:
            result = client.get(BASE + "/document-versions/" + article["versionId"])
            assert result.status_code == 200
            assert result.json() == {
                "id": article["versionId"], "documentId": article["documentId"],
                "contentHash": hashlib.sha256(body.encode()).hexdigest(),
                "body": body, "format": "untrusted_text", "datasetClass": "grounded",
                "sourceUrl": "https://example.org/one"}
        assert fingerprint(store) == before


def test_local_journal_relations_and_evidence_are_public_version_bound(tmp_path):
    app = create_workbench_app(tmp_path, start_worker=False)
    store = app.state.workbench
    left, right = save(store), save(store, "two")
    relation_id, evidence = link(store, left, right)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        before = fingerprint(store)
        graph = client.get(BASE + f'/entities/{left["documentId"]}/neighborhood').json()
        assert graph["relationIds"] == [relation_id]
        assert {node["object"]["id"] for node in graph["nodes"]} == {
            left["documentId"], right["documentId"]}
        relation = client.get(BASE + "/relations/" + relation_id).json()
        assert relation["from"]["id"] == left["documentId"]
        assert relation["to"]["id"] == right["documentId"]
        assert relation["evidenceIds"] == [evidence["id"]]
        result = client.get(BASE + "/evidence/" + evidence["id"])
        assert result.status_code == 200
        assert result.json()["source"] == evidence["source"]
        assert result.json()["quote"] == BODY
        assert fingerprint(store) == before


def test_private_article_versions_edges_and_evidence_are_not_public(tmp_path):
    app = create_workbench_app(tmp_path, start_worker=False)
    store = app.state.workbench
    public, private = save(store), save(store, "private", privacy="private")
    relation_id, evidence = link(store, public, private)
    with store.connection() as conn:
        journal = Journal(conn, "grounded", lambda: NOW)
        private_evidence = {**evidence, "id": "private-evidence", "source": {
            **evidence["source"], "documentId": private["documentId"],
            "versionId": private["versionId"]}}
        journal.append("evidence", private_evidence["id"], private_evidence)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        before = fingerprint(store)
        for path in [f'/entities/{private["documentId"]}/snapshot',
                     f'/entities/{private["documentId"]}/neighborhood',
                     f'/document-versions/{private["versionId"]}',
                     "/relations/" + relation_id, "/assertions/citation/revisions/1", "/evidence/private-evidence"]:
            assert client.get(BASE + path).status_code == 404
        graph = client.get(BASE + f'/entities/{public["documentId"]}/neighborhood?include_candidates=true&include_history=true&include_hypotheses=true').json()
        assert [node["object"]["id"] for node in graph["nodes"]] == [public["documentId"]]
        assert graph["relationIds"] == []
        assert private["documentId"] not in json.dumps(graph)
        assert client.get(BASE + "/evidence/" + evidence["id"]).json()["uses"] == []
        assert fingerprint(store) == before


@pytest.mark.parametrize("field,value", [("versionId", "missing"), ("documentId", "missing"),
                                         ("contentHash", "0" * 64)])
def test_evidence_requires_exact_local_document_version_identity(tmp_path, field, value):
    app = create_workbench_app(tmp_path, start_worker=False)
    store = app.state.workbench
    left, right = save(store), save(store, "two")
    relation_id, evidence = link(store, left, right)
    with store.connection() as conn:
        payload = conn.execute("SELECT id,payload_json FROM dossier_events WHERE event_type='read_slice.evidence'").fetchone()
        record = json.loads(payload["payload_json"])
        record["record"]["source"][field] = value
        conn.execute("UPDATE dossier_events SET payload_json=? WHERE id=?",
                     (json.dumps(record), payload["id"]))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get(BASE + "/evidence/" + evidence["id"]).status_code == 404
        assert client.get(BASE + "/relations/" + relation_id).status_code == 404
        graph = client.get(BASE + f'/entities/{left["documentId"]}/neighborhood').json()
        assert graph["relationIds"] == []


@pytest.mark.parametrize("first_privacy,second_privacy", [("private", "public"), ("public", "private")])
def test_private_history_and_revoked_public_documents_stay_hidden(tmp_path, first_privacy, second_privacy):
    app = create_workbench_app(tmp_path, start_worker=False)
    store = app.state.workbench
    first = save(store, privacy=first_privacy)
    second = save(store, body="Second source version.", privacy=second_privacy)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get(BASE + "/document-versions/" + first["versionId"]).status_code == 404
        status = 200 if second_privacy == "public" else 404
        assert client.get(BASE + "/document-versions/" + second["versionId"]).status_code == status
        assert client.get(BASE + f'/entities/{second["documentId"]}/snapshot').status_code == status


def test_local_version_does_not_use_shadowing_export_record(tmp_path):
    app = create_workbench_app(tmp_path, start_worker=False)
    store = app.state.workbench
    article = save(store)
    with store.connection() as conn:
        Journal(conn, "grounded", lambda: NOW).append("export_documentVersions", article["versionId"], {
            "id": article["versionId"], "body": "Unrelated prepared body"})
    with TestClient(app, base_url="http://127.0.0.1") as client:
        version = client.get(BASE + "/document-versions/" + article["versionId"]).json()
        assert version["body"] == BODY
        assert version["contentHash"] == hashlib.sha256(BODY.encode()).hexdigest()


def test_local_relation_inspector_reads_exact_assertion_revision_without_writing(tmp_path):
    app = create_workbench_app(tmp_path, start_worker=False)
    store = app.state.workbench
    left, right = save(store), save(store, "two")
    relation_id, _ = link(store, left, right)
    with store.connection() as conn:
        journal = Journal(conn, "grounded", lambda: NOW)
        original = journal.get("assertion", "citation@1")
        revision = copy.deepcopy(original)
        revision.update(revision=2, revisionAction="correction", revisionReason="Corrected source context",
                        supersedes={"id": "citation", "revision": 1})
        journal.append("assertion", "citation@2", revision)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        before = fingerprint(store)
        relation = client.get(BASE + "/relations/" + relation_id).json()
        for number in (relation["assertion"]["revision"], 2):
            response = client.get(BASE + f"/assertions/citation/revisions/{number}")
            assert response.status_code == 200
            assert response.json()["revision"] == number
            assert response.json()["subject"]["id"] == left["documentId"]
        assert client.get(BASE + "/assertions/citation/revisions/3").status_code == 404
        assert fingerprint(store) == before


def test_local_signals_are_public_article_and_evidence_bound(tmp_path):
    app = create_workbench_app(tmp_path, start_worker=False)
    store = app.state.workbench
    left, right, private = save(store), save(store, "two"), save(store, "private", privacy="private")
    _, evidence = link(store, left, right)
    with store.connection() as conn:
        journal = Journal(conn, "grounded", lambda: NOW)
        signal = {
            "id": "public-signal", "title": "Recorded public article change", "signalType": "source_content_changed",
            "state": "source_bound", "involvedObjects": [{"object": {
                "id": left["documentId"], "kind": "document"}, "role": "subject_of_change"}],
            "occurredAt": None, "publishedAt": None, "observedAt": None, "recordedAt": None,
            "timeBasis": "unknown", "sourceUrl": "https://example.org/one", "documentId": left["documentId"],
            "documentVersionId": left["versionId"], "threadIds": [], "questionIds": [],
            "evidenceIds": [evidence["id"]], "interpretationState": "unavailable", "gaps": [],
            "origin": "repository_derived", "provenance": evidence["provenance"]}
        journal.append("signal", signal["id"], signal)
        journal.append("signal", "private-signal", {**signal, "id": "private-signal",
                       "documentId": private["documentId"], "documentVersionId": private["versionId"]})
        journal.append("signal", "private-links", {**signal, "id": "private-links", "threadIds": ["private-thread"]})
        journal.append("signal", "unbacked", {**signal, "id": "unbacked", "evidenceIds": ["unknown"]})
    with TestClient(app, base_url="http://127.0.0.1") as client:
        before = fingerprint(store)
        assert client.get(BASE + "/signals").json() == [signal]
        assert client.get(BASE + f'/signals?entity_id={left["documentId"]}').json() == [signal]
        assert client.get(BASE + f'/signals?entity_id={right["documentId"]}').json() == []
        assert client.get(BASE + "/signals/public-signal").json() == signal
        for value in ("private-signal", "private-links", "unbacked"):
            assert client.get(BASE + "/signals/" + value).status_code == 404
        assert fingerprint(store) == before


def test_local_source_refs_resolve_only_safe_version_metadata_and_stored_quotes(tmp_path):
    app = create_workbench_app(tmp_path, start_worker=False)
    store = app.state.workbench
    article, other = save(store), save(store, "two")
    _, evidence = link(store, article, other)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        before = fingerprint(store)
        snapshot = client.get(BASE + f'/entities/{article["documentId"]}/snapshot').json()
        ref = snapshot["provenance"]["/"][0]
        metadata = client.get(BASE + "/sources/resolve", params=ref)
        assert metadata.status_code == 200
        assert metadata.json()["value"]["versionId"] == article["versionId"]
        assert metadata.json()["value"]["title"] == "Article one"
        quote_ref = evidence["provenance"]["/"][0]
        quote = client.get(BASE + "/sources/resolve", params=quote_ref)
        assert quote.status_code == 200
        assert quote.json()["value"]["quote"] == BODY
        for field in ("object_path", "objectPath", "raw", "raw_json"):
            assert field not in metadata.json()["value"]
            assert client.get(BASE + "/sources/resolve", params={**ref, "path": "/" + field}).status_code == 404
        assert client.get(BASE + "/sources/resolve", params={**ref, "path": "../../secret"}).status_code == 400
        assert client.get(BASE + "/sources/resolve", params={"record": "/etc/passwd"}).status_code == 404
        assert fingerprint(store) == before


def test_local_repository_refs_require_genuine_safe_stored_provenance(tmp_path):
    app = create_workbench_app(tmp_path, start_worker=False)
    store = app.state.workbench
    article, private = save(store), save(store, "private", privacy="private")
    ref = {"record": "public-source", "path": "/title"}
    with WorkspaceResearch(store).application() as research:
        research.slice.trace(ref["record"], {"documentId": article["documentId"],
            "versionId": article["versionId"], "title": "Article one"})
        research.slice.trace("private-source", {"versionId": private["versionId"], "title": "Private source"})
        research.slice.trace("filesystem-source", {"versionId": article["versionId"], "object_path": "/etc/passwd"})
        research.journal.append("export_repositoryDocuments", "public-reference", {
            **ref, "internal_note": "Must not cross the local read boundary"})
        research.journal.append("export_repositoryDocuments", "private-reference", {"record": "private-source", "path": ""})
        research.journal.append("export_repositoryDocuments", "filesystem-reference", {"record": "filesystem-source", "path": ""})
    with TestClient(app, base_url="http://127.0.0.1") as client:
        before = fingerprint(store)
        response = client.get(BASE + "/repository-documents/public-reference")
        assert response.status_code == 200
        assert response.json() == ref
        resolved = client.get(BASE + "/sources/resolve", params=response.json())
        assert resolved.json() == {"ref": ref, "value": "Article one"}
        for name in ("private", "filesystem"):
            assert client.get(BASE + f"/repository-documents/{name}-reference").status_code == 404
            assert client.get(BASE + "/sources/resolve", params={"record": name + "-source"}).status_code == 404
        assert fingerprint(store) == before


@pytest.mark.parametrize("excluded_head", ["retraction", "unavailable_evidence", "private_endpoint"])
def test_excluded_assertion_head_cannot_resurrect_public_previous_revision(tmp_path, excluded_head):
    app = create_workbench_app(tmp_path, start_worker=False)
    store = app.state.workbench
    left, right, private = save(store), save(store, "two"), save(store, "private", privacy="private")
    relation_id, evidence = link(store, left, right)
    with store.connection() as conn:
        journal = Journal(conn, "grounded", lambda: NOW)
        head = copy.deepcopy(journal.get("assertion", "citation@1"))
        head.update(revision=2, supersedes={"id": "citation", "revision": 1},
                    revisionAction="correction", revisionReason="Withdraw previous source scope")
        if excluded_head == "retraction":
            head.update(revisionAction="retraction", evidenceIds=[])
        elif excluded_head == "unavailable_evidence":
            head["evidenceIds"] = ["unavailable-evidence"]
        else:
            head["object"] = {"kind": "reference", "ref": {"id": private["documentId"], "kind": "document"}}
        journal.append("assertion", "citation@2", head)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        before = fingerprint(store)
        snapshot = client.get(BASE + f'/entities/{left["documentId"]}/snapshot').json()
        assert snapshot["currentFactRefs"] == []
        for options in ("", "?include_history=true&include_candidates=true&include_hypotheses=true"):
            graph = client.get(BASE + f'/entities/{left["documentId"]}/neighborhood' + options).json()
            assert graph["relationIds"] == []
            assert [node["object"]["id"] for node in graph["nodes"]] == [left["documentId"]]
        assert client.get(BASE + "/relations/" + relation_id).status_code == 404
        assert client.get(BASE + "/assertions/citation/revisions/1").status_code == 404
        assert client.get(BASE + "/evidence/" + evidence["id"]).json()["uses"] == []
        assert fingerprint(store) == before


def test_excluded_future_head_does_not_hide_public_revision_at_projection_cutoff(tmp_path):
    from getinfo.research_slice.service import SliceService
    from getinfo.workbench.research import ArticleJournal

    app = create_workbench_app(tmp_path, start_worker=False)
    store = app.state.workbench
    left, right = save(store), save(store, "two")
    relation_id, _ = link(store, left, right)
    with store.connection() as conn:
        journal = Journal(conn, "grounded", lambda: NOW)
        future = copy.deepcopy(journal.get("assertion", "citation@1"))
        future.update(revision=2, revisionAction="retraction", evidenceIds=[],
                      recordedAt={"value": "2026-01-04T00:00:00Z", "precision": "timestamp"},
                      supersedes={"id": "citation", "revision": 1}, revisionReason="Later retraction")
        journal.append("assertion", "citation@2", future)
    before = fingerprint(store)
    with WorkspaceResearch(store).application(read_only=True) as workspace:
        journal = ArticleJournal(workspace.journal.connection, workspace.slice.documents, lambda: NOW, as_of=NOW)
        projected = ResearchApplication(SliceService(journal, workspace.slice.documents), as_of=NOW)
        assert projected.get_local_neighborhood(left["documentId"])["relationIds"] == [relation_id]
        assert projected.get_entity_snapshot(left["documentId"])["currentFactRefs"] == [{"id": "citation", "revision": 1}]
    assert fingerprint(store) == before


@pytest.mark.parametrize("poison", ["other_version", "partial_same_version", "invented_suffix"])
def test_stored_sources_cannot_override_or_invent_generated_version_metadata(tmp_path, poison):
    app = create_workbench_app(tmp_path, start_worker=False)
    store = app.state.workbench
    article, other = save(store), save(store, "two")
    version_id = "invented" if poison == "invented_suffix" else article["versionId"]
    record_id = "source_document_versions_v2:" + version_id
    fields = {"versionId": article["versionId"] if poison == "partial_same_version" else other["versionId"]}
    with WorkspaceResearch(store).application() as research:
        research.slice.trace(record_id, fields)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        before = fingerprint(store)
        response = client.get(BASE + "/sources/resolve", params={"record": record_id})
        if poison == "invented_suffix":
            assert response.status_code == 404
        else:
            assert response.status_code == 200
            assert response.json()["value"] == {
                "documentId": article["documentId"], "versionId": article["versionId"],
                "contentHash": hashlib.sha256(BODY.encode()).hexdigest(), "title": "Article one",
                "sourceUrl": "https://example.org/one", "capturedAt": NOW, "publishedAt": None}
        assert fingerprint(store) == before


def test_document_event_lookup_is_independent_of_timeline_filters_and_pagination(tmp_path):
    app = create_workbench_app(tmp_path, start_worker=False)
    store = app.state.workbench
    article = save(store, "old-article")
    for number in range(101):
        save(store, f"newer-{number}")
    with store.connection() as conn:
        conn.execute("UPDATE wb_items SET captured_at='2020-01-01T00:00:00Z' WHERE id=?", (article["id"],))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        before = fingerprint(store)
        timeline = client.get("/api/v1/workbench/timeline").json()
        assert article["id"] not in {item["id"] for item in timeline["items"]}
        assert client.get("/api/v1/workbench/timeline?q=no-such-article&offset=10000").json()["items"] == []
        result = client.get(BASE + f'/documents/{article["documentId"]}/event?q=no-such-article&offset=10000')
        assert result.status_code == 200
        assert result.json() == {"eventId": article["id"], "documentId": article["documentId"], "versionId": article["versionId"]}
        assert result.headers["x-read-contract"] == "ui-read.v0.1"
        assert result.headers["x-research-store"] == "workbench"
        assert fingerprint(store) == before


@pytest.mark.parametrize("state", ["private", "private_record", "revoked", "missing"])
def test_document_event_lookup_rejects_nonpublic_or_missing_snapshots(tmp_path, state):
    app = create_workbench_app(tmp_path, start_worker=False)
    store = app.state.workbench
    article = save(store, privacy="private" if state == "private" else "public")
    if state == "revoked":
        article = save(store, body="Now private source version", privacy="private")
    if state == "private_record":
        with store.connection() as conn:
            conn.execute("UPDATE source_document_records_v2 SET privacy_scope='private' WHERE id=?", (article["documentId"],))
    document_id = "missing" if state == "missing" else article["documentId"]
    with TestClient(app, base_url="http://127.0.0.1") as client:
        before = fingerprint(store)
        response = client.get(BASE + f"/documents/{document_id}/event")
        assert response.status_code == 404
        assert "eventId" not in response.json()
        assert response.headers["x-research-dataset"] == "grounded"
        assert response.headers["x-read-contract"] == "ui-read.v0.1"
        assert fingerprint(store) == before


@pytest.mark.parametrize("path", ["/entities/missing/snapshot", "/entities/missing/neighborhood",
                                  "/document-versions/missing", "/evidence/missing", "/relations/missing",
                                  "/assertions/missing/revisions/1", "/signals/missing", "/signals?entity_id=missing",
                                  "/repository-documents/missing", "/sources/resolve?record=missing"])
def test_missing_local_resources_are_404(tmp_path, path):
    with TestClient(create_workbench_app(tmp_path, start_worker=False), base_url="http://127.0.0.1") as client:
        response = client.get(BASE + path)
        assert response.status_code == 404
        assert response.headers["x-research-dataset"] == "grounded"
        assert response.headers["x-read-contract"] == "ui-read.v0.1"


def test_local_reads_keep_origin_protection_and_do_not_add_commands(tmp_path):
    app = create_workbench_app(tmp_path, start_worker=False)
    article = save(app.state.workbench)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        path = BASE + f'/entities/{article["documentId"]}/neighborhood'
        rejected = client.get(path, headers={"Origin": "https://hostile.example"})
        assert rejected.status_code == 403
        assert rejected.headers["x-read-contract"] == "ui-read.v0.1"
        invalid = client.get(path + "?max_hops=4")
        assert invalid.status_code == 422
        assert invalid.headers["x-research-dataset"] == "grounded"
        token = client.get("/api/v1/workbench/session").json()["token"]
        for method in ("post", "patch", "delete"):
            assert getattr(client, method)(path, headers={
                "Origin": "http://127.0.0.1", "x-workbench-token": token}).status_code == 405


def test_unavailable_local_store_returns_contract_headers_without_initializing_database(tmp_path):
    app = create_workbench_app(tmp_path, start_worker=False)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        missing = tmp_path / "not-created.sqlite"
        app.state.workbench.db = missing
        response = client.get(BASE + "/entities/missing/snapshot")
        assert response.status_code == 503
        assert response.headers["x-research-dataset"] == "grounded"
        assert response.headers["x-read-contract"] == "ui-read.v0.1"
        assert not missing.exists()


def test_read_only_workspace_application_does_not_initialize_or_allow_writes(tmp_path):
    app = create_workbench_app(tmp_path, start_worker=False)
    workspace = WorkspaceResearch(app.state.workbench)
    before = fingerprint(app.state.workbench)
    with workspace.application(read_only=True) as research:
        assert research.journal.records("snapshot") == []
        with pytest.raises((PermissionError, sqlite3.OperationalError)):
            research.journal.append("evidence", "forbidden", {"id": "forbidden"})
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            research.journal.connection.execute("DELETE FROM wb_items")
    assert fingerprint(app.state.workbench) == before


def test_concurrent_local_source_reads_keep_sqlite_connections_request_local(tmp_path):
    app = create_workbench_app(tmp_path, start_worker=False)
    article = save(app.state.workbench)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        path = BASE + "/document-versions/" + article["versionId"]
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: client.get(path), range(32)))
        assert all(result.status_code == 200 and result.json()["body"] == BODY for result in results)
