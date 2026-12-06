import json
import shutil
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from getinfo.workbench import reading_stream
from getinfo.workbench.app import create_workbench_app
from getinfo.workbench.ingest import Article
from getinfo.workbench.store import WorkbenchStore
from getinfo.workbench.stream_tools import StreamSearchRequest, StreamSearchTool


def page(key, title, publisher, body, published=None, captured=None):
    return dict(id=key, versionId="v-" + key, title=title, publisher=publisher,
                publishedAt=published, capturedAt=captured,
                sections=[dict(id="s1", heading="Overview", body=body)])


PAGES = [
    page("ignite", "Azure Ignite infrastructure", "Microsoft Azure Blog",
         "Deployment on the factory floor.", "2026-12-02T23:00:00-08:00", "2026-12-05"),
    page("cobalt", "Azure Cobalt 200 workloads", "Microsoft Azure Blog",
         "Deployment of compute workloads.", "2026-11-17", "2026-12-02"),
    page("digest", "基础设施观察", "Orbisarium", "An editorial mention of Cobalt 200. " * 40,
         None, "2026-12-02"),
]


def search(query, reference="2026-12-05", pages=PAGES):
    return StreamSearchTool(pages).search(StreamSearchRequest(query=query, referenceDate=reference))


def ids(result):
    return [c.itemId for c in result.candidates]


def test_field_ranking_version_and_exact_excerpt():
    result = search("Cobalt 200")
    assert result.status == "found"
    hit = result.candidates[0]
    assert (hit.itemId, hit.versionId, hit.publisher) == ("cobalt", "v-cobalt", "Microsoft Azure Blog")
    assert "cobalt" in hit.reason.lower()
    assert hit.excerpt == PAGES[1]["sections"][0]["body"]
    assert search("基础设施").candidates[0].itemId == "digest"


def test_shared_publisher_and_exact_tie_never_select_by_iteration_order():
    result = search("Microsoft Azure Blog")
    assert result.status == "ambiguous" and set(ids(result)) == {"ignite", "cobalt"}
    twin = dict(PAGES[1], id="a", versionId="v-a")
    for pages in ([twin, PAGES[1]], [PAGES[1], twin]):
        result = search("Cobalt 200", pages=pages)
        assert result.status == "ambiguous" and ids(result) == ["a", "cobalt"]


@pytest.mark.parametrize("query", ["Azure published three days ago", "三天前发布的 Azure 文章",
                                  "帮我找三天前 Azure 发布的文章", "帮我打开三天前 Azure 发布的那篇",
                                  "Azure published 2026-12-02"])
def test_publication_uses_source_calendar_day_not_capture_or_utc(query):
    result = search(query)
    assert result.status == "found" and ids(result)[0] == "ignite"
    assert result.candidates[0].publishedAt == "2026-12-02T23:00:00-08:00"
    assert "2026-12-02" in result.candidates[0].reason


def test_capture_and_personal_reading_are_not_publication():
    hit = search("Azure captured three days ago")
    assert hit.status == "found" and ids(hit)[0] == "cobalt"
    assert "采集" in hit.candidates[0].reason and hit.candidates[0].publishedAt == "2026-11-17"
    for q in ("我三天前看过的 Azure", "三天前我读过的 Azure", "我三天前看到的 Azure", "Azure I saw three days ago"):
        result = search(q)
        assert result.reasonCode == "date_unverified" and result.status == "ambiguous"
        assert set(ids(result)) == {"ignite", "cobalt"}
        assert all("阅读" in c.reason for c in result.candidates)


def test_dates_are_never_identity_and_unknown_names_do_not_inherit_date_hits():
    for q in ("三天前", "the article published three days ago", "2026-12-02"):
        result = search(q)
        assert result.status == "ambiguous" and ids(result) == ["ignite"]
        assert result.candidates[0].excerpt == PAGES[0]["sections"][0]["body"]
    for q in ("AstraPick", "三天前可能 AstraPick", "三天前发布的 AstraPick", "Cobalt 200 published three days ago"):
        result = search(q)
        assert result.status == "not_found" and not result.candidates
        assert result.message and result.reasonCode in {"no_match", "date_conflict"}
    result = search("AstraPick Azure published three days ago")
    assert result.status != "found"
    assert all("astrapick" in c.reason.lower() for c in result.candidates)


def test_keyword_fallback_is_not_a_verified_date_or_spelling():
    for q, reference in (("Ignite three days ago", None), ("三天前 Cobalt 200", "2026-12-05"),
                         ("Cobalt 200 revised three days ago", "2026-12-05")):
        assert search(q, reference).status == "ambiguous"
    assert search("published three days ago", None).status == "not_found"
    hit = search("Coblat 200")
    assert hit.status == "ambiguous" and ids(hit)[0] == "cobalt"
    assert all(word in hit.candidates[0].reason.lower() for word in ("coblat", "cobalt"))
    hit = search("factory floor")
    assert hit.status == "ambiguous" and "factory floor" in hit.candidates[0].excerpt


@pytest.mark.parametrize("query", ["a", "AI", "200", "文章", "打开那篇文章", "the article", "!!!"])
def test_generic_queries_never_resolve_to_an_item(query):
    assert search(query).status != "found"


@pytest.mark.parametrize(("publisher", "topic", "title"), [
    ("Meridian Press", "海底光缆", "Subsea cable routes"),
    ("Field Bulletin", "机器人记忆", "Robotic memory"),
])
def test_publisher_match_is_not_a_topic_translation(publisher, topic, title):
    body = "The survey compares measurements from two separate sites."
    article = page("original", title, publisher, body)
    commentary = page("commentary", f"{publisher} 的{topic}研究", "Other Desk", "本期讨论该报道。")
    pages = [commentary, article]
    result = search(f"{publisher} 写{topic}的那篇", pages=pages)
    assert (result.status, result.reasonCode, ids(result)) == ("ambiguous", "partial_match", ["original"])
    hit = result.candidates[0]
    assert "发布方命中" in hit.reason and topic in hit.reason and "翻译" in result.message
    assert "标题命中" not in hit.reason and hit.excerpt == body
    assert search(topic, pages=[article]).status == "not_found"
    assert search(f"Unknown Desk 写{topic}的那篇", pages=pages).status == "not_found"

    for query, expected in [(f"帮我打开 {title} 的那篇", "original"), (f"帮我找{topic}的那篇", "commentary")]:
        result = search(query, pages=pages)
        assert (result.status, ids(result)) == ("found", [expected])


@pytest.mark.parametrize("body", ["", "![Photo of apparatus](https://example.org/item.png)",
                                  "Authors: Ada Liu, John Smith", "```py\nprint(1)\n```"])
def test_no_readable_paragraph_never_falls_back_to_title(body):
    assert search("Cobalt", pages=[page("a", "Cobalt measurements", "News", body)]).candidates[0].excerpt == ""


def test_excerpt_does_not_start_mid_clause_after_markdown_formatting():
    body = "For **early testers**, Cobalt was available in one region.\n\nThe Cobalt team added two new regions."
    hit = search("Cobalt", pages=[page("a", "Cobalt release", "Azure", body)]).candidates[0]
    assert hit.excerpt == "The Cobalt team added two new regions."


def test_one_ubiquitous_topic_is_not_an_identity():
    pages = [page("a", "System update", "One", "The system has changed."),
             page("b", "Rollout", "Two", "The system stayed online."),
             page("c", "Analysis", "Three", "This system runs locally.")]
    assert search("system", pages=pages).status == "ambiguous"


def test_search_is_not_registered_on_ordinary_workbench(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path.resolve()))
    app = create_workbench_app(tmp_path / "ordinary", start_worker=False)
    assert reading_stream.PREFIX + "/tools/search" not in {r.path for r in app.routes}
    assert reading_stream.PREFIX + "/tools/article" not in {r.path for r in app.routes}


@pytest.mark.parametrize("fields", [{"query": 123}, {"query": "  "}, {"query": "x" * 513},
    {"query": "Azure", "referenceDate": "2026-12-05T00:00:00Z"},
    {"query": "Azure", "referenceDate": "2026-02-30"},
    {"query": "Azure", "referenceDate": 1796428800}, {"query": "Azure", "timezone": "America/Los_Angeles"}])
def test_input_is_bounded_and_reference_is_only_a_civil_date(fields):
    with pytest.raises(ValidationError):
        StreamSearchRequest(**fields)


@pytest.fixture
def local_edition(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path.resolve()))
    root = reading_stream.workspace_path()
    store = WorkbenchStore(root)
    rows = []
    for key in ("openai", "azure"):
        title = key + " release"
        body = f"{key} text\n\n## Measurements\n\n{key} observations\n\n## Measurements\n\nNext run."
        article = Article("https://example.org/" + key, title, body, body.encode(), "text/plain",
                          published_at="2026-12-02")
        item = store.reader(store.save_article(article)["id"])
        rows.append(dict(key=key, eventId=item["id"], documentId=item["documentId"], versionId=item["versionId"],
                         bodyHash=item["bodyHash"], kind="original", title=title, publisher=key, author=None,
                         publishedAt=item["publishedAt"], sections=reading_stream.split_source_sections(body)))
    (root / "stream-sources.json").write_text(json.dumps(dict(schema=1, sources=rows)))
    editorial = tmp_path / "editorial.json"
    editorial.write_text("[]")
    monkeypatch.setattr(reading_stream, "EDITORIAL", editorial)
    return root, rows


def test_isolated_http_uses_same_tool_without_reading_private_state(local_edition, monkeypatch):
    root, rows = local_edition
    app = create_workbench_app(root, reading_stream_demo=True, start_worker=False)
    base, path = "http://127.0.0.1:5251", reading_stream.PREFIX + "/tools/search"
    with TestClient(app, base_url=base) as client:
        items = client.get(reading_stream.PREFIX).json()["items"]
        token = client.get("/api/v1/workbench/session").json()["token"]
        headers = {"origin": base, "x-workbench-token": token}
        monkeypatch.setattr(WorkbenchStore, "connection", lambda *_: pytest.fail("Search opened storage"))
        payload = {"query": "azure release"}
        response = client.post(path, json=payload, headers=headers)
        assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
        assert response.json() == search(**payload, pages=items).model_dump(mode="json")
        assert response.json()["candidates"][0]["versionId"] == rows[1]["versionId"]
        assert client.get(path, headers=headers).status_code == 403
        assert client.post(path + "/more", headers=headers, json=payload).status_code == 403
        assert client.post(path, headers=headers, json={**payload, "history": []}).status_code == 422
        for invalid in ({}, {"origin": base}, {"x-workbench-token": token}, {**headers, "origin": "https://elsewhere.org"},
                        {**headers, "sec-fetch-site": "cross-site"}):
            assert client.post(path, json=payload, headers=invalid).status_code == 403
        client.cookies.clear()
        client.cookies.set("workbench_session", token)
        assert client.post(path, json=payload, headers=headers).status_code == 403
        assert app.state.runner is None


def test_article_outline_is_version_bound_and_read_only(local_edition, monkeypatch):
    root, _ = local_edition
    app = create_workbench_app(root, reading_stream_demo=True, start_worker=False)
    path, base = reading_stream.PREFIX + "/tools/article", "http://127.0.0.1:5251"
    with TestClient(app, base_url=base) as client:
        view = client.get(reading_stream.PREFIX).json()
        assert not view["assistedSearchAvailable"]
        token = client.get("/api/v1/workbench/session").json()["token"]
        headers = {"origin": base, "x-workbench-token": token}
        for item in view["items"]:
            active = {"itemId": item["id"], "versionId": item["versionId"]}
            payload = {"query": "这篇文章有哪些章节？", "active": active}
            expected = {"status": "outline", "active": active, "title": item["title"],
                        "sections": [{"sectionId": s["id"], "heading": s["heading"]} for s in item["sections"]]}
            assert [s["heading"] for s in expected["sections"]] == ["开篇", "Measurements", "Measurements"]
            with monkeypatch.context() as patch:
                patch.setattr(WorkbenchStore, "connection", lambda *_: pytest.fail("Article tool opened storage"))
                for query in (payload["query"], "请列出本文的目录。", "看看这篇的大纲", "List the sections of this article."):
                    response = client.post(path, headers=headers, json={**payload, "query": query})
                    assert response.status_code == 200 and response.json() == expected
                    assert response.headers["cache-control"] == "no-store"
            for query in ("帮我找 Azure 那篇文章", "不要列出这篇文章的大纲", "保存这篇文章的大纲",
                          "列出上一篇的章节", "列出章节并保存笔记", "总结这篇文章"):
                response = client.post(path, headers=headers, json={**payload, "query": query})
                assert response.status_code == 200 and response.json() == {"status": "not_handled"}
        for fields, code in [
            ({"active": {**active, "versionId": "old"}}, 409),
            ({"query": "查找 Azure", "active": {**active, "versionId": "old"}}, 409),
            ({"active": {**active, "itemId": "missing"}}, 404),
            ({"query": "  "}, 422), ({"query": 123}, 422), ({"query": "x" * 513}, 422),
            ({"history": []}, 422), ({"active": {**active, "body": "client text"}}, 422),
        ]:
            assert client.post(path, headers=headers, json={**payload, **fields}).status_code == code
        assert client.post(path, json=payload).status_code == 403
        assert client.post(path, headers={**headers, "origin": "https://elsewhere.example"}, json=payload).status_code == 403
        assert client.get(path, headers=headers).status_code == 403
        assert client.post(path + "/more", headers=headers, json=payload).status_code == 403
        client.cookies.clear()
        client.cookies.set("workbench_session", token)
        assert client.post(path, headers=headers, json=payload).status_code == 403
        assert client.get(reading_stream.PREFIX).json()["state"] == view["state"]


def test_article_outline_on_saved_publisher_originals(tmp_path, monkeypatch):
    from test_prepare_stream_demo import demo

    originals = reading_stream.workspace_path() / "originals"
    if not originals.is_dir():
        pytest.skip("requires the saved public Reader HTML fixture")
    monkeypatch.setenv("HOME", str(tmp_path.resolve()))
    root = reading_stream.workspace_path()
    copies = root / "originals"
    copies.mkdir(parents=True)
    for name in [*demo.INDEXES, *(key + ".html" for key in demo.URLS)]:
        shutil.copyfile(originals / name, copies / name)
    subprocess.run([sys.executable, demo.__file__, "--offline"], check=True, capture_output=True, text=True)
    records = json.loads((root / demo.MARKER).read_text())["sources"]
    app = create_workbench_app(root, reading_stream_demo=True, start_worker=False)
    base, path = "http://127.0.0.1:5251", reading_stream.PREFIX + "/tools/article"
    with TestClient(app, base_url=base) as client:
        token = client.get("/api/v1/workbench/session").json()["token"]
        headers = {"origin": base, "x-workbench-token": token}
        for record in records:
            active = {"itemId": record["eventId"], "versionId": record["versionId"]}
            payload = {"query": "这篇文章有哪些章节？", "active": active}
            response = client.post(path, headers=headers, json=payload)
            assert response.status_code == 200
            expected = [{"sectionId": f"s{i}", "heading": s["heading"] or "开篇"}
                        for i, s in enumerate(record["sections"], 1)]
            assert response.json() == {"status": "outline", "active": active, "title": record["title"],
                                       "sections": expected}
            if record["key"] == "mit":
                assert [s["heading"] for s in expected] == ["开篇", "Two heads are better than one", "A “latent harness”"]
        other = next(r for r in records if r["eventId"] != active["itemId"])
        wrong = {**active, "versionId": other["versionId"]}
        assert client.post(path, headers=headers, json={**payload, "active": wrong}).status_code == 409
