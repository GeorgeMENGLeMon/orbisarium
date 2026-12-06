from bs4 import BeautifulSoup
import pytest

from scripts.prepare_publisher_layout import PAGE, static_page
from getinfo.workbench.publisher_snapshot import SNAPSHOT_CSP, snapshot_file


def example():
    return f'''<html><head><link rel="canonical" href="{PAGE}"></head><body>
    <header id="header">
    <button id="header-drawer-button" class="lg:hidden" aria-label="Toggle menu">Menu</button>
    <button data-header-search-button>Search</button>
    <div data-site-settings><button>Settings</button></div>
    <nav><div><a href="/api/docs" aria-haspopup="menu">API<svg class="chevron"></svg></a>
    <div class="invisible"><a href="/api/docs/models">Models</a></div></div></nav>
    <a href="//elsewhere.example">Away</a></header>
    <div data-docs-agent-page><main><h1>Article</h1>
    <div class="xl:hidden"><button data-page-copy-action>Copy Page</button></div>
    <article>
    <h2 id="evidence">Evidence</h2><figure>Source diagram</figure>
    <a href="{PAGE}#evidence" target="_top" ping="https://example.org">Absolute section</a>
    <a href="#missing">Broken section</a>
    <a href="/codex/build-skills" target="_top" download ping="https://example.org"
       referrerpolicy="unsafe-url" onclick="launch()">Codex skill</a>
    <a href="https://learn.chatgpt.com/docs/agent-configuration/subagents#why-subagent-workflows-help">Subagents</a>
    <iframe src="https://www.youtube-nocookie.com/embed/RQfg-zo4R-g" title="Article video"></iframe>
    <iframe src="https://example.org" title="External video"></iframe>
    <a onclick="launch()" href="javascript:launch()">Action</a>
    <script>secret()</script><meta http-equiv="refresh" content="0;url=https://example.org">
    <link rel="prefetch" href="https://example.org"><form action="/"><button>Submit</button></form></article>
    <div data-content-page-toc-rail><nav><ul></ul></nav></div></main></div></body></html>'''.encode()


def test_static_body_and_native_toc_survive_but_publishers_cannot_execute():
    page = BeautifulSoup(static_page(example(), lambda *_: pytest.fail("Unexpected fetch")), "html.parser")
    assert page.figure.get_text() == "Source diagram"
    assert [tag.get_text(strip=True) for tag in page.select('a[href="#evidence"]:not([target])')] == [
        "Evidence", "Absolute section", "Evidence",
    ]
    assert page.h2["tabindex"] == "-1"
    assert page.select_one("details > summary").get_text(strip=True) == "Menu"
    assert page.select_one("details nav a").get_text(strip=True) == "API"
    assert page.select_one("details nav[aria-label='On this page'] a").get_text(strip=True) == "Evidence"
    assert not page.select("header .chevron")
    assert not page.select("script,iframe,form,button,[onclick],link,[http-equiv],[ping],[download],[aria-haspopup]")
    for name in ["Copy Page", "Search", "Settings", "Models"]:
        assert name not in page.body.get_text(" ", strip=True)
    for name, url in {
        "Codex skill": "https://developers.openai.com/codex/build-skills",
        "Subagents": "https://learn.chatgpt.com/docs/agent-configuration/subagents#why-subagent-workflows-help",
    }.items():
        link = page.find("a", string=name)
        assert link["href"] == url
        assert link["target"] == "_blank"
        assert set(link["rel"]) == {"noopener", "noreferrer"}
    assert page.select_one("a[href='https://www.youtube.com/watch?v=RQfg-zo4R-g']")
    assert "External video" in page.article.get_text()
    assert "default-src 'none'" in SNAPSHOT_CSP and "form-action 'none'" in SNAPSHOT_CSP
    assert set(SNAPSHOT_CSP.partition("; sandbox ")[2].split()) == {
        "allow-popups", "allow-popups-to-escape-sandbox",
    }


@pytest.mark.parametrize("href", [
    "javascript:alert(1)", "data:text/html,example", "file:///example", "mailto:reader@example.org",
    "https://developers.openai.com@localhost/", "https://localhost/", "https://127.0.0.1/",
    "https://developers.openai.com:444/", "https://developers.openai.com.example.org/",
    "https://developers.openai.com\\@localhost/", "https:///developers.openai.com",
    "https:codex", "https://devel\t opers.openai.com/", "http://developers.openai.com/",
    "//elsewhere.example/", "#missing", "#", "",
])
def test_rejected_links_are_plain_text(href):
    page = BeautifulSoup(static_page(example().replace(
        b'<a onclick="launch()" href="javascript:launch()">Action</a>',
        f'<a href="{href}">Unlinked text</a>'.encode(),
    ), lambda *_: pytest.fail("Unexpected fetch")), "html.parser")
    label = page.find(string="Unlinked text")
    assert label and label.parent.name != "a"


def test_no_unreviewed_assets_are_fetched():
    raw = example().replace(b"<article>", b'<article><img src="https://example.org/pixel.png">')
    with pytest.raises(ValueError, match="Unreviewed image"):
        static_page(raw, lambda *_: pytest.fail("Unexpected fetch"))


def test_snapshot_path_is_local_and_distinct_per_version(tmp_path):
    a = snapshot_file(tmp_path, "../v1")
    assert a.parent == tmp_path / "publisher-layouts"
    assert a != snapshot_file(tmp_path, "v2")


def test_azure_keeps_publisher_structure_and_only_reviewed_media():
    from scripts.prepare_publisher_layout import azure_page
    from getinfo.workbench.reading_public_sources import URLS
    base = URLS["azure"]
    picture = "https://azure.microsoft.com/en-us/blog/wp-content/uploads/2026/11/Azure-Cobalt-Header-Image.webp"
    raw = f'''<html><head><link rel="canonical" href="{base}"></head><body><main>
    <div><article class="card-block--hero not-visible"><h1>Edition</h1><img src="{picture}" srcset="https://example.org/tracker 2x"><time datetime="2026-11-17">November 17</time></article></div>
    <div class="is-style-sidebar"><div class="entry-content"><h2 id="board">Board</h2>
    <details><summary>Sizes</summary><table><tr><td>One</td></tr></table></details>
    <a href="#board">Section</a>
    <a href="https://learn.microsoft.com/en-us/azure/virtual-machines/sizes/cobalt-overview"
       target="_parent" ping="//example.org" class="wp-block-button__link">Explore Cobalt 200</a>
    <a href="https://nam06.safelinks.protection.outlook.com/?url=https://learn.microsoft.com">Wrapped link</a>
    <script>run()</script></div></div></main></body></html>'''.encode()
    def get(url, mime):
        assert (url, mime) == (picture, "image/webp")
        return b"fixture"
    page = BeautifulSoup(azure_page(raw, get, "azure"), "html.parser")
    assert page.h1.string == "Edition" and page.time["datetime"] == "2026-11-17"
    assert page.select_one("details table td").string == "One"
    assert not page.select("script,[srcset],.not-visible")
    assert page.img["src"].startswith("data:image/webp;")
    assert page.select_one("a[href='#board']")
    assert page.select_one("a.wp-block-button__link[target='_blank'][rel~='noreferrer']")
    assert not page.select("[ping],a[href*='safelinks']")
    with pytest.raises(ValueError, match="Unreviewed image"):
        azure_page(raw.replace(picture.encode(), b"https://example.org/tracker.jpg"), get, "azure")
