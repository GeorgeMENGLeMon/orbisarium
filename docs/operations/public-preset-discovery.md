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

### Reading acceptance, 2026-11-05

Different installations and runs are deliberately reported separately. These are observations of public endpoints on one host/network, not guarantees of availability. Local originals, screenshots and annotations are excluded from Git.

| Source | Development bootstrap | Clean checkout, first bootstrap |
| --- | --- | --- |
| Five arXiv categories | RSS abstracts only, 113 category observations before cross-list deduplication | First headers timed out; others suppressed after same-origin failure |
| Google Research | 3 stored full articles | TLS EOF |
| Google DeepMind | 2 full; 1 cross-origin redirect refused | TLS EOF |
| OpenAI News | Feed worked; first article returned 403; no more requests to denied origin | TLS EOF |
| OpenAI Developer Blog / API Changelog | 3 full blog articles and 1 full living changelog; publication dates unknown where not evidenced | 4 full, 21 excerpts, 1 metadata only |
| Hashgraph | 1 full article | Headers timed out |
| Lil’Log | Feed read; no article met the lookback | TLS EOF |

The development workspace exposes 166 unique entries (10 full, 151 excerpt, 1 metadata, 3 blocked, 1 failed). The original 12-source clean bootstrap ended partial, with 26 entries and only four full texts. A developer-blog-only refresh preserved event/version IDs and the anchored note. After adding a single budgeted retry only for transport EOF/reset/timeout on the same route, a separate manual three-source refresh returned Google Research 3 full, Hashgraph 1 full, and Lil’Log 0 within the window; the clean workspace then held 30 entries, including 8 full. No retry bypassed a publisher denial.

Clean Playwright reading check: a real 8,844-character rendered OpenAI developer article opened on desktop and at 390px width. A text selection produced a persisted highlight/note; both survived a process restart on the same workspace, with no stale annotation and no repeated bootstrap. Integration checks included undated metadata, available excerpts, source health and empty 72h/14d windows instead of invented dates. The real-source result is partial; this is neither per-source availability SLA nor full arXiv PDF extraction.

The product has no automatic person subscription: verified papers, code, profiles and public talks are a later identity-linked expansion. Reader stores a stable local version and annotation anchors; a future authenticated Browser should open the same work and return to the same reading context. An ordinary original-source link is available today; an embedded authenticated session and Agent access to it are not.
