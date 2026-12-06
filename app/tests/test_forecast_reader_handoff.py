import json
import os
import socket
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from getinfo.workbench.app import create_workbench_app
from getinfo.workbench.ingest import Article
from getinfo.workbench.store import WorkbenchStore


BASE = "/api/v1/workbench"
RUNS = BASE + "/investigations"
ORIGIN = "http://127.0.0.1:5248"
DEMO = Path("Library/Application Support/Orbisarium/Demos/forecast-reader-v1")


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path.resolve()))
    return Path.home() / DEMO


@pytest.fixture
def sources(root):
    store = WorkbenchStore(root)
    rows = []
    for key in ("agent", "initial", "revision"):
        quote = f"The {key} source says this."
        body = "Before. " + quote + " After."
        result = store.save_article(Article(f"https://example.test/{key}", key, body,
                                            body.encode(), "text/markdown"))
        item = store.reader(result["id"])
        rows.append(dict(key=key, eventId=item["id"], documentId=item["documentId"],
                         versionId=item["versionId"], title=item["title"], quote=quote))
    manifest(root, rows)
    return rows


def manifest(root, rows):
    (root / "forecast-demo.json").write_text(json.dumps({"schema": 1, "sources": rows}))


def demo(root, **options):
    return create_workbench_app(root, **{"forecast_demo": True, "start_worker": False, **options})


def session(client):
    token = client.get(BASE + "/session").json()["token"]
    return {"origin": str(client.base_url).rstrip("/"), "x-workbench-token": token}


def test_only_exact_prepared_root_before_any_store_access(root, tmp_path, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("store opened before validating workspace and options")
    monkeypatch.setattr("getinfo.workbench.app.WorkbenchStore", unexpected)
    for path in (tmp_path / ".local/share/getinformation/workbench",
                 tmp_path / "output/local-workpad/user-workspace", tmp_path / "other" / DEMO.name):
        path.mkdir(parents=True)
        manifest(path, [])
        with pytest.raises(ValueError):
            demo(path)
    with pytest.raises(ValueError):
        demo(root)
    assert not root.exists()
    root.mkdir(parents=True)
    manifest(root, [])
    with pytest.raises(ValueError):
        demo(root)
    assert not (root / "data").exists()


@pytest.mark.parametrize("options", [
    {"start_worker": True}, {"public_collection": True}, {"discovery_read_only": True},
    {"discovery_worker_python": "/should/not/run"}, {"local_workpad": True},
    {"research_services": {}},
])
def test_incompatible_modes_rejected(root, sources, options, monkeypatch):
    monkeypatch.setattr("getinfo.workbench.app.WorkbenchStore",
                        lambda *a: pytest.fail("opened workspace in conflicting mode"))
    with pytest.raises(ValueError):
        demo(root, **options)


@pytest.mark.parametrize("target", ["root", "data", "database", "manifest", "hardlinked_db"])
def test_linked_workspace_rejected(root, sources, tmp_path, target):
    path = {"root": root, "data": root / "data", "manifest": root / "forecast-demo.json",
            "database": root / "data/runtime.sqlite",
            "hardlinked_db": root / "data/runtime.sqlite"}[target]
    moved = path.rename(tmp_path / "other-workspace-object")
    if target == "hardlinked_db":
        os.link(moved, path)
    else:
        path.symlink_to(moved)
    with pytest.raises(ValueError):
        demo(root)


@pytest.mark.parametrize("damage", ["missing", "empty", "same-key", "same-version", "blank-quote", "schema"])
def test_bad_manifest_rejected(root, sources, damage):
    path = root / "forecast-demo.json"
    if damage == "missing":
        path.unlink()
    elif damage == "schema":
        path.write_text(json.dumps({"schema": True, "sources": sources}))
    else:
        if damage == "empty":
            sources.clear()
        elif damage == "same-key":
            sources[1]["key"] = sources[0]["key"]
        elif damage == "same-version":
            sources[1]["versionId"] = sources[0]["versionId"]
        else:
            sources[0]["quote"] = " "
        manifest(root, sources)
    with pytest.raises(ValueError):
        demo(root)


def test_handoff_persists_without_jobs_network_or_workers(root, sources, monkeypatch):
    def forbidden(*a, **kw):
        pytest.fail("demo tried to open a network connection or operate a job worker")
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr("getinfo.workbench.app.JobRunner", forbidden)
    monkeypatch.setattr(WorkbenchStore, "recover_jobs", forbidden)
    version = sources[0]["versionId"]
    with TestClient(demo(root), base_url=ORIGIN) as client:
        caps = client.get(RUNS + "/capabilities").json()
        assert caps["readerHandoff"] is True and caps["enabled"] is False
        assert client.get(RUNS + "/unknown").status_code == 404
        created = client.post(RUNS, json={"documentVersionId": version}, headers=session(client))
        assert created.status_code == 201
        record = created.json()
        assert record["documentVersionId"] == version and record["status"] == "ready_no_model"
        assert record["citationSelection"] == "manual"
        assert record["citations"] == [{k: v for k, v in row.items() if k != "key"} for row in sources]
        assert client.get(RUNS + "/" + record["id"]).json() == record
        assert client.get(BASE + "/jobs").json()["items"] == []
    with TestClient(demo(root), base_url=ORIGIN) as reopened:
        assert reopened.get(RUNS + "/" + record["id"]).json() == record
        assert reopened.get(BASE + "/jobs").json()["items"] == []


def test_demo_cookie_coexists_with_normal_session_and_is_required(root, sources, tmp_path):
    normal = create_workbench_app(tmp_path / "ordinary-fixture", start_worker=False)
    with TestClient(normal, base_url="http://127.0.0.1:5186") as ordinary, TestClient(
        demo(root), base_url=ORIGIN
    ) as client:
        regular = session(ordinary)
        client.cookies.update(ordinary.cookies)
        auth = session(client)
        assert client.cookies["workbench_session"] == regular["x-workbench-token"]
        assert client.cookies["forecast_demo_session"] == auth["x-workbench-token"]
        payload = {"documentVersionId": sources[0]["versionId"]}
        for headers in ({}, {**auth, "origin": regular["origin"]},
                        {**auth, "sec-fetch-site": "cross-site"},
                        {**auth, "x-workbench-token": regular["x-workbench-token"]}):
            assert client.post(RUNS, json=payload, headers=headers).status_code == 403
        ordinary.cookies.update(client.cookies)
        assert ordinary.post(RUNS, headers=regular, json={"question": "Session still works"}).status_code == 503
        client.cookies.delete("forecast_demo_session")
        client.cookies.set("workbench_session", auth["x-workbench-token"], domain="127.0.0.1", path="/api/v1")
        assert client.post(RUNS, json=payload, headers=auth).status_code == 403


def test_demo_accepts_only_the_reader_command(root, sources):
    with TestClient(demo(root), base_url=ORIGIN) as client:
        auth = session(client)
        for payload in ({}, {"documentVersionId": 1}, {"documentVersionId": ["bad"]},
                        {"documentVersionId": " "}, {"question": "Run native discovery"},
                        {"documentVersionId": sources[0]["versionId"], "approve": True}):
            assert client.post(RUNS, headers=auth, json=payload).status_code == 422
        status = client.post(RUNS, headers=auth, json={"documentVersionId": "unapproved"}).status_code
        assert status == 403
        for path in ("/imports", "/refresh", "/jobs/id/retry", "/collection/refresh",
                     "/investigations/id/cancel", "/research-proposals/p/decision", "/workpad/notes"):
            assert client.post(BASE + path, headers=auth, json={}).status_code == 403
        assert client.get(BASE + "/jobs").json()["items"] == []


@pytest.mark.parametrize(("damage", "expected"), [
    ("deleted-event", 410), ("deleted-original", 410), ("changed-version", 409),
    ("corrupt-original", 409), ("corrupt-reader", 409), ("reprocessed", 409),
    ("manifest-requoted", 409), ("manifest-removed", 410),
])
def test_existing_handoff_revalidates_all_three_bindings(root, sources, damage, expected):
    version = sources[0]["versionId"]
    other = sources[2]
    app = demo(root)
    store = app.state.workbench
    with TestClient(app, base_url=ORIGIN) as client:
        auth = session(client)
        payload = {"documentVersionId": version}
        saved = client.post(RUNS, json=payload, headers=auth).json()
        with store.connection() as conn:
            repo = store.repository(conn)
            original = repo.get_original(other["versionId"])
            rep = repo.latest_clean_representation(other["documentId"], version_id=original.id)
            if damage == "deleted-event":
                conn.execute("DELETE FROM wb_items WHERE id=?", (other["eventId"],))
            elif damage == "changed-version":
                conn.execute("UPDATE wb_items SET version_id=? WHERE id=?", (version, other["eventId"]))
            elif damage == "deleted-original":
                (store.objects / original.object_path).unlink()
            elif damage == "corrupt-original":
                (store.objects / original.object_path).write_bytes(b"not the checked original")
            elif damage == "corrupt-reader":
                (store.objects / rep.object_path).write_text(other["quote"])
            elif damage == "reprocessed":
                repo.store_clean_representation(document_id=other["documentId"], original_version_id=original.id,
                                                markdown=other["quote"] + " New body.", cleaner_version="next")
                conn.execute("UPDATE source_document_representations_v2 SET created_at='2000' WHERE id=?", (rep.id,))
            elif damage == "manifest-requoted":
                other["quote"] = "After."
                manifest(root, sources)
            else:
                (root / "forecast-demo.json").unlink()
        result = client.get(RUNS + "/" + saved["id"])
        assert result.status_code == expected and "citations" not in result.json()
        if damage != "reprocessed":
            assert client.post(RUNS, json=payload, headers=auth).status_code == expected
    if damage in ("reprocessed", "manifest-requoted"):
        with TestClient(demo(root), base_url=ORIGIN) as reopened:
            assert reopened.get(RUNS + "/" + saved["id"]).status_code == 409


@pytest.mark.parametrize("quote", ["The agent source says this.", "."])
def test_quote_must_resolve_to_one_passage_in_its_own_reader_body(root, sources, quote):
    sources[1]["quote"] = quote
    manifest(root, sources)
    with TestClient(demo(root), base_url=ORIGIN) as client:
        result = client.post(RUNS, json={"documentVersionId": sources[0]["versionId"]}, headers=session(client))
        assert result.status_code == 409
        assert "quote" in result.json()["error"]["message"].lower()
        assert client.get(BASE + "/jobs").json()["items"] == []


@pytest.mark.parametrize("redirect", [False, True])
def test_moved_database_never_recreated_or_followed(root, sources, tmp_path, redirect):
    with TestClient(demo(root), base_url=ORIGIN) as client:
        auth = session(client)
        db = root / "data/runtime.sqlite"
        moved = db.rename(tmp_path / "moved.sqlite")
        if redirect:
            db.symlink_to(moved)
        before = moved.read_bytes()
        for response in (client.get(BASE + "/timeline"),
                         client.post(RUNS, headers=auth, json={"documentVersionId": sources[0]["versionId"]})):
            assert response.status_code == (409 if redirect else 410)
        assert moved.read_bytes() == before
        assert db.is_symlink() if redirect else not db.exists()
