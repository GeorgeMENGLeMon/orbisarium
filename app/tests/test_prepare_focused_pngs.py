from io import BytesIO
import json

from PIL import Image
import pytest

from scripts import prepare_focused_pngs as cli
from getinfo.workbench import focused_media, focused_png_cache as cache, network
from getinfo.workbench.network import Response


def picture():
    out = BytesIO()
    Image.new("RGB", (7, 5), color="green").save(out, format="PNG")
    return out.getvalue()


def test_one_fetch_fills_both_version_slots_and_cached_run_does_not_fetch(tmp_path):
    roots = [tmp_path/"5253", tmp_path/"5254"]
    e = cache.EDITIONS[0]
    calls = []
    data = picture()
    def fetch(url, **options):
        calls.append(url)
        options["redirect_policy"](url)
        return Response(url, data, "image/png; charset=binary")
    assert cli.process(roots, e)["images"][0]["status"] == "missing"
    assert not roots[0].exists()
    result = cli.process(roots, e, fetch)["images"][0]
    assert result["status"] == "captured" and result["size"] == [7, 5]
    assert calls == list(e.urls)
    assert cli.process(roots, e, lambda *a, **k: pytest.fail("cache hit fetched again"))["images"][0]["status"] == "cached"
    for root in roots:
        meta, actual = cache.read_slot(root, e, e.urls[0])
        assert (meta, actual) == (cache.receipt(e, e.urls[0], data), data)
        assert meta["sha256"] == result["sha256"] and meta["originalSha256"] == e.original_hash


@pytest.mark.parametrize("failure", ["robots", "timeout", "redirect", "mime", "invalid-png", "wrong-final", "corrupt-idat"])
def test_first_failure_stops_source_and_writes_only_an_attempt_record(tmp_path, failure):
    e = cache.EDITIONS[1]
    roots = [tmp_path/"5253", tmp_path/"5254"]
    calls = []
    def fetch(url, **options):
        calls.append(url)
        if failure == "robots": raise PermissionError("Blocked by robots.txt")
        if failure == "timeout": raise TimeoutError("timed out")
        if failure == "redirect": options["redirect_policy"](e.urls[1])
        data = picture()
        if failure == "invalid-png": data = b"<html>fake</html>"
        if failure == "corrupt-idat":
            pos = data.index(b"IDAT") + 5
            data = data[:pos] + bytes([data[pos] ^ 255]) + data[pos+1:]
        return Response(e.urls[1] if failure == "wrong-final" else url, data, "text/html" if failure == "mime" else "image/png")
    report = cli.process(roots, e, fetch)
    assert calls == [e.urls[0]]
    assert [r["status"] for r in report["images"]] == ["stopped"] + ["not-attempted"] * 8
    for root in roots:
        assert not list(root.rglob("*.png"))
        assert json.loads(next(root.rglob("last-attempt.json")).read_bytes()) == report


def test_real_public_session_checks_robots_and_never_retries_transport_timeout(monkeypatch):
    url = cache.EDITIONS[0].urls[0]
    robot = "https://news.mit.edu/robots.txt"
    calls = []
    def refused(target, **_):
        calls.append(target)
        return Response(target, b"User-agent: *\nDisallow: /sites/\n", "text/plain")
    monkeypatch.setattr(network, "fetch", refused)
    with pytest.raises(PermissionError, match="robots"):
        cli.public_session()(url)
    assert calls == [robot]
    def timeout(target, **_):
        calls.append(target)
        raise network.FetchError("response_headers", "timed out")
    calls.clear()
    monkeypatch.setattr(network, "fetch", timeout)
    with pytest.raises(OSError, match="timed out"):
        cli.public_session()(url)
    assert calls == [robot]


def test_offline_reader_requires_exact_original_version_url_and_bytes(tmp_path, monkeypatch):
    url = cache.EDITIONS[0].urls[0]
    article = cli.URLS["mit"]
    raw = (f'<link rel="canonical" href="{article}"><div class="news-article--image-item">'
           f'<img data-src="{url}" alt="Robot"></div>').encode()
    e = cache.Edition("mit", "fixture-version", cache.sha(raw), (url,))
    monkeypatch.setattr(cache, "EDITIONS", (e,))
    data = picture()
    cli.process([tmp_path], e, lambda u, **_: Response(u, data, "image/png"))
    item = dict(url=article, versionId=e.version, sections=[dict(id="s1", heading="Intro", body=f"![Robot]({url})")])
    sections, assets = focused_media.build_focused_media(tmp_path, item, raw)
    assert assets == {cache.sha(data): ("image/png", data)}
    assert sections["s1"][0]["images"][0]["assetId"] == cache.sha(data)
    assert not focused_media.build_focused_media(tmp_path, {**item, "versionId":"other"}, raw)[1]
    assert not focused_media.build_focused_media(tmp_path, item, raw + b" ")[1]
    path = cache.slot(tmp_path, e, url)
    meta = json.loads((path/"receipt.json").read_bytes())
    (path/"receipt.json").write_text(json.dumps({**meta, "url":"https://unrelated.test/asset.png"}))
    with pytest.raises(ValueError, match="receipt"):
        focused_media.build_focused_media(tmp_path, item, raw)
    with pytest.raises(ValueError, match="approved"):
        cache.read_slot(tmp_path, e, "https://arxiv.org/other.svg")
