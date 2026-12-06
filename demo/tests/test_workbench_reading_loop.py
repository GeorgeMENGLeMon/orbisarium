from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from getinfo.workbench.app import create_workbench_app
from getinfo.workbench.ingest import Article
from getinfo.workbench.store import WorkbenchStore


def article(body: str = "A source-backed paragraph for annotation and inspection. " * 8) -> Article:
    return Article(
        "https://example.org/research/one",
        "A real research article",
        body,
        f"<html><article><p>{body}</p></article></html>".encode(),
        "text/html",
        author="Researcher One",
    )


def test_evidence_is_source_bound_and_never_invents_claims(tmp_path):
    store = WorkbenchStore(tmp_path)
    event_id = store.save_article(article())["id"]
    evidence = store.evidence(event_id)
    assert evidence["status"] == "unavailable"
    assert evidence["claims"] == []
    assert evidence["sourceUrl"] == "https://example.org/research/one"
    assert evidence["versionId"] == store.reader(event_id)["versionId"]
    assert evidence["contentHash"] == store.reader(event_id)["contentHash"]
    assert evidence["bodyStatus"] == "available"


def test_evidence_requires_a_quote_in_the_current_document(tmp_path):
    store = WorkbenchStore(tmp_path)
    event_id = store.save_article(article())["id"]
    item = store.reader(event_id)
    raw = json.dumps({
        "version_id": item["versionId"],
        "content_sha256": item["contentHash"],
        "source_url": item["sourceUrl"],
    })
    with store.connection() as conn:
        for id_, quote, metadata in (
            ("missing-quote", "This text was never in the source", raw),
            ("old-version", "source-backed paragraph", json.dumps({**json.loads(raw), "version_id": "old"})),
            ("current", "source-backed paragraph", raw),
        ):
            conn.execute(
                "INSERT INTO evidence_spans(id,document_id,normalized_event_id,claim_type,claim_text,quote_text,confidence,raw_json,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (id_, item["documentId"], event_id, "source_claim", "A claim", quote, 0.8, metadata, "2026-01-01"),
            )
    evidence = store.evidence(event_id)
    assert [claim["id"] for claim in evidence["claims"]] == ["current"]


def test_target_profile_uses_existing_identity_and_events(tmp_path):
    store = WorkbenchStore(tmp_path)
    entity = {"id": "lab_one", "name": "Lab One", "kind": "lab", "role": "official_source"}
    event_id = store.save_article(article(), entities=[entity])["id"]
    profile = store.target_profile("lab_one")
    assert profile["identity"]["id"] == "lab_one"
    assert profile["identity"]["name"] == "Lab One"
    assert profile["identity"]["kind"] == "lab"
    assert [item["id"] for item in profile["activity"]] == [event_id]
    assert profile["topics"] == []
    assert profile["gaps"]
    with pytest.raises(KeyError):
        store.target_profile("does-not-exist")


def test_annotation_round_trip_and_stale_version(tmp_path):
    store = WorkbenchStore(tmp_path)
    event_id = store.save_article(article())["id"]
    reader = store.reader(event_id)
    payload = {
        "versionId": reader["versionId"],
        "bodyHash": reader["bodyHash"],
        "blockId": "line:1",
        "startOffset": 2,
        "endOffset": 8,
        "quoteText": "source",
        "note": "Check this later",
    }
    saved = store.create_annotation(event_id, payload)
    assert saved["quoteText"] == "source"
    assert saved["note"] == "Check this later"
    assert store.annotations(event_id)["active"] == [saved]
    changed = store.update_annotation(saved["id"], {"note": "A revised note"})
    assert changed["note"] == "A revised note"
    assert WorkbenchStore(tmp_path).annotations(event_id)["active"][0]["note"] == "A revised note"
    store.save_article(article("Changed source paragraph. " * 12))
    annotations = store.annotations(event_id)
    assert annotations["active"] == []
    assert annotations["staleCount"] == 1
    assert annotations["stale"][0]["id"] == saved["id"]


def test_annotation_rejects_mismatched_quote_and_cross_block(tmp_path):
    store = WorkbenchStore(tmp_path)
    event_id = store.save_article(article())["id"]
    reader = store.reader(event_id)
    base = {
        "versionId": reader["versionId"],
        "bodyHash": reader["bodyHash"],
        "blockId": "line:1",
        "startOffset": 2,
        "endOffset": 8,
        "quoteText": "source",
    }
    with pytest.raises(ValueError, match="quote"):
        store.create_annotation(event_id, {**base, "quoteText": "invented"})
    with pytest.raises(ValueError, match="block"):
        store.create_annotation(event_id, {**base, "blockId": "line:999"})
    with pytest.raises(ValueError, match="offset"):
        store.create_annotation(event_id, {**base, "endOffset": 9999})
    store.save_article(article("A changed source paragraph. " * 12))
    with pytest.raises(ValueError, match="version"):
        store.create_annotation(event_id, base)


def test_annotation_offsets_match_browser_utf16_selection(tmp_path):
    store = WorkbenchStore(tmp_path)
    event_id = store.save_article(article("An idea 🚀 with evidence. " * 4))["id"]
    reader = store.reader(event_id)
    payload = {
        "versionId": reader["versionId"],
        "bodyHash": reader["bodyHash"],
        "blockId": "line:1",
        "startOffset": 11,
        "endOffset": 15,
        "quoteText": "with",
    }
    assert store.create_annotation(event_id, payload)["quoteText"] == "with"
    # The emoji starts at offset 8 and occupies two UTF-16 code units.
    with pytest.raises(ValueError, match="splits a character"):
        store.create_annotation(event_id, {**payload, "startOffset": 8, "endOffset": 9})


def test_annotation_writes_require_local_session(tmp_path):
    app = create_workbench_app(tmp_path, start_worker=False)
    event_id = app.state.workbench.save_article(article())["id"]
    reader = app.state.workbench.reader(event_id)
    path = f"/api/v1/workbench/events/{event_id}/annotations"
    payload = {
        "versionId": reader["versionId"],
        "bodyHash": reader["bodyHash"],
        "blockId": "line:1",
        "startOffset": 2,
        "endOffset": 8,
        "quoteText": "source",
    }
    with TestClient(app, base_url="http://127.0.0.1:5173") as client:
        assert client.post(path, json=payload).status_code == 403
        token = client.get("/api/v1/workbench/session").json()["token"]
        headers = {"Origin": "http://127.0.0.1:5173", "X-Workbench-Token": token}
        created = client.post(path, json=payload, headers=headers)
        assert created.status_code == 201
        assert client.get(path).json()["active"][0]["id"] == created.json()["id"]
        assert client.get(f"/api/v1/workbench/events/{event_id}/evidence").json()["claims"] == []
        assert client.get("/api/v1/workbench/targets/missing").status_code == 404
