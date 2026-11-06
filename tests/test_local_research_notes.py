from __future__ import annotations

import copy
import hashlib
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from getinfo.workbench.store import WorkbenchStore

BASE = "/api/v1/workbench/workpad"
ORIGIN = "http://127.0.0.1:5173"


def notes_for(store):
    from getinfo.workbench.research_notes import ResearchNotes

    return ResearchNotes(store)


def capture(store, *, url="https://example.org/source", title="Original title",
            author="Original author", published="2025-01-02", body="Original local source.",
            captured="2026-01-03T00:00:00Z"):
    article = SimpleNamespace(url=url, title=title, author=author, published_at=published,
                              body=body, payload=body.encode(), content_type="text/markdown",
                              source_label="Saved source")
    event = store.save_article(article, captured_at=captured, origin="manual")
    return notes_for(store).source(event["id"], store.reader(event["id"])["versionId"])


def command(source, **changes):
    return {"commandId": str(uuid4()), "noteId": None, "baseRevision": 0,
            "title": "My working question", "text": "My private interpretation, not a fact.",
            "sources": [{"eventId": source["id"], "versionId": source["versionId"],
                         "contentHash": source["contentHash"], "representationId": source["representationId"],
                         "representationHash": source["representationHash"]}], **changes}


def records(store, kind):
    with store.connection() as conn:
        return [json.loads(row[0])["record"] for row in conn.execute(
            "SELECT payload_json FROM dossier_events WHERE event_type=? ORDER BY sequence_no",
            ("read_slice." + kind,))]


def test_private_draft_reopens_without_new_schema_or_domain_mutations(tmp_path):
    store = WorkbenchStore(tmp_path)
    source = capture(store)
    with store.connection() as conn:
        schema = conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall()
        tables = [row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        before = {name: [tuple(r) for r in conn.execute(f'SELECT * FROM "{name}"')]
                  for name in tables}
    saved = notes_for(store).save(command(source))
    assert re.fullmatch(r"note_[0-9a-f]{32}", saved["id"])
    assert saved["revision"] == 1
    assert saved["authorType"] == "user"
    assert saved["status"] == "draft"
    assert saved["canonicalMutation"] is False
    assert saved["modelUsed"] is False
    assert saved["sources"] == [{
        "eventId": source["id"], "documentId": source["documentId"],
        "versionId": source["versionId"], "contentHash": source["contentHash"],
        "representationId": source["representationId"], "representationHash": source["representationHash"],
        "title": "Original title", "sourceUrl": "https://example.org/source",
        "publishedAt": "2025-01-02", "capturedAt": "2026-01-03T00:00:00Z"}]
    reopened = notes_for(WorkbenchStore(tmp_path))
    assert reopened.get(saved["id"]) == saved
    assert reopened.list() == {"items": [saved], "total": 1}
    with store.connection() as conn:
        assert conn.execute("SELECT sql FROM sqlite_master ORDER BY name").fetchall() == schema
        for name in tables:
            if name not in {"research_dossiers", "dossier_events"}:
                assert [tuple(r) for r in conn.execute(f'SELECT * FROM "{name}"')] == before[name]
        dossier = conn.execute("SELECT privacy_scope FROM research_dossiers WHERE slug='read_slice_journal_grounded'").fetchone()
        assert dossier[0] == "private"
    revision = records(store, "local_research_note_revision")[0]
    assert revision["note"]["authorType"] == "user"
    assert revision["privacyScope"] == "private"
    assert revision["kind"] == "manual_user_authored_draft"
    assert records(store, "assertion") == records(store, "question") == records(store, "signal") == []


def test_revisions_are_immutable_and_stale_save_has_no_effect(tmp_path):
    store = WorkbenchStore(tmp_path)
    notes = notes_for(store)
    first = notes.save(command(capture(store)))
    update = command(first["sources"][0] | {"id": first["sources"][0]["eventId"]},
                     noteId=first["id"], baseRevision=1, title="Reconsidered", text="Still a draft.")
    second = notes.save(update)
    assert second["revision"] == 2
    assert second["createdAt"] == first["createdAt"]
    assert notes.get(first["id"], revision=1) == first
    assert notes_for(WorkbenchStore(tmp_path)).get(first["id"]) == second
    with pytest.raises(ValueError, match="revision"):
        notes.save({**update, "commandId": str(uuid4()), "text": "Stale edit"})
    assert notes.list() == {"items": [second], "total": 1}
    assert len(records(store, "local_research_note_revision")) == 2


def test_exact_old_command_replays_original_revision_even_after_source_loss(tmp_path):
    store = WorkbenchStore(tmp_path)
    source = capture(store)
    notes = notes_for(store)
    create = command(source)
    first = notes.save(create)
    second = notes.save(command(source, noteId=first["id"], baseRevision=1, text="Edited"))
    with store.connection() as conn:
        version = store.repository(conn).get_original(source["versionId"])
    (store.objects / version.object_path).unlink()
    retry = notes_for(WorkbenchStore(tmp_path))
    assert retry.save(copy.deepcopy(create)) == first
    assert retry.get(first["id"]) == second
    for changed in ({"text": "Changed"}, {"title": "Changed"}, {"baseRevision": 1},
                    {"noteId": first["id"]}, {"sources": [{**create["sources"][0], "contentHash": "0" * 64}]},
                    {"sources": [{**create["sources"][0], "representationId": "changed"}]},
                    {"sources": [{**create["sources"][0], "representationHash": "0" * 64}]}):
        with pytest.raises(ValueError, match="command"):
            retry.save({**create, **changed})
    assert len(records(store, "local_research_note_revision")) == 2


def test_concurrent_saves_reserve_writer_before_reading_base(tmp_path):
    store = WorkbenchStore(tmp_path)
    source = capture(store)
    first = notes_for(store).save(command(source))
    def save(text):
        try:
            return notes_for(store).save(command(source, noteId=first["id"], baseRevision=1, text=text))
        except ValueError:
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(save, ["First editor", "Second editor"]))
    assert sum(value is not None for value in results) == 1
    assert len(records(store, "local_research_note_revision")) == 2


@pytest.mark.parametrize("author,published", [(None, None), ("Original author", "2025-01-02")])
def test_historical_source_uses_original_capture_metadata_and_citation(tmp_path, author, published):
    store = WorkbenchStore(tmp_path)
    old = capture(store, author=author, published=published)
    current = capture(store, title="Current title", author="Current author", published="2026-09-01",
                      body="Replacement body", captured="2026-09-02T00:00:00Z")
    notes = notes_for(store)
    historical = notes.source(old["id"], old["versionId"])
    assert historical["currentVersion"] is False
    assert historical["title"] == "Original title"
    assert historical["author"] == author
    assert historical["publishedAt"] == published
    assert historical["capturedAt"] == "2026-01-03T00:00:00Z"
    assert historical["body"] == "Original local source."
    assert historical["bodyHash"] == hashlib.sha256(b"Original local source.").hexdigest()
    assert historical["contentHash"] == old["contentHash"]
    assert historical["dataKind"] == "real"
    assert historical["state"] == {"read": False, "saved": False, "position": 0}
    assert historical["entities"] == []
    assert historical["origin"] == "manual"
    assert historical["sourceId"] is None
    assert historical["analysis"] is None
    assert notes.source(current["id"], current["versionId"])["currentVersion"] is True
    saved = notes.save(command(old))
    assert saved["sources"][0]["title"] == "Original title"
    assert saved["sources"][0]["publishedAt"] == published


def test_unknown_note_update_is_an_invalid_command_not_a_new_note(tmp_path):
    store = WorkbenchStore(tmp_path)
    source = capture(store)
    notes = notes_for(store)
    with pytest.raises(ValueError):
        notes.save(command(source, noteId="note_" + uuid4().hex, baseRevision=1))
    assert notes.list() == {"items": [], "total": 0}


def test_same_command_concurrently_returns_one_immutable_result(tmp_path):
    store = WorkbenchStore(tmp_path)
    payload = command(capture(store))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: notes_for(store).save(payload), range(2)))
    assert results[0] == results[1]
    assert len(records(store, "local_research_note_revision")) == 1
    assert len(records(store, "local_research_note_command")) == 1


def test_notes_do_not_change_existing_grounded_truth_or_analysis(tmp_path):
    from getinfo.discovery.materials import WorkspaceResearch

    store = WorkbenchStore(tmp_path)
    research = WorkspaceResearch(store)
    packet = Path(__file__).resolve().parents[1] / "docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json"
    research.seed(json.loads(packet.read_text()))
    with research.application() as app:
        before = app.canonical_state()
        events = {kind: app.journal.records(kind) for kind in ("assertion", "question", "signal", "analysis")}
    source = capture(store)
    notes = notes_for(store)
    first = notes.save(command(source))
    notes.save(command(source, noteId=first["id"], baseRevision=1, text="My revised private draft"))
    with research.application() as app:
        assert app.canonical_state() == before
        assert {kind: app.journal.records(kind) for kind in events} == events


def test_legacy_version_without_capture_metadata_never_borrows_current_metadata(tmp_path):
    store = WorkbenchStore(tmp_path)
    old = capture(store)
    capture(store, title="Current title", author="Current author", body="New content")
    with store.connection() as conn:
        conn.execute("UPDATE source_document_versions_v2 SET raw_json='{}' WHERE id=?", (old["versionId"],))
    historical = notes_for(store).source(old["id"], old["versionId"])
    assert historical["title"] != "Current title"
    assert historical["author"] is None
    assert historical["publishedAt"] is None


@pytest.mark.parametrize("metadata", [
    {},
    {"capture_metadata": {"title": None, "author": None, "publisher": None},
     "article_metadata": {"published_at": None}},
])
def test_current_version_can_use_exact_current_row_metadata_and_save_meaningful_citation(tmp_path, metadata):
    store = WorkbenchStore(tmp_path)
    current = capture(store)
    with store.connection() as conn:
        conn.execute("UPDATE source_document_versions_v2 SET raw_json=? WHERE id=?",
                     (json.dumps(metadata), current["versionId"]))
    notes = notes_for(store)
    source = notes.source(current["id"], current["versionId"])
    assert source["currentVersion"] is True
    assert source["title"] == "Original title"
    assert source["sourceLabel"] == "Saved source"
    assert source["author"] == "Original author"
    assert source["publishedAt"] == "2025-01-02"
    saved = notes.save(command(current))
    assert saved["sources"][0]["title"] == "Original title"
    assert saved["sources"][0]["publishedAt"] == "2025-01-02"
    capture(store, title="New title", author="New author", published="2026-09-01", body="New version")
    historical = notes.source(current["id"], current["versionId"])
    assert historical["currentVersion"] is False
    assert historical["title"] == "Untitled source"
    assert historical["sourceLabel"] == "Local source"
    assert historical["author"] is None
    assert historical["publishedAt"] is None
    assert notes.get(saved["id"]) == saved


def test_unbound_or_incorrect_source_references_cannot_be_saved(tmp_path):
    store = WorkbenchStore(tmp_path)
    source = capture(store)
    other = capture(store, url="https://example.org/unrelated", body="Unrelated document.")
    notes = notes_for(store)
    for changes in ({"eventId": "unknown"}, {"versionId": "unknown"},
                    {"versionId": other["versionId"], "contentHash": other["contentHash"]},
                    {"contentHash": "0" * 64}):
        payload = command(source)
        payload["sources"][0].update(changes)
        with pytest.raises(ValueError):
            notes.save(payload)
    assert notes.list() == {"items": [], "total": 0}


@pytest.mark.parametrize("artifact,damage", [("original", "missing"), ("original", "tampered"),
                                           ("representation", "missing"), ("representation", "tampered")])
def test_unverifiable_historical_blobs_fail_explicitly_without_current_fallback(tmp_path, artifact, damage):
    store = WorkbenchStore(tmp_path)
    source = capture(store)
    notes = notes_for(store)
    saved = notes.save(command(source))
    capture(store, body="Current readable replacement")
    with store.connection() as conn:
        repo = store.repository(conn)
        blob = (repo.get_original(source["versionId"]) if artifact == "original" else
                repo.latest_clean_representation(source["documentId"], version_id=source["versionId"]))
    path = store.objects / blob.object_path
    if damage == "missing":
        path.unlink()
    else:
        path.write_bytes(b"Modified bytes")
    result = notes.source(source["id"], source["versionId"])
    assert result["bodyStatus"] == "missing"
    assert result["body"] is None
    assert result["bodyHash"] is None
    assert result["bodyError"]
    assert result["contentHash"] == source["contentHash"]
    with pytest.raises(ValueError):
        notes.save(command(source, noteId=saved["id"], baseRevision=1))
    assert notes.get(saved["id"]) == saved


def test_list_limits_latest_notes_to_100_not_100_revisions(tmp_path):
    store = WorkbenchStore(tmp_path)
    source = capture(store)
    notes = notes_for(store)
    saved = [notes.save(command(source, title=f"Note {i}")) for i in range(102)]
    latest = notes.save(command(source, noteId=saved[0]["id"], baseRevision=1, text="Latest edit"))
    result = notes.list()
    assert result["total"] == 102
    assert len(result["items"]) == 100
    assert result["items"][0] == latest
    assert len({item["id"] for item in result["items"]}) == 100


@pytest.mark.parametrize("changes", [
    {"commandId": "not-a-uuid"}, {"commandId": 1}, {"baseRevision": True}, {"baseRevision": "0"},
    {"baseRevision": -1}, {"baseRevision": 1}, {"noteId": ""}, {"title": ""}, {"title": " "},
    {"title": "t" * 201}, {"text": ""}, {"text": " "}, {"text": "t" * 30001},
    {"sources": []}, {"sources": [{}]}, {"sources": "invalid"}, {"modelUsed": True},
])
def test_save_input_is_strict_without_coercion(tmp_path, changes):
    store = WorkbenchStore(tmp_path)
    payload = command(capture(store), **changes)
    with pytest.raises(ValueError):
        notes_for(store).save(payload)
    assert notes_for(store).list()["total"] == 0


def test_source_input_bounds_and_extra_fields(tmp_path):
    store = WorkbenchStore(tmp_path)
    payload = command(capture(store))
    notes = notes_for(store)
    for source in ({**payload["sources"][0], "contentHash": "x" * 64},
                   {**payload["sources"][0], "documentId": "forged"},
                   {**payload["sources"][0], "eventId": 123},
                   {**payload["sources"][0], "representationId": 123},
                   {**payload["sources"][0], "representationId": ""},
                   {**payload["sources"][0], "representationHash": "x" * 64},
                   {**payload["sources"][0], "representationHash": 123}):
        with pytest.raises(ValueError):
            notes.save({**payload, "sources": [source]})
    with pytest.raises(ValueError):
        notes.save({**payload, "sources": payload["sources"] * 9})
    for missing in payload:
        with pytest.raises(ValueError):
            notes.save({k: v for k, v in payload.items() if k != missing})
    for missing in ("representationId", "representationHash"):
        source = {k: v for k, v in payload["sources"][0].items() if k != missing}
        with pytest.raises(ValueError):
            notes.save({**payload, "sources": [source]})


def reprocess(store, source):
    with store.connection() as conn:
        return store.repository(conn).store_clean_representation(
            document_id=source["documentId"], original_version_id=source["versionId"],
            cleaner_version="local-regression-cleaner-2", markdown="Reprocessed clean text for the same original.")


def test_citation_reopens_exact_first_representation_after_same_original_reprocessing(tmp_path):
    store = WorkbenchStore(tmp_path)
    first = capture(store)
    notes = notes_for(store)
    payload = command(first)
    saved = notes.save(payload)
    second = reprocess(store, first)
    latest = notes.source(first["id"], first["versionId"])
    assert latest["body"] == "Reprocessed clean text for the same original."
    assert latest["representationId"] == second.id
    assert latest["representationHash"] == second.representation_sha256
    assert latest["bodyHash"] == hashlib.sha256(latest["body"].encode()).hexdigest()
    assert latest["contentHash"] == first["contentHash"]
    assert latest["currentVersion"] is True
    assert latest["currentRepresentation"] is True
    citation = saved["sources"][0]
    assert citation["representationId"] == first["representationId"]
    assert citation["representationHash"] == first["representationHash"]
    reopened = notes_for(WorkbenchStore(tmp_path))
    pinned = reopened.source(citation["eventId"], citation["versionId"],
                             representation_id=citation["representationId"],
                             representation_hash=citation["representationHash"])
    assert pinned["body"] == "Original local source."
    assert pinned["bodyStatus"] == "available"
    assert pinned["currentVersion"] is True
    assert pinned["currentRepresentation"] is False
    assert pinned["representationId"] == first["representationId"]
    assert pinned["representationHash"] == pinned["bodyHash"] == first["bodyHash"]
    assert reopened.save(payload) == saved
    another = reopened.save(command(first))
    assert another["sources"][0]["representationId"] == first["representationId"]
    assert reopened.get(saved["id"]) == saved


def test_old_representation_does_not_reuse_current_rendering_scroll_position(tmp_path):
    store = WorkbenchStore(tmp_path)
    first = capture(store)
    second = reprocess(store, first)
    store.set_state(first["id"], {"read": True, "saved": True, "position": 420, "versionId": first["versionId"]})
    notes = notes_for(store)
    current = notes.source(first["id"], first["versionId"], representation_id=second.id,
                           representation_hash=second.representation_sha256)
    assert current["currentVersion"] is True
    assert current["currentRepresentation"] is True
    assert current["state"] == {"read": True, "saved": True, "position": 420}
    old = notes.source(first["id"], first["versionId"], representation_id=first["representationId"],
                       representation_hash=first["representationHash"])
    assert old["currentVersion"] is True
    assert old["currentRepresentation"] is False
    assert old["state"] == {"read": True, "saved": True, "position": 0}
    assert store.reader(first["id"])["state"]["position"] == 420
    capture(store, body="Another original version")
    historical = notes.source(first["id"], first["versionId"], representation_id=second.id,
                              representation_hash=second.representation_sha256)
    assert historical["currentVersion"] is False
    assert historical["currentRepresentation"] is True
    assert historical["state"]["position"] == 0


def test_wrong_representation_document_version_or_hash_cannot_be_cited(tmp_path):
    store = WorkbenchStore(tmp_path)
    first = capture(store)
    next_version = capture(store, body="New original content")
    unrelated = capture(store, url="https://example.org/unrelated", body="Unrelated content")
    notes = notes_for(store)
    for representation in (next_version, unrelated, {"representationId": "missing", "representationHash": "0" * 64},
                           {**first, "representationHash": "0" * 64}):
        payload = command(first)
        payload["sources"][0].update({key: representation[key] for key in ("representationId", "representationHash")})
        with pytest.raises(ValueError):
            notes.save(payload)
        result = notes.source(first["id"], first["versionId"],
                              representation_id=representation["representationId"],
                              representation_hash=representation["representationHash"])
        assert result["bodyStatus"] == "missing"
        assert result["body"] is None
    assert notes.list() == {"items": [], "total": 0}


@pytest.mark.parametrize("damage", ["missing", "tampered", "missing_record"])
def test_missing_or_unverifiable_pinned_representation_never_uses_latest(tmp_path, damage):
    store = WorkbenchStore(tmp_path)
    first = capture(store)
    notes = notes_for(store)
    saved = notes.save(command(first))
    reprocess(store, first)
    with store.connection() as conn:
        row = conn.execute("SELECT object_path FROM source_document_representations_v2 WHERE id=?",
                           (first["representationId"],)).fetchone()
        if damage == "missing_record":
            conn.execute("DELETE FROM source_passage_anchors_v2 WHERE representation_id=?", (first["representationId"],))
            conn.execute("DELETE FROM source_document_representations_v2 WHERE id=?", (first["representationId"],))
    if damage == "missing":
        (store.objects / row[0]).unlink()
    elif damage == "tampered":
        (store.objects / row[0]).write_bytes(b"Unverified replacement bytes")
    assert notes.source(first["id"], first["versionId"])["bodyStatus"] == "available"
    pinned = notes.source(first["id"], first["versionId"], representation_id=first["representationId"],
                          representation_hash=first["representationHash"])
    assert pinned["bodyStatus"] == "missing"
    assert pinned["body"] is None
    assert pinned["bodyHash"] is None
    assert pinned["currentRepresentation"] is False
    assert pinned["state"]["position"] == 0
    assert pinned["representationId"] == first["representationId"]
    assert pinned["representationHash"] == first["representationHash"]
    assert pinned["bodyError"]
    with pytest.raises(ValueError):
        notes.save(command(first, noteId=saved["id"], baseRevision=1))
    assert notes.get(saved["id"]) == saved


def test_legacy_citations_stay_read_only_and_unchanged(tmp_path):
    from getinfo.research_slice.journal import Journal
    from getinfo.utils import utc_now

    store = WorkbenchStore(tmp_path)
    source = capture(store)
    note = {"id": "note_" + uuid4().hex, "revision": 1, "title": "Legacy QA note", "text": "Old manual draft",
            "sources": [{"eventId": source["id"], **{key: source[key] for key in (
                "documentId", "versionId", "contentHash", "title", "sourceUrl", "publishedAt", "capturedAt")}}],
            "createdAt": "2026-01-03T00:00:00Z", "updatedAt": "2026-01-03T00:00:00Z",
            "authorType": "user", "status": "draft", "canonicalMutation": False, "modelUsed": False}
    with store.connection() as conn:
        journal = Journal(conn, "grounded", utc_now)
        journal.append("local_research_note_revision", note["id"] + ":1", {
            "note": note, "privacyScope": "private", "kind": "manual_user_authored_draft"})
        before = list(conn.execute("SELECT * FROM dossier_events ORDER BY sequence_no"))
    notes = notes_for(store)
    assert notes.get(note["id"]) == note
    assert notes.list() == {"items": [note], "total": 1}
    with pytest.raises(ValueError, match="read-only"):
        notes.save(command(source, noteId=note["id"], baseRevision=1))
    assert notes.get(note["id"]) == note
    with store.connection() as conn:
        assert list(conn.execute("SELECT * FROM dossier_events ORDER BY sequence_no")) == before


@pytest.mark.parametrize("pins", [
    {"representation_id": "source_representation_missing"}, {"representation_hash": "0" * 64},
    {"representation_id": 1, "representation_hash": "0" * 64},
    {"representation_id": "", "representation_hash": "0" * 64},
    {"representation_id": "source_representation_missing", "representation_hash": "invalid"},
])
def test_source_requires_strict_paired_representation_pins(tmp_path, pins):
    store = WorkbenchStore(tmp_path)
    source = capture(store)
    with pytest.raises(ValueError):
        notes_for(store).source(source["id"], source["versionId"], **pins)


def test_pinned_source_route_preserves_clean_text_and_rejects_partial_pins(tmp_path):
    from fastapi.testclient import TestClient
    from getinfo.workbench.app import create_workbench_app
    from getinfo.workbench.research_notes import install_routes

    app = create_workbench_app(tmp_path, start_worker=False)
    store = app.state.workbench
    source = capture(store)
    reprocess(store, source)
    install_routes(app, store)
    endpoint = BASE + f'/sources/{source["id"]}/versions/{source["versionId"]}'
    pins = {"representation_id": source["representationId"], "representation_hash": source["representationHash"]}
    with TestClient(app, base_url=ORIGIN) as client:
        assert client.get(endpoint).json()["body"] == "Reprocessed clean text for the same original."
        pinned = client.get(endpoint, params=pins)
        assert pinned.status_code == 200
        assert pinned.json()["body"] == "Original local source."
        assert pinned.json()["bodyHash"] == source["representationHash"]
        assert pinned.json()["currentVersion"] is True
        assert pinned.json()["currentRepresentation"] is False
        for invalid in ({"representation_id": source["representationId"]},
                        {"representation_hash": source["representationHash"]},
                        {**pins, "representation_hash": "invalid"}):
            assert client.get(endpoint, params=invalid).status_code == 409
        missing = client.get(endpoint, params={**pins, "representation_id": "missing"})
        assert missing.status_code == 200
        assert missing.json()["bodyStatus"] == "missing"
        assert missing.json()["body"] is None
        auth = {"Origin": ORIGIN, "X-Workbench-Token": client.get("/api/v1/workbench/session").json()["token"]}
        unpinned = command(source)
        del unpinned["sources"][0]["representationId"]
        del unpinned["sources"][0]["representationHash"]
        assert client.post(BASE + "/notes", headers=auth, json=unpinned).status_code == 409


def test_routes_are_opt_in_and_obey_existing_local_session_boundary(tmp_path):
    from fastapi.testclient import TestClient
    from getinfo.workbench.app import create_workbench_app
    from getinfo.workbench.research_notes import install_routes

    app = create_workbench_app(tmp_path, start_worker=False)
    with TestClient(app, base_url=ORIGIN) as client:
        assert client.get(BASE + "/capabilities").status_code == 404
    store = app.state.workbench
    source = capture(store)
    install_routes(app, store)
    with TestClient(app, base_url=ORIGIN) as client:
        assert client.get(BASE + "/capabilities").json() == {
            "enabled": True, "modelCalls": False, "collection": False, "canonicalWrites": False,
            "workspaceId": hashlib.sha256(str(store.root.resolve()).encode()).hexdigest()[:24]}
        payload = command(source)
        assert client.post(BASE + "/notes", json=payload).status_code == 403
        token = client.get("/api/v1/workbench/session").json()["token"]
        auth = {"Origin": ORIGIN, "X-Workbench-Token": token}
        for headers in ({"Origin": ORIGIN}, {"X-Workbench-Token": token},
                        {**auth, "Origin": "https://evil.example"}, {**auth, "Sec-Fetch-Site": "cross-site"}):
            assert client.post(BASE + "/notes", headers=headers, json=payload).status_code == 403
        client.cookies.clear()
        assert client.post(BASE + "/notes", headers=auth, json=payload).status_code == 403
        client.get("/api/v1/workbench/session")
        response = client.post(BASE + "/notes", headers=auth, json=payload)
        assert response.status_code == 200
        saved = response.json()
        assert client.get(BASE + "/notes").json() == {"items": [saved], "total": 1}
        assert client.get(BASE + "/notes/" + saved["id"] + "?revision=1").json() == saved
        assert client.get(BASE + "/notes/" + saved["id"] + "?revision=2").status_code == 404
        assert client.get(BASE + "/notes/missing").status_code == 404
        assert client.post(BASE + "/notes", headers=auth, json={**payload, "text": "Changed"}).status_code == 409
        assert client.post(BASE + "/notes", headers=auth, json={**payload, "extra": True}).status_code == 409
        endpoint = BASE + f'/sources/{source["id"]}/versions/{source["versionId"]}'
        assert client.get(endpoint).json()["body"] == "Original local source."
        assert client.get(endpoint, headers={"Origin": "https://evil.example"}).status_code == 403
        assert client.get(BASE + f'/sources/{source["id"]}/versions/missing').status_code == 404
        assert client.get(BASE + f'/sources/missing/versions/{source["versionId"]}').status_code == 404
        assert client.get("/api/v1/workbench/jobs").json()["items"] == []


def test_capabilities_identify_only_same_workspace_without_persisting_or_exposing_paths(tmp_path):
    from fastapi.testclient import TestClient
    from getinfo.workbench.app import create_workbench_app
    from getinfo.workbench.research_notes import install_routes

    identities = []
    for root in (tmp_path / "first", tmp_path / "first", tmp_path / "second"):
        app = create_workbench_app(root, start_worker=False)
        store = app.state.workbench
        install_routes(app, store)
        with TestClient(app, base_url=ORIGIN) as client:
            with store.connection() as conn:
                before = list(conn.iterdump())
            response = client.get(BASE + "/capabilities")
            assert response.status_code == 200
            capabilities = response.json()
            identity = capabilities["workspaceId"]
            assert re.fullmatch(r"[0-9a-f]{24}", identity)
            assert identity == hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:24]
            assert str(root.resolve()) not in response.text
            assert set(capabilities) == {"enabled", "modelCalls", "collection", "canonicalWrites", "workspaceId"}
            assert client.get(BASE + "/capabilities").json() == capabilities
            with store.connection() as conn:
                assert list(conn.iterdump()) == before
            identities.append(identity)
    assert identities[0] == identities[1]
    assert identities[0] != identities[2]


def test_module_import_and_local_save_need_no_runtime_or_network_modules(tmp_path):
    script = """
import importlib.abc
import sys
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
sys.path.insert(0, str(Path.cwd() / 'src'))
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.startswith(('getinfo.runtime', 'getinfo.discovery', 'getinfo.collectors',
                                'getinfo.workbench.network', 'openai', 'codex_sdk', 'httpx')):
            raise AssertionError('Unexpected dependency: ' + fullname)
sys.meta_path.insert(0, Block())
from getinfo.workbench.research_notes import ResearchNotes
from getinfo.workbench.store import WorkbenchStore
store = WorkbenchStore(Path(sys.argv[1]))
notes = ResearchNotes(store)
assert notes.list() == {'items': [], 'total': 0}
event = store.save_article(SimpleNamespace(url='https://example.org/local', title='Saved locally',
    author=None, published_at=None, body='Source body', payload=b'Source body',
    content_type='text/markdown', source_label='Local'))
source = notes.source(event['id'], store.reader(event['id'])['versionId'])
saved = notes.save({'commandId': str(uuid4()), 'noteId': None, 'baseRevision': 0,
    'title': 'Manual note', 'text': 'My draft', 'sources': [{'eventId': source['id'],
    'versionId': source['versionId'], 'contentHash': source['contentHash'],
    'representationId': source['representationId'], 'representationHash': source['representationHash']}]})
assert notes.get(saved['id']) == saved
"""
    result = subprocess.run([sys.executable, "-c", script, str(tmp_path)], capture_output=True, text=True,
                            cwd=Path(__file__).resolve().parents[1], timeout=30)
    assert result.returncode == 0, result.stderr
