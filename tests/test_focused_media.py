from copy import deepcopy
from hashlib import sha256
import json

from fastapi.testclient import TestClient
import pytest

from getinfo.workbench import focused_media as fm, reading_stream as stream
from getinfo.workbench.app import create_workbench_app
from getinfo.workbench.ingest import Article
from getinfo.workbench.store import WorkbenchStore


@pytest.fixture
def azure(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path.resolve()))
    root = stream.workspace_path()
    directory = root / "publisher-layouts/resources"
    directory.mkdir(parents=True)
    url = fm.URLS["azure"]
    src = fm.UPLOADS + "11/fixture.jpg"
    variant = fm.UPLOADS + "11/fixture-small.jpg"
    hero = fm.UPLOADS + "11/fixture-cover.webp"
    payload = b"test-only publisher bytes"
    digest = sha256(payload).hexdigest()
    monkeypatch.setattr(fm, "AZURE_RASTERS", {variant: digest, hero: "0" * 64})
    path = directory / sha256(variant.encode()).hexdigest()
    path.write_bytes(payload)
    raw = (f'<link rel="canonical" href="{url}"><main><div class="card-block--hero"><img src="{hero}"></div>'
           f'<div class="MSTTSPlayerContentSource"><figure><img alt="A" src="{src}" srcset="{variant} 320w" '
           'onerror="bad()"><figcaption>Board.</figcaption></figure></div></main>').encode()
    body = f"Before.\n\n![A]({src})\n\nBoard.\n\nAfter."
    item = dict(url=url, sections=stream.section_views(stream.split_source_sections(body)))
    return root, item, raw, src, variant, path, digest


def test_only_captured_declared_bytes_in_exact_section_and_caption(azure):
    root, item, raw, src, variant, path, digest = azure
    before = deepcopy(item)
    sections, assets = fm.build_focused_media(root, item, raw)
    cover, fig = sections["s1"]
    assert cover["start"] == cover["end"] == 0 and cover["images"][0]["assetId"] is None
    assert (fig["start"], fig["end"], fig["captionLine"]) == (2, 5, 4)
    assert fig["images"] == [dict(sourceUrl=src, assetId=digest, alt="A", variantUrl=variant)]
    assert assets == {digest: ("image/jpeg", path.read_bytes())}
    assert item == before
    for bad in [raw.replace(variant.encode(), b"https://other.test/a.jpg"),
                raw.replace(src.encode(), b"https://other.test/undeclared.jpg")]:
        assert not fm.build_focused_media(root, item, bad)[1]
    assert fm.build_focused_media(root, item, raw.replace(item["url"].encode(), b"https://other.test")) == ({}, {})
    path.write_bytes(b"not the reviewed publisher response")
    with pytest.raises(ValueError, match="differ"):
        fm.build_focused_media(root, item, raw)
    path.unlink()
    path.symlink_to(root / "foreign")
    with pytest.raises(ValueError, match="Redirected"):
        fm.build_focused_media(root, item, raw)


def test_image_in_a_code_sample_or_ambiguous_position_does_not_mint_an_asset(azure):
    root, item, raw, *_ = azure
    s = item["sections"][0]
    line = s["body"].splitlines()[2]
    for body in (f"```markdown\n{line}\n```", f"{line}\n\nSome text\n\n{line}"):
        s["body"] = body
        sections, assets = fm.build_focused_media(root, item, raw)
        assert not assets and len(sections["s1"]) == 1


def test_diagram_verifies_full_transcript_and_exports_no_publisher_attributes(tmp_path):
    url = fm.URLS["openai"]
    raw = (f'<link rel="canonical" href="{url}"><article class="blog-prose-content"><h2>Access</h2>'
           '<div data-markdown-export="illustration"><figure aria-label="Layers" class="monitoring-diagram">'
           '<dl class="layers injected" onclick="bad()"><dt>Tools</dt><dd style="background:url(bad)">'
           'Observe</dd></dl></figure></div></article>').encode()
    item = dict(url=url, sections=[dict(id="s2", heading="Access", body="Before\n\nLayers\n\nTools  \nObserve\n\nAfter")])
    blocks, assets = fm.build_focused_media(tmp_path, item, raw)
    fig, = blocks["s2"]
    assert (fig["start"], fig["end"], fig["label"], assets) == (2, 6, "Layers", {})
    assert "Observe" in json.dumps(fig) and all(x not in json.dumps(fig) for x in ("onclick", "bad", "injected"))
    assert fm.build_focused_media(tmp_path, item, raw.replace(b"Observe", b"Different")) == ({}, {})


def test_asset_route_is_scoped_to_a_real_article_version(azure, monkeypatch):
    root, item, raw, _, _, path, digest = azure
    store = WorkbenchStore(root)
    rows = []
    for key, url, body, original in [
        ("azure", item["url"], item["sections"][0]["body"], raw),
        ("openai", "https://example.test/other", "Other", b"Other")
    ]:
        r = store.reader(store.save_article(Article(url, key, body, original, "text/html"))["id"])
        rows.append(dict(key=key, eventId=r["id"], documentId=r["documentId"], versionId=r["versionId"],
                         title=key, bodyHash=r["bodyHash"], kind="original", publishedAt=None, author=None,
                         publisher=key, sections=stream.split_source_sections(body)))
    (root / "stream-sources.json").write_text(json.dumps(dict(schema=1, sources=rows)))
    editorial = root / "fixture.json"
    editorial.write_text("[]")
    monkeypatch.setattr(stream, "EDITORIAL", editorial)
    app = create_workbench_app(root, start_worker=False, reading_stream_demo=True)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        pages = c.get(stream.PREFIX).json()["items"]
        article = next(p for p in pages if p["id"] == rows[0]["eventId"])
        assert article["url"] == item["url"].rstrip("/")
        assert article["focusedMedia"]["versionId"] == rows[0]["versionId"]
        get = lambda v, m: c.get(f"{stream.PREFIX}/asset/{v}", params={"media":m})
        res = get(rows[0]["versionId"], digest)
        assert res.content == path.read_bytes() and res.headers["content-type"] == "image/jpeg"
        assert res.headers["cross-origin-resource-policy"] == "same-origin"
        assert res.headers["x-content-type-options"] == "nosniff"
        assert get(rows[1]["versionId"], digest).status_code == 404
        assert get(rows[0]["versionId"], "../private").status_code == 404
        assert c.get(res.url, headers={"sec-fetch-site":"cross-site"}).status_code == 403
