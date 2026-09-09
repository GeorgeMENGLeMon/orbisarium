from __future__ import annotations

from getinfo.collectors.entry_discovery import (
    discover_feed_links,
    parse_html_entry_links,
    parse_feed_entries,
    parse_jsonld_entries,
    parse_sitemap_entries,
    parse_sitemap_links,
)


def test_discovers_rss_and_atom_links_from_html() -> None:
    html = """
    <html><head>
      <link rel="alternate" type="application/rss+xml" href="/feed.xml">
      <link rel="alternate" type="application/atom+xml" href="https://example.com/atom.xml">
    </head></html>
    """

    assert discover_feed_links(html, "https://example.com/blog/") == [
        "https://example.com/feed.xml",
        "https://example.com/atom.xml",
    ]


def test_parses_rss_and_atom_as_individual_entries() -> None:
    rss = """
    <rss><channel><item>
      <title>Research update</title>
      <link>https://example.com/blog/research-update</link>
      <description><![CDATA[The full research summary and method notes.]]></description>
      <pubDate>Sat, 08 Aug 2026 10:00:00 GMT</pubDate>
    </item></channel></rss>
    """
    atom = """
    <feed xmlns="http://www.w3.org/2005/Atom"><entry>
      <title>New benchmark</title>
      <link rel="alternate" href="/papers/new-benchmark" />
      <summary>Evaluation details and reproducible baselines.</summary>
      <updated>2026-08-08T11:00:00Z</updated>
    </entry></feed>
    """

    rss_entries = parse_feed_entries(rss, "https://example.com/feed.xml")
    atom_entries = parse_feed_entries(atom, "https://example.com/atom.xml")

    assert [(entry.title, entry.url) for entry in rss_entries] == [
        ("Research update", "https://example.com/blog/research-update")
    ]
    assert rss_entries[0].body == "The full research summary and method notes."
    assert [(entry.title, entry.url) for entry in atom_entries] == [
        ("New benchmark", "https://example.com/papers/new-benchmark")
    ]
    assert atom_entries[0].published_at == "2026-08-08T11:00:00Z"


def test_parses_sitemap_and_jsonld_article_entries() -> None:
    sitemap = """
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://example.com/blog/one</loc><lastmod>2026-08-08</lastmod></url>
      <url><loc>https://example.com/blog/two</loc><lastmod>2026-08-07</lastmod></url>
    </urlset>
    """
    html = """
    <script type="application/ld+json">
    {"@context":"https://schema.org","@type":"BlogPosting",
     "headline":"World model notes","url":"/blog/world-model-notes",
     "datePublished":"2026-08-08T12:00:00Z","articleBody":"Detailed body text.",
     "author":{"@type":"Person","name":"A Researcher"}}
    </script>
    """

    sitemap_entries = parse_sitemap_entries(sitemap, "https://example.com/sitemap.xml")
    jsonld_entries = parse_jsonld_entries(html, "https://example.com/blog/")

    assert [entry.url for entry in sitemap_entries] == [
        "https://example.com/blog/one",
        "https://example.com/blog/two",
    ]
    assert jsonld_entries[0].title == "World model notes"
    assert jsonld_entries[0].url == "https://example.com/blog/world-model-notes"
    assert jsonld_entries[0].author == "A Researcher"
    assert jsonld_entries[0].body == "Detailed body text."


def test_parses_sitemap_index_links_for_bounded_recursion() -> None:
    sitemap_index = """
    <sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <sitemap><loc>https://example.com/news-sitemap.xml</loc></sitemap>
      <sitemap><loc>/research-sitemap.xml</loc></sitemap>
    </sitemapindex>
    """

    assert parse_sitemap_links(sitemap_index, "https://example.com/sitemap.xml") == [
        "https://example.com/news-sitemap.xml",
        "https://example.com/research-sitemap.xml",
    ]


def test_parses_jsonld_job_event_and_nested_item_list_entries() -> None:
    html = """
    <script type="application/ld+json">
    {
      "@context": "https://schema.org",
      "@type": "ItemList",
      "itemListElement": [
        {
          "@type": "ListItem",
          "position": 1,
          "item": {
            "@type": "JobPosting",
            "title": "Research Engineer, Agent Evaluation",
            "url": "/careers/agent-evaluation",
            "description": "Build long-horizon agent evaluations.",
            "datePosted": "2026-08-09",
            "hiringOrganization": {"@type": "Organization", "name": "Frontier Lab"}
          }
        },
        {
          "@type": "Event",
          "name": "AI Systems Hackathon",
          "url": "/events/ai-systems-hackathon",
          "description": "A reproducible AI systems competition.",
          "startDate": "2026-09-01T09:00:00Z",
          "organizer": {"@type": "Organization", "name": "Systems Society"}
        }
      ]
    }
    </script>
    """

    entries = parse_jsonld_entries(html, "https://example.com/")

    assert [(entry.title, entry.url) for entry in entries] == [
        ("Research Engineer, Agent Evaluation", "https://example.com/careers/agent-evaluation"),
        ("AI Systems Hackathon", "https://example.com/events/ai-systems-hackathon"),
    ]
    assert entries[0].published_at == "2026-08-09"
    assert entries[0].author == "Frontier Lab"
    assert entries[1].published_at == "2026-09-01T09:00:00Z"
    assert entries[1].author == "Systems Society"


def test_parses_conservative_same_site_html_entry_links() -> None:
    html = """
    <nav>
      <a href="/">Home</a>
      <a href="/about">About</a>
      <a href="https://other.example/research/external">External research</a>
    </nav>
    <main>
      <article>
        <a href="/blog/agent-evaluation-in-the-wild?utm_source=home">
          Agent evaluation in the wild
        </a>
        <time datetime="2026-08-08T09:00:00Z">August 8</time>
      </article>
      <article>
        <a href="/research/world-model-memory">World model memory systems</a>
      </article>
      <a href="/privacy">Privacy</a>
    </main>
    """

    entries = parse_html_entry_links(html, "https://example.com/news/")

    assert [(entry.title, entry.url) for entry in entries] == [
        (
            "Agent evaluation in the wild",
            "https://example.com/blog/agent-evaluation-in-the-wild?utm_source=home",
        ),
        ("World model memory systems", "https://example.com/research/world-model-memory"),
    ]
    assert entries[0].published_at == "2026-08-08T09:00:00Z"
    assert all(entry.discovery_method == "html_entry_link" for entry in entries)


def test_html_entry_links_respect_explicit_include_and_exclude_patterns() -> None:
    html = """
    <main>
      <a href="/updates/agent-runtime-v2">Agent runtime version two</a>
      <a href="/updates/archive">Archived product updates</a>
      <a href="/blog/not-selected">A blog item outside the configured lane</a>
    </main>
    """

    entries = parse_html_entry_links(
        html,
        "https://example.com/updates/",
        include_patterns=("/updates/",),
        exclude_patterns=("/archive",),
    )

    assert [(entry.title, entry.url) for entry in entries] == [
        ("Agent runtime version two", "https://example.com/updates/agent-runtime-v2")
    ]


def test_html_entry_links_allow_only_explicitly_trusted_external_job_board() -> None:
    html = """
    <main>
      <a href="https://job-boards.greenhouse.io/frontierlab/jobs/123">
        Research Engineer, Agent Systems
      </a>
      <a href="https://untrusted.example/jobs/456">Untrusted mirrored role</a>
    </main>
    """

    default_entries = parse_html_entry_links(
        html,
        "https://frontierlab.example/careers/jobs",
        include_patterns=("/jobs/",),
    )
    trusted_entries = parse_html_entry_links(
        html,
        "https://frontierlab.example/careers/jobs",
        include_patterns=("/frontierlab/jobs/",),
        allowed_hosts=("job-boards.greenhouse.io",),
    )

    assert default_entries == []
    assert [(entry.title, entry.url) for entry in trusted_entries] == [
        (
            "Research Engineer, Agent Systems",
            "https://job-boards.greenhouse.io/frontierlab/jobs/123",
        )
    ]
