# GetInformation WebUI Reference Pack

## Purpose

This pack is the fixed reference set for the first WebUI design lab. Each critique round for each
concept must reference this full set, then zoom in on the pages or patterns most relevant to the
round.

The target product is not a marketing site. It is a restrained operator-facing interface for:

- reading AI intelligence reports
- monitoring collectors and contracts
- inspecting logs and traces
- checking source health and candidate queues
- reviewing schedules, providers, and settings

## Reference Pack

| Site | URL | Why it is in the pack | Pattern to borrow carefully |
| --- | --- | --- | --- |
| OpenAI | https://openai.com/ | Calm product framing, strong hierarchy, low ornamentation | restrained typography, quiet chrome, emphasis on meaning over decoration |
| Anthropic | https://www.anthropic.com/ | Warm but serious editorial surfaces | paper-toned palette, readable section rhythm, subdued dividers |
| Notion | https://www.notion.so/product | Knowledge-work clarity without visual noise | left-rail organization, low-contrast separators, compact mixed content |
| Linear | https://linear.app/ | Excellent operator density and workflow focus | compact tables, concise status language, keyboard-first feel |
| GitHub | https://github.com/ | Real engineering operations surfaces | monospace cues, tab bars, activity and audit tables |
| Figma | https://www.figma.com/dev-mode/ | Multi-pane tool layout and inspector logic | split views, inspector rails, data-dense right-side panels |
| Stripe | https://stripe.com/ | Precise spacing and strong grid discipline | firm structure, clear groups, crisp labels |
| Vercel | https://vercel.com/ | Deployment and log workflows presented cleanly | run lists, environment badges, terse action rows |
| Cloudflare | https://developers.cloudflare.com/ | Documentation-grade developer navigation | deep nav trees, utility headers, disciplined content width |
| Supabase | https://supabase.com/ | Product surface that blends SQL, logs, and platform controls | console flavor, simple tables, readable dark/light code areas |
| Datadog | https://www.datadoghq.com/ | Monitoring and observability density | dashboards that mix counters, charts, logs, and filters |
| Grafana | https://grafana.com/ | Strong dashboard composition and time-scoped panels | panel system, query-context placement, data-first layout |
| Sentry | https://sentry.io/ | Investigation workflow for errors and traces | issue detail pages, event evidence stack, contextual side panels |
| Slack | https://slack.com/ | Stream-oriented reading and triage | activity stream structure, pinned context, fast navigation landmarks |
| Retool | https://retool.com/ | Internal tooling ergonomics | admin layout, forms + tables, utility actions without ornament |

## Constraints Derived From the Pack

1. This should look like an operating surface, not a landing page.
2. Rounded corners should stay modest: `4-8px`.
3. Dense information is allowed, but only with strong alignment and section logic.
4. Sidebars and tables are preferred over card walls.
5. Logs, traces, source health, and report reading must all feel native in the same shell.
6. Color should encode system state and information type, not decoration.
7. The interface should support both:
   - quick operator scan
   - deliberate long-form reading
8. Reading surfaces for reports should feel closer to a restrained knowledge tool than to a feed app.

## Pages To Cover

Every preview direction must include these page types:

1. `Dashboard`
2. `Signals`
3. `Runs & Logs`
4. `Sources / Graph / DB`
5. `Settings`

## Product-Specific Requirements

- The report area must support the formal daily brief layout:
  - `Executive Brief`
  - `Research Info`
  - `AI Info`
  - `Finance Info`
  - `Learning / Action Queue`
  - `Watchlist`
- The runtime area must show:
  - recent runs
  - latest contract status
  - trace snippets
  - candidate queue state
  - source health
  - provider and schedule state
- The overall shell should be simple enough to migrate into the real Python WebUI later.
