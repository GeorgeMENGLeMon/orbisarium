import json
from xml.etree import ElementTree as ET

from fastapi.testclient import TestClient
import pytest

from getinfo.workbench import reading_stream as stream
from getinfo.workbench import reading_library as following
from getinfo.workbench.app import create_workbench_app
from getinfo.workbench.ingest import Article
from getinfo.workbench.store import WorkbenchStore


@pytest.fixture
def edition(tmp_path, monkeypatch, request):
    home = tmp_path.resolve()
    if getattr(request, "param", None) == "rss-replay":
        home = home / "DemoBuilds/reading-stream-rss-replay-5255/rss-replay-home"
    monkeypatch.setenv("HOME", str(home))
    root = stream.workspace_path()
    store = WorkbenchStore(root)
    rows, refs = [], []
    for key in ("openai", "azure", "mit", "paper"):
        url = "https://arxiv.org/html/2609.20820v1" if key == "paper" else f"https://example.com/{key}"
        body = "Body for " + key
        if key == "mit":
            body += ", with a [paper](https://arxiv.org/abs/2609.20820)."
        item = store.reader(store.save_article(Article(url, key, body, body.encode(), "text/plain"))["id"])
        rows.append(dict(key=key, eventId=item["id"], documentId=item["documentId"], versionId=item["versionId"],
                         title=key, bodyHash=item["bodyHash"], kind="original" if key != "paper" else "paper",
                         url=url, author=None, publishedAt=None, publisher=key, sections=[dict(heading="", body=body)]))
        refs.append(dict(key=key, versionId=item["versionId"], quote="Body for " + key, label="Source"))
    (root / "stream-sources.json").write_text(json.dumps(dict(schema=1, sources=rows)))
    editorial = [dict(kind=k, title=k, sources=refs[:2], publishedAt=None,
                      sections=[dict(heading="test", body="interpretation")]) for k in ("report", "idea")]
    path = tmp_path / "edition.json"
    path.write_text(json.dumps(editorial))
    monkeypatch.setattr(stream, "EDITORIAL", path)
    return root, store, editorial, rows


def test_evidence_and_hypotheses_have_different_graph_edges(edition):
    _, store, editorial, _ = edition
    items, graph, _ = stream.catalog(store, editorial)
    assert len(items) == 6
    assert {e["kind"] for e in graph["edges"]} == {"published", "cites", "hypothesis", "source_link"}
    for e in graph["edges"]:
        if ref := e["citation"]:
            doc = next(i for i in items if i["id"] == ref["itemId"])
            assert doc["versionId"] == ref["versionId"]
            assert ref["quote"] in next(s for s in doc["sections"] if s["id"] == ref["sectionId"])["body"]


@pytest.mark.parametrize("field", ["versionId", "quote"])
def test_refuses_stale_editorial_citation(edition, field):
    _, store, editorial, _ = edition
    editorial[0]["sources"][0][field] = "not the captured source"
    with pytest.raises(ValueError, match="uniquely bound"):
        stream.catalog(store, editorial)


def test_api_scope_persistence_and_versioned_bookmarks(edition):
    root, _, _, rows = edition
    app = create_workbench_app(root, reading_stream_demo=True, start_worker=False)
    base = "http://127.0.0.1:5251"
    with TestClient(app, base_url=base) as c:
        view = c.get(stream.PREFIX).json()
        assert app.state.runner is None
        assert len(view["state"]["revealedIds"]) == 2 and not view["state"]["readIds"]
        token = c.get("/api/v1/workbench/session").json()["token"]
        headers = {"origin": base, "x-workbench-token": token}
        assert "reading_stream_session" in c.cookies and "workbench_session" not in c.cookies
        post = lambda a: c.post(stream.PREFIX + "/actions", json=a, headers=headers)
        source = {"itemId":rows[0]["eventId"], "versionId":rows[0]["versionId"]}
        assert c.post(stream.PREFIX + "/actions", json={"type":"reveal"}).status_code == 403
        assert c.post("/api/v1/workbench/investigations", json={},headers=headers).status_code == 403
        assert c.post("/api/v1/workbench/refresh", headers=headers).status_code == 403
        assert post(dict(type="bookmark", **source, sectionId="s0", value=True)).status_code == 404
        assert post(dict(type="save", itemId=source["itemId"], versionId="stale", value=True)).status_code == 409
        for _ in range(2):
            saved = post(dict(type="bookmark", sectionId="s1", **source, value=True)).json()["state"]
            assert len(saved["bookmarks"]) == 1
        assert post(dict(type="note", **source, value="one question")).json()["state"]["notes"][0]["text"] == "one question"
        assert post({"type":"hand","value":"left"}).json()["state"]["hand"] == "left"
        all_ids = [item["id"] for item in view["items"]]
        assert post({"type":"reveal"}).json()["state"]["revealedIds"] == all_ids
        assert post({"type":"reveal"}).json()["state"]["revealedIds"] == all_ids
        assert post(dict(type="read", **source)).json()["state"]["readIds"] == [source["itemId"]]
    with TestClient(create_workbench_app(root, reading_stream_demo=True, start_worker=False), base_url=base) as c:
        state = c.get(stream.PREFIX).json()["state"]
        assert state["revealedIds"] == all_ids
        assert state["hand"] == "left" and len(state["notes"]) == len(state["bookmarks"]) == 1


def test_refuses_other_roots_before_opening_them(tmp_path):
    path = tmp_path / "everyday"
    with pytest.raises(ValueError, match="separate"):
        create_workbench_app(path, start_worker=False, reading_stream_demo=True)
    assert not path.exists()


def test_library_following_uses_local_session_and_persists_without_stream_mutation(edition):
    root, _, _, _ = edition
    base = "http://127.0.0.1:5254"
    library = stream.PREFIX + "/library"

    def app():
        return create_workbench_app(root, reading_stream_demo=True, start_worker=False)

    with TestClient(app(), base_url=base) as c:
        stream_before = c.get(stream.PREFIX).json()
        catalog = c.get(library).json()
        assert catalog["profiles"] == []
        candidate, steph = catalog["candidates"]
        links = {channel["kind"]: channel for channel in candidate["channels"]}
        assert candidate["id"] == "person_lilian_weng"
        assert {"blog", "x", "scholar"} <= links.keys()
        assert all(channel["evidenceUrl"] == "https://lilianweng.github.io/" for channel in links.values())
        assert {activity["channelId"] for activity in candidate["activity"]} == {links["blog"]["id"]}
        assert len(candidate["activity"]) == 2
        assert steph["id"] == "person_steph_ango"
        assert {channel["kind"] for channel in steph["channels"]} == {"blog", "rss", "github", "x"}
        assert {row["channelId"] for row in steph["activity"]} == {"src_steph_ango_feed"}
        assert c.post(library, json={"candidateId": candidate["id"]}).status_code == 403
        token = c.get("/api/v1/workbench/session").json()["token"]
        headers = {"origin": base, "x-workbench-token": token}
        assert c.post(library + "/replay/reset", headers=headers).status_code == 403
        assert c.post(library, headers={**headers, "origin": "https://example.com"},
                      json={"candidateId": candidate["id"]}).status_code == 403
        assert c.post(library, headers=headers, json={"candidateId": "missing"}).status_code == 404
        for _ in range(2):
            assert c.post(library, headers=headers, json={"candidateId": candidate["id"]}).json() == candidate
        assert c.get(library).json() == {"profiles": [candidate], "candidates": [steph]}
        assert c.delete(f'{library}/{candidate["id"]}/channels/{links["x"]["id"]}', headers=headers).status_code == 404

        profile = c.post(library, headers=headers, json={"name": "  Example Lab  ", "kind": "organization"}).json()
        assert profile["name"] == "Example Lab" and profile["activity"] == []
        endpoint = f'{library}/{profile["id"]}/channels'
        for bad in ("javascript:alert(1)", "https://user:password@example.org/", "https://example.org/handle",
                    "https://x.com/handle/status/123"):
            assert c.post(endpoint, headers=headers, json={"kind": "x", "url": bad}).status_code == 422
        assert c.post(endpoint, headers=headers, json={"kind": "blog", "url": "https://a.test/",
                      "evidenceUrl": "https://a.test/"}).status_code == 422
        x_profile = c.post(endpoint, headers=headers, json={"kind": "x", "url": "https://twitter.com/ExampleLab/"}).json()
        x, = x_profile["channels"]
        assert x["evidenceUrl"] is None and x_profile["activity"] == []
        assert c.post(endpoint, headers=headers, json={"kind": "x", "url": "https://x.com/examplelab?s=20"}).status_code == 409
        assert c.post(endpoint, headers=headers, json={"kind": "scholar",
                      "url": "https://scholar.google.com/citations?user=example"}).status_code == 200
        assert c.delete(endpoint + "/" + x["id"], headers=headers).status_code == 200
        assert c.post(endpoint, headers=headers, json={"kind": "blog", "url": "https://example.org/blog"}).status_code == 200
        assert c.get(stream.PREFIX).json() == stream_before

    with TestClient(app(), base_url=base) as c:
        profiles = {profile["id"]: profile for profile in c.get(library).json()["profiles"]}
        assert profiles[candidate["id"]] == candidate
        assert {channel["kind"] for channel in profiles[profile["id"]]["channels"]} == {"blog", "scholar"}


def test_lilian_manual_refresh_deduplicates_and_distinguishes_failure(edition, monkeypatch):
    root, store, _, _ = edition
    base = "http://127.0.0.1:5251"
    library = stream.PREFIX + "/library"
    profile_id = "person_lilian_weng"
    refresh = f"{library}/{profile_id}/refresh"
    opens = []
    raw = b"""<rss version="2.0"><channel>
      <item><title>Harness Engineering for Self-Improvement</title>
        <link>https://lilianweng.github.io/posts/2026-07-04-harness/?utm_source=test</link>
        <pubDate>Sat, 04 Jul 2026 00:00:00 +0000</pubDate></item>
      <item><title>Test-only new article</title><link>https://lilianweng.github.io/posts/test-only/</link>
        <pubDate>Sat, 05 Dec 2026 09:00:00 +0800</pubDate><description>Original test excerpt</description></item>
      <item><title>Duplicate link</title><link>https://lilianweng.github.io/posts/test-only?utm_medium=test</link>
        <pubDate>Sat, 05 Dec 2026 09:00:00 +0800</pubDate></item>
      <item><title>Old article not in seed</title><link>https://lilianweng.github.io/posts/old/</link>
        <pubDate>Wed, 01 Jul 2026 00:00:00 +0000</pubDate></item>
      </channel></rss>"""
    pending = [raw, raw, b"<html><head /></html>", TimeoutError("feed timeout")]

    def fetch(url):
        opens.append(url)
        result = pending.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(following, "fetch_reviewed_feed", fetch, raising=False)

    def app():
        return create_workbench_app(root, reading_stream_demo=True, start_worker=False)

    with TestClient(app(), base_url=base) as c:
        state = c.get(stream.PREFIX).json()
        headers = {"origin": base, "x-workbench-token": c.get("/api/v1/workbench/session").json()["token"]}
        assert c.post(refresh).status_code == 403
        assert c.post(refresh, headers=headers).status_code == 404
        assert c.post(library, headers=headers, json={"candidateId": "person_steph_ango"}).status_code == 200
        assert c.post(f"{library}/person_steph_ango/refresh", headers=headers).status_code == 404
        assert not opens
        assert c.post(library, headers=headers, json={"candidateId": profile_id}).status_code == 200
        assert c.post(f"{library}/{profile_id}/channels", headers=headers,
                      json={"kind": "rss", "url": "https://example.org/feed"}).status_code == 200
        updated = c.post(refresh, headers=headers).json()
        assert updated["status"] == "updated"
        original = "https://lilianweng.github.io/posts/test-only/"
        assert updated["newUrls"] == [original]
        entry, = [entry for entry in updated["profile"]["activity"] if entry.get("discoveredAt")]
        assert entry["url"] == original and entry["title"] == "Test-only new article"
        assert entry["publishedAt"] == "2026-12-05T09:00:00+08:00"
        assert entry["sourceUrl"] == "https://lilianweng.github.io/index.xml"
        unchanged = c.post(refresh, headers=headers).json()
        assert unchanged["status"] == "unchanged" and unchanged["newUrls"] == []
        assert unchanged["profile"] == updated["profile"]
        for _ in range(2):
            failed = c.post(refresh, headers=headers)
            assert failed.status_code == 502
            assert failed.json()["error"]["message"] == "Could not check Lil'Log RSS. Saved activity is unchanged."
        assert opens == [entry["sourceUrl"]] * 4
        assert c.get(stream.PREFIX).json() == state
        with store.connection() as conn:
            assert conn.execute("SELECT payload FROM wb_stream_library_feed_captures").fetchone()[0] == raw
    with TestClient(app(), base_url=base) as c:
        assert updated["profile"] in c.get(library).json()["profiles"]


def test_replay_rejects_live_workspace_before_creating_profiles(edition):
    root, store, _, _ = edition
    with pytest.raises(ValueError, match="replay home"):
        create_workbench_app(root, reading_stream_demo=True, start_worker=False, rss_replay=True)
    with store.connection() as c:
        assert not c.execute("SELECT name FROM sqlite_master WHERE name LIKE 'wb_stream_library_%'").fetchall()


@pytest.mark.parametrize("edition", ["rss-replay"], indirect=True)
def test_rss_replay_progression_and_session_protected_reset(edition, monkeypatch):
    root, store, _, _ = edition
    base = "http://127.0.0.1:5255"
    library = stream.PREFIX + "/library"
    refresh = f"{library}/person_lilian_weng/refresh"
    reset = library + "/replay/reset"
    harness = "https://lilianweng.github.io/posts/2026-07-04-harness/"

    def no_network(*args, **kwargs):
        pytest.fail("RSS replay must not call the live fetcher")

    monkeypatch.setattr(following, "fetch_reviewed_feed", no_network)
    with pytest.raises(ValueError, match="replay home"):
        create_workbench_app(root, reading_stream_demo=True, start_worker=False)
    with pytest.raises(ValueError, match="credential"):
        create_workbench_app(root, reading_stream_demo=True, start_worker=False,
                             rss_replay=True, approved_reading_project_key="fixture")

    def app():
        return create_workbench_app(root, reading_stream_demo=True, start_worker=False, rss_replay=True)

    def session(client):
        token = client.get("/api/v1/workbench/session").json()["token"]
        return {"origin": base, "x-workbench-token": token}

    def check_capture():
        with store.connection() as conn:
            capture, = conn.execute("SELECT payload FROM wb_stream_library_feed_captures")
            urls = [item.findtext("link") for item in ET.fromstring(capture[0]).findall("./channel/item")]
            assert urls.count(harness) == 2
            assert conn.execute("SELECT count(*) FROM wb_stream_library_feed_activity").fetchone()[0] == 1

    with TestClient(app(), base_url=base) as c:
        initial = c.get(library).json()
        assert initial["replay"] is True
        baseline, = initial["profiles"]
        assert baseline["id"] == "person_lilian_weng"
        assert [row["title"] for row in baseline["activity"]] == ["Scaling Laws, Carefully"]
        stream_before = c.get(stream.PREFIX).json()
        assert c.post(refresh).status_code == 403
        headers = session(c)
        assert "reading_stream_replay_session" in c.cookies and "reading_stream_session" not in c.cookies
        first = c.post(refresh, headers=headers)
        assert first.status_code == 200
        updated = first.json()
        assert updated["status"] == "updated" and updated["newUrls"] == [harness]
        new, old = updated["profile"]["activity"]
        assert old == baseline["activity"][0]
        assert new == {
            "title": "Harness Engineering for Self-Improvement",
            "url": harness,
            "publishedAt": "2026-07-04",
            "channelId": "src_lilian_weng_blog",
            "sourceUrl": "https://lilianweng.github.io/index.xml",
            "discoveredAt": updated["checkedAt"],
        }
        check_capture()

    # The replay cursor and the captured activity resume together.
    with TestClient(app(), base_url=base) as c:
        headers = session(c)
        assert c.post(reset).status_code == 403
        assert c.post(reset, headers={**headers, "origin": "https://example.org"}).status_code == 403
        assert c.post(reset, headers={**headers, "cookie": ""}).status_code == 403
        second = c.post(refresh, headers=headers).json()
        assert second["status"] == "unchanged" and second["newUrls"] == []
        assert second["profile"] == updated["profile"]
        for _ in range(2):
            failed = c.post(refresh, headers=headers)
            assert failed.status_code == 502
            assert failed.json()["error"]["message"] == "Simulated fetch failure. Saved activity is unchanged."
            assert c.get(library).json()["profiles"] == [updated["profile"]]
            check_capture()

        manual = c.post(library, headers=headers, json={"name": "Example Lab", "kind": "organization"}).json()
        reset_response = c.post(reset, headers=headers)
        assert reset_response.status_code == 200 and reset_response.json() == baseline
        assert c.get(library).json()["profiles"] == [baseline, manual]
        assert c.get(stream.PREFIX).json() == stream_before
        with store.connection() as conn:
            assert not conn.execute("SELECT id FROM wb_stream_library_feed_captures").fetchall()
            assert not conn.execute("SELECT entry FROM wb_stream_library_feed_activity").fetchall()
        assert c.post(reset, headers=headers).json() == baseline
        assert c.post(refresh, headers=headers).json()["newUrls"] == [harness]
        check_capture()


def test_rejects_altered_sections_even_if_manifest_repeats_valid_body_hash(edition):
    root, store, editorial, rows = edition
    rows[0]["sections"][0]["body"] += " unsigned interpretation"
    (root / "stream-sources.json").write_text(json.dumps(dict(schema=1, sources=rows)))
    with pytest.raises(ValueError, match="differ from the captured"):
        stream.catalog(store, editorial)


@pytest.fixture
def context_client(edition):
    root, _, _, _ = edition
    app = create_workbench_app(root, reading_stream_demo=True, start_worker=False)
    base = "http://127.0.0.1:5251"
    with TestClient(app, base_url=base) as client:
        assert app.state.runner is None
        token = client.get("/api/v1/workbench/session").json()["token"]
        headers = {"origin": base, "x-workbench-token": token}
        pages = [
            dict(itemId=item["id"], **{k: item[k] for k in ("versionId", "title", "kind", "publisher", "url")})
            for item in client.get(stream.PREFIX).json()["items"]
        ]
        yield client, headers, pages


def page_ref(page):
    return {k: page[k] for k in ("itemId", "versionId")}


def test_context_exposes_only_selected_metadata_without_reading_private_state(context_client, monkeypatch):
    client, headers, pages = context_client
    active, other, third = pages[:3]

    def forbid_storage(*args, **kwargs):
        pytest.fail("Context must use the validated edition without reading or writing private storage")

    monkeypatch.setattr(WorkbenchStore, "connection", forbid_storage)
    payload = dict(active=page_ref(active), open=[], includeOpen=False)
    endpoint = stream.PREFIX + "/context"
    response = client.post(endpoint, json=payload, headers=headers)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == dict(active=active, open=[], includeOpen=False)
    payload.update(includeOpen=True, open=[page_ref(p) for p in (third, active, other, third)])
    response = client.post(endpoint, json=payload, headers=headers)
    assert response.status_code == 200
    assert response.json() == dict(active=active, open=[third, other], includeOpen=True)


def test_context_fails_closed_on_scope_unknown_and_stale_refs(context_client):
    client, headers, pages = context_client
    active, other = [page_ref(p) for p in pages[:2]]
    valid = dict(active=active, open=[], includeOpen=False)
    for change, status in [
        ({"open": [other]}, 422),
        ({"active": {**active, "versionId": "stale"}}, 409),
        ({"active": {**active, "itemId": "unknown"}}, 404),
        ({"includeOpen": True, "open": [other, {**active, "versionId": "stale"}]}, 409),
        ({"includeOpen": True, "open": [other, {**other, "itemId": "unknown"}]}, 404),
        ({"includeOpen": "true"}, 422),
        ({"history": []}, 422),
        ({"active": {**active, "body": "not an input"}}, 422),
        ({"includeOpen": True, "open": [{"url": "https://example.com"}]}, 422),
        ({"includeOpen": True, "open": [other] * 8}, 422),
    ]:
        response = client.post(stream.PREFIX + "/context", headers=headers, json={**valid, **change})
        assert response.status_code == status, change
        assert "active" not in response.json()
    for key in valid:
        missing = {k: v for k, v in valid.items() if k != key}
        response = client.post(stream.PREFIX + "/context", headers=headers, json=missing)
        assert response.status_code == 422, key


@pytest.mark.parametrize("route", ["/context", "/highlights", "/editorial/read", "/editorial/save"])
def test_private_reading_commands_require_demo_cookie_token_and_same_origin_post(context_client, route):
    client, headers, pages = context_client
    payload = dict(active=page_ref(pages[0]), open=[], includeOpen=False)
    path = stream.PREFIX + route
    assert client.get(path, headers=headers).status_code == 403
    for denied in [{"origin": headers["origin"]}, {"x-workbench-token": headers["x-workbench-token"]},
                   {**headers, "origin": "https://elsewhere.example"}, {**headers, "sec-fetch-site": "cross-site"}]:
        assert client.post(path, headers=denied, json=payload).status_code == 403
    client.cookies.clear()
    client.cookies.set("workbench_session", headers["x-workbench-token"])
    assert client.post(path, headers=headers, json=payload).status_code == 403


def test_context_is_not_registered_on_ordinary_workbench(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    app = create_workbench_app(tmp_path / "ordinary-fixture", start_worker=False)
    base = "http://127.0.0.1:5251"
    with TestClient(app, base_url=base) as client:
        token = client.get("/api/v1/workbench/session").json()["token"]
        headers = {"origin": base, "x-workbench-token": token}
        for route in ("/context", "/highlights", "/editorial/read", "/editorial/save"):
            assert client.post(stream.PREFIX + route, json={}, headers=headers).status_code == 404


def test_open_tool_resolves_only_the_requested_version_without_mutating_the_library(context_client):
    client, headers, pages = context_client
    ref = page_ref(pages[-1])
    endpoint = stream.PREFIX + "/tools/open"
    before = client.get(stream.PREFIX).json()["state"]
    assert client.post(endpoint, json=ref).status_code == 403
    assert client.post(endpoint, json={**ref, "url": "https://example.com"}, headers=headers).status_code == 422
    assert client.post(endpoint, json={**ref, "versionId": "stale"}, headers=headers).status_code == 409
    assert client.post(endpoint, json={**ref, "itemId": "not-here"}, headers=headers).status_code == 404
    expected = {**ref, "action": "open_in_reader", "publisher": pages[-1]["publisher"], "title": pages[-1]["title"], "example": None}
    assert client.post(endpoint, json=ref, headers=headers).json() == expected
    assert client.get(stream.PREFIX).json()["state"] == before


def test_example_is_an_exact_unique_passage_not_alt_text_code_or_a_title():
    from getinfo.workbench.reading_navigation import source_example
    body = "![For example, this alt text is not a passage.](pic.png)\n\n```\nFor example, this is code.\n```"
    item = {"title": "Article", "publisher": "Publisher", "sections": [{"id": "s1", "heading": "For example, a heading.", "body": body}]}
    assert source_example(item) is None
    text = "For example, two measurements can trace back to one instrument."
    example = source_example({**item, "sections": [{"id":"s2", "body": body + "\n\n" + text}]})
    assert example.sectionId == "s2" and example.quote == text
