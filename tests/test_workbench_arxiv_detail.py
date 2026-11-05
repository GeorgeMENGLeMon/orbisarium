import pytest

from getinfo.workbench.network import Response
from getinfo.workbench.presets import enrich_arxiv


URL = "https://arxiv.org/abs/2210.03629"
ROW = dict(url=URL, title="From feed", published_at=None, updated_at=None, source_id="arxiv")


def page(history, links=""):
    return f"""<html><meta name="citation_arxiv_id" content="2210.03629">
    <blockquote class="abstract mathjax"><span class="descriptor">Abstract:</span>
    A <em>source</em> abstract.</blockquote><div class="submission-history">{history}</div>
    <div class="full-text">{links}</div><article>Not the abstract</article></html>"""


def parse(html, row=ROW):
    calls = []
    def fetch(url, *, max_bytes, deadline_seconds, redirect_policy):
        calls.append(url)
        assert 0 < max_bytes <= 256_000 and 0 < deadline_seconds <= 15
        redirect_policy(url)
        for other in (url + "v9", "https://arxiv.org/login", "https://example.com/abs/2210.03629"):
            with pytest.raises(ValueError):
                redirect_policy(other)
        return Response(url, html.encode(), "text/html; charset=UTF-8")
    result = enrich_arxiv(row, fetch)
    assert calls == [row["url"]]
    return result


def test_revision_history_source_abstract_and_links_only():
    html = page("""<strong>[v3]</strong> Fri, 10 Mar 2023 01:00:17 UTC (1 MB)<br>
      <strong><a>[v1]</a></strong> Thu, 6 Oct 2022 01:00:32 UTC (538 KB)<br>
      <strong>[v2]</strong> Sun, 27 Nov 2022 22:55:54 UTC (538 KB)""",
      '<a href="/pdf/2210.03629">View PDF</a><a href="/html/2210.03629v3">HTML</a>')
    got = parse(html)
    assert got == {**ROW, "published_at": "2022-10-06T01:00:32+00:00",
                   "updated_at": "2023-03-10T01:00:17+00:00", "abstract": "A source abstract.",
                   "excerpt": "A source abstract.", "pdf_url": "https://arxiv.org/pdf/2210.03629",
                   "html_url": "https://arxiv.org/html/2210.03629v3"}
    assert ROW["published_at"] is None and "abstract" not in ROW


@pytest.mark.parametrize("extra", ["", "<strong>[v3]</strong> unknown",
                                   "<strong>[v2]</strong> invalid"])
def test_no_invented_revision_date_or_format_links(extra):
    got = parse(page("<strong>[v1]</strong> Thu, 6 Oct 2022" + extra,
                     '<a href="//evil.example/pdf/2210.03629">PDF</a>'
                     '<a href="/html/2210.99999">Other paper</a>'))
    assert got["published_at"] == "2022-10-06"
    assert got["updated_at"] is None and got["pdf_url"] is None and got["html_url"] is None


def test_unreadable_latest_does_not_promote_earlier_revision():
    got = parse(page("<strong>[v2]</strong> Sun, 27 Nov 2022 22:55:54 UTC"
                     "<strong>[v3]</strong> unknown"), dict(ROW, published_at="2022-10"))
    assert got["published_at"] == "2022-10" and got["updated_at"] is None


@pytest.mark.parametrize("url", [URL + "?next=/login", URL + "/../../pdf/2210.03629",
                                 URL.replace("/abs/", "/pdf/"), URL.replace("arxiv.org", "evil.org"),
                                 URL.replace("arxiv.org", "user@arxiv.org")])
def test_only_official_abstract_url_can_trigger_fetch(url):
    with pytest.raises(ValueError):
        enrich_arxiv({"url": url}, lambda *a, **kw: pytest.fail("unexpected fetch"))


def test_access_denial_and_invalid_pages_are_not_enriched():
    def denied(*args, **kwargs):
        raise PermissionError("Blocked by robots.txt")
    with pytest.raises(PermissionError):
        enrich_arxiv(ROW, denied)
    for html in ["<html>Sign in</html>", page("").replace('content="2210.03629"', 'content="1234.56789"'),
                 "x" * 256_001]:
        with pytest.raises(ValueError):
            parse(html)
