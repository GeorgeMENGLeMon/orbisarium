# GetInformation WebUI Review Synthesis

## What This Is

This is the synthesis layer over the first preview pass.

Inputs:

- fixed reference pack of 15 restrained product sites
- three preview directions
- Codex design synthesis
- Gemini review on all three directions
- Claude review on the Codex-led and Claude-led directions

Primary artifacts:

- [Reference Pack](</Users/mengqingliu/Project/GetInformation/getinformation-codex/docs/architecture/webui-reference-pack.md>)
- [Design Lab](</Users/mengqingliu/Project/GetInformation/getinformation-codex/docs/architecture/webui-design-lab.md>)
- [Preview Index](</Users/mengqingliu/Project/GetInformation/getinformation-codex/docs/ui-previews/index.html>)
- [Gemini review: Codex-led](</Users/mengqingliu/Project/GetInformation/getinformation-codex/artifacts/ui-previews/reviews/gemini-codex-led.md>)
- [Gemini review: Claude-led](</Users/mengqingliu/Project/GetInformation/getinformation-codex/artifacts/ui-previews/reviews/gemini-claude-led.md>)
- [Gemini review: Gemini-led](</Users/mengqingliu/Project/GetInformation/getinformation-codex/artifacts/ui-previews/reviews/gemini-gemini-led.md>)
- [Claude review: Codex-led](</Users/mengqingliu/Project/GetInformation/getinformation-codex/artifacts/ui-previews/reviews/claude-codex-led.md>)
- [Claude review: Claude-led](</Users/mengqingliu/Project/GetInformation/getinformation-codex/artifacts/ui-previews/reviews/claude-claude-led.md>)

## Top Decision

The implementation baseline should be:

`Codex-led shell`
plus
`Claude-led reading mode`
plus
`Gemini-led governance surfaces`

That gives the best balance between:

- migration realism
- report readability
- source and candidate governance

## Direction-by-Direction Summary

### Codex-led / Ledger Console

Best at:

- real implementation fit
- run and source health visibility
- making the current Python WebUI evolve naturally

Needs help from the other lanes on:

- reading width and typography
- less full-width report rendering
- stronger master-detail investigation flow

### Claude-led / Field Notes Ops

Best at:

- making the daily brief feel worth reading
- keeping the product calm
- connecting intelligence work with study and reflection

Needs guardrails on:

- not hiding runtime failures
- not drifting into a document shell with weak operations

### Gemini-led / Command Atlas

Best at:

- making ranking and governance legible
- exposing thresholds, source trust, and graph signal logic
- helping power users inspect why something ranked high or low

Needs help from the other lanes on:

- avoiding a cold analytics-tool feel
- giving the daily brief a distinct reading mode

## Five-Round Synthesis

### Round 1 — Shell and Navigation

Keep:

- compact persistent rail
- strong command palette
- top-level IA that is not overstuffed

Change:

- do not keep `Runs` and `Logs` as flat siblings
- graph should not dominate navigation

Decision:

- top-level pages become `Dashboard`, `Signals`, `Runs`, `Sources`, `Settings`
- logs move inside run detail
- add keyboard navigation and command palette in the first real implementation

### Round 2 — Dashboard Density

Keep:

- a restrained front door
- a short runtime strip
- explicit action queue

Change:

- avoid a wall of tiles or a wall of charts
- avoid using the reading surface as the only place where system health is visible

Decision:

- above the fold:
  - runtime ribbon
  - latest brief block
  - top signals table
  - action queue
- dashboards use sparklines and deltas rather than gauges

### Round 3 — Investigative Surfaces

Keep:

- source health as first-class
- deep run trace inspection
- candidate queue visibility

Change:

- graph becomes secondary
- list-first and master-detail patterns replace free-floating graph exploration

Decision:

- `Runs`: list + timeline + inspector
- `Sources`: default table, graph as auxiliary tab
- every signal links back to run and evidence lineage

### Round 4 — Reading Experience

Keep:

- long-form daily brief inside the same product
- actions per item
- provenance and confidence

Change:

- do not render long-form briefs in a full-width operator-console measure

Decision:

- report pages use a centered reading column
- provenance chips open side peeks
- keep the shell available, but reduce chrome visually on reading pages

### Round 5 — Realism and Migration

Keep:

- a small, sober component vocabulary
- practical tables and side panels over bespoke experiments

Change:

- split settings into sections
- add audit log and export early

Decision:

- phase implementation:
  1. shell + dashboard + runs
  2. signals and report reader
  3. sources table + graph secondary tab
  4. settings sections + audit log

## Recommended Real Build Order

1. Promote the `Codex-led` shell into the real Python WebUI.
2. Replace the current report list with a proper report reader surface using the `Claude-led` reading rules.
3. Add run detail master-detail inspection.
4. Add source health table and candidate queue.
5. Add explicit ranking and threshold explanation panels from the `Gemini-led` direction.

## What To Build First

If there is only enough time for one pass, build these pieces:

1. left rail + top utility bar
2. dashboard runtime ribbon
3. latest report preview
4. recent runs list with trace detail
5. source health table

That subset already turns the current WebUI from a diagnostic stub into a working operator surface.

## Operational Note

The local Kiro Claude lane was partially flaky during this review pass. The synthesis above uses:

- one successful Claude review on the Codex-led direction
- one successful Claude review on the Claude-led direction
- Gemini reviews on all three directions

That is enough to guide the next implementation step, but the review harness should treat the Claude
lane as `available but unstable` until the upstream dispatch failures stop recurring.
