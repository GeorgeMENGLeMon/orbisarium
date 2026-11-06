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
