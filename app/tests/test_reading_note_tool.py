import json
from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from getinfo.workbench.app import create_workbench_app
from getinfo.workbench.reading_stream import PREFIX
from getinfo.workbench.reading_note_tool import _excerpt
from tests.test_reading_stream_demo import edition  # noqa: F401


BASE = "http://127.0.0.1:5251"
CREATE = PREFIX + "/tools/note"


def reader(root):
    return TestClient(create_workbench_app(root, reading_stream_demo=True, start_worker=False), base_url=BASE)


def session(client):
    return {"origin": BASE, "x-workbench-token": client.get("/api/v1/workbench/session").json()["token"]}


def selection(rows):
    def ref(row):
        return {"itemId": row["eventId"], "versionId": row["versionId"]}
    return {"requestId": str(uuid4()), "active": ref(rows[0]), "other": ref(rows[1])}


def test_separate_documents_retry_and_restart(edition):
    root, store, _, rows = edition
    selected = selection(rows)
    with reader(root) as client:
        auth = session(client)
        before = client.get(PREFIX).json()
        def create(payload):
            return client.post(CREATE, headers=auth, json=payload)
        response = create(selected)
        assert response.status_code == 200, response.text
        note = response.json()
        assert note["kind"] == "reading_extract" and note["creationMode"] == "local_excerpt"
        assert note["modelUsed"] is False and datetime.fromisoformat(note["createdAt"]).utcoffset() == timedelta(0)
        assert len(note["excerpts"]) == 2
        for excerpt, row in zip(note["excerpts"], rows[:2], strict=True):
            assert excerpt == {"itemId": row["eventId"], "versionId": row["versionId"], "title": row["title"],
                               "sectionId": "s1", "heading": "正文", "quote": row["sections"][0]["body"]}
        assert create(selected).json() == note
        assert create({**selected, "active": selected["other"], "other": selected["active"]}).status_code == 409
        second = create({**selected, "requestId": str(uuid4())}).json()
        assert second["id"] != note["id"]
        assert client.get(PREFIX).json() == before
    with reader(root) as client:
        headers = session(client)
        del headers["origin"]  # same-origin browser GET need not send Origin
        for doc in (note, second):
            result = client.get(PREFIX + "/notes/" + doc["id"], headers=headers)
            assert result.status_code == 200 and result.json() == doc
            assert result.headers["cache-control"] == "no-store"
        assert client.post(CREATE, headers={**headers, "origin": BASE}, json=selected).json() == note
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM wb_stream_note").fetchone()[0] == 2


def test_invalid_inputs_never_write_partial_note(edition):
    root, store, _, rows = edition
    valid = selection(rows)
    with reader(root) as client:
        headers = session(client)
        for change, status in [
            ({"active": {**valid["active"], "versionId": "changed"}}, 409),
            ({"other": {**valid["other"], "itemId": "unknown"}}, 404),
            ({"other": {**valid["other"], "versionId": "changed"}}, 409),
            ({"other": valid["active"]}, 422), ({"other": None}, 422),
            ({"active": {**valid["active"], "body": "injected"}}, 422),
            ({"requestId": "not a UUID"}, 422), ({"open": rows[2:]}, 422),
        ]:
            assert client.post(CREATE, headers=headers, json={**valid, **change}).status_code == status
        assert client.post(CREATE, headers=headers, json={"requestId": valid["requestId"], "active": valid["active"]}).status_code == 422
    with store.connection() as db:
        assert db.execute("SELECT count(*) FROM wb_stream_note").fetchone()[0] == 0


def test_only_authenticated_local_session_can_reopen(edition):
    root, _, _, rows = edition
    with reader(root) as client:
        auth = session(client)
        payload = selection(rows)
        assert client.post(CREATE, json=payload).status_code == 403
        doc = client.post(CREATE, headers=auth, json=payload).json()
        path = PREFIX + "/notes/" + doc["id"]
        for denied in [{}, {"origin": BASE}, {"sec-fetch-site": "none", "sec-fetch-mode": "navigate"},
                       {**auth, "x-workbench-token": "invalid"}, {**auth, "origin": "https://other.example"},
                       {**auth, "sec-fetch-site": "cross-site"}]:
            result = client.get(path, headers=denied)
            assert result.status_code == 403 and doc["title"] not in result.text
        assert client.get(PREFIX + "/notes/" + str(uuid4()), headers=auth).status_code == 404
        assert client.get(PREFIX + "/notes", headers=auth).status_code != 200
        client.cookies.clear()
        assert client.get(path, headers=auth).status_code == 403
        client.cookies.set("reading_stream_session", "forged")
        assert client.get(path, headers={**auth, "x-workbench-token": "forged"}).status_code == 403


def test_no_daily_store_registration(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    app = create_workbench_app(tmp_path / "everyday", start_worker=False)
    assert CREATE not in {r.path for r in app.routes}
    assert PREFIX + "/notes/{note_id}" not in {r.path for r in app.routes}
    with app.state.workbench.connection() as db:
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='wb_stream_note'").fetchone()


def test_only_selected_versions_and_no_drafts_enter_document(edition, monkeypatch):
    from getinfo.workbench import reading_note_tool
    root, _, _, rows = edition
    refs = selection(rows)
    allowed = {rows[0]["eventId"], rows[1]["eventId"]}
    class SelectedOnly(dict):
        def __getitem__(self, item_id):
            assert item_id in allowed
            return super().__getitem__(item_id)
        def get(self, item_id):
            return self[item_id]
        def values(self):
            pytest.fail("Note creation must not scan the catalog")
        def __iter__(self):
            pytest.fail("Note creation must not enumerate the catalog")
    install = reading_note_tool.install_note_tool
    def selected_catalog(app, stream, prefix):
        install(app, stream, prefix)
        stream.by_id = SelectedOnly(stream.by_id)
    monkeypatch.setattr(reading_note_tool, "install_note_tool", selected_catalog)
    with reader(root) as client:
        auth = session(client)
        assert client.post(PREFIX + "/actions", headers=auth, json={
            "type": "note", **refs["active"], "value": "Unrelated private question"}).status_code == 200
        result = client.post(CREATE, headers=auth, json=refs)
        assert result.status_code == 200 and "Unrelated private question" not in result.text
        assert rows[2]["versionId"] not in result.text


def test_reopen_preserves_citation_when_original_leaves_edition(edition):
    root, _, _, rows = edition
    refs = selection(rows[1:])
    with reader(root) as client:
        doc = client.post(CREATE, json=refs, headers=session(client)).json()
    manifest = root / "stream-sources.json"
    data = json.loads(manifest.read_text())
    data["sources"] = [s for s in data["sources"] if s["key"] != "mit"]
    manifest.write_text(json.dumps(data))
    with reader(root) as client:
        auth = session(client)
        assert client.get(PREFIX + "/notes/" + doc["id"], headers=auth).json() == doc
        assert doc["excerpts"][1]["versionId"] == rows[2]["versionId"]
        assert client.post(CREATE, json={**refs, "requestId": str(uuid4())}, headers=auth).status_code == 404


@pytest.mark.parametrize("paragraph,expected", [
    ("A complete sentence. " + "unbroken" * 45, "A complete sentence."),
    ("第一句话。第二句话！" + "中文" * 200, "第一句话。第二句话！"),
    ("lead " + "word " * 79, "lead " + " ".join(["word"] * 63)),
], ids=["sentence", "chinese-sentence", "word"])
def test_unique_literal_paragraph_and_readable_boundaries(paragraph, expected):
    body = "Repeated.\n\nRepeated.\n\n" + paragraph
    item = dict(id="article", versionId="v1", title="Source", sections=[
        dict(id="s1", heading="Not body text", body="```\ncode is not a paragraph\n```"),
        dict(id="s2", heading="Results", body=body)])
    result = _excerpt(item)
    assert result["sectionId"] == "s2" and result["quote"] == expected and body.count(expected) == 1
    item["sections"] = item["sections"][:1]
    with pytest.raises(HTTPException) as exc:
        _excerpt(item)
    assert exc.value.status_code == 422
