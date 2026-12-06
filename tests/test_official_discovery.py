from __future__ import annotations

from datetime import date

import pytest


def test_openai_feed_requires_explicit_research_category_and_keeps_date():
    from getinfo.collectors.official_discovery import CHANNELS, discover_feed

    payload = b'''<rss><channel><item><title>Research paper</title><link>https://openai.com/index/paper</link>
    <category>Publication</category><pubDate>Tue, 06 Oct 2026 12:00:00 GMT</pubDate></item>
    <item><title>Customer story</title><link>https://openai.com/index/customer</link></item>
    <item><link>https://evil.test/index/paper</link><category>Research</category></item></channel></rss>'''
    items = discover_feed(payload, "https://openai.com/news/rss.xml", CHANNELS["src_openai_research"])
    assert len(items) == 1
    assert items[0].published_at == "2026-10-06T12:00:00+00:00"
    assert items[0].publication_source == "feed.pubDate"
    assert items[0].discovered_from == ["https://openai.com/news/rss.xml"]


def test_deepmind_official_outbound_cards_and_month_precision():
    from getinfo.collectors.official_discovery import CHANNELS, discover_index

    payload = b'''<html><main><article class="card-blog"><h3>Embedding</h3><time datetime="October 2026"></time>
    <a href="https://blog.google/innovation-and-ai/technology/developers-tools/embedding/?utm_source=gdm">Learn more</a></article>
    <article class="card-blog"><h3>Old</h3><time datetime="June 2026"></time>
    <a href="/blog/old/">Learn more</a></article>
    <a href="/blog/page/2/">2</a><a href="https://evil.test/blog/page/3/">3</a></main></html>'''
    items, pages = discover_index(payload, "https://deepmind.google/blog/", CHANNELS["src_google_deepmind_blog"])
    assert len(items) == 2
    assert items[0].url == "https://blog.google/innovation-and-ai/technology/developers-tools/embedding"
    assert items[0].published_at == "2026-10"
    assert items[0].date_precision == "month"
    assert items[0].window_status(date(2026, 7, 9), date(2026, 10, 9)) == "needs_article_date"
    assert items[1].window_status(date(2026, 7, 9), date(2026, 10, 9)) == "outside"
    assert pages == ["https://deepmind.google/blog/page/2"]


def test_sitemap_lastmod_is_not_a_publication_date_and_team_is_excluded():
    from getinfo.collectors.official_discovery import CHANNELS, discover_sitemap

    payload = b'''<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
    <url><loc>https://www.anthropic.com/research/paper</loc><lastmod>2026-09-01</lastmod></url>
    <url><loc>https://www.anthropic.com/research/team/alignment</loc></url>
    <url><loc>https://evil.test/research/paper</loc></url></urlset>'''
    items = discover_sitemap(payload, "https://www.anthropic.com/sitemap.xml", CHANNELS["src_anthropic_research"])
    assert len(items) == 1
    assert items[0].published_at is None and items[0].updated_at == "2026-09-01"
    assert items[0].window_status(date(2026, 7, 9), date(2026, 10, 9)) == "needs_article_date"


@pytest.mark.parametrize("payload", [b'<!DOCTYPE rss><rss/>', b'<!ENTITY x SYSTEM "file:///etc/passwd"><rss/>'])
def test_xml_discovery_rejects_declarations(payload):
    from getinfo.collectors.official_discovery import CHANNELS, discover_feed
    with pytest.raises(ValueError):
        discover_feed(payload, "https://openai.com/news/rss.xml", CHANNELS["src_openai_research"])


def test_doc_index_deduplicates_and_retains_only_official_english_paths():
    from getinfo.collectors.official_discovery import CHANNELS, discover_document_index

    payload = b'''# Official docs\n\n[Tool use](https://platform.claude.com/docs/en/tools.md)
    [Again](https://platform.claude.com/docs/en/tools.md)
    [Chinese](https://platform.claude.com/docs/zh-CN/tools.md)
    [Not official](https://evil.test/docs/en/tools.md)
    [Console](https://platform.claude.com/login)'''
    items = discover_document_index(payload, "https://platform.claude.com/llms.txt", CHANNELS["src_claude_developer_docs"])
    assert len(items) == 1
    assert items[0].url == "https://platform.claude.com/docs/en/tools.md"
    assert items[0].content_kind == "developer_documentation"


def test_full_doc_bundle_requires_source_boundaries_and_keeps_per_page_payload():
    from getinfo.collectors.official_discovery import CHANNELS, split_document_bundle

    payload = ("# First\nSource: https://code.claude.com/docs/en/first\n\n"+"First content. "*30+
               "\n\n# Second\nSource: https://code.claude.com/docs/en/second\n\n"+"Second content. "*30).encode()
    items = split_document_bundle(payload, CHANNELS["src_claude_code_docs"])
    assert len(items) == 2
    assert items[0].url == "https://code.claude.com/docs/en/first"
    assert "First content" in items[0].body and "Second content" not in items[0].body
    assert "Second content" in items[1].body
    assert all(i.published_at is None for i in items)


def test_platform_full_bundle_uses_yaml_frontmatter_source_boundaries():
    from getinfo.collectors.official_discovery import CHANNELS, split_document_bundle
    payload = ('# Full official documentation\n\n---\ntitle: Tool use\n'
               'url: https://platform.claude.com/docs/en/tools\ndescription: Public guide\n---\n\n'+
               'Use these tools. '*30+'\n\n---\ntitle: Effort\n'
               'url: https://platform.claude.com/docs/en/effort\n---\n\n'+
               'Use effort controls. '*30).encode()
    items = split_document_bundle(payload,CHANNELS['src_claude_developer_docs'])
    assert [i.title for i in items] == ['Tool use','Effort']
    assert items[0].url == 'https://platform.claude.com/docs/en/tools'
    assert 'Use effort controls' not in items[0].body
    assert items[0].payload.startswith(b'---\ntitle: Tool use')


def test_refresh_source_reuses_strict_discovery_and_official_redirect_allowlist(monkeypatch):
    from getinfo.workbench import ingest
    from getinfo.workbench.network import Response
    from getinfo.workbench.store import SOURCES

    feed = b'''<rss><channel><item><title>Customer</title><link>https://openai.com/index/customer</link></item>
    <item><title>Paper</title><link>https://openai.com/index/paper</link><category>Publication</category>
    <pubDate>Tue, 06 Oct 2026 12:00:00 GMT</pubDate></item></channel></rss>'''
    monkeypatch.setattr(ingest, "fetch", lambda url: Response(url, feed, "application/xml"))
    calls = []
    def capture(url):
        calls.append(url)
        return ingest.Article(url,"Paper","Text",b"Text","text/html")
    monkeypatch.setattr(ingest, "capture", capture)
    result = list(ingest.refresh_source(SOURCES[0]))
    assert calls == ["https://openai.com/index/paper"]
    assert result[0].published_at == "2026-10-06T12:00:00+00:00"


def test_google_blog_is_not_a_general_external_domain_exception():
    from getinfo.collectors.official_discovery import CHANNELS, is_official_url
    channel = CHANNELS["src_google_deepmind_blog"]
    assert is_official_url("https://blog.google/innovation-and-ai/models-and-research/paper/", channel)
    assert not is_official_url("https://blog.google.evil.test/innovation-and-ai/paper/", channel)
    assert not is_official_url("https://blog.google/company-news/random/", channel)
