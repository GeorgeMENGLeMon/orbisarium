# Personalized Sources

## Decision

Personalized account feeds such as Zhihu collections, Zhihu home recommendations, follows, saved
articles, YouTube subscriptions, and similar logged-in surfaces are supported, but they are treated
as private interest signals rather than public evidence.

The first concrete source is:

- `src_zhihu_collection_747285069`
- URL: `https://www.zhihu.com/collection/747285069`
- Collector: `logged_in_browser_snapshot`
- Privacy: `private_personalized`
- Publishable: `false`

## Collection Rule

Use a manually logged-in browser session. The system must not store passwords, inspect cookies, or
try to bypass CAPTCHA, paywalls, or access controls. If the page is not accessible, the collector
records a failed private snapshot and waits for manual login.

Scheduled collection should use a dedicated browser profile, not the user's normal foreground
Safari/Chrome session. The preferred mode is documented in
`docs/architecture/no-interruption-browser-collection.md`:

```text
dedicated Playwright profile
  -> DOM/readability extraction
  -> browser text/screenshot artifacts
  -> Accessibility rescue only when manually requested
```

The current Accessibility-based Chrome/Safari collectors are kept as rescue/manual collectors
because they may affect the frontmost app.

## Daily Zhihu Pipeline

For frequent Zhihu intelligence collection:

1. Run official Zhihu API search/hotlist with rotating topic queries.
2. Put returned items into `candidate_items` as summaries/metadata.
3. Rank by personal interest, source trust, author signal, novelty, and topic match.
4. Use the dedicated logged-in browser profile to fetch full text only for Top-K candidates.
5. Store hard pages as `api_text_snapshot` or `needs_browser_text`, not as full text.
6. Feed accepted items into the private daily report, learning queue, or watchlist.

This keeps the system fresh without scraping every search result.

## Triage Rule

Each saved item must be judged before it influences reports:

- `useful_now`: still useful and should enter the daily or learning queue.
- `evergreen_learning`: useful as background knowledge or a learning-path input.
- `outdated`: historically interesting but no longer actionable.
- `casual_save`: low priority, keep only as weak preference evidence.
- `needs_source_check`: requires opening the original source or author profile.

The collection itself is not a factual source. Public drafts may cite only the original public URL
after separate verification.

## Ranking Behavior

Personalized feeds are a strong prior for what George may care about, not a strong trust signal.

- Boost `learning_value` and `personal_fit`.
- Keep `source_trust` modest until the original article/source is verified.
- Keep new authors, topics, and links in `candidate` status.
- Route promising items to `Personal Feed Signals`, `Learning / Action Queue`, or `Watchlist`.

## Report Placement

Markdown reports include an optional `Personal Feed Signals` section after `AI Info` and before
`Finance Info`.

Each item should answer:

- Is this still useful now?
- Is it evergreen learning material?
- Is it outdated or just casually saved?
- What original source, author, person, lab, project, or topic should be tracked next?
