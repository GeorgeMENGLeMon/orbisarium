# Orbisarium Reader UIX Review (isolated Graph Preview)

The Theme Fidelity build now runs on port 5209 (2026-11-11).
The previous 5209 build is retained under
`artifacts/runs/2026-11-11/theme-fidelity-v01/before/dist`.
5211 (previous unified Reader) and 5206 (original Local Graph) are untouched.
It mounts the same existing read-only public article and grounded graph
queries. It does not capture sources, expose annotations, or write state.

Open the stored Sleep Framework article at
`http://127.0.0.1:5209/?event=norm_wb_e97319d8730a2e8019549014&build=theme-f01057b0d476`.
Use the appearance control to compare light and dark. The explicit
**Local Graph** button opens a dialog without replacing the source Reader.
Escape returns to the button at the same article position.
In Library, ReAct still demonstrates an existing relationship and evidence
Inspector. A paper record is metadata and a versioned outbound link, not
a locally captured full paper.

ReaderBody uses the existing Markdown and GFM parser with a narrowly
allowlisted HTML stage. No source CSS, executable markup or automatically
loaded remote images enter the Reader. Captions, links, lists, tables and
code survive. The first exact duplicated H1 is omitted only in display;
the stored version and body hash remain unchanged. The Graph Preview uses
its own session positions, keyed by article, version and displayed body.
Arrival has a separate tested anchor implementation; neither preview
changes the real WebUI.

From this directory, with the existing prototype dependencies available:

```sh
npm ci --ignore-scripts
../../prototypes/make-bilingual/node_modules/.bin/vite build --config vite.config.mjs --outDir dist
python3 -B serve.py --port 5209 --dist dist
```

Run `node --test layout.test.mjs`, `node browser.test.cjs`, and
`node reader-uix.test.cjs`. The last test compares the public stored body with
5209 and injects explicitly synthetic HTML, Markdown and wide MathML cases
in the browser only. Run `node unified-reader.test.cjs http://127.0.0.1:5211/ <artifact-directory>`
for both themes and the width matrix, keyboard, local relation coverage,
and A/B article return. Run it against 5209 with `baseline` as the last
argument only when serving a deliberately retained old build.

## Theme Fidelity Checkpoint

The user-supplied side-by-side screenshot really showed the old 5209 build:
green-tinted `#171c1b`, a 620px stacked breakpoint, and two columns at 700px.
This was not a failure of the newer 900px rule on 5211. No service worker
controlled the audited pages; the viewport meta was correct. The actual
host-window CSS width/zoom remains unavailable through the app tools.
The supplied screenshot is preserved as evidence, not reverse-engineered
into a purported live DOM measurement.

5209 now uses the existing shared candidate palette: dark Reader/canvas
`#181818`, Stream/navigation `#202020`, elevated graph/Inspector `#222`.
Light Reader is white; structural divisions use neutral surfaces and thin
rules. Accent is for links, focus and selection, not large green areas.
Graph relation meanings still use line styles and explicit evidence labels.
No ChatGPT Appearance API or official token synchronization is implied.

The current preview budget is a 58px rail, 264px Stream and approximately
600px of text plus gutters. At <=980px, one list/Reader navigation state
uses the full available space; at 1024/1440px, reading is side by side.
Title type uses 24/28/30px container-query steps, not viewport-scaled type
or title truncation. The body remains capped at 42rem.
Returning from a deep link reveals the selected row once; remembered list
positions are restored instead of repeatedly scrolling to the selection.
This does not change read, verification or analysis state.

The HTML meta `orbisarium-preview-build` and `build-info.json` identify the
actual source digest. A query parameter alone is NOT proof of that version.
The new browser test records loaded JS/CSS hashes, CSS/visual viewport and
theme alongside every screenshot batch. Check these before comparing screenshots.

From repository root:

```sh
node output/reader-uix-graph/theme-fidelity.test.cjs http://127.0.0.1:5209 artifacts/runs/2026-11-11/theme-fidelity-v01/after
```

The receipt covers both themes at 320, 390, 600, 700, 800, 900, 950, 980,
981, 1024 and 1440px, plus Stream/Reader A/B/A, first-return visibility,
keyboard focus, theme switches and graph close/return. Tests deny writes
and off-origin requests. Real local articles have no stored edges;
reviewed ReAct evidence is a separate dataset, not a fabricated local link.
Original stored body/version and the local database hash remain unchanged.
Semantic HTML and synthetic stress checks live in `reader-uix.test.cjs`;
all fixture injection is browser-only.

Evidence: `artifacts/runs/2026-11-11/theme-fidelity-v01/`, relative to repo root.
Before/after screenshots use the same public stored article and viewport.
The host browser's actual refresh, Safari, hardware phones and screen
readers remain unverified. The old Arrival 5208/5210 builds were regression
tested, not replaced. Shared palette changes affect Arrival only on its
next build; no production WebUI theme or state logic was changed.

The authority remains the Reference Book section
`reader-uix-quality`. Shared rendering, Agent Note typography, richer
cross-view history and content-driven layout remain proposed, not enabled.
