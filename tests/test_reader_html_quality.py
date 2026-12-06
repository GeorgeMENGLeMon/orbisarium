import pytest

from getinfo.workbench import ingest
from getinfo.workbench.network import Response


URL = "https://example.org/notes/entry"
TEXT = "The experiment compared two independent groups under controlled conditions. " * 5


def page(main, head="<title>Lab notes</title>"):
    return f"<html><head>{head}</head><body>{main}</body></html>".encode()


def test_full_text_comes_from_same_capture_as_raw(monkeypatch):
    raw = page(f'<article><h2>Result</h2><p>{TEXT}<code>mean(x)</code></p>'
               '<pre><code>if x:\n    f(x)</code></pre>'
               '<p><a href="./data">Measurements</a></p>'
               '<aside>Related pages</aside><p hidden>hidden finding</p></article>')
    result = ingest.classify_html(URL, raw, "text/html")
    assert result.status == "FULL_TEXT"
    article = result.article
    assert article.payload is raw
    for fragment in ("## Result", "`mean(x)`", "if x:\n    f(x)", "[Measurements](https://example.org/notes/data)"):
        assert fragment in article.body
    assert "Related pages" not in article.body and "hidden finding" not in article.body
    monkeypatch.setattr(ingest, "fetch", lambda url: Response(url, raw, "text/html"))
    assert ingest.capture(URL) == article


@pytest.mark.parametrize(("raw", "status"), [
    (page("<article><p>A preliminary observation from the first trial.</p></article>"), "EXCERPT_ONLY"),
    (page(f"<article><p>{TEXT}</p><a href='/full'>Read full article</a></article>"), "EXCERPT_ONLY"),
    (page("", '<meta property="og:title" content="Known title"><meta name="description" content="SEO summary">'), "METADATA_ONLY"),
    (page("<main>" + "<p><a href='/index'>Other research from the lab</a></p>" * 40 + "</main>"), "METADATA_ONLY"),
    (page("<ul>" + "<li>Previous entries</li>" * 40 + "</ul>"), "METADATA_ONLY"),
    (page(f"<main>{('<article><p>' + TEXT + '</p></article>') * 2}</main>"), "METADATA_ONLY"),
    (page(f"<form>Sign in to continue</form><article><p>{TEXT}</p></article>"), "BLOCKED"),
    (page(f"<article><p>{TEXT}</p><p>Subscribe to continue reading</p></article>"), "BLOCKED"),
    (page("<div>Checking your browser</div>", "<title>Just a moment</title>"), "BLOCKED"),
    (page(f"<p>{TEXT}</p>")[:-10], "FAILED"),
    (b"", "FAILED"),
])
def test_not_full_text_never_returns_a_storable_article(raw, status):
    result = ingest.classify_html(URL, raw, "text/html")
    assert result.status == status
    assert result.article is None and result.reason
    assert bool(result.excerpt) == (status == "EXCERPT_ONLY")
    with pytest.raises(ValueError):
        ingest.extract_article(URL, raw, "text/html")


@pytest.mark.parametrize(("code", "expected"), [(206, "FAILED"), (403, "BLOCKED"), (429, "BLOCKED"), (503, "FAILED")])
def test_known_http_status_overrides_plausible_body(code, expected):
    result = ingest.classify_html(URL, page(f"<article><p>{TEXT}</p></article>"), "text/html", status_code=code)
    assert result.status == expected and result.article is None


def test_injected_policy_denial_does_not_retry(monkeypatch):
    def deny(url):
        raise ValueError("robots denied")

    monkeypatch.setattr(ingest, "fetch", lambda url: pytest.fail("unexpected fallback"))
    with pytest.raises(ValueError, match="robots denied"):
        ingest.capture(URL, fetcher=deny)


def test_div_prose_and_fences_in_technical_article():
    raw = page(f"<main><div>{TEXT}</div><pre>example:\n```\nend.</pre></main>")
    article = ingest.extract_article(URL, raw, "text/html")
    assert TEXT.strip() in article.body
    assert "````\nexample:\n```\nend.\n````" in article.body
