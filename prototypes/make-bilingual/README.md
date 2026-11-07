# Orbisarium Bilingual Prototype

Local Chinese/English interface adaptation of the retained Figma Make revision
`3fa2d6a69906bacbe331e616407b04198f38743e`.

The static demo is a prototype derivative; an explicit local mode now connects
manual reading/notes to existing Workbench services. Neither replaces `webui/`
or creates a new approved visual baseline. The original recovered source/build
is unchanged. [The reference book](../../docs/context/getinformation-chat-handoff.md#prototype-preview)
remains the complete product explanation.

## Open Locally

On the configured Mac, run `source ~/.zshrc` once in an existing terminal, then
`orbi-proto`. It now opens the real local reading/note mode, normally
`http://127.0.0.1:5186/?mode=local`; `orbi-workpad` remains an equivalent explicit
shortcut. It requires an existing local workspace and does not fall back to demo
records when that workspace is missing. See [Run The Local Slice](#run-the-local-slice).

Use `orbi-proto --demo` for the separate static demo, normally on port 5176,
or `orbi-proto --original` for the retained historical build. Existing services
are not stopped or redirected. Both modes share the same bilingual UI build;
their real and demo records remain separate. In the lower-left rail, click
**EN / 中** to change interface language. English is the default; one local
browser preference restores the chosen language after reload.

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
credential, collection or automatic monitoring is needed for this explicit static
entry. The shortcut's default real mode uses the existing local backend/database,
but still does not start collection or models.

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
Library search is used for the localized-query regression. No Figma file, default
Workbench behavior, original source claims or native-execution permissions change.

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

## Local Research Workpad Slice

User-approved scope: real local sources and manual research notes, without models.
The separate local mode reuses Workbench source/version/reading APIs and the same
SQLite Dossier journal for private, user-authored note revisions. It does not
import fixtures into that database or turn notes into canonical facts. The static
demo remains available separately. No collection worker, native execution,
scheduler or model is started in this mode.

Implementation plan (stacked on `a75e1e6`, not old main):

1. Test and add opt-in note commands: exact version/hash-bound citations,
   immutable revisions, optimistic conflict detection and idempotent retries.
2. Add `--workpad` to the local app entry, disabling acquisition/Agent writes and
   workers while preserving existing same-origin/session protections. Add a
   foreground `orbi-workpad` launcher; no silent copy/import or backend fallback.
3. Add a local-only UI adapter over existing reads, retaining the pane layout and
   avatar window. Read/search real articles, inspect source-bound evidence, write
   notes manually, save/reopen/edit and navigate exact cited source versions.
4. Test missing data, unavailable backend, hostile Markdown, stale versions,
   conflicts/retry, bilingual controls and desktop/phone interaction. Validate
   against an explicit, hash-verified local workspace clone before handoff.
5. Update the reference book/progress, review the safe staging list, checkpoint
   and push the dedicated feature branch/Draft PR. Keep all data/notes local.

### Run The Local Slice

On the configured Mac, `source ~/.zshrc` once, then run `orbi-proto` or
`orbi-workpad`. It opens
the real local UI at a printed loopback URL, normally
`http://127.0.0.1:5186/?mode=local`. Keep that terminal open; Ctrl+C stops it.
`orbi-proto --demo` opens the separate static demo, not these private notes.

Equivalent foreground command from a configured Python checkout:

```sh
pnpm --dir prototypes/make-bilingual install --frozen-lockfile --ignore-scripts
pnpm --dir prototypes/make-bilingual run build
python3 scripts/local_workpad.py --root /path/to/existing/workbench
```

The default on this Mac is the explicitly verified workspace clone at ignored
`output/local-workpad/user-workspace`, not the source runtime still serving port 5196.
It is a local snapshot: later changes in the source workspace do not sync into
it automatically. A clean checkout has no personal database; pass an existing
workspace or follow the book's explicit public-reading setup. The launcher will
not seed, download or import demo records. Missing data is an error. Do not run
two independent servers against a workspace already locked by another server.

Acceptance used separate `output/local-workpad/workspace`; its labeled test notes
are retained there, not imported into the clean user workspace. No cleanup was
performed to obtain that clean handoff.

Flow: open a local source -> avatar -> Create research note -> manually write
and save -> reopen from Research notes -> edit or inspect an older revision ->
open an exact cited source version. Another local search result can be attached
to the retained draft. Search currently covers titles, authors and source labels,
not semantic or full-text retrieval. Markdown export is a local browser download.

Notes are private manual drafts in existing Dossier events, not publications,
canonical questions, assertions or AI analysis. Citations pin original document
version/hash AND clean representation ID/hash. A missing/legacy rendering is
explicit and is never silently replaced by a newer cleaned text. Saves append
revisions and use command IDs for safe retries. A stale editor retains its text
and can read the latest revision or explicitly fork a new note; it cannot
overwrite someone else's revision. No note bodies enter localStorage or Git.

Verification artifacts and acceptance notes remain local under ignored
`artifacts/runs/2026-11-06/local-workpad`; acceptance notes are labeled as checks,
not research results. The isolated clone is not an off-host/independent backup
or permission to delete the source. No original data is deleted by this task.

Known unrelated regression: the shared dirty directory currently imports 143
records, but `test_real_catalogue_import_is_complete_and_idempotent` expects 140.
That failure was observed and left unchanged; those registry edits are excluded.
This task does not claim a green entire legacy suite or a complete AI research
system. Monitoring, collection workers and canonical/Agent write routes remain
disabled in explicit local mode.

Current slice checks: 143 related backend/book/launcher tests passed, with the
previously observed 140/143 catalogue assertion explicitly deselected on replay;
20 frontend unit/coverage/provenance tests, typecheck/build and nine actual local
browser scenarios pass. Thirteen existing static-demo browser scenarios also
pass. This is scoped verification, not a claim about the entire legacy suite.
