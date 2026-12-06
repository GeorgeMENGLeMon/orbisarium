from hashlib import sha256
from io import BytesIO

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from getinfo.workbench import publisher_hero as hero
from getinfo.workbench import reading_stream as stream
from getinfo.workbench.app import create_workbench_app
from getinfo.workbench.ingest import Article
from getinfo.workbench.network import Response
from getinfo.workbench.publisher_snapshot import snapshot_file
from getinfo.workbench.store import WorkbenchStore


def original(url):
    return (f'<link rel="canonical" href="{hero.ARTICLE_URL}"><meta property="og:image" content="{url}">'
            f'<main><picture><img src="{url}" alt="Source alt" width="2048" height="768">'
            '</picture></main>').encode()


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path.resolve()))
    root = stream.workspace_path()
    (root / "originals").mkdir(parents=True)
    (root / "originals/openai.html").write_bytes(original(hero.HERO_URL))
    out = BytesIO()
    Image.new("RGB", (2048, 768)).save(out, format="WEBP", lossless=True)
    data = out.getvalue()
    monkeypatch.setattr(hero, "HERO_SHA256", sha256(data).hexdigest())
    return root, data


def test_capture_and_offline_copy_are_exact(prepared, tmp_path):
    root, data = prepared
    def fetch(url, *, redirect_policy):
        assert url == hero.HERO_URL
        with pytest.raises(ValueError):
            redirect_policy("https://example.org/")
        return Response(url, data, "image/webp")

    hero.prepare_publisher_hero(root, fetch)
    hero.prepare_publisher_hero(root)
    dest = tmp_path / "preview"
    (dest / "originals").mkdir(parents=True)
    (dest / "originals/openai.html").write_bytes(original(hero.HERO_URL))
    hero.copy_publisher_hero(root, dest)
    assert hero.read_publisher_hero(dest) == data


@pytest.mark.parametrize("failure", ["foreign-declaration", "wrong-final-url", "wrong-mime", "html", "other-image"])
def test_capture_refuses_substitution(prepared, failure):
    root, data = prepared
    if failure == "foreign-declaration":
        (root / "originals/openai.html").write_bytes(original("https://example.org/cover.webp"))
    def fetch(url, **_):
        assert failure != "foreign-declaration", "an unapproved declaration must never be fetched"
        return Response("https://example.org/" if failure == "wrong-final-url" else url,
                        b"<html>" if failure == "html" else data + b"extra" if failure == "other-image" else data,
                        "text/plain" if failure == "wrong-mime" else "image/webp")
    with pytest.raises(ValueError):
        hero.prepare_publisher_hero(root, fetch)
    assert hero.read_publisher_hero(root) is None


def test_tampered_cache_is_not_served_or_overwritten(prepared):
    root, data = prepared
    target = root / hero.LOCAL_HERO
    target.write_bytes(data + b"<script>")
    with pytest.raises(ValueError):
        hero.prepare_publisher_hero(root, lambda *a, **kw: pytest.fail("unexpected network access"))
    assert target.read_bytes() == data + b"<script>"
    target.unlink()
    target.symlink_to(root / "originals/openai.html")
    with pytest.raises(ValueError):
        hero.read_publisher_hero(root)


def test_demo_get_is_version_bound_and_has_only_local_presentation(prepared, monkeypatch):
    import json

    root, data = prepared
    (root / hero.LOCAL_HERO).write_bytes(data)
    store = WorkbenchStore(root)
    rows = []
    for key, url, raw in [("openai", hero.ARTICLE_URL, original(hero.HERO_URL)),
                          ("azure", "https://example.org/azure", b"Other article")]:
        r = store.reader(store.save_article(Article(url, key, key, raw, "text/html"))["id"])
        rows.append(dict(key=key, eventId=r["id"], documentId=r["documentId"], versionId=r["versionId"],
                         title=key, bodyHash=r["bodyHash"], kind="original", publishedAt=None, author=None,
                         publisher=key, sections=stream.split_source_sections(key)))
    (root / "stream-sources.json").write_text(json.dumps(dict(schema=1, sources=rows)))
    path = root / "editorial.json"
    path.write_text("[]")
    monkeypatch.setattr(stream, "EDITORIAL", path)
    def client():
        return TestClient(create_workbench_app(root, start_worker=False, reading_stream_demo=True),
                          base_url="http://127.0.0.1:5253")
    with client() as c:
        article, other = c.get(stream.PREFIX).json()["items"]
        url = f"{stream.PREFIX}/asset/{article['versionId']}"
        assert article["publisherPresentation"] == dict(heroUrl=url, heroAlt="Source alt", width=2048, height=768)
        assert "publisherPresentation" not in other
        (root / hero.LOCAL_HERO).unlink()  # Path substitution after validation cannot change the response.
        res = c.get(url)
        assert res.content == data and res.headers["content-type"] == "image/webp"
        assert res.headers["x-content-type-options"] == "nosniff"
        assert c.get(url, headers={"sec-fetch-site": "cross-site"}).status_code == 403
        assert c.get(url.replace(article["versionId"], other["versionId"])).status_code == 404
        assert c.post(url).status_code == 403
    with client() as c:
        assert all("publisherPresentation" not in i for i in c.get(stream.PREFIX).json()["items"])
        assert c.get(url).status_code == 404

    stale = snapshot_file(root, "other-version")
    stale.parent.mkdir()
    stale.write_text("<main>older page</main>")
    with client() as c:
        assert "publisherPresentation" not in c.get(stream.PREFIX).json()["items"][0]
    snapshot_file(root, article["versionId"]).write_text("<main>matching page</main>")
    with client() as c:
        snapshot = f"{stream.PREFIX}/publisher-layout/{article['versionId']}"
        assert c.get(stream.PREFIX).json()["items"][0]["publisherPresentation"] == dict(snapshotUrl=snapshot)
        # The launcher owns this GET handler, not the Workbench; its middleware permits only this shape.
        assert c.get(snapshot).status_code == 404
        assert c.get(snapshot + "/anything").status_code == 403
        assert c.post(snapshot).status_code == 403
