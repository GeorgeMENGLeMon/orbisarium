# Figma Make to Work: Engineering Handoff v0.1

Reviewed: 2026-10-09, Asia/Shanghai. Scope: recovery, comparison and safe setup.

## Decision And Status

**Recovery PASS; integrated product NOT READY.** The uploaded export builds and
reproduces its implemented desktop interactions. It is a fixture-only React app,
not a second production application. Preserve its visual reference and adapt
bounded components into the existing `webui/`; do not replace that directory.

Production branch created: `codex/make-engineering-handoff-v01`, based on
`61af9be5d487107275a47246547c35f201b544b8` from
`codex/workbench-learning-01`. Remote `main` observed at
`24e95c1189ed4b5d5aea07074719e9ddbb8d102d` is older. No merge, commit or push is
included in this recovery pass. No frontend component, frozen contract, database,
Figma node, monitoring configuration or model routing was changed.

## Source Recovery

| Source | Exact identity / result |
|---|---|
| Make repository | [Historical source](https://github.com/GeorgeMENGLeMon/my-information-research-figma-prototype/tree/3fa2d6a69906bacbe331e616407b04198f38743e) |
| Make revision | `3fa2d6a69906bacbe331e616407b04198f38743e`, `Add files from Figma Make`, committed `2026-10-08T16:12:57Z` |
| Uploaded ZIP | `High-fidelity prototype plan.zip`; SHA-256 `bda131752c113a08995699c9edaa99021a4d20471366f9e899221fb059ec621c` |
| Archive validation | CRC passed; 59 files, 679,593 uncompressed bytes; no unsafe paths or symlinks |
| ZIP vs Git | All 59 files byte-identical; no additional, missing or changed files |
| Frozen DTO | Export `src/contracts/ui-read-model-v0.1.ts` is byte-identical to [production contract](../contracts/ui-read-model-v0.1.ts) |
| Portable packet | Export JSON is byte-identical to [frozen packet](ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json); SHA-256 `ae71276697c6126e7cdf2e2e19ec650576dbc6e3e10382227d6429a55ccf0489` |

The detached Git checkout remains pristine under
`artifacts/reference-sources/figma-make-20261009/repository/`. Dependency install
and build happened only in the extracted sibling `export/`. Both are ignored;
the Make remote is read-only for this workflow.

Inspection covered application components, hooks, reducer, both data adapters,
legacy demo module, CSS, frozen contract/structured packet, dependency lock,
build/bootstrap configuration, three plans and Make environment wrappers. Plans
are historical intent, not evidence that a feature shipped. `.tmp`, `.figaro`
and `.figma/make` tooling are not production application dependencies.

There are no bundled portrait/image/video assets. Icons are Lucide; graphs are
inline SVG. Fonts are fetched from Google Fonts at runtime. React 19.2.4,
TypeScript 5.9.3, Vite 8.0.5 and Tailwind 4.2.2 build successfully. `d3-force`
is installed but the recovered graph uses static ellipse placement, not a force
simulation. No API client, router or persistence library powers this export.

**Parity boundary:** ZIP/Git parity is verified. Approved Design frames were
read live and compared with local screenshots. The hosted Make preview was not
independently replayed; source parity is not a pixel-diff claim against that
remote session or its laptop presentation frame.

## What Actually Works In Make

- In-memory Context/reducer selects Stream/Library, events, graph/list, Focus,
  search, objects, relations, evidence, excerpts and pane visibility/width.
- Three source-bound Anthropic reading records populate Stream. Capture dates
  are not presented as publication dates; these are not today's news.
- ReAct search renders **2 Matches / 2 Related / 2 Mentioned in** with reasons,
  matched fields, types, actions and repository snippets.
- Object selection opens a snapshot; relation selection opens Target Context;
  evidence opens the right rail; an audited excerpt replaces only the central
  pane, with a return action. Source bodies are intentionally not in this packet.
- Mouse resize, keyboard node selection, graph/list controls, source links,
  Focus/search and reduced-motion CSS exist. There is no graph drag, pan or
  force/collision simulation in the recovered implementation.
- Annotations are transient reducer entries plus direct DOM marks; no durable
  document/version/block anchor is saved. Unread/Saved filters exist but the
  three events are initialized read/unsaved and have no persistence commands.
- Operations explains the offline packet; it is not a task/source dashboard.
  Profile has no action. Contextual AI is still a plan, not an implemented chat.

## Make / Production Comparison

Paths below are relative to each repository; Make paths refer to the pinned
revision, not files to overwrite into production.

| Surface / behavior | Classification | Engineering decision |
|---|---|---|
| `shell/NavRail`, pane composition | Adapt | Preserve the existing shell and English accessibility. Transfer approved composition incrementally; do not remove working utilities before their Operations replacement exists. |
| `stream/StreamTimeline`, `StreamEvent` | Adapt | Reuse the continuous axis/quiet selection reference. Keep real Workbench event IDs, source times, saved/read commands and navigation state. |
| `shell/ScopedSearch`, Focus | Adapt | Preserve compact interaction grammar; keep production Focus semantics, focus restoration, multi-target query and controlled dismissal. |
| `library/LibrarySearchResults` | Reuse presentation; adapt transport | Keep separate groups and action semantics; use `SearchResponse` returned by the application, not a local exact-query fixture lookup. |
| `library/TargetProfile`, `TargetContext` | Adapt | Use snapshot/assertion/relation/evidence APIs. Render freshness and temporal uncertainty; do not infer current affiliation or authorship. |
| `library/LibraryGraph` projection | Replace data/layout internals | Use policy-filtered `LocalNeighborhood`; retain point-node aesthetic. Do not fall back to every incident relation or persist view groups as ontology. |
| Reader / `SourceExcerptReader` | Adapt | Use existing safe Markdown reader and document version identity; retain audited-excerpt distinction and source navigation. |
| Highlight / Note / Copy | Replace Make implementation | Retain production `AnnotatedSource`, SQLite annotations, version/hash/block/range checks and stale-version behavior. |
| Saved / read / scroll state | Reuse production | Existing `App` and Workbench API persist these. Make reducer cannot replace them. |
| Manual import / source refresh / jobs | Reuse production | Existing command/session checks and task status remain; Make Operations has no equivalent. |
| Frozen DTO / portable packet | Reuse unchanged for tests | Same `ui-read.v0.1`; grounded and synthetic namespaces stay separate. Fixtures are not an import into the live knowledge database. |
| `readFixtureAdapter`, `groundedStream` | Replace as live transport | Keep only explicit isolated fixture/test use. Use application services via typed HTTP adapter in the application. |
| `data/demo.ts`, dead Profile action | Retire from integration | No guessed real-person relations, dates or article bodies enter the database. Do not add nonworking navigation. |
| Tailwind/Make Vite wrappers | Retire from migration | Production already has Vite, plain CSS, local fonts and test infrastructure. No second dependency tree inside `webui/`. |

## Exact Visual Discrepancies

Live authority: [Stream 70:7](https://www.figma.com/design/ZW3xEOqpb1UXUdXSzm0rwG/?node-id=70-7),
[Library 70:123](https://www.figma.com/design/ZW3xEOqpb1UXUdXSzm0rwG/?node-id=70-123),
[rules 70:242](https://www.figma.com/design/ZW3xEOqpb1UXUdXSzm0rwG/?node-id=70-242).
The [visual authority protocol](../architecture/figma-visual-source-of-truth.md)
and Pane Integrity Rule remain unchanged.

| Area | Approved frame / current production | Recovered Make / disposition |
|---|---|---|
| Desktop widths | Approved 64px nav + 340px local pane; Library Context 320px. Production Reader Context 220px. | Make keeps 64/340 and Library Context 320px; Reader Context 280px. Two 4px dividers affect boundaries; not pixel-identical. |
| Nav | Approved has GI tile and different utility glyphs; production has GI and separate Sources/Activity. | Make omits GI, uses Home/Library/Settings2 and an inactive Profile. Its bridge plan records a later GI-removal decision; preserve that record, resolve precedence with the design owner before migration, not by silently restoring/removing branding. |
| Stream controls | Approved separate Focus row, small filter buttons/count. Production separate Focus, filter row, import/refresh actions. | Make inline Focus/filter row, no count/import/refresh. This reflects later Make plans, not proof the approved frame was updated. |
| Timeline | Approved continuous spine, 26/30px avatar treatment. Production remains bordered article rows. | Make continuous spine, 20px neutral nodes, very light selected wash. Node size/source-row hierarchy differs from approved. |
| Reader type | Approved and production body 14px/1.6, title 28px. | Make body 15px/1.65, title 28px, negative tracking; the excerpt displays literal Markdown `#` and link syntax as plain paragraph text. Keep production safe Markdown rendering; do not globally overwrite tokens based on the export. |
| Graph / Context surfaces | Approved graph has a lightly framed rounded surface; Context has framed groups. Production has no semantic graph. | Make graph unframed, Context separated by rules; long labels clip/overlap. Later plans request this treatment; visual-authority conflict must be recorded before shipping. |
| Profile / activity | Approved shows example sections and compact Recent Activity. Production has directory channels and actual local events. | Make shows grounded directory context, references and gaps; external-profile collection, recent Signals, questions/threads and temporal history are not fully rendered. Omit missing facts, not their provenance. |
| Palette / fonts | Approved cool neutral examples; production `#1f1f1f` text, `#d6d6d6` border, bundled Geist/Inter. | Make warm neutral `#1f1f1d` / `#e5e5e2`, remote Geist. Do not transplant global CSS or add remote font requests to production. |

Different content lengths prevent a meaningful whole-page pixel diff. Screenshots
were reviewed for pane geometry, type, clipping and hierarchy; no numeric visual
similarity score is claimed.

## Reproduced Defects And Integration Risks

1. **Responsive clipping:** Reader article width is 660px at 1440, 244px at
   1024, 96px at 876 and 8px at 390. At 390 the Reader begins beyond the
   viewport and its title is hidden. Body overflow is hidden, so a passing
   `scrollWidth <= innerWidth` check alone would miss the failure. Retain the
   production list/detail fallback; obtain design approval for visible changes.
2. **Escape opens Operations when closed:** global listener in
   `components/operations/OperationsDrawer.tsx` toggles without checking open
   state. Reproduced during search dismissal. Do not transplant this handler.
3. **Scroll continuity lost:** profile scroll 200px becomes 0px after
   Stream -> Library. Reader/profile unmounts and reducer lacks scroll anchors.
   Existing production continuity must not regress.
4. **Graph policy bypass:** `LibraryGraph.tsx` falls back to
   `getRelationsForObject()` when a projection is absent. That selector returns
   all incident relations without default history/candidate/verification gates.
   No database write occurs, but weak facts can be visually elevated. Use the
   server projection; explicitly distinguish direct relation inspection.
5. **Graph labels:** Tri Dao's six-node graph visibly clips long URL labels and
   overlaps the two lower labels. `d3-force`/collision/drag from plans are not
   implemented. No new layout physics is introduced in this pass.
6. **Annotation semantics:** transient selections are counted as “claims marked”
   by `ReaderContextRail`; DOM marks may fail after reducer insertion. A note is
   not evidence. Keep existing durable annotation code and distinct evidence UI.
7. **Query identity:** fixture search case-folds `ReAct`/`React` to the same
   precomputed response. Production search must determine match semantics; the
   browser must not resolve identity by display name or case-folded aliases.
8. **Two data scopes, not two truths:** real Workbench currently contains 110
   items and 140 entities/directory records; Make exposes only 14 grounded
   snapshots / 4 Signals, of which 3 appear in Stream. This is a deliberately
   small export, not evidence the other local records disappeared. Grounded
   questions/threads are empty; synthetic examples have 2 each.
9. **AI transport absent:** service/tools/host approval exist, but no HTTP
   AI-run/approval command route exists. Saved-context CPA recovery is not fresh
   end-to-end research acceptance. No key belongs in the frontend; never simulate
   approval as a canonical mutation.
10. **Dependency boundary:** current Agents SDK environment is separate because
    of backend dependency conflicts. Keep that separation; do not upgrade the
    working FastAPI stack merely to bundle the Make app or SDK.

The live Workbench was inspected read-only: 21/110 items have a publication date;
capture range is 2026-08-11 through 2026-09-27 UTC. It has 0 annotations and 2
existing jobs. No new acquisition or today's-news claim is made. SQLite checksum
before/after is unchanged: `c28d94bae388fd8050bd97ed672d3b2770f970c0f5c66a94b4a64feb2e6649f2`.

## Services And APIs To Reuse

[ResearchApplication](../../src/getinfo/application/research.py) is the shared
application boundary; [read routes](../../src/getinfo/api/routes/research.py)
and [typed tools](../../src/getinfo/ai_tools/research.py) call it. No graph database,
new ontology, duplicate identity registry or frontend truth store is needed.

Opt-in base: `/api/v1/research/{grounded|synthetic}`. Dataset and contract headers
are explicit; unconfigured stores return 503, absent resources 404, no demo fallback.

| UI need | Existing GET suffix / application operation |
|---|---|
| Library groups | `/search?query=ReAct&intent=library`; `search_library` |
| Identity / snapshot | `/entities?query=...`, `/entities/{id}/snapshot`; `find_entity`, `get_entity_snapshot` |
| Local semantic space | `/entities/{id}/neighborhood`; `get_local_neighborhood` (history, candidates and hypotheses off by default) |
| Relationship / fact history | `/relations/{id}`, `/assertions/{id}/revisions/{revision}` |
| Evidence / source | `/evidence/{id}`, `/document-versions/{id}`, `/repository-documents/{id}` |
| Recent changes | `/signals?entity_id=...`, `/signals/{id}` |
| Questions / threads | `/questions?entity_id=...`, `/questions/{id}`, `/threads/{id}` |
| Reading / saved / annotations / manual jobs | Retain existing `/api/v1/workbench` API and `workbench/store.py`; do not repurpose research GETs as commands |

[ApprovalAuthority](../../src/getinfo/application/permissions.py) binds a trusted
reviewer's grant to the exact operation and payload. [SDK adapter](../../src/getinfo/ai_tools/sdk_agent.py)
and [CPA runtime](../../src/getinfo/ai_tools/cpa_runtime.py) already provide bounded
tools, audit and citation checking. Model-exposed tools may propose, not promote,
merge or delete. [Foundation guide](application-tool-foundation-v0.1/README.md)
and [CPA limits](model-tool-acceptance-v0.1/cpa-final-generation-diagnostic.md)
remain authoritative for implemented scope.

## Recommended First Integrated Slice

1. **Read transport only:** add a typed frontend adapter to existing research
   GETs; opt-in prepared stores, loading/error/empty states, no fixture fallback.
   Do not automatically import this packet into the live Workbench.
2. **Search -> snapshot:** preserve Matches/Related/Mentioned in, reasons,
   fields, snippets and exact navigation. Resolve snapshot/fact revisions and
   external profiles; show as-of, freshness, unknown validity and gaps.
3. **Neighborhood -> Inspector -> evidence:** consume only the filtered local
   projection. Resolve exact relations/assertions/evidence/source; preserve
   central scroll and return state. No graph-radius truth semantics.
4. **Contextual AI session:** after the read/evidence path works, add a narrowly
   scoped server session transport over the existing tool foundation. Keep CPA
   credentials server-side, budgets/cancellation/audit explicit, proposals pending.
5. **Human approval:** only after trusted review transport/session authorization
   is implemented and tested. Show exact evidence and payload before granting.
   Until then, pending approval remains unavailable, not falsely successful.

Evidence navigation precedes live AI because the answer's citations need a working
destination. This is sequencing within the frozen design, not new architecture.
Stop this pass here; no broad UI replacement or main merge has started.

## Acceptance Gates For That Slice

- Exact ReAct match remains separate from related person/concept and document
  mentions; navigation preserves IDs, dataset, revisions and source snippets.
- Historical affiliation never becomes current; unknown end date stays unknown;
  correcting/retracting a fact preserves prior revision and provenance.
- Weak/unverified candidates and history stay excluded from the default graph;
  each included item retains reason, layer, relation ref and evidence state.
- Profile/Reader stay selected and at the same scroll offset while right Context
  switches to Evidence. Workspaces retain their own query and scroll state.
- Evidence/source missing, 404/503, slow response and retry have honest UI states;
  no synthetic fallback and no automatic model call on initial render.
- Existing saved/read/annotation/import/task regressions continue to pass. Notes
  are not claims. Grounded and synthetic tests use separate namespaces/stores.
- At 1440x1024, 1024x768, 876x820 and 390x844, actual Reader reachability and pane
  widths are checked, not only document overflow. Keyboard and reduced motion
  receive explicit interaction checks; visible deviations require design review.
- AI failure/cancel/approval-required states preserve canonical state. A future
  live CPA run must independently pass; earlier recovery is not substituted.

## Builds, Preview And Validation

Local historical preview: <http://127.0.0.1:5176/>. Static export only, loopback,
no backend or production data connection. Its lifecycle is recorded in
`artifacts/runs/2026-10-09/make-engineering-handoff/make-preview.json`.

Reproduce recovery from the pinned Make checkout in a separate local directory:

```sh
git clone https://github.com/GeorgeMENGLeMon/my-information-research-figma-prototype.git /tmp/getinfo-make-reference
git -C /tmp/getinfo-make-reference checkout --detach 3fa2d6a69906bacbe331e616407b04198f38743e
cd /tmp/getinfo-make-reference
pnpm install --frozen-lockfile --ignore-scripts
pnpm exec tsc --noEmit
pnpm run build
python3 -m http.server 5176 --bind 127.0.0.1 --directory dist
```

Use another free port if 5176 is already serving the retained preview. No Make
deploy/deploy-preview wrapper is required. From production `webui/`, run:

```sh
node scripts/verify-make-recovery.mjs http://127.0.0.1:5176/ ../artifacts/runs/2026-10-09/make-engineering-handoff
npm run check
npm run test:browser
```

| Check actually run | Result |
|---|---|
| Make frozen install / strict TypeScript / production build | PASS; 1,921 modules; Node deprecation warning only |
| Make recovery/browser checks | PASS recovery; 4 widths, 3 events, 2/2/2 search, relation/evidence/excerpt/back, no page exceptions. Product readiness NOT READY: defects above deliberately retained. |
| Production frontend typecheck/unit/build | PASS; 27 tests, 7 files |
| Existing production browser regression | PASS; 12 tests at 1440/876/390; isolated synthetic DB and deterministic transport, not live acquisition |
| Related application/tools/read API/slice/Workbench backend tests | PASS; 84 tests |
| Separate SDK/CPA deterministic regression | PASS; 34 tests; no real-model requests |
| Grounding/model/export fixture suites | PASS; 80 tests plus 2 subtests, run separately from their fixture directories |
| Portable packet reference/provenance validator | PASS; 329 provenance pointers, 185 object refs, 100 revision refs; zero dangling refs |
| Actual application GET output / strict DTO typecheck | PASS; 7 read-model types; prepared isolated stores unchanged |

Browser plugin was unavailable; the existing Playwright workflow used an isolated
headless Chrome context, not the user's browser profile. Google Fonts requests
are visible in the Make receipt; production browser tests block external traffic.
The initial combined fixture invocation with `--import-mode=importlib` could not
resolve the suites' existing bare local imports. Running each suite from its own
directory passed without source changes; do not use that combined invocation.

Reference captures/receipts are ignored under
`artifacts/runs/2026-10-09/make-engineering-handoff/`: approved Stream/Library,
Make Stream/Library at all four widths, ReAct search, evidence excerpt,
`make-browser-recovery.json`, `fixture-validation.json`, `application-read/`.
Existing production comparison captures are in `webui/test-results/` and use
clearly synthetic browser-test content. No temporary sources, dependencies,
databases, screenshots, credentials or Make environment scripts are intended
for commit.
