import threading

import pytest

from getinfo.workbench.collection import Collection, PublicSession, mark_workspace, now
from getinfo.workbench.network import FetchError, Response
from getinfo.workbench.store import WorkbenchStore


def test_private_or_existing_workspace_never_reused(tmp_path):
    (tmp_path / "private").touch()
    with pytest.raises(ValueError, match="empty"):
        mark_workspace(tmp_path)
    fresh = tmp_path / "reading"
    mark_workspace(fresh)
    mark_workspace(fresh)


def test_policy_denies_wildcard_and_does_not_get_body():
    requests = []

    def fetch(url, **kw):
        requests.append(url)
        return Response(url, b"User-agent: *\nDisallow: /*secret", "text/plain")

    with pytest.raises(PermissionError, match="robots"):
        PublicSession(threading.Event(), fetch)("https://example.org/a/secret")
    assert requests == ["https://example.org/robots.txt"]


def test_robots_unavailable_is_not_empty_feed():
    def offline(url, **kw):
        raise FetchError("dns", "offline")

    with pytest.raises(FetchError):
        PublicSession(threading.Event(), offline)("https://example.org/article")


@pytest.mark.parametrize("problem,expected", [("HTTP 403", 1), ("timed out", 2)])
def test_denial_final_transient_bounded(problem, expected):
    calls = []

    def broken(url, **kwargs):
        calls.append(url)
        raise FetchError("response_headers", problem)

    class NoSleep:
        def wait(self, seconds):
            return False

    session = PublicSession(NoSleep(), broken)
    with pytest.raises(FetchError):
        session("https://example.org/story")
    with pytest.raises(ValueError, match=problem):
        session("https://example.org/other")
    assert calls == ["https://example.org/robots.txt"] * expected


def test_health_is_not_reader_quality_and_restart_does_not_recollect(tmp_path, monkeypatch):
    from getinfo.workbench import presets

    store = WorkbenchStore(tmp_path)
    collection = Collection(store)
    source = next(p for p in collection.state()["presets"] if p["id"] == "google-research")
    row = dict(
        title="Example",
        url="https://research.google/blog/item/",
        published_at=now(),
        updated_at=None,
        author=None,
        excerpt="Feed excerpt",
    )
    monkeypatch.setattr(presets, "discover", lambda *args: [row])
    monkeypatch.setattr(
        PublicSession, "__call__", lambda *args: (_ for _ in ()).throw(PermissionError("HTTP 403"))
    )
    job = dict(id="one", status="running", processed=0, total=1, error=None)
    collection.run(job, [source])
    state = collection.state()
    health = next(p for p in state["presets"] if p["id"] == source["id"])
    assert health["lastSuccess"] and health["status"] == "ok"
    assert health["counts"]["BLOCKED"] == 1 and state["job"]["status"] == "partial"
    (entry,) = state["articles"]
    assert (
        entry["quality"] == "BLOCKED"
        and entry["eventId"] is None
        and entry["excerpt"] == "Feed excerpt"
    )
    restarted = Collection(store)
    restarted.startup()
    assert restarted.thread is None and restarted.state()["job"]["id"] == "one"
    restarted.set_enabled(source["id"], False)
    assert not next(p for p in restarted.state()["presets"] if p["id"] == source["id"])["enabled"]


def test_recent_cutoff_and_duplicate_urls(tmp_path, monkeypatch):
    from getinfo.workbench import presets

    c = Collection(WorkbenchStore(tmp_path))
    s = next(p for p in c.state()["presets"] if p["id"] == "arxiv-cs-ai")
    current = dict(
        title="Example", url="https://arxiv.org/abs/1234", published_at=None, excerpt="Summary"
    )
    old = {**current, "url": "https://arxiv.org/abs/5678", "published_at": "2020-01-01"}
    monkeypatch.setattr(presets, "discover", lambda *args: [current, old, current])
    monkeypatch.setattr(presets, "enrich_arxiv", lambda item, session: item)
    for id_ in ["first", "second"]:
        c.run(dict(id=id_, status="running", processed=0, total=1), [s])
    (e,) = c.state()["articles"]
    assert e["quality"] == "EXCERPT_ONLY" and e["publishedAt"] is None and e["eventId"] is None


def test_version_replay_and_failed_recheck_keeps_readable_snapshot(tmp_path):
    c = Collection(WorkbenchStore(tmp_path))
    source = {"id": "news", "name": "Example"}
    row = dict(url="https://example.org/news", title="Lab report", excerpt="Feed summary")

    def capture(version):
        html = (
            "<html><head><title>Lab report</title></head><body><article><h1>Lab report</h1>"
            + "<p>"
            + "The first paragraph explains the proposed method in reproducible detail. " * 5
            + "</p><h2>Results</h2><p>"
            + "The second paragraph compares limitations with earlier results. " * 5
            + version
            + "</p></article></body></html>"
        )
        return lambda url: Response(url, html.encode(), "text/html")

    initial = c.record("one", source, row, capture("first"), True)
    assert initial["quality"] == "FULL_TEXT", initial["reason"]
    duplicate = c.record("two", source, row, capture("first"), True)
    assert duplicate["versionId"] == initial["versionId"]
    updated = c.record("three", source, row, capture("second"), True)
    assert updated["versionId"] != initial["versionId"] and updated["eventId"] == initial["eventId"]
    retained = c.record(
        "four", source, row, lambda _: (_ for _ in ()).throw(PermissionError("access denied")), True
    )
    assert retained["lastAttemptQuality"] == "BLOCKED" and retained["eventId"] == initial["eventId"]
    assert len(c.state()["articles"]) == 1


def test_cancel_and_interrupted_bootstrap_are_not_automatically_retried(tmp_path):
    c = Collection(WorkbenchStore(tmp_path))
    c.stop.set()
    c.run(dict(id="one", status="running", processed=0, total=1), [{"id": "unused"}])
    assert c.state()["job"]["status"] == "cancelled"
    c.save_job(dict(id="two", status="running", processed=1, total=3))
    c.startup()
    assert c.state()["job"]["status"] == "interrupted" and c.thread is None


def test_opt_in_api_is_local_and_session_protected(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from getinfo.workbench.app import create_workbench_app

    path = "/api/v1/workbench/collection"
    monkeypatch.setattr(Collection, "startup", lambda self: None)
    for enabled in (False, True):
        app = create_workbench_app(
            tmp_path / str(enabled), start_worker=False, public_collection=enabled
        )
        with TestClient(app, base_url="http://localhost") as client:
            state = client.get(path)
            if not enabled:
                assert state.status_code == 404
                continue
            assert state.status_code == 200 and state.json()["articles"] == []
            endpoint = path + "/presets/google-research"
            assert client.post(endpoint, json={"enabled": False}).status_code == 403
            token = client.get("/api/v1/workbench/session").json()["token"]
            headers = {"Origin": "http://localhost", "X-Workbench-Token": token}
            assert (
                client.post(endpoint, headers=headers, json={"enabled": False}).json()["enabled"]
                is False
            )
            assert (
                client.post(
                    path + "/cancel", headers={**headers, "Origin": "https://bad.example"}
                ).status_code
                == 403
            )
