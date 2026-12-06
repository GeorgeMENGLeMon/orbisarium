# Library Real-Data Integration V0.1

Date: 2026-10-09. Branch: `codex/library-integration-v01`.

## Scope And Checkpoints

The prior engineering handoff was committed and pushed separately as
`24fa0da` on `codex/make-engineering-handoff-v01`. This feature branch starts
there. Neither checkpoint merges `main` or changes the frozen domain/DTOs.
Make revision `3fa2d6a69906bacbe331e616407b04198f38743e` remains a read-only
historical source, not the application or a production data importer.

This milestone connects the existing WebUI to `ResearchApplication` read APIs.
It does not implement an AI Research Session, monitoring, model calls,
canonical writes, graph database, or new migration/dependency. Approved Figma
[Library 70:123](https://www.figma.com/design/ZW3xEOqpb1UXUdXSzm0rwG?node-id=70-123)
remains the visual authority. This is integration acceptance, not approval of
a final graph layout or a claim of pixel-identical Make transplantation.

## Review The Local Product

Integrated preview: **http://127.0.0.1:5177/**. The historical Make preview on
5176 is separate and is not the integrated application.

1. Open Library and search `ReAct`: 2 Matches, 2 Related, 2 Mentioned in.
2. Select ReAct; open Target Context, inspect its stored relation, then evidence.
   The evidence scope is abstract/method naming, not benchmark validation.
3. Open its original arXiv source, or select a repository mention in search to
   read the audited reference section locally. These are different source kinds.
4. Search `Anthropic`, open an entity-bound Signal and its captured-version
   excerpt, then return to the same profile.
5. Compare `Tri Dao` and `Lilian Weng`. Missing current facts, capture successes
   and source channels are gaps, not filled-in identity claims.
6. In Graph, type another query: it locates possible destinations without
   replacing the selected entity or recomputing the visible neighborhood.
7. Directory still exposes the existing local catalog; Stream still uses the
   full-text Reader and SQLite-backed reading/annotation state.

The preview has independent Workbench and prepared-research stores under
`artifacts/runs/2026-10-09/library-integration-v01/`. A public-only archive import
copied 100 existing readable documents after path/hash checks: 100 successes,
0 missing, 0 hash conflicts, 0 skipped. The catalog import recorded 137 additions,
3 reused identities, 0 conflicts; all 140 entries have explicit missing-field
checks, not 140 broken imports. The original Workbench database was only read.

The prepared GROUNDED research namespace contains 14 entities, 6 relations,
4 Signals and 1 evidence reference. Three Signals genuinely bind Anthropic;
the unbound record remains unbound. This is the audited public fixture export
served through real application queries, **not live monitoring or the entire
Workbench archive projected into research facts**. Full article bodies are
omitted in that export: its source reader explicitly says excerpt-only and
does not accept annotations on the missing body. Original full-text Stream
annotations remain version/hash/range bound and use the existing storage.

## Figma, Component And Data Map

| Approved surface / behavior | Component | Data / implementation |
|---|---|---|
| 70:123 local Library pane | `ResearchLibraryWorkspace`, `SearchRow` | Typed frozen SearchResponse, three groups, reasons, matched fields, snippets, actions |
| Selected-node main profile | `Snapshot`, `Fact` | EntitySnapshot plus exact assertion revisions, as-of/freshness, source channels, gaps |
| Target Context / selected relation | `Neighborhood`, `RelationInspector` | Filtered LocalNeighborhood, relation and assertion reads; four query groups, never ontology/confidence classes |
| Point/label navigation | `PointNeighborhood` | Only API-included nodes and relation IDs; query-independent locator preview |
| Evidence Inspector | `ResearchEvidence`, `EvidenceSource` | Exact evidence source kind, quote, scope, uses, limitations and provenance |
| Source reading / return | `ResearchSource` | DocumentVersion body/excerpt or resolved repository section; source/version/hash preserved |
| Existing Stream reading | `AnnotatedSource` | Existing Workbench APIs, SQLite notes/highlights, version and UTF-16 text offsets |

Canonical desktop pane widths remain 64 / 340 / flexible / 320. Below 1300px,
Context becomes a dismissible overlay instead of squeezing the profile; below
761px, list and detail are separate surfaces. Keyboard focus enters and returns
from the overlay without scrolling the profile; Tab stays within the overlay.
Search results, profile and Stream keep independent selection/scroll state.

## Existing Services And APIs Reused

The client imports types from the frozen `ui-read-model-v0.1.ts`; it does not
ship a second domain model or read the fixture packet in production JavaScript.
Successful responses must match the requested dataset and `ui-read.v0.1` headers.
Missing services return a visible 503/Retry state, never a silent demo fallback.

Base: `/api/v1/research/grounded` (SYNTHETIC is test-only, not enabled in preview).

| GET | Used for |
|---|---|
| `/search?query=...&intent=library\|graph_find` | Grouped search or non-destructive graph locator |
| `/entities/{id}/snapshot` | Profile and referenced object names |
| `/entities/{id}/neighborhood?include_history=...` | Server-filtered local graph; weak/candidate/hypothesis exclusions unchanged |
| `/relations/{id}` | Exact selected relationship |
| `/assertions/{id}/revisions/{revision}` | Immutable factual/semantic/hypothesis revision and temporal state |
| `/evidence/{id}` | Source-bound quote, scope and limitations |
| `/signals?entity_id=...`, `/signals/{id}` | Genuine entity-bound recent activity and source navigation |
| `/document-versions/{id}` | Version/hash-bound source body or explicit excerpt omission |
| `/repository-documents/{id}` | Existing provenance pointer for a repository mention |
| `/sources/resolve?record=...&path=...` | Thin new read-only HTTP adapter to existing `resolve_source` |

The last route fixes a concrete transport gap: repository documents returned a
SourceRef, but the browser could not resolve it. Only journal-known provenance
records/JSON pointers resolve; unknown records/paths fail, and callers cannot
read arbitrary local files. No frozen field or persistence schema was changed.

The Workbench launcher adds explicit `--research-root` and fresh-only
`--prepare-research-bundle`. It registers read-only GROUNDED service factories
on the same local host while preserving the existing local write/session guard.
No preparation/import occurs during a GET. Existing stores cannot be overwritten.

## Quality Fixes And Verification

- Anchored profile actions prevent opening Context from scrolling the profile
  to the top. Context toggle and Stream/Library round trip preserve scroll.
- Search completion is keyed/abortable, so late responses cannot replace newer
  queries. Escape dismisses its local control, never toggles Operations.
- Graph labels fit their surface; full labels/inclusion reasons remain in titles,
  accessible names and the inspector. Edges are only stored filtered relations.
- A full browser run exposed an existing Reader bug: inline Markdown component
  identities remounted text when the annotation toolbar opened. Stable component
  identities fix selection loss without changing visuals/storage. The unit test
  now asserts both DOM identity and the surviving selected text.
- Source links reject non-HTTP protocols and embedded credentials. Raw source
  HTML is not executed; images remain external references, not fetched assets.
- The typed frontend, backend bridge, source-pointer security, separate dataset
  transport, sparse/temporal profiles and existing reading state have regressions.

Final validation distinguishes isolated synthetic browser-test articles from
the public prepared preview; no acquisition or live-model success is claimed.

| Check actually run | Result |
|---|---|
| Related backend/application/read API/slice/Workbench regressions | **141 passed** |
| Frontend unit tests | **32 passed**, 8 files; includes text-node/selection stability |
| Frontend strict typecheck / production build | **PASS**, no dependency change |
| Full browser regression | **24 passed** at 1440/1024/876/390; existing annotation save/reload included |
| Grounding/model/export fixtures | **13 + 67 passed**; frozen packet unchanged |
| Self-contained packet/provenance validator | **PASS**; 329 pointers, 185 object refs, 100 revision refs, zero unresolved refs |
| Strict TypeScript packet + existing actual-GET DTO literals | **PASS** |
| Changed Python compilation / Markdown internal file links | **PASS**; 38 links, zero missing |
| Separate public-preview visual/interaction probe | **PASS**, all four widths, zero page exceptions/external requests, 300px scroll restored |
| Protected live Workbench DB / DTO / packet SHA-256 | **UNCHANGED** |

The first full browser run exposed the annotation remount defect above; it was
fixed, not skipped or retried into a PASS. A preview probe initially sampled
graph edges before their read completed; it now waits for the stored edge before
comparing topology. Final runs above contain those fixes.

Reference screenshots and geometry receipt are local-only at
`artifacts/runs/2026-10-09/library-integration-v01/visual/`:

- `{desktop,tablet,compact,phone}-search.png`
- `{desktop,tablet,compact,phone}-entity.png`
- `{desktop,tablet,compact,phone}-evidence.png`
- `{desktop,tablet,compact}-graph-locator.png`
- `{desktop,tablet,compact,phone}-source.png`
- `{desktop,tablet,compact,phone}-rich-profile.png`
- `{desktop,tablet,compact,phone}-sparse-profile.png`
- `library-integration-visual.json`

The desktop geometry measured 64 / 340 / 716 / 320. Main profile widths at
1024 / 876 / 390 measured 678 / 530 / 342px; no document-level horizontal
overflow. Desktop/compact/tablet/mobile screenshots were visually inspected,
including expanded Evidence and repository excerpts. The existing Playwright
workflow uses fresh headless Chrome contexts, not the user's browser profile.

Protected Workbench SHA-256:
`c28d94bae388fd8050bd97ed672d3b2770f970c0f5c66a94b4a64feb2e6649f2`.
Prepared research is opened `mode=ro`; its data is never silently merged into
the live database. A separate validation receipt and archive-import receipt
remain under the ignored run directory, not committed source material.

Reproduce frontend/API checks:

```sh
python3 -m pytest tests/test_research_application.py tests/test_research_tools.py tests/test_research_read_slice.py tests/test_workbench_dogfood.py tests/test_workbench_reading_loop.py tests/test_workbench_library.py tests/test_workbench_research_bridge.py tests/api -q
python3 -m unittest discover -s docs/context/ui-grounded-fixtures/model-v0.1 -p 'test_*.py' -v
python3 -m unittest discover -s docs/context/ui-grounded-fixtures -p 'test_*.py' -v
cd webui
npm run check
npm run test:browser
node scripts/verify-library-integration.mjs http://127.0.0.1:5177/ ../artifacts/runs/2026-10-09/library-integration-v01/visual
```

Fresh local preview (use NEW paths, and a free port; never reuse the live DB):

```sh
python3 scripts/workbench.py start --root /tmp/getinfo-library-review/workbench --research-root /tmp/getinfo-library-review/research --prepare-research-bundle docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json --port 5177
```

That minimal command prepares only the research dataset and an empty Workbench.
It does not recreate the local 100-document archive import automatically. No
secrets, user database or private browser session are needed for read validation.

## Remaining Review Boundaries

1. The small graph locator is a temporary point/label preview, not a new permanent
   layered layout. Dense graph positioning, label behavior and the final visual
   representation still require Figma/user review. All four groups are available
   in the inspector, including honest empty groups in sparse real data.
2. The original global rail/Operations consolidation and unrelated product-feel
   discrepancies remain outside this Library-only patch. No placeholder AI action
   or synthetic live activity was added to match a screenshot.
3. Directory and prepared research are explicit scopes; no broad migration or
   identity merge turns catalog associations into authorship/affiliation facts.
4. Research source excerpts are read-only. Connecting complete captured documents
   to the annotatable Reader requires a verified full-body/version binding, not
   copying Make's in-memory annotation state.
5. AI-session/approval transport and fresh CPA autonomous tool-loop acceptance
   remain later milestones. Monitoring and main-branch merging remain off.

## Exact Intended Files

```text
docs/context/library-integration-v0.1.md
docs/context/getinformation-chat-handoff.md
docs/context/getinformation-source-index.md
scripts/workbench.py
src/getinfo/api/routes/research.py
src/getinfo/workbench/app.py
tests/api/test_research_reads.py
tests/test_workbench_research_bridge.py
tests/workbench_browser_server.py
webui/playwright.config.ts
webui/scripts/verify-library-integration.mjs
webui/src/api/research.ts
webui/src/app/App.tsx
webui/src/app/library.test.tsx
webui/src/app/readingLoop.test.tsx
webui/src/app/researchLibrary.test.tsx
webui/src/features/library/LibraryWorkspace.tsx
webui/src/features/library/ResearchLibraryWorkspace.tsx
webui/src/features/reader/AnnotatedSource.tsx
webui/src/styles/workbench.css
webui/src/test/researchFixtureClient.ts
webui/tests/browser/library.spec.ts
webui/tests/browser/research-library.spec.ts
```

Excluded: Make checkout/ZIP/dependencies, `webui/dist`, test caches/results,
screenshots, preview databases/source bodies, run receipts/server logs/PIDs,
local credentials and unrelated files. Frozen DTO/packet and the original
Workbench DB stay unchanged. There are no migration or dependency-file changes.
