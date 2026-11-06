# Orbisarium Bilingual Prototype

Local Chinese/English interface adaptation of the retained Figma Make revision
`3fa2d6a69906bacbe331e616407b04198f38743e`.

This is a prototype-only derivative, not a replacement for `webui/`, a new
backend, or a new approved visual baseline. The original recovered source/build
is unchanged. [The reference book](../../docs/context/getinformation-chat-handoff.md#prototype-preview)
remains the complete product explanation.

## Open Locally

On the configured Mac, run `orbi-proto`. In the lower-left rail, click **EN / 中**
to change interface language. English is the default; one local browser
preference restores the chosen language after reload. An already-open older
preview must be stopped in its original terminal with Ctrl+C, then started again.
The launcher does not kill other servers; an occupied port may produce a different
URL, which it prints.

From a checkout with Node.js 22.18+ and pnpm:

```sh
pnpm --dir prototypes/make-bilingual install --frozen-lockfile --ignore-scripts
pnpm --dir prototypes/make-bilingual run test
pnpm --dir prototypes/make-bilingual run typecheck
pnpm --dir prototypes/make-bilingual run build
python3 scripts/preview_prototype.py
```

Builds go only to ignored `output/prototype-bilingual/dist`. The launcher prefers
that build when present, otherwise the existing historical Make build. Use
`python3 scripts/preview_prototype.py --original` for the unchanged historical
version if it has been recovered on that machine. No backend, database, model
credential, collection or automatic monitoring is needed.

## Language Boundary

- Interface navigation, filters, search controls, profile headings, evidence
  labels, empty states, utilities, dialogs and accessible names are localized.
- Names, work titles, URLs, object/version IDs, source quotations and research
  descriptions remain as supplied by the shared packet. They are not silently
  rewritten or machine-translated. Switching does not alter canonical records.
- The language preference uses only `orbisarium.prototype.ui-locale.v1` in local
  storage. If storage is unavailable, switching still works for that visit.
- Selection, query, filters and transient prototype annotations survive a language
  change. This does not make those prototype interactions database-persistent.
- Existing pane sizes and visual tokens are retained. The only new control is a
  compact language switch in the existing utility rail.

The packet is imported directly from the existing versioned design handoff;
the TypeScript domain contract is re-exported from its canonical location. There
is no duplicated fixture truth store or backend schema. `origin.json` records
the upstream revision and source hashes.

## Verification

With `preview_prototype.py --no-browser --port 5182` running:

```sh
pnpm --dir prototypes/make-bilingual run test:browser http://127.0.0.1:5182/
```

Browser checks use a separate Chrome context and block external requests. They
cover both directions, keyboard input, preference reload, denied storage,
selection/filter/search retention, original excerpts, links, annotations and
profile scrolling. Captures and receipts stay under ignored `artifacts/runs/`.

The original prototype's narrow-screen limitations remain; a reachable language
switch at 390px is not certification of an entire responsive product. The
English Stream search input was also measured at zero width in the unchanged
Make build; that inherited layout defect is not silently declared fixed here.
Library search is used for the localized-query regression. No Figma file, real
Workbench behavior, private data, source claims or execution permissions change.

## Research Partner Interaction

Approved prototype direction (2026-11-06): an upper-right colleague-style avatar
opens a small, anchored work window; outside click or Escape closes it. This was
chosen instead of a draggable permanent window or a traditional chat sidebar.
Keep the Stream/Library panes and original Make source unchanged. The avatar is
an AI identity illustration, not a researcher portrait or online-status claim.

The window uses the selected article/object as context and offers task drafts,
available source material and a clearly labeled permission preview. There are
no message bubbles, invented discoveries, fake live execution or model/API calls.
Drafts freeze their original context; changing the selected object cannot silently
retarget an existing task. Demo review changes only transient prototype state.

Implementation and checks:

- [x] Add pure task-draft/review tests, including frozen context and terminal
  review decisions; observe the missing implementation fail.
- [x] Add the local model and anchored window using existing React, Lucide and
  theme tokens. Reuse the current source adapter and navigation actions.
- [x] Test English/Chinese, external click/Escape/focus return, task continuity,
  unchanged source text/pane widths, denied network and compact/phone geometry.
- [x] Rebuild, review screenshots, refresh source hashes and book links; commit
  only reviewed prototype changes. Do not merge main or change production UI.

`pnpm --dir prototypes/make-bilingual run test:partner:browser http://127.0.0.1:5182/`
checks the anchored work window. Both locale and partner browser suites use
isolated Chrome contexts and block external requests. User notes and demo
decisions remain in memory for this visit; only the language preference persists.
There are no backend/model calls or simulated live progress. Findings stay empty
until a real executor is deliberately integrated; existing packet material keeps
its original source IDs and GROUNDED/SYNTHETIC designation.

Verified locally: 15 prototype unit/coverage/provenance tests, 17 related
launcher/book tests, typecheck/build and 13 browser scenario groups (seven
existing bilingual, six partner) pass. Partner checks also distinguish multiple
pending drafts by note/ID and retain keyboard focus after cancellation. Actual
port 5176 serves this build; screenshots cover 1440, 876, 390 and 320px. The
underlying inherited phone workspace remains limited, independently of popup fit.
