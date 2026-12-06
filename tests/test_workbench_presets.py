import pytest

from getinfo.workbench.network import FetchError, Response
from getinfo.workbench.presets import discover, load_presets


def preset(key):
    return next(p for p in load_presets() if p["id"] == key)


def parse(key, payload, mime="application/xml"):
    source = preset(key)
    calls = []

    def fetch(url, *, max_bytes, deadline_seconds, redirect_policy):
        calls.append(url)
        assert 0 < max_bytes <= 4_000_000 and 0 < deadline_seconds <= 20
        redirect_policy(url)
        with pytest.raises(ValueError):
            redirect_policy("https://elsewhere.example/login")
        return Response(url, payload.encode(), mime)

    rows = discover(source, fetch)
    assert calls == [source["url"]]
    return rows


def test_catalog_is_packaged_complete_and_returns_fresh_dicts():
    rows = load_presets()
    assert len(rows) == len({p["url"] for p in rows}) == 12
    assert {p["id"] for p in rows} == {
        "arxiv-cs-ai", "arxiv-cs-lg", "arxiv-cs-cl", "arxiv-cs-dc", "arxiv-cs-pf",
        "google-research", "deepmind", "openai-news", "openai-developer",
        "openai-changelog", "hashgraph", "lilian-weng",
    }
    assert all(set(p) == {"id", "name", "url", "enabled", "kind"} for p in rows)
    rows[0]["name"] = "edited"
    assert load_presets()[0]["name"] != "edited"


def test_arxiv_announcements_are_not_paper_dates_and_dc_creator_is_retained():
    item = """<item><title>Paper</title><link>https://arxiv.org/abs/1234.56789</link>
        <pubDate>Thu, 05 Nov 2026 00:00:00 -0500</pubDate><dc:creator>A, B</dc:creator>
        <description>&lt;p&gt;An abstract&lt;/p&gt;</description></item>"""
    rows = parse("arxiv-cs-cl", '<rss xmlns:dc="http://purl.org/dc/elements/1.1/"><channel>'
                 + item * 2 + "</channel></rss>")
    assert rows == [dict(url="https://arxiv.org/abs/1234.56789", title="Paper", author="A, B",
                         published_at=None, updated_at=None, excerpt="An abstract")]


def test_atom_relative_alternate_author_and_independent_partial_dates():
    rows = parse("lilian-weng", """<feed xmlns="http://www.w3.org/2005/Atom"><entry>
      <title>Research notes</title><link rel="self" href="/api/notes"/><link href="/posts/notes/"/>
      <updated>2026-10</updated><author><name>A</name></author><author><name>B</name></author>
      <summary>Short note</summary></entry></feed>""")
    assert rows == [dict(url="https://lilianweng.github.io/posts/notes/", title="Research notes",
                         author="A, B", excerpt="Short note", published_at=None, updated_at="2026-10")]


def test_feed_filters_unofficial_and_non_blog_links_and_bounds_output():
    links = ["https://research.google.evil.example/blog/fake", "//127.0.0.1/blog/local",
             "/learn/docs", "/blog/", "https://research.google/blog/../login",
             "/blog/%2e%2e/login", "/blog/%252e%252e/login",
             "/blog/%5c..%5clogin", "/blog/post%2f..%2f..%2flogin"
             ] + [f"/blog/post-{i}" for i in range(35)]
    rows = parse("google-research", "<rss><channel>" + "".join(
        f"<item><link>{url}</link><title>Post</title><pubDate>2026-11-01</pubDate></item>"
        for url in links) + "</channel></rss>")
    assert len(rows) == 25
    assert rows[0]["url"] == "https://research.google/blog/post-0"
    assert rows[0]["published_at"] == "2026-11-01"
    assert rows[-1]["url"].endswith("/post-24")


def test_developer_cards_do_not_invent_year_or_include_navigation():
    page = """<main><a href="/blog/unrelated">Navigation</a>
      <a class="resource-item" href="/blog/demo"><div>Oct 14</div>
      <div class="line-clamp-2">Demo</div><p>The excerpt.</p></a></main>"""
    assert parse("openai-developer", page, "text/html") == [
        dict(url="https://developers.openai.com/blog/demo", title="Demo", published_at=None,
             updated_at=None, excerpt="The excerpt.", author=None)]


def test_changelog_returns_document_not_linked_guides_or_invented_entry_urls():
    page = """<main><h1>Changelog</h1><section><h3>November, 2026</h3>
      <div><div data-variant="outline">Nov 4</div><div class="_ChangelogMarkdown_x">
      <p>Released <a href="/api/docs/models/something">a model</a>.</p></div></div></section></main>"""
    rows = parse("openai-changelog", page, "text/html")
    assert len(rows) == 1 and rows[0]["url"] == preset("openai-changelog")["url"]
    assert "a model" in rows[0]["excerpt"]
    assert rows[0]["updated_at"] is None and rows[0]["published_at"] is None


def test_disabled_or_tampered_presets_never_fetch():
    def never(*args, **kwargs):
        pytest.fail("unexpected network access")
    source = preset("openai-news")
    assert discover(dict(source, enabled=False), never) == []
    with pytest.raises(ValueError):
        discover(dict(source, url="https://elsewhere.example/"), never)


def test_fetch_failure_propagates_without_fallback():
    calls = []
    def fail(url, **kwargs):
        calls.append(url)
        raise FetchError("response_headers", "HTTP 403")
    with pytest.raises(FetchError, match="403"):
        discover(preset("openai-news"), fail)
    assert len(calls) == 1


@pytest.mark.parametrize("bad", ["<html>Sign in</html>", "<rss>", "<!DOCTYPE rss><rss/>"])
def test_malformed_and_nonfeeds_are_not_empty_feeds(bad):
    with pytest.raises(ValueError):
        parse("google-research", bad)
    assert parse("google-research", "<rss><channel/></rss>") == []
