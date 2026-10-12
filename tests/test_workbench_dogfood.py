from __future__ import annotations

import hashlib
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient


def make_store(tmp_path):
    from getinfo.workbench.store import WorkbenchStore

    return WorkbenchStore(tmp_path)


def page(text="An original research paragraph. " * 20):
    from getinfo.workbench.ingest import Article

    return Article(
        "https://example.com/research",
        "Research article",
        text,
        ("<html><article><p>" + text + "</p></article></html>").encode(),
        "text/html",
        author="A Researcher",
        published_at=None,
    )


def test_capture_dedup_version_and_read_state(tmp_path):
    store = make_store(tmp_path)
    first = store.save_article(page())
    item = store.reader(first["id"])
    assert item["analysis"] is None
    assert item["publishedAt"] is None
    assert item["body"] == page().body
    store.set_state(
        item["id"], {"read": True, "saved": True, "position": 420, "versionId": item["versionId"]}
    )
    assert store.save_article(page())["outcome"] == "duplicate"
    assert make_store(tmp_path).reader(item["id"])["state"]["position"] == 420
    changed = store.save_article(page("Changed research findings. " * 20))
    assert changed["id"] == item["id"]
    assert changed["outcome"] == "updated"
    updated = store.reader(item["id"])
    assert updated["versionId"] != item["versionId"]
    assert updated["state"]["position"] == 0
    assert updated["state"]["saved"] is True
    with pytest.raises(ValueError, match="version"):
        store.set_state(item["id"], {"position": 50, "versionId": item["versionId"]})


def test_filters_and_missing_body(tmp_path):
    store = make_store(tmp_path)
    item = store.save_article(page())
    assert len(store.timeline(q="research")["items"]) == 1
    assert not store.timeline(q="unmatched")["items"]
    assert not store.timeline(view="saved")["items"]
    store.set_state(item["id"], {"read": True, "saved": True})
    assert not store.timeline(view="unread")["items"]
    assert len(store.timeline(view="saved")["items"]) == 1
    with store.connection() as conn:
        rep = conn.execute("select object_path from source_document_representations_v2").fetchone()
    (store.objects / rep[0]).unlink()
    assert store.reader(item["id"])["bodyStatus"] == "missing"


def test_focus_union_deduplicates_events_and_composes_with_other_filters(tmp_path):
    store = make_store(tmp_path)
    ids = []
    for i, targets in enumerate((['a'], ['b'], ['a', 'b'], ['c'])):
        ids.append(store.save_article(
            replace(page(), url=f"https://example.com/{i}"),
            entities=[{"id": target, "name": target, "kind": "person"} for target in targets],
        )["id"])
    both = store.timeline(entity_id=['a', 'b', 'a'])
    assert both["total"] == 3
    assert {item["id"] for item in both["items"]} == set(ids[:3])
    assert store.timeline(entity_id='a')["total"] == 2
    first = store.timeline(entity_id=['a', 'b'], limit=1)
    remaining = store.timeline(entity_id=['a', 'b'], offset=first["nextOffset"])
    assert {item["id"] for item in first["items"] + remaining["items"]} == set(ids[:3])
    store.set_state(ids[2], {"saved": True, "read": True})
    assert store.timeline(entity_id=['a', 'b'], view='saved')["items"][0]["id"] == ids[2]
    assert store.timeline(entity_id=['a', 'b'], view='unread')["total"] == 2
    assert store.timeline(entity_id=['a', 'b'], q='unmatched')["total"] == 0
    assert len(store.timeline(entity_id=['a'])["entities"]) == 3


def test_focus_api_accepts_repeated_ids_and_bounds_selection(tmp_path):
    from getinfo.workbench.app import create_workbench_app

    app = create_workbench_app(tmp_path, start_worker=False)
    for i in range(3):
        app.state.workbench.save_article(
            replace(page(), url=f"https://example.com/{i}"),
            entities=[{"id": f"target-{i}", "name": f"Target {i}", "kind": "person"}],
        )
    with TestClient(app, base_url="http://127.0.0.1:5173") as client:
        endpoint = "/api/v1/workbench/timeline"
        assert client.get(endpoint).json()["total"] == 3
        assert client.get(endpoint, params={"entity_id": "target-0"}).json()["total"] == 1
        assert client.get(endpoint, params={"entity_id": ["target-0", "target-1"]}).json()["total"] == 2
        assert client.get(endpoint, params={"entity_id": ["x"] * 51}).status_code == 422


def test_commands_require_same_origin_and_session(tmp_path):
    from getinfo.workbench.app import create_workbench_app

    with TestClient(
        create_workbench_app(tmp_path, start_worker=False), base_url="http://127.0.0.1:5173"
    ) as client:
        assert (
            client.post(
                "/api/v1/workbench/imports", json={"url": "https://example.com"}
            ).status_code
            == 403
        )
        token = client.get("/api/v1/workbench/session").json()["token"]
        headers = {"Origin": "http://127.0.0.1:5173", "X-Workbench-Token": token}
        assert (
            client.post(
                "/api/v1/workbench/imports", json={"url": "file:///tmp/x"}, headers=headers
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/v1/workbench/imports",
                json={"url": "https://example.com"},
                headers={**headers, "Origin": "https://evil.test"},
            ).status_code
            == 403
        )
        a = client.post(
            "/api/v1/workbench/imports", json={"url": "https://example.com"}, headers=headers
        )
        b = client.post(
            "/api/v1/workbench/imports", json={"url": "https://example.com"}, headers=headers
        )
        assert a.status_code == 202
        assert a.json()["id"] == b.json()["id"]
        assert client.get("/api/v1/workbench/jobs").json()["items"][0]["status"] == "queued"
        assert (
            client.get("/api/v1/workbench/session", headers={"Host": "evil.test"}).status_code
            == 400
        )


@pytest.mark.parametrize(
    "html",
    [
        "<html><title>Sign in</title><p>Sign in to continue</p></html>",
        "<html><title>Just a moment</title><p>Verify you are human</p></html>",
        "<html><p>You need to enable JavaScript to run this app</p></html>",
        "<html><body></body></html>",
    ],
)
def test_rejects_non_articles(html):
    from getinfo.workbench.ingest import extract_article

    with pytest.raises(ValueError):
        extract_article("https://example.com", html.encode(), "text/html")


def test_extraction_has_no_script_navigation_and_keeps_links():
    from getinfo.workbench.ingest import extract_article

    html = (
        "<html><title>Real article</title><nav>Ignore this navigation</nav><article><h1>Real article</h1><p>"
        + ("Useful research. " * 30)
        + '<a href="/paper">Paper</a></p><script>evil()</script></article></html>'
    )
    article = extract_article("https://example.com", html.encode(), "text/html")
    assert "Ignore this" not in article.body
    assert "evil()" not in article.body
    assert "https://example.com/paper" in article.body


def test_job_recovery_and_partial_refresh(tmp_path):
    from getinfo.workbench.jobs import JobRunner

    store = make_store(tmp_path)
    job = store.enqueue("refresh", {})

    def refresh(source):
        if source["id"] == "src_anthropic_research":
            raise ValueError("login_wall_page")
        return [page()]

    runner = JobRunner(store, refresh=refresh)
    runner.run_once()
    result = store.job(job["id"])
    assert result["status"] == "partial"
    assert len(result["results"]) == 3
    assert result["results"][1]["failed"] == 1
    interrupted = store.enqueue("import", {"url": "https://example.com/other"})
    with store.connection() as conn:
        conn.execute("update wb_jobs set status='running' where id=?", (interrupted["id"],))
    store.recover_jobs()
    assert store.job(interrupted["id"])["status"] == "interrupted"


def test_public_url_rejects_internal():
    from getinfo.workbench.network import fetch

    for url in (
        "http://127.0.0.1",
        "http://169.254.169.254",
        "file:///etc/passwd",
        "https://user:password@example.com",
    ):
        with pytest.raises(ValueError):
            fetch(url)


def test_import_checks_hash_privacy_and_preserves_ids(tmp_path):
    from getinfo.storage.sqlite_capsule import connect, init_sqlite
    from getinfo.workbench.archive import import_archive

    root = tmp_path / "archive"
    root.mkdir()
    db = init_sqlite(root / "runtime.sqlite")
    text = "# Public original\n\n" + "Original evidence. " * 30
    body = root / "original.md"
    body.write_text(text)
    with connect(db) as conn:
        for i, privacy, sha in [
            (1, "public", hashlib.sha256(body.read_bytes()).hexdigest()),
            (2, "private_personalized", "bad"),
            (3, "public", "bad"),
        ]:
            conn.execute(
                "insert into artifacts(id,artifact_type,uri,content_sha256,media_type,created_at,raw_json) values(?, 'source', ?, ?, 'text/markdown','2026-08-01','{}')",
                (f"a{i}", str(body), sha),
            )
            conn.execute(
                "insert into normalized_events(id,canonical_url,normalized_json) values(?,?,'{}')",
                (f"n{i}", f"https://example.com/{i}"),
            )
            conn.execute(
                "insert into source_documents(id,normalized_event_id,source_url,privacy_scope,extraction_method,original_artifact_id,original_path,raw_json,created_at,updated_at) values(?,?,?,?,?,?,?,?,?,?)",
                (
                    f"d{i}",
                    f"n{i}",
                    f"https://example.com/{i}",
                    privacy,
                    "markdown_artifact",
                    f"a{i}",
                    str(body),
                    "{}",
                    "2026-08-01",
                    "2026-08-01",
                ),
            )
    store = make_store(tmp_path / "live")
    report = import_archive(store, db, root)
    assert report["imported"] == 1
    assert report["hash_conflicts"] == 1
    assert store.timeline()["items"][0]["id"] == "n1"
    assert store.reader("n1")["legacyDocumentId"] == "d1"
    assert store.reader("n1")["origin"] == "archive"


def test_import_v2_content_addressed_archive(tmp_path):
    from getinfo.workbench.archive import import_archive
    from getinfo.workbench.store import SOURCES

    old = make_store(tmp_path / "old")
    item = old.save_article(page(), source=SOURCES[1])
    original = old.reader(item["id"])
    new = make_store(tmp_path / "new")
    report = import_archive(new, old.db, old.root)
    assert report["imported"] == 1
    copied = new.reader(item["id"])
    assert copied["documentId"] == original["documentId"]
    assert copied["versionId"] == original["versionId"]
    assert copied["body"] == original["body"]
    assert copied["sourceId"] == original["sourceId"]


def test_archive_skips_private_event_and_repeat_import_is_bounded(tmp_path):
    from getinfo.workbench.archive import import_archive

    old = make_store(tmp_path / "old")
    item = old.save_article(page())
    with old.connection() as conn:
        conn.execute(
            "update normalized_events set normalized_json=?",
            ('{"privacy_level":"private_personalized"}',),
        )
    new = make_store(tmp_path / "new")
    assert import_archive(new, old.db, old.root)["imported"] == 0
    with old.connection() as conn:
        conn.execute("update normalized_events set normalized_json='{}'")
    second = page()
    second.url = "https://example.com/second"
    old.save_article(second, captured_at="2020-01-01")
    assert import_archive(new, old.db, old.root, limit=1)["imported"] == 1
    assert import_archive(new, old.db, old.root, limit=1)["duplicates"] == 1
    assert new.timeline()["total"] == 1


def test_source_discovery_enriches_duplicate_without_resetting_state(tmp_path):
    from getinfo.workbench.store import SOURCES

    store = make_store(tmp_path)
    item = store.save_article(page())
    store.set_state(item["id"], {"read": True})
    assert store.save_article(page(), source=SOURCES[1])["outcome"] == "duplicate"
    updated = store.reader(item["id"])
    assert updated["sourceId"] == SOURCES[1]["id"]
    assert updated["entities"][0]["id"] == SOURCES[1]["entity_id"]
    assert updated["state"]["read"] is True
    store.save_article(page("New original. " * 40))
    assert store.reader(item["id"])["entities"] == updated["entities"]


def test_import_html_without_preexisting_clean_version(tmp_path):
    from getinfo.workbench.archive import import_archive

    old = make_store(tmp_path / "old")
    article = page()
    article.payload = (
        b"<html><title>Research article</title><article><p>"
        + article.body.encode()
        + b"</p></article></html>"
    )
    item = old.save_article(article)
    with old.connection() as conn:
        conn.execute("delete from source_passage_anchors_v2")
        conn.execute("delete from source_document_representations_v2")
    new = make_store(tmp_path / "new")
    assert import_archive(new, old.db, old.root)["imported"] == 1
    assert new.reader(item["id"])["bodyStatus"] == "available"


def test_rss_failure_falls_back_to_official_page(monkeypatch):
    import getinfo.workbench.ingest as ingest
    from getinfo.workbench.network import Response
    from getinfo.workbench.store import SOURCES

    def fetch(url):
        if url.endswith("rss.xml"):
            raise TimeoutError("fixture RSS timeout")
        return Response(url, b'<html><a href="/index/article">Article</a></html>', "text/html")

    monkeypatch.setattr(ingest, "fetch", fetch)
    monkeypatch.setattr(ingest, "capture", lambda url: page())
    assert len(list(ingest.refresh_source(SOURCES[0]))) == 1


def test_anthropic_refresh_does_not_choose_team_pages_as_news(monkeypatch):
    from getinfo.workbench import ingest
    from getinfo.workbench.network import Response
    from getinfo.workbench.store import SOURCES

    index = b'<html><a href="/research/team">Teams</a><a href="/research/team/alignment">Alignment</a><a href="/research/actual-article">Article</a></html>'
    monkeypatch.setattr(ingest, "fetch", lambda url: Response(url, index, "text/html"))
    captured = []

    def capture(url):
        captured.append(url)
        article = page()
        article.url = url
        return article

    monkeypatch.setattr(ingest, "capture", capture)
    source = next(s for s in SOURCES if s["id"] == "src_anthropic_research")
    result = list(ingest.refresh_source(source))
    assert captured == ["https://www.anthropic.com/research/actual-article"]
    assert len(result) == 1 and not isinstance(result[0], Exception)


def test_anthropic_team_only_index_is_not_reported_as_fresh_news(monkeypatch):
    from getinfo.workbench import ingest
    from getinfo.workbench.network import Response
    from getinfo.workbench.store import SOURCES

    index = b'<html><a href="/research/team/alignment">Alignment</a></html>'
    monkeypatch.setattr(ingest, "fetch", lambda url: Response(url, index, "text/html"))
    source = next(s for s in SOURCES if s["id"] == "src_anthropic_research")
    with pytest.raises(ValueError, match="No article links found"):
        list(ingest.refresh_source(source))


def test_truncated_html_is_not_accepted():
    from getinfo.workbench.ingest import extract_article

    with pytest.raises(ValueError, match="truncated"):
        extract_article(
            "https://example.com",
            b"<html><title>Research</title><article><p>" + b"Evidence " * 100,
            "text/html",
        )


def test_archive_uses_public_version_metadata_not_private_predecessor(tmp_path):
    from getinfo.source_documents.versioning import CapturedPage
    from getinfo.workbench.archive import import_archive

    old = make_store(tmp_path / "old")
    with old.connection() as conn:
        old.repository(conn).store_capture(
            CapturedPage(
                "https://example.com/research",
                "Private title",
                b"private",
                "text/html",
                "private_personalized",
                "private_review_required",
                "test",
                "Private author",
                "Private publisher",
                "2026-01-01",
                {},
            )
        )
    article = page()
    article.author = None
    result = old.save_article(article)
    new = make_store(tmp_path / "new")
    assert import_archive(new, old.db, old.root)["imported"] == 1
    item = new.reader(result["id"])
    assert item["author"] is None
    assert "Private" not in str(item)


def test_state_version_check_is_atomic_with_refresh(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from threading import Event, Thread

    store = make_store(tmp_path)
    item = store.reader(store.save_article(page())["id"])
    original_connection = store.connection
    checked, finished = Event(), Event()
    failures = []

    class Cursor:
        def __init__(self, cursor):
            self.cursor = cursor

        def fetchone(self):
            row = self.cursor.fetchone()
            checked.set()
            finished.wait(0.2)
            return row

    class Connection:
        def __init__(self, conn):
            self.conn = conn

        def __getattr__(self, name):
            return getattr(self.conn, name)

        def execute(self, sql, *args):
            cursor = self.conn.execute(sql, *args)
            return Cursor(cursor) if sql.startswith("SELECT version_id FROM wb_items") else cursor

    @contextmanager
    def connection():
        with original_connection() as conn:
            yield Connection(conn)

    monkeypatch.setattr(store, "connection", connection)

    def refresh():
        try:
            assert checked.wait(3)
            store.save_article(page("New version. " * 40))
        except Exception as exc:
            failures.append(exc)
        finally:
            finished.set()

    worker = Thread(target=refresh)
    worker.start()
    store.set_state(item["id"], {"position": 123, "versionId": item["versionId"]})
    worker.join(3)
    assert not worker.is_alive() and not failures
    assert store.reader(item["id"])["state"]["position"] == 0


def test_refresh_rejects_final_redirect_off_official_domain(monkeypatch):
    from getinfo.workbench import ingest
    from getinfo.workbench.network import Response
    from getinfo.workbench.store import SOURCES

    monkeypatch.setattr(
        ingest,
        "fetch",
        lambda url: Response(
            url,
            b"<rss><channel><item><link>https://openai.com/index/article</link><category>Research</category></item></channel></rss>",
            "application/xml",
        ),
    )
    article = page()
    article.url = "https://unrelated.example/article"
    monkeypatch.setattr(ingest, "capture", lambda url: article)
    result = list(ingest.refresh_source(SOURCES[0]))
    assert len(result) == 1 and isinstance(result[0], ValueError)


@pytest.mark.parametrize("scenario", ["truncated", "oversized", "private_redirect", "mixed_dns"])
def test_network_rejects_unsafe_and_incomplete_responses(monkeypatch, scenario):
    from unittest.mock import Mock
    from getinfo.workbench import network

    monkeypatch.setattr(network, "validate_public_http_url", lambda url: url)
    monkeypatch.setattr(network.urllib.request, "getproxies", lambda: {})
    monkeypatch.delenv("GETINFO_PUBLIC_HTTP_PROXY", raising=False)

    def addresses(host, *args, **kwargs):
        values = ["127.0.0.1"] if host == "127.0.0.1" else ["93.184.216.34"]
        if scenario == "mixed_dns":
            values.append("127.0.0.1")
        return [(2, 1, 6, "", (ip, 80)) for ip in values]

    monkeypatch.setattr(network.socket, "getaddrinfo", addresses)
    monkeypatch.setattr(network.socket, "create_connection", lambda *a, **kw: Mock())
    response = Mock(status=302 if scenario == "private_redirect" else 200)
    headers = {
        "Location": "http://127.0.0.1/admin",
        "Content-Type": "text/html",
        "Content-Length": "6000000" if scenario == "oversized" else "5000",
    }
    response.getheader.side_effect = lambda key, default=None: headers.get(key, default)
    response.read1.side_effect = [page().payload, b""]
    connection = Mock()
    connection.getresponse.return_value = response
    monkeypatch.setattr(network.http.client, "HTTPConnection", lambda *a, **kw: connection)
    with pytest.raises(ValueError):
        network.fetch("http://public.example/article")
