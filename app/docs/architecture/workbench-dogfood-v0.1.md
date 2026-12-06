# Workbench Dogfood v0.1

Updated: 2026-09-27. Scope: local reading and explicit public HTML acquisition.
This supersedes the teaching-first assignment, not the long-term research roadmap.
This page preserves the 2026-09-27 checkpoint. The 2026-09-28 Evidence Inspector,
full target profile, and version-bound annotations are documented in the
[Figma/Workbench alignment](figma-workbench-alignment.md); statements below about
their absence describe the earlier checkpoint only.

## Product boundary

The usable loop is: historic public article -> reader -> save/resume -> paste a
public URL or refresh three official sources -> inspect the persisted task -> read.
No models, background news schedule, cloud resources, experiments, full annotations,
automatic research synthesis, or graph editor are part of this release.

The frontend preserves the Figma reader-heavy layout from
[Workbench / All](https://www.figma.com/design/ZW3xEOqpb1UXUdXSzm0rwG/01--GetInformation-UI?node-id=20-39):
compact navigation, event stream, reader, contextual source/profile panel.
The [Figma alignment checkpoint](figma-workbench-alignment.md) records a subsequent
correction of the initially simplified Focus control, hidden Context, typography
and spacing. It distinguishes the corrected subset from unfinished prototype flows.
Keyboard-native event buttons, explicit unavailable states, and mobile list/reader
switching replace nonfunctional prototype controls. Fixtures are test-only.

## Data flow

```text
React Workbench
  -> same-origin /api/v1/workbench
  -> local SQLite projection + existing source-document repository
  -> hash-addressed original and clean representation

Explicit import / refresh command
  -> persisted, deduplicated queue
  -> one serial worker
  -> public-address validation at every redirect
  -> bounded HTML retrieval and page-quality checks
  -> versioned source document + timeline projection
```

`scripts/workbench.py start` builds and serves the app on loopback only. It uses a
separate runtime directory, not the old cloud deployment configuration or dotenv
credentials. The original Python WebUI is unchanged.

### Contracts

| Route under `/api/v1/workbench` | Behavior |
|---|---|
| `GET /session` | Local HttpOnly cookie plus per-process command token |
| `GET /timeline` | Search, all/unread/saved, repeated `entity_id` union filter (max 50), offset pagination |
| `GET /events/{id}` | Original text, source/version/provenance, read state, eligible analysis |
| `PATCH /events/{id}/state` | Read, saved, selected, version-bound scroll position |
| `POST /imports` | Public URL intake command; returns persistent job |
| `POST /refresh` | Fixed three-source command; max ten candidates per source |
| `GET /jobs` | Recent task progress, results and errors |
| `POST /jobs/{id}/retry` | Explicit retry of failed, partial or interrupted work |
| `GET /sources` | Per-source health and last successful attempt |

Existing source-document and person/organization profile endpoints remain read-only
and serve the context panel. `wb_*` tables are a local reading projection and queue,
not a second identity registry. Original entity, event, source and document identities
are retained when available. Unknown identities are not guessed from a URL label.

Canonical URL and content hashes distinguish duplicates from new versions. A changed
version resets position/read status but retains the bookmark. Legacy analysis is not
imported through loose topic/title matches: both original version ID and original
content hash must match for display. None was automatically promoted in this import.

### Archive and network boundaries

- Archive database is opened read-only; originals must reside inside its root and
  pass SHA-256 verification. Public privacy checks apply to documents and associated events.
- Prefer latest versioned documents, then use legacy documents for remaining capacity;
  sort each family by capture time. This is not a globally merged chronology across
  the two historical schemas. The receipt records precisely which entries were selected.
- Existing clean representations are verified; otherwise derive readable HTML text
  from verified originals. Metadata-only, invalid, unsupported and missing records
  are reported, not replaced with invented prose.
- Intake uses HTTP(S), public addresses only, ports 80/443, validated redirects,
  DNS-pinned connections, payload and time limits. It sends no login cookies.
- HTML scripts/frames/navigation are removed. The reader renders Markdown with raw
  HTML disabled; images become original-image links rather than automatic remote requests.
- Writes require loopback host, matching Origin, session cookie and token. There is
  no permissive CORS; no backup directory or raw archive is served as static content.
- One runtime lock and one worker serialize jobs. On restart unfinished jobs become
  interrupted; only a user retry starts them again.

## Verification and current limits

Tests cover source/version binding, public-only archive intake, ID preservation,
deduplication, updates, bookmarks, stale-position rejection, session/origin checks,
unsafe URLs, rejected pages, partial refresh, job recovery, missing body, and UI states.
Browser integration tests exercise the real local API and SQLite with fixture network
responses, at 1440px and 390px. They include keyboard selection, scrolling, reload,
link intake, reading, partial refresh status, page errors and horizontal overflow.

Final checks on 2026-09-27: 2598 Python tests passed, 39 skipped; 24 focused
Workbench backend tests passed; 17 frontend unit/lesson checks passed; TypeScript
and production build passed. Desktop/narrow workflows passed three repetitions
each (six browser runs). A real local service restart preserved the selected
article, bookmark, scroll position, original hash and version.

Separate live receipts and screenshots are kept under
`artifacts/runs/2026-09-27/workbench-dogfood-v01/` (not committed collected content).
Initial import: 100 usable public records; 54 unsupported/incomplete captures skipped.
Live import of Anthropic's "Building effective agents" succeeded as a new captured
version of an existing article. Live source refresh added ten Anthropic articles;
OpenAI discovery and ten DeepMind article requests timed out. The task is **partial**,
not a successful three-source refresh. Later RSS fallback logic is regression-tested;
it is not evidence that these external hosts are now reachable.

Old reports/analyses without exact source-version linkage remain unavailable in this
reader. Heavy source-specific extraction, X/PDF/audio/video, diagrams, full profile
enrichment and AI analysis need separate acceptance before being advertised as available.

Subsequent Figma alignment check on the same date: 26 Workbench backend tests plus 26 existing API regression tests,
20 frontend tests, typecheck and build passed; six browser workflows passed across
1440px, 876px and 390px. This round made no external collection attempts and does
not change the earlier partial live-refresh result. Geist/Geist Mono/Inter are
bundled locally. Multi-target Focus and default desktop Context are now implemented;
the full Evidence Inspector and main-area Target Profile are not.

## Next dogfood cycle

1. Record actual reading interruptions and incorrect/missing metadata against the source URL.
2. Improve failed-source reachability and article extraction without relaxing validation.
3. Expand profiles from retained public identity evidence, not inferred affiliations.
4. Add evidence-bound analysis only after the reading/acquisition loop is reliable.
5. Learn through [the code tour](../../webui/README.md), then tackle a bounded component change.
