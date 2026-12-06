"""Local Reader passage ownership and source-coordinate regression tests."""
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from getinfo.workbench import reading_stream as stream
from getinfo.workbench.app import create_workbench_app
from getinfo.workbench.ingest import Article
from getinfo.workbench.store import WorkbenchStore
from getinfo.workbench.stream_highlights import install_stream_highlights

TEXT = "前😀 repeat repeat"


@pytest.fixture
def edition(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path.resolve()))
    store = WorkbenchStore(stream.workspace_path())
    rows = []
    for key in ("openai", "azure"):
        body = f"# {key}\n\n{TEXT}\n\n## Again\n\n{TEXT}"
        url = f"https://example.test/{key}"
        entry = store.reader(store.save_article(Article(url, key, body, body.encode(), "text/plain"))["id"])
        rows.append(dict(key=key, eventId=entry["id"], kind="original", publisher=key,
                         author=None, sections=stream.split_source_sections(entry["body"]),
                         **{k: entry[k] for k in ("versionId", "documentId", "bodyHash", "publishedAt", "title")}))
    (store.root / "stream-sources.json").write_text(json.dumps(dict(schema=1, sources=rows)))
    editorial = [dict(kind="idea", title="Notes", publishedAt=None, sources=[dict(key="openai",
        versionId=rows[0]["versionId"], quote="openai", label="source")],
        sections=[dict(heading="One", body=TEXT), dict(heading="Two", body=TEXT)])]
    path = tmp_path / "edition.json"
    path.write_text(json.dumps(editorial))
    monkeypatch.setattr(stream, "EDITORIAL", path)
    def reopen():
        app = FastAPI()
        reader = stream.ReadingStream(store, editorial)
        install_stream_highlights(app, reader, stream.PREFIX)
        return TestClient(app), reader
    return reopen


def command(client, item, op, **fields):
    return client.post(stream.PREFIX + "/highlights", json=dict(op=op, itemId=item["id"],
                       versionId=item["versionId"], **fields))


def anchor(**changes):
    return dict(dict(sectionId="s2", blockId="line:1", startOffset=11, endOffset=17, quoteText="repeat",
                     blockHash=hashlib.sha256(TEXT.encode()).hexdigest()), **changes)


def test_demo_boundary_and_stale_saved_excerpt(edition):
    _, reader = edition()
    item = reader.items[0]
    base = "http://127.0.0.1:8177"
    path = stream.PREFIX + "/highlights"
    with TestClient(create_workbench_app(reader.store.root, reading_stream_demo=True, start_worker=False),
                    base_url=base) as client:
        assert client.get(path).status_code == 403
        assert command(client, item, "list").status_code == 403
        token = client.get("/api/v1/workbench/session").json()["token"]
        client.headers.update({"origin":"https://elsewhere.test", "x-workbench-token":token})
        assert command(client, item, "list").status_code == 403
        client.headers.update({"origin":base})
        assert client.get("/api/v1/workbench/events/"+item["id"]+"/annotations").status_code == 403
        row, = command(client, item, "create", **anchor()).json()
        assert command(client, item, "update", id=row["id"], expectedNote=None, note="private").json()[0]["note"] == "private"
        with reader.store.connection() as db:
            db.execute("UPDATE wb_annotations SET version_id='previous-version' WHERE id=?", (row["id"],))
        stale, = command(client, item, "list").json()
        assert stale["stale"] and stale["blockText"] is None
        assert (stale["note"], stale["quoteText"]) == ("private", "repeat")
        assert command(client, item, "delete", id=row["id"], expectedNote="private").status_code == 404
        assert row["id"] not in client.get(stream.PREFIX).text
        client.cookies.clear()
        assert command(client, item, "list").status_code == 403


@pytest.mark.parametrize("kind", ["original", "idea"])
def test_repeat_second_section_second_occurrence_roundtrip(edition, kind):
    client, reader = edition()
    item = next(i for i in reader.items if i["kind"] == kind)
    assert command(client, item, "list").json() == []
    result = command(client, item, "create", **anchor())
    assert result.status_code == 200, result.text
    row, = result.json()
    assert (row["sectionId"], row["blockId"], row["startOffset"], row["blockText"]) == ("s2", "line:1", 11, TEXT)
    if kind == "original":
        saved, = reader.store.annotations(item["id"])["active"]
        assert (saved["blockId"], saved["startOffset"], saved["id"]) == ("line:7", 11, row["id"])
    for previous, note in ((None, "first note"), ("first note", "updated note"), ("updated note", None)):
        assert command(client, item, "update", id=row["id"], expectedNote=previous, note=note).json()[0]["note"] == note
    client, _ = edition()
    assert command(client, item, "list").json() == [row]
    other = next(i for i in reader.items if i["id"] != item["id"])
    assert command(client, other, "delete", id=row["id"], expectedNote=None).status_code == 404
    assert command(client, item, "delete", id=row["id"], expectedNote=None).json() == []


@pytest.mark.parametrize("kind", ["original", "idea"])
def test_competing_note_writers_and_stale_delete(edition, kind):
    a, reader = edition()
    b, _ = edition()
    item = next(i for i in reader.items if i["kind"] == kind)
    row, = command(a, item, "create", **anchor()).json()
    gate = Barrier(2)

    def submit(client, note):
        gate.wait(timeout=5)
        return command(client, item, "update", id=row["id"], expectedNote=None, note=note).status_code

    with ThreadPoolExecutor(2) as pool:
        outcomes = [pool.submit(submit, client, note) for client, note in ((a, "one"), (b, "two"))]
        assert sorted(f.result() for f in outcomes) == [200, 409]
    winner = command(a, item, "list").json()[0]["note"]
    assert winner in ("one", "two")
    assert command(b, item, "delete", id=row["id"]).status_code == 422
    assert command(b, item, "update", id=row["id"], note="blind overwrite").status_code == 422
    assert command(b, item, "delete", id=row["id"], expectedNote=None).status_code == 409
    if kind == "original":
        reader.store.update_annotation(row["id"], {"note":"formal editor"})
        assert command(a, item, "update", id=row["id"], expectedNote=winner, note="stale").status_code == 409
        assert command(b, item, "delete", id=row["id"], expectedNote=winner).status_code == 409
        winner = "formal editor"
    assert command(a, item, "list").json()[0]["note"] == winner
    assert command(a, item, "delete", id=row["id"], expectedNote=winner).json() == []


@pytest.mark.parametrize("kind", ["original", "idea"])
def test_mismatches_never_guess(edition, kind):
    client, reader = edition()
    item = next(i for i in reader.items if i["kind"] == kind)
    for changes in [dict(quoteText="absent"), dict(startOffset=2), dict(endOffset=18),
                    dict(blockId="line:9"), dict(sectionId="s7"), dict(blockHash="0"*64)]:
        assert command(client, item, "create", **anchor(**changes)).status_code == 409
    assert command(client, {**item, "versionId":"stale"}, "create", **anchor()).status_code == 409
    assert command(client, item, "create", **anchor(), url="https://example.test").status_code == 422
    assert command(client, item, "list").json() == []
