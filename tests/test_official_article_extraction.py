from __future__ import annotations

import json

import pytest

from getinfo.workbench.ingest import extract_article
from getinfo.workbench.store import WorkbenchStore


def html_page(content, metadata=""):
    return (f'<html><head><title>Research</title>{metadata}</head><body><nav>Navigation</nav>'
            f'<main><article><h1>Research</h1><p>{"Research evidence. " * 25}</p>'
            f'{content}</article></main></body></html>').encode()


def test_json_ld_publication_and_modification_are_distinct():
    data = {"@graph": [{"@type": "Organization", "name": "Lab"},
                       {"@type": "BlogPosting", "datePublished": "2026-07-11T09:00:00Z",
                        "dateModified": "2026-09-10T09:00:00Z",
                        "author": [{"@type": "Person", "name": "A. Author"}]}]}
    article = extract_article("https://example.com/research", html_page(
        "", '<script type="application/ld+json">'+json.dumps(data)+'</script>'), "text/html")
    assert article.published_at == "2026-07-11T09:00:00+00:00"
    assert article.updated_at == "2026-09-10T09:00:00+00:00"
    assert article.author == "A. Author"
    assert article.publication_source == "json_ld.datePublished"


def test_document_modified_date_never_becomes_publication():
    article = extract_article("https://example.com/docs", html_page(
        "", '<script type="application/ld+json">{"@type":"TechArticle",'
        '"dateModified":"2026-10-01"}</script>'), "text/html")
    assert article.published_at is None
    assert article.updated_at == "2026-10-01"


def test_structured_timestamp_beats_day_only_date_and_lazy_image_beats_placeholder():
    article = extract_article("https://example.com/blog", html_page(
        '<img src="/placeholder.webp" data-srcset="/plot.webp 400w, /plot-full.webp 1000w" '
        'alt="Original diagram">', '<meta name="date" content="2026-10-06">'
        '<script type="application/ld+json">{"@type":"NewsArticle",'
        '"datePublished":"2026-10-06T16:00:00Z"}</script>'), "text/html")
    assert article.published_at == "2026-10-06T16:00:00+00:00"
    assert article.images[0]["url"] == "https://example.com/plot-full.webp"


def test_images_links_captions_and_tables_survive_extraction():
    article = extract_article("https://example.com/research", html_page(
        '<figure><img src="/plot.png" srcset="/plot.png 400w, /plot-large.png 1200w" '
        'alt="Accuracy curve"><figcaption>Figure 1: original accuracy</figcaption></figure>'
        '<figure><img data-src="/lazy.webp" alt="Architecture"></figure>'
        '<p><a href="/paper.pdf">Paper</a></p>'
        '<table><tr><th>Model</th><th>Accuracy</th></tr><tr><td>Baseline</td><td>75%</td></tr></table>'
        '<img src="data:image/png;base64,AAAA"><img src="http://127.0.0.1/private">'
        '<iframe src="https://www.youtube.com/embed/example"></iframe>'), "text/html")
    assert [a["url"] for a in article.images] == [
        "https://example.com/plot.png", "https://example.com/lazy.webp"]
    assert article.images[0]["caption"] == "Figure 1: original accuracy"
    assert article.images[0]["source_url"] == article.url
    assert "https://example.com/plot-large.png" in article.images[0]["variants"]
    assert "![Accuracy curve](https://example.com/plot.png)" in article.body
    assert "Baseline" in article.body and "75%" in article.body
    assert "https://example.com/paper.pdf" in article.links
    assert "https://www.youtube.com/embed/example" in article.links
    assert "127.0.0.1" not in article.body and "data:image" not in article.body


def test_pre_code_keeps_newlines_and_article_header_is_content():
    article = extract_article("https://example.com/blog", html_page(
        '<header><p>A necessary author introduction.</p></header>'
        '<pre>one\n  two\nthree</pre>'), "text/html")
    assert "A necessary author introduction" in article.body
    assert "one\n  two\nthree" in article.body
    assert "Navigation" not in article.body


def test_recommended_article_card_does_not_replace_main_body():
    content=('Main research findings. '*40)
    page=('<html><head><title>Research</title></head><body><main><h1>Research</h1>'
          '<p>'+content+'</p><article class="card card-blog"><h3>Another paper</h3>'
          '<p>'+'Related teaser. '*20+'</p></article></main></body></html>').encode()
    article=extract_article('https://deepmind.google/blog/paper/',page,'text/html')
    assert content.strip() in article.body
    assert 'Related teaser' not in article.body


def test_article_metadata_uses_page_canonical_alias_for_json_ld_identity():
    page=html_page('', '<link rel="canonical" href="https://blog.google/technology/paper/">'
        '<meta name="date" content="2026-10-06">'
        '<script type="application/ld+json">{"@type":"NewsArticle",'
        '"mainEntityOfPage":"https://blog.google/technology/paper/",'
        '"datePublished":"2026-10-06T16:00:00Z"}</script>')
    article=extract_article('https://blog.google/innovation-and-ai/paper/',page,'text/html')
    assert article.published_at=='2026-10-06T16:00:00+00:00'


def test_day_only_published_meta_does_not_discard_matching_json_ld_timestamp():
    article=extract_article('https://example.com/paper',html_page('',
        '<meta property="article:published_time" content="2026-10-06">'
        '<script type="application/ld+json">{"@type":"NewsArticle",'
        '"datePublished":"2026-10-06T16:00:00Z"}</script>'),'text/html')
    assert article.published_at=='2026-10-06T16:00:00+00:00'


def test_reprocessing_keeps_original_history_and_updates_clean_representation(tmp_path):
    from getinfo.workbench.ingest import Article
    payload=html_page('Original page content')
    store=WorkbenchStore(tmp_path)
    old=Article('https://example.com/research','Research','Old extraction',payload,'text/html')
    item=store.save_article(old)
    before=store.reader(item['id'])
    fixed=extract_article(old.url,payload,'text/html')
    assert store.save_article(fixed)['outcome']=='duplicate'
    after=store.reader(item['id'])
    assert after['versionId']==before['versionId'] and after['contentHash']==before['contentHash']
    assert after['body']==fixed.body
    assert store.timeline()['total']==1


def test_tracking_parameters_do_not_change_article_body_or_links():
    payload=html_page('<p><a href="#diagram">Diagram</a><a href="./next">Next</a></p>')
    plain=extract_article('https://example.com/research/paper/',payload,'text/html')
    tracked=extract_article('https://example.com/research/paper/?utm_source=lab&utm_campaign=launch',payload,'text/html')
    assert tracked.payload==payload
    assert tracked.body==plain.body
    assert tracked.links==plain.links
    assert 'https://example.com/research/paper/next' in plain.links


def test_image_metadata_bound_to_exact_version_and_reader_round_trip(tmp_path):
    article = extract_article("https://example.com/research", html_page(
        '<figure><img src="/plot.png" alt="Plot"><figcaption>Measured curve</figcaption></figure>'),
        "text/html")
    store = WorkbenchStore(tmp_path)
    item = store.save_article(article)
    reader = store.reader(item["id"])
    assert reader["images"] == article.images
    assert reader["links"] == article.links
    with store.connection() as conn:
        version = store.repository(conn).get_original(reader["versionId"])
        assert version.raw["article_metadata"]["images"] == article.images
        assert version.raw["article_metadata"]["content_kind"] == "article"
        assets = conn.execute("SELECT * FROM media_assets WHERE owner_id=?", (version.id,)).fetchall()
        assert len(assets) == 1 and assets[0]["source_url"] == "https://example.com/plot.png"
    assert store.save_article(article)["outcome"] == "duplicate"
    assert store.reader(item["id"])["images"] == article.images


def test_official_markdown_is_a_document_snapshot_not_a_dated_article():
    from getinfo.workbench.ingest import extract_markdown

    payload = ('# Tool use\n\n'+"Developer instructions. "*30+
               '\n\n![Tool diagram](./diagram.png)\n\n[Related](../overview.md)').encode()
    article = extract_markdown("https://platform.claude.com/docs/en/tools.md", payload, "text/markdown")
    assert article.content_kind == "developer_documentation"
    assert article.published_at is None
    assert article.title == "Tool use"
    assert article.images[0]["url"] == "https://platform.claude.com/docs/en/diagram.png"
    assert article.payload == payload
    assert "https://platform.claude.com/docs/overview.md" in article.links


def test_markdown_storage_has_honest_capture_method(tmp_path):
    from getinfo.workbench.ingest import extract_markdown
    article=extract_markdown('https://platform.claude.com/docs/en/tools',
                            ('# Tools\n\n'+'Developer documentation. '*30).encode(),'text/markdown')
    store=WorkbenchStore(tmp_path)
    item=store.save_article(article)
    with store.connection() as conn:
        version=store.repository(conn).get_original(store.reader(item['id'])['versionId'])
    assert version.capture_method=='public_markdown'


def test_markdown_mdx_image_and_link_metadata_is_retained_but_not_executed():
    from getinfo.workbench.ingest import extract_markdown
    article = extract_markdown('https://platform.claude.com/docs/en/tools.md',
        ('# Tool use\n\n'+'Documentation. '*30+
         '<img src="/diagram.png" alt="Tools"/><a href="/docs/en/overview">Overview</a>').encode(),
        'text/markdown')
    assert article.images[0]['url'] == 'https://platform.claude.com/diagram.png'
    assert 'https://platform.claude.com/docs/en/overview' in article.links


def test_official_frontmatter_title_beats_example_heading_in_document():
    from getinfo.workbench.ingest import extract_markdown
    article=extract_markdown('https://platform.claude.com/docs/en/tools',
        ('---\ntitle: Tool use with Claude\nurl: https://platform.claude.com/docs/en/tools\n---\n\n'+
         'Instructions. '*30+'\n\n# Run the example tool\n').encode(),'text/markdown')
    assert article.title=='Tool use with Claude'


@pytest.mark.parametrize("payload", [b'<html><title>Just a moment</title></html>', b'# Tool\n\nShort'])
def test_markdown_rejects_error_or_short_shell(payload):
    from getinfo.workbench.ingest import extract_markdown

    with pytest.raises(ValueError):
        extract_markdown("https://platform.claude.com/docs/en/tools.md", payload, "text/markdown")
