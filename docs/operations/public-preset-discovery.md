# Public preset discovery

`getinfo.workbench.presets.load_presets()` returns fresh dictionaries with
`id, name, url, enabled, kind`. The URL is the discovery document, not an
article URL. Edit the packaged `public-presets.json` to change defaults,
discovery endpoints, and permitted destination hosts/paths. Changing
`enabled` on a returned dictionary affects that call only. This module neither
subscribes nor schedules anything.

`discover(preset, fetch)` takes `getinfo.workbench.network.fetch` or an
equivalent injected callable, including its keyword limits and redirect policy.
Disabled presets return an empty list without fetching. Enabled presets allow
one top-level request (4,000,000 bytes, 20 seconds, same endpoint redirects
only); no article fetch, alternate transport, pagination, or persistence.
Results are in source order, at most 25 unique URLs, with plain-text titles
and excerpts. A transport denial or unrecognized document raises an error;
a valid feed without eligible items can legitimately return zero.

### Official endpoints and bounded check

2026-11-05, manual Workbench transport, no credentials, private sources, or
stored responses. Counts are returned candidates, not feed sizes, coverage
guarantees, or article captures.

| Source / publisher evidence | Discovery endpoint | Returned |
| --- | --- | ---: |
| [arXiv category feed specification](https://info.arxiv.org/help/rss.html) | [cs.AI](https://rss.arxiv.org/rss/cs.AI), [cs.LG](https://rss.arxiv.org/rss/cs.LG), [cs.CL](https://rss.arxiv.org/rss/cs.CL), [cs.DC](https://rss.arxiv.org/rss/cs.DC), [cs.PF](https://rss.arxiv.org/rss/cs.PF) | 25 / 25 / 25 / 25 / 13 |
| [Google Research Blog](https://research.google/blog/) | [publisher-linked RSS](https://research.google/blog/rss/) | 25 |
| [Google DeepMind Blog](https://deepmind.google/blog/) | [DeepMind RSS](https://deepmind.google/blog/rss.xml) | 25 |
| [OpenAI News](https://openai.com/news/) | [OpenAI News RSS](https://openai.com/news/rss.xml) | 25 |
| OpenAI Developer Blog | [official HTML article cards](https://developers.openai.com/blog) | 25 |
| OpenAI API Changelog | [official living document](https://developers.openai.com/api/docs/changelog) | 1 |
| [Hashgraph company blog](https://hashgraph.com/blog/) | [publisher RSS](https://hashgraph.com/feed/) restricted to blog posts | 8 |
| [Lilian Weng's personal blog](https://lilianweng.github.io/) identifies its author and links its feed | [Lil'Log RSS](https://lilianweng.github.io/index.xml) restricted to posts | 25 |

Initial cs.AI and cs.CL probes encountered intermittent TLS errors; later
bounded checks succeeded without changing transport. The developer site's
advertised general RSS yielded no eligible blog posts during verification;
the preset uses the blog index directly, not an automatic fallback.

### Metadata boundaries

- Every row has `url, title, published_at, updated_at, excerpt, author`.
  Missing dates and authors are `None`; missing excerpts are empty strings.
  Dates belong to that item, not the feed's build time or the time of retrieval.
  A year or year-month does not gain an invented day.
- arXiv RSS reports daily announcements (including cross-lists and revisions).
  Its RSS pubDate is not evidence of a paper's submission or revision date.
- The developer index's month/day labels lack a year. They do not establish
  an absolute publication date. The changelog has dated notes without
  individual permalinks; return the document URL with its first note as an
  excerpt. A note date is not the document's publication or modification date.
- Publisher attribution does not supply an absent personal byline. Excerpts
  are source-provided snippets, not generated abstracts or full text.
