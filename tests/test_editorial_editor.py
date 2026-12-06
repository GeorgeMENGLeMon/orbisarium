import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from getinfo.workbench import reading_stream
from getinfo.workbench.app import create_workbench_app
from getinfo.workbench.editorial_editor import install_editorial_routes
from tests.test_reading_stream_demo import edition  # noqa: F401


def test_install_rejects_wrong_workspace_before_connecting(tmp_path):
    store = SimpleNamespace(root=tmp_path, connection=lambda: pytest.fail("Unexpected database access"))
    with pytest.raises(ValueError, match="isolated reading-stream workspace"):
        install_editorial_routes(FastAPI(), SimpleNamespace(store=store), "/reader")


@pytest.fixture
def editor(edition):
    _, store, records, _ = edition

    def open_editor():
        stream = reading_stream.ReadingStream(store, records)
        app = FastAPI()
        install_editorial_routes(app, stream, "/reader")
        return TestClient(app), stream

    return open_editor


def ref(item):
    return {"itemId": item["id"], "versionId": item["versionId"]}


@pytest.mark.parametrize("kind", ["report", "idea"])
def test_saved_copy_survives_restart_without_changing_edition(editor, edition, kind):
    client, stream = editor()
    published = json.dumps(stream.view(), ensure_ascii=False)
    item = stream.by_id["editorial-" + kind]
    original_records = reading_stream.EDITORIAL.read_bytes()
    page = ref(item)
    assert client.post("/reader/editorial/read", json=page).json() == {
        **page, "revision": 0, "sections": item["sections"]}
    revised = [{**s, "heading": "My heading", "body": "My reading\nSecond line."} for s in item["sections"]]
    write = {**page, "baseRevision": 0, "sections": revised}
    response = client.post("/reader/editorial/save", json=write)
    assert response.status_code == 200, response.text
    saved = {**page, "revision": 1, "sections": revised}
    assert response.json() == saved
    reopened, fresh = editor()
    assert reopened.post("/reader/editorial/read", json=page).json() == saved
    assert json.dumps(fresh.view(), ensure_ascii=False) == published
    assert reading_stream.EDITORIAL.read_bytes() == original_records
    # A new published base starts its own local history.
    edition[2][0 if kind == "report" else 1]["sections"][0]["body"] += " Updated."
    newer, fresh = editor()
    assert newer.post("/reader/editorial/read", json=page).status_code == 409
    assert newer.post("/reader/editorial/read", json=ref(fresh.by_id[item["id"]])).json()["revision"] == 0


def test_simultaneous_saves_have_one_winner(editor):
    client, stream = editor()
    item = stream.by_id["editorial-report"]
    page = ref(item)

    def save(text):
        return client.post("/reader/editorial/save", json={**page, "baseRevision": 0,
            "sections": [{**s, "body": text} for s in item["sections"]]})

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(save, ["Draft A", "Draft B"]))
    assert sorted(r.status_code for r in results) == [200, 409]
    assert client.post("/reader/editorial/read", json=page).json() == next(r.json() for r in results if r.is_success)


def test_rejects_non_editorial_version_structure_and_citation_changes(editor):
    client, stream = editor()
    item = stream.by_id["editorial-idea"]
    page = ref(item)
    section = item["sections"][0]
    write = {**page, "baseRevision": 0, "sections": [section]}
    for kind in ("original", "paper"):
        source = next(i for i in stream.items if i["kind"] == kind)
        assert client.post("/reader/editorial/save", json={**write, **ref(source)}).status_code == 403
        assert client.post("/reader/editorial/read", json=ref(source)).status_code == 403
    for delta, status in [
        ({"itemId": "unknown"}, 404), ({"versionId": "different"}, 409), ({"baseRevision": "0"}, 422),
        ({"citations": []}, 422), ({"sections": [{**section, "quote": "fake"}]}, 422),
        ({"sections": []}, 422), ({"sections": [section, section]}, 422),
        ({"sections": [{**section, "id": "s5"}]}, 422), ({"sections": [{**section, "body": " "}]}, 422),
    ]:
        assert client.post("/reader/editorial/save", json={**write, **delta}).status_code == status
    assert client.post("/reader/editorial/read", json=page).json()["revision"] == 0


def test_both_endpoints_require_exact_authenticated_reader_post(edition):
    root, _, _, _ = edition
    base = "http://127.0.0.1"
    with TestClient(create_workbench_app(root, reading_stream_demo=True, start_worker=False), base_url=base) as client:
        item = next(i for i in client.get(reading_stream.PREFIX).json()["items"] if i["kind"] == "idea")
        token = client.get("/api/v1/workbench/session").json()["token"]
        auth = {"origin": base, "x-workbench-token": token}
        for operation, payload in [("read", ref(item)), ("save", {**ref(item), "baseRevision":0,
                "sections":[{**s, "body":"Private text"} for s in item["sections"]]})]:
            url = reading_stream.PREFIX + "/editorial/" + operation
            for headers in [{"origin":base}, {"x-workbench-token":token}, {**auth,"origin":"https://example.org"},
                            {**auth,"sec-fetch-site":"cross-site"}]:
                assert client.post(url, json=payload, headers=headers).status_code == 403
            assert client.get(url, headers=auth).status_code == 403
            assert client.post(url+"/other", json=payload, headers=auth).status_code == 403
            client.cookies.clear()
            assert client.post(url, json=payload, headers=auth).status_code == 403
            client.get("/api/v1/workbench/session")
        result = client.post(reading_stream.PREFIX + "/editorial/read", json=ref(item), headers=auth)
        assert result.json()["revision"] == 0 and result.headers["cache-control"] == "no-store"
