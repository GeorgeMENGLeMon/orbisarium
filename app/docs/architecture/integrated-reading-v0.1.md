# Integrated Reading V0.1

Scope: 2026-11-12 user-approved promotion of the validated Reader and Local
Graph interactions into the actual WebUI. This is not a new domain model,
visual redesign, monitoring deployment or approval to publish research data.

Current mechanism explanation and editable figures: [Reading Architecture](reading-architecture.md).
This companion separates actual storage/API boundaries from future Agent Note design;
it does not replace or expand this implementation's acceptance evidence.

## Contract Review

<a id="unified-review"></a>

### Unified reading review · 2026-12-02

One review build under `webui/`, not a shell around separate preview servers. Both profiles use the existing Stream, Reader and local Graph. The compact list borrows Mail's source/title/date hierarchy; it does not generate an abstract when none exists. Opening an article does not imply verification. The research desk lists stored positions and saved entries separately; note controls require the explicit manual Workpad backend. A note is user-authored and revisioned, not an Agent finding, annotation or canonical claim. A citation opens its exact source version and representation through the existing Workpad service; missing or mismatched versions are errors. The source text reuses the safe Reader renderer. No new API, migration, remote media fetch, collection or model is required.

**Review, not promotion.** Start via [WebUI usage](../../webui/README.md). The original desktop layout remains available outside the candidate flag; a visual decision and daily-install cutover remain separate. The existing architecture figures still describe the underlying read, evidence and version paths; the local manual draft is not the proposed Agent Note. The candidate has no background arrival poll.

**Verification.** [Unified browser check](../../webui/tests/unified-workspace.cjs): real local articles, compact return/focus, same-version scroll, English/Chinese main controls, light/dark, 320/700/980/1024/1440 px, create/revise/reopen a private draft and read its citation. An intercepted response tests arrival without adding synthetic data to the database. [Integrated graph check](../../webui/tests/integrated-reading.cjs) uses prepared grounded evidence separately; the ordinary ten-article workspace does not supply the positive ReAct relation. No cross-article edge is inferred from similarity.

**Retirement gate.** [Historical UIX snapshot](https://github.com/GeorgeMENGLeMon/orbisarium/tree/5d4c237cb25ee913d795acf9d3df8280a4c87832) includes the editable Make variants, two graph studies and standalone motion study. The archive was read back from GitHub; Make rebuilt with its frozen pnpm lock and both historical layout suites passed. This is not a recovery claim for the original Figma export, recordings, private databases or original evidence. After user review, retire only reviewed prototype source/build paths and comparison processes; do not remove their enclosing output directories, source material or someone else's uncommitted work.

| UI object | Existing authority / stable linkage |
| --- | --- |
| Stream Entry | Workbench event ID, with documentId and versionId |
| Article / Source | SourceDocumentRepository; source URL is an outbound reference, not identity |
| DocumentVersion | Immutable version ID, contentHash, displayed bodyHash; missing body is explicit |
| Entity / Relationship / Claim | Existing Snapshot, relation and assertion revisions; local and prepared research namespaces remain separate |
| Evidence | Existing source-bound Workbench evidence or typed research evidence; external version pointer is not captured full text |
| Annotation | Document version + bodyHash + line block + UTF-16 range + exact text; no silent anchor migration |
| Reading position | Same-version session anchor, persisted pixel fallback; changed versions start safely |

The former Graph preview reused formal Library inspectors via build transforms.
Integration replaces those transforms with explicit exports/context; runtime
code must not depend on ignored preview directories. Keep the original preview
builds and unrelated side-chat changes intact.

## Delivery Plan

- [x] Batch A: regression-first safe source renderer preserving Markdown
  annotation coordinates; shared semantic theme, bounded responsive reading,
  per-version Reader state, per-filter Stream anchoring, keyboard return.
- [x] Batch B: port the proven graph, omit synthetic stress controls, reuse
  existing inspectors, connect read-only local document projections, verify
  real empty neighborhoods and separately grounded ReAct evidence.
- [x] Batch C: document a small version-bound Agent Reading Note proposal
  using existing drafts/material references and explicit review. No model run.

## Verification

Test source CSS/scripts/remote images, unchanged Markdown annotation offsets,
version mismatch, delayed saves, view switches, user scrolling and no-data/error
states. Check 320/390/700/900/1024/1440px in both themes using the actual built
WebUI and isolated runtime data. Keep synthetic browser tests distinct from
real public article and grounded evidence acceptance. No full A→Graph→B success
claim without a recorded, verifiable edge.

Results and exact local reproduction are added after executed checks; tests
alone do not mean User Workflow Accepted. No main merge or production deploy.

### Executed Acceptance

| Status | Evidence |
| --- | --- |
| Integrated in WebUI | Actual App, annotated source renderer, theme, compact navigation and Graph components build from tracked `webui/`; no runtime imports from preview output |
| Backend Connected | Local public-document projections use Workbench's storage through read-only adapters; separate prepared research service supplies existing ReAct |
| Real Data Verified | 10 copied public article identities and source versions resolved; 12 actual-WebUI light/dark runs at 320/390/700/900/1024/1440px return to the same article version and 650px position |
| Existing grounded relation verified | ReAct method relationship → assertion → Evidence → exact external arXiv v3 link. External pointer is not captured full text or independent performance validation |
| Not Yet Implemented | Recorded cross-article edge among the 10 daily articles, automatic Agent Reading Note, multi-source synthesis, monitoring and canonical writes |
| User Workflow Accepted | Pending the user's actual reading/review; automated browser acceptance does not set this status |

Current checks: 89 frontend unit tests; typecheck and build; 179 targeted
backend tests including 41 local API cases; 32 existing/extended browser
regressions plus four delayed-annotation/user-scroll cases. The real-data
12-case matrix is separate from synthetic browser fixtures. Backend-wide test
discovery was not completed: this environment lacks the optional `protego`
dependency imported by collection tests. A frontend bundle-size warning
remains. Safari, physical devices, screen readers and host-theme integration
were not tested.

Review caught and corrected three data/navigation defects: a withdrawn revision
could reappear if visibility filtering happened before revision-head selection;
stored provenance records could shadow authoritative version records; and
document navigation incorrectly depended on the visible timeline page.
Batch tests reproduce all three. Delayed saved-highlight counts exposed an
18px reading shift; restore now waits for the initial annotation layout unless
the user has already intentionally scrolled.

Screenshots and measurements remain local at
`artifacts/runs/2026-11-12/integrated-reading/browser/`. No source bodies,
private notes, database copies or raw audit logs are published with this file.

## Agent Reading Note: Next Slice, Not Implemented

Reuse the existing private Dossier revision journal and
`ResearchNotes.SourceReference` (event/version/content hash and representation
ID/hash), not a second article store. Do not silently reuse the manual-note
save command as an AI generator: its current contract is user-authored drafts.

Proposed command boundaries:

| Action | Minimum input | Output / authority |
| --- | --- | --- |
| Request reading draft | One exact source reference, explicit question and authorized runtime/budget | Existing audit/run ID plus draft ID; no canonical fact write |
| Read draft | Draft/revision ID | Original version link, substantial note, source-bound passages, interpretation/hypothesis labels, gaps and runtime metadata |
| Review and save | Expected revision, user's edited text and explicit decision | New private note revision, source refs and reviewed state; review is not independent validation |
| Reopen / revise | Note ID + exact revision | Original and Note remain separate; changed source yields a review suggestion, not automatic overwrite |

The draft should explain the research question, mechanism, methods, reported
results, limitations, grounded connections and unresolved questions in readable
prose. Evidence points to actual source spans; unsupported connections remain
hypotheses. A Chat excerpt is user-provided material, not a primary source merely
because it was saved. Preserve provider/model/run provenance without hidden
chain of thought. Permission preview or approval never starts unapproved work.

P0 next: one long real document, one reviewed saved note and exact source
return. P1: temporary workpad plus explicit capture of useful Chat explanations.
P2: Living Note revision suggestions and cross-source comparison. Evidence Graph
needs real supports/contradicts/version history first. Improve search and
collection only for measured retrieval/source gaps, not to inflate graph density.

## Local Use

Build the actual frontend, then serve a protected acceptance copy:

```sh
npm --prefix webui ci --ignore-scripts
npm --prefix webui run build
python3 -B scripts/serve_integrated_reading.py \
  --source output/local-workpad/user-workspace \
  --workspace artifacts/runs/2026-11-12/integrated-reading/runtime --port 5213
```

This is the actual WebUI + Workbench API on separate data, not a new UI
prototype. The copy stays under ignored artifacts. Sources/Refresh controls
are existing product capabilities; acceptance does not run them against real
sites, enable workers, or authorize future acquisition. ReAct is explicitly
prepared public research; local article graphs use a different read namespace.
Do not merge the two stores or their identities merely because both say grounded.

Local graph reads: `/api/v1/workbench/research/grounded`, using existing research
route suffixes for snapshots/neighborhoods/relations/assertions/evidence/signals/
document versions and safe provenance. `/documents/{document_id}/event` resolves
public article navigation independently of the visible/paginated timeline.
No migration. Reads use read-only journal/storage paths; weak/private data cannot
become a public fact. Historical revisions remain inspectable but an excluded or
withdrawn head must never resurrect an older relation.

Formal UI uses neutral theme tokens with system/default and manual preference.
At <=980px it uses Reader-first list/detail navigation; 1024px and wider retain
the existing split. This is the user's explicit integration approval, not a
claim that new Figma frames have been authored. Batch-specific boundaries are
recorded in the visual-authority document.

## Article recall in the isolated Reader

In the prepared public reading edition, a reader may ask for a half-remembered
article without granting access to other browser tabs. The assistant searches
the edition, not private drafts, the daily database or the web. A single
identifying match can open its exact version. A shared publisher or possible
misspelling calls for a choice; an unknown name does not inherit a date match.
Publication and last-read dates are different: this edition has no per-day
reading history. Closing or superseding a lookup revokes its ability to navigate.

**Reading together (isolated build).** Ion opens in a right-hand pane beside
the article, not below it. Above 1239px, the reading list remains alongside;
at 901-1239px it temporarily hides to preserve article width. At 900px or less,
Ion occupies the reading area with the bottom navigation still available;
closing restores the mounted article and its scroll position. Expanding Ion
on desktop temporarily replaces the article area. This does not merge the
Agent and evidence-inspector responsibilities. The conversation scrolls
independently and the composer stays at its bottom. The input, outline action,
reply profile, plus-menu catalog, browser dictation and send/stop button share one rounded compose surface, without
a separate settings strip. On a wide pane, Research Tools opens beside the conversation; in a
narrow pane, it replaces the visible conversation without discarding it. The
current version's draft and source-bound extracts are in those tools. Opening
Ion from the compact list shares no unseen article and shows no article tools.
Clicking or scrolling the article does not dismiss Ion. The gear opens a
Settings workspace with category navigation and an Appearance page. Closing it
returns to the mounted reading workspace; it does not reload the article.
On narrow screens, opening a found article keeps Ion visible and updates its source context;
jumping to a specific passage closes the compact panel to give the text room.

The open article has three bottom actions: save the article, open Ion, and open
the reading inspector. The inspector opens to section navigation with icon-only tabs;
switch to related objects inside the same panel. The compact list has its own
destinations (Stream, Ion and Library). Desktop has room for a persistent list
and a view selector in its header. A view changes which rows are shown; it
does not enqueue an arrival or select or verify a document. The article row,
Reader header, and footer share the same saved state and filled blue bookmark.
Section stars remain a separate, version-bound control. The isolated Reader uses
opaque chrome, one inline footer bar, and static navigation and mode selection.
There is no search field in a page header; article lookup is inside Ion.
This is independent of the list's explicit arrival animation.
The source header contains an article bookmark and, when a snapshot exists, one
icon-only reading-mode switch. The two actions start vertically below the date
and compact into a horizontal row at the sticky boundary with a 500ms transition.
The bottom bar retains its three reading actions. There is no separate live-site mode.
Publisher identity, publication date and original URL
use independent native sticky positions: the publisher reaches the top first,
then the date joins its row, then the URL settles beneath them. These are the
same elements, not a duplicate header revealed after the whole metadata block
has disappeared. Scrolling upward reverses naturally, without a timed entrance
or a change to body height. Publisher snapshots
show the same source strip outside their sandbox; their internal scroll is not
observed by the app. The URL opens the original website, not a simulated browser.

Section stars and the filled-star filter are distinct from saving an article.
A section title jumps to that version; its chevron expands the stored section
text. The panel does not invent summaries or show a fixed paragraph count.
Remote media in this outline expansion remains a source link.

Appearance groups theme previews, layout direction and workspace scale presets
(Small 87.5%, Medium 100%, Large 112.5%). CSS zoom scales text, controls, icons
and panes together, while the root keeps the viewport's actual dimensions.
Command/Control +/-/0 adjusts the same preference, with a bounded 75-150% range;
no shortcut hint is inserted into the interface. A host that consumes a key
before delivering it to the embedded page remains outside this handler's control.
The old font-size preference is reused as a scale numerator over 16, not applied
again to the body. Pane dragging converts pointer pixels back to layout pixels.
Desktop pane defaults are 280px for Stream, 340px for Ion and 280px
for the inspector. Drag or keyboard separators constrain them respectively to
220-360, 300-520 and 240-420px, further limited to reserve article width.
These browser-local preferences do not alter source text or research state.
At narrow widths the existing full reading-area panel is retained rather than
forcing two undersized columns. Settings sit above separators in stacking order.
The list is named `动态`; its title opens filters, and its trailing control hides
it. A Reader toolbar control restores the list, retaining its mounted scroll
state. Collapse/expand uses 500ms motion, omitted with reduced motion enabled.
The Reader consumes spare horizontal margins before changing text width. Width
steps are 64px, with a 32px additional expansion margin to prevent oscillation
around a boundary; very narrow readers fit continuously instead of overflowing.
This is a prototype reading policy, not an asserted platform standard.

The composer uses `Ask anything`. The plus menu groups the catalog, article
outline, dictation and reply options, leaving only the plus and send/stop
controls in the resting composer. The catalog searches the isolated catalog's
titles, publishers and section bodies and opens an exact-version receipt. It
does not search private notes or add every result to model context. Browser
dictation is optional: explicit audio-processing consent precedes microphone
activation, recognized text only enters the draft, and unsupported browsers
disable it. No paid fallback exists. Mock speech lifecycle tests do not verify
real microphone recognition, browser service availability or its accuracy.

The December 5 compact-layout regression uses the real local API, blocked
external/model requests, unit tests and screenshots at 320-1920px. It checks
sticky source identity, icon-only modes, star filtering/expansion, font changes,
separator limits, exact-version catalog opening and existing reading continuity.
The workspace-scale regression checks all three presets at 320/700/1024/1440px,
normal and reduced motion, a 500ms collapse, buffered reading width, and scaled
pointer dragging (36 screen pixels becomes 32 layout pixels at Large).
This is isolated-prototype validation, not a completed formal WebUI integration.

The optional Chinese edition appends two publisher originals: [DeepSeek V3.2](https://api-docs.deepseek.com/zh-cn/news/news251201/)
(2025-12-01) and [Shanghai AI Laboratory Intern-S1-mini](https://www.shlab.org.cn/news/5444201)
(2025-08-21). These are dated examples, not a claim of the newest releases.
The reviewed captures retain the article bodies and six original images, including
the DeepSeek GIF. Author claims remain publisher claims, not independently
verified results. Raw captures and image bytes stay outside Git.

[`append_chinese_stream_sources.py`](../../scripts/append_chinese_stream_sources.py)
captures/verifies a bounded bundle, then appends it offline to an explicit
`public-review-home`; it does not rerun initialization. Existing editions, notes
and reading state remain unchanged. Restart the corresponding isolated service
to load the addition. The Chinese image projection handles a publisher image
followed by a Markdown hard break and caption without rewriting the stored body
or line locators. All six images decoded in browser checks with external requests
blocked. Publisher-layout snapshots for these two pages are not implemented;
they use the clean Reader and the original URL.

The two Chinese publishers have stable organization IDs rather than identity
derived from their display names. `sourceOrganizationId` points from an article
to its `publisher` graph node; `entityType: organization`, official address,
captured avatar and provenance describe that node. Only the supported `published`
edge is added. This does not create a subscription, inferred research relation,
or autonomous monitoring permission. The avatar helper verifies each official
page's icon declaration and pins its bytes; the graph, Reader and timeline use
the same local asset route. No third-party avatar service or remote image
request is needed while reading.

<a id="isolated-library-following"></a>

The rail's `Library` retains the existing publisher directory projected from
the stored reading graph. Selecting a publisher shows linked articles and
their recorded relations; Reader jumps still name an exact version.

Within this isolated preview, `Library → Add` also saves a person or
organization and lets the user attach multiple channels to that one identity.
The Observatory picker offers a curated subset of existing watch candidates,
not a live connection to a chat or an import of the full roster. Lilian Weng
reuses `person_lilian_weng` and the existing blog, X and Scholar identifiers
from the project registries. [Lil'Log](https://lilianweng.github.io/) gives the
identity-link evidence; its [RSS](https://lilianweng.github.io/index.xml) gives
the two dated publication entries in this preview. Steph Ango reuses the
`person_steph_ango` entry from the Observatory's prior roster work; his
[About page](https://stephango.com/about) links the blog, feed, X and GitHub.
The Atom index supplies article links and the article pages supply dates;
no Scholar entry is inferred.

The browser reads `GET /api/v1/workbench/reading-stream/library` and uses
session-protected writes to create a profile, link a channel, or remove a
user-linked channel. Following a preset twice reuses its identity. The
prototype adds two tables only to the prepared SQLite workspace: profiles
and manually linked channels, with an explicit profile foreign key and
per-profile URL deduplication. Built-in source links and dated activity are
read from [the reviewed public metadata snapshot](../../config/demos/reading-stream-library.json).
A user-entered link is not an identity verification or permission to fetch it;
it cannot supply the preset evidence field. External links open by user
action, never as automatic page loads or browser embeds.

The local relationship view distinguishes an object-to-channel association
from a channel-to-published-entry link. It is not an inferred coauthor,
affiliation or claim graph. The activity snapshot contains links and
publication dates, not ingested full text or real-time coverage. X and
Scholar are navigable profile links only; recommendations are not publication
evidence. Existing Reader state and official Library data are not touched;
no model, background monitor or automatic account merge runs.

### Manual Lil'Log refresh

Add Lilian Weng in the isolated Library, then choose **Refresh RSS** in
Indexed activity. The session-protected action checks only the exact reviewed
Lil'Log RSS URL after the publisher's robots policy; it does not read manually
linked feeds, X, Scholar, or article pages. Fetches have a byte limit and timeout,
and the action serializes checks for this one profile.

The two reviewed posts remain the initial snapshot. New means an unseen
post URL with a source date on or after the latest snapshot day, not a
backfill of the blog archive. URLs are deduplicated without overwriting the
first seen title, original link or source date. The app saves the source feed
URL and discovery time per new post and retains the exact RSS bytes once per
new batch in the isolated SQLite workspace. The article link opens the full
original; the retained feed is not assumed to contain full article text.
On success, the current response marks new entries or says there are none.
A fetch/parse failure is a separate error, leaves all saved activity intact,
and does not become evidence for no change. No background refresh runs.

The Library uses Lilian's portrait from her [Girl Geek X speaker profile](https://girlgeek.io/speaker/lilian-weng/).
The organizer's 150px image is bundled locally and keyed to the preset identity.
Page rendering and RSS refresh do not contact the image host.

### Repeatable Lil'Log replay

For a walkthrough even when the live feed has no new articles, open the
isolated [RSS replay](http://127.0.0.1:5255/?view=library). The profile begins
at the reviewed June 24 edition. Click **Refresh RSS** three times:

1. The first run replays the July 4 article and a duplicate URL. Exactly one
   new entry appears with the actual title, publication day, article link and
   RSS URL.
2. The second run reuses the same feed data. There is no new entry, and the
   first one is still saved.
3. The third run simulates an unavailable feed. The alert is explicitly
   marked simulated and the indexed activity remains readable after reload.

**Reset replay** restores the replay baseline without touching the normal
Reader's SQLite workspace. This compares dated public article metadata;
it is not a claim that Lilian published something new during the walkthrough.
No credentials, live source fetch, background monitor or model are used in
the replay. Use the ordinary isolated preview on port 5254 for live RSS.

With the reviewed public originals already prepared, from the repository root:

```sh
python scripts/serve_reading_stream.py --public-copy --rss-replay --build --port 5255
node webui/tests/reading-refresh-replay.cjs
```

The browser test checks the normal publisher view and resets only the separate
replay workspace. It verifies the popup at the reported viewport and in a
short, scaled window, then walks all three outcomes including reload and reset.

In the narrow relationship inspector, the current document is a full-width
icon-and-title root, with indented icon-and-label neighbors. Organization names
sit directly beside their captured logos. The vertical arrangement avoids
truncating long titles or shrinking them into a narrow horizontal node; arrows
retain edge direction, and the evidence list below retains citation destinations.
The tab strip uses source icons, and pinning moves the exact version to the left
as a compact icon tab. Pins are a browser-local layout preference, restored on
reload independently of article bookmarks. Pinning does not write to the Library
or switch the active article.

The [composer](../../webui/src/features/reading-stream/ReadingRecall.tsx)
adapts the send, editing and stop states from Pablo Stanley's
[Designing a composer](https://pablostanley.substack.com/p/designing-a-composer)
and its [interactive example](https://composer.pablostanley.com/).
Chinese input composition does not submit a query. Closing or stopping the
lookup keeps the draft and a late response cannot open a different tab.

With an article visible, the local composer first asks the read-only
`POST /api/v1/workbench/reading-stream/tools/article` about that exact
`itemId` and `versionId`. For an outline request, FastAPI returns ordered
section IDs and the edition's own headings; choosing one jumps within that
edition. An unrelated query continues to local search; a missing edition
or version mismatch does not. The compact list never supplies an unseen
article as context. This path uses neither an LLM nor a web search.

**Markup and authorship.** A highlight in focused reading belongs to an exact
version and text block. The client selects UTF-16 offsets; the server checks
the block hash and exact quote. The quote and its optional personal note are
separate from the captured body. A changed or unresolved location must not
be painted onto similar text. Publisher-layout snapshots do not expose their
DOM to the annotation tools. See [passage locators](../../src/getinfo/workbench/stream_highlights.py).
For an anchorable selection the toolbar follows the selection endpoint and
stays inside the visible Reader. A saved highlight can be removed from the
passage itself without a confirmation step; note conflicts still require comparison.

Only the locally authored Report and Idea open with directly editable section
headings and bodies. The reader explicitly saves the working copy; section IDs,
originals and the published version used by citations and graph edges are
unchanged. An exact section link opens the published text, and the reader can
switch to that text manually. A stale save is rejected rather than overwriting
a later edit. Neither personal annotations nor private working copies are part
of the public stream catalog or Ion's search context.
See [working copies](../../src/getinfo/workbench/editorial_editor.py).

**Arrival is not opening.** Source circles group material waiting to enter this
edition's timeline, not today's publications. One explicit action reveals all
pending rows, ordered by publication, without opening or marking any of them
read. At the top the rows move down; farther down, the visible list anchor is
preserved. Reduced motion gives the same result immediately. In the focused
Reader, returning to a version in the same workspace restores its scroll
position; an explicit citation instead takes precedence over that position.

```mermaid
sequenceDiagram
    actor R as Reader
    participant UI as Reading workspace
    participant API as Local FastAPI
    R->>UI: Find an article
    UI->>API: search(query, local calendar date)
    API-->>UI: Candidates with version IDs and reasons
    alt Several possible versions
        UI-->>R: Show choices without switching tabs
        R->>UI: Choose a version
    else No match
        UI-->>R: Explain the gap; keep the current page
    end
    opt One identified or explicitly chosen version
        UI->>API: open(item ID, version ID)
        API-->>UI: Resolved version or a stale-version error
        UI-->>R: On success, select the Reader tab and show a passage
    end
```

**Tool and scoring boundaries.** [Search](../../src/getinfo/workbench/stream_tools.py)
uses field-normalized term frequencies and inverse document frequency following
[Robertson & Zaragoza's BM25F formulation](https://www.staff.city.ac.uk/~sbrp622/papers/foundations_bm25_review.pdf).
Identity coverage and ambiguity rules decide whether navigation is appropriate.
The score is neither a calibrated probability nor a measure of truth, research
quality or opportunity value. The [open tool](../../src/getinfo/workbench/reading_navigation.py)
returns a navigation intent to the requesting UI, not a global command to other
tabs. The three [reading instructions](../../webui/src/features/reading-stream/readingInstructions.ts)
change how a local excerpt or explicitly identified example is presented; they
never grant more permissions or claim a model wrote an explanation.

**Artifacts.** Only an explicit two-version selection and create command writes a
[reading extract](../../src/getinfo/workbench/reading_note_tool.py) to the demo's
SQLite database. Each passage points to a source version and section. Replaying
the same request does not create a second document. This is not a generated
Report or an approved fact. The native investigation worker is not connected to
this assistant. No API key, remote model, scheduler or graph mutation is required.

<a id="local-ion-model"></a>

**Local Ion trial (2026-12-06).** Launch an independent public copy with
`python3.12 scripts/serve_reading_stream.py --build --public-copy --ollama-agent --port 5256`.
With the installed `llama3.2:latest` served by Ollama, open Ion and choose
**本机模型 · Ollama** under **+ → 检索模式**. Ordinary local search remains
available without the model. The adapter sends the query to the loopback
[Ollama Chat API](https://docs.ollama.com/api/chat) for a structured rewrite.
FastAPI compares the original and rewritten searches against the stored edition.
Only a unique, version-bound match that preserves the original clues can open
automatically; partial matches remain suggestions. The response excerpt comes
from the saved version, not from model prose.

Current-article outlines and saved Library profile lookups stay deterministic.
For example, **找 Lilian Weng 的档案** reads the existing Library view and can
open that exact profile without closing the article tab. Its recent activity
is indexed metadata and links, not fetched full text. This trial does not read
the daily database, fetch new material on behalf of Ion, or run autonomous
investigations. Ollama and the metered OpenAI option cannot be enabled together.
The [real local browser check](../../webui/tests/reading-ollama.browser.cjs)
exercises MIT News version opening, prior-tab retention, outlines, a date
with no matching article, and the saved Lilian Weng profile.

<a id="paid-ion-demo"></a>

**OpenAI Ion trial (2026-12-06).** Local search stays the default. The isolated
launcher accepts `--openai-agent` only with `--public-copy` on a separate port.
It reads the project credential from this checkout's private, Git-ignored
`.env.local` on the server, never from the frontend or an alternative provider.
Use `python3.12 scripts/serve_reading_stream.py --build --public-copy --openai-agent --port 5257`.
When direct access is unavailable, `--openai-proxy-port 7892` explicitly uses the
existing loopback HTTPS CONNECT proxy. The TLS peer and API origin remain
`api.openai.com`; no alternate base URL or implicit proxy discovery.

Select **OpenAI 辅助检索** under **+ → 检索模式**. Search and exact-version
opening use the same local tool contracts, with a model-assisted verification
step. Ask **根据原文：…** to answer from the current saved public version.
FastAPI checks the exact article reference before the call, sends only bounded
prose fragments from that article, and resolves the model's citation ID to an
actual stored quote. The answer is labeled as model text; the evidence button
anchors back to the source. Citation binding does not establish semantic
correctness for all questions. Missing evidence yields an explicit abstention.
Library profile lookups and current-page outlines remain local in OpenAI mode.
Selecting OpenAI and submitting a cloud query permits the query and bounded
public evidence to leave the demo. Without the credential the endpoint
returns `reading_agent_disabled`; the Reader keeps its tab and does not silently
substitute local search. The reader can explicitly switch back to local mode.

The [budget ledger](../../src/getinfo/workbench/reading_agent_budget.py) lives
outside all preview copies. Before any first paid test, reconcile the project's
prior test spend from billing, including other tools or machines. Only then
initialize the ledger with that amount (micro-USD, rounded up); **unknown is not
zero**. Each request reserves its conservative ceiling before sending; an
uncertain charge blocks further calls. Reservations are not invoice amounts.
This local gate cannot meter unrelated clients using a key elsewhere: route
all paid tests through the same ledger or reconcile them before resuming.
The 2026-12-06 [live browser check](../../webui/tests/reading-ollama.browser.cjs)
with `--paid` verified official Responses, the correct MIT News tab with the
previous tab retained, the article's cube experiment answer with a highlighted
supporting quote, and the saved Lilian Weng profile. It did not access the daily
workspace, enable web search, or run unattended research.

<a id="ion-linked-source-synthesis"></a>

**Linked-source synthesis trial (2026-12-06).** The dedicated preview runs with
`--build --public-copy --openai-agent --openai-proxy-port 7892 --port 5258`
on this Mac. Open the MIT News article, select OpenAI in Ion, and use
**跨文章综合** to prepare the query. The trial resolves the two saved versions
through the existing publisher-to-paper `source_link`. The publisher linked
the unversioned arXiv record; the paper stored in the Demo is v3. Missing or
ambiguous links do not start a billable request.

The server selects bounded quotations from both editions and returns three
separate items: **报道所述**, **论文所述**, and **联合推断**. Each attributed
statement requires evidence from its own source; the inference requires an
anchor from both. Invalid or missing citation IDs withhold the synthesis.
Anchors retain the item, edition, section and literal stored quote. The result
stays in the current Ion session while the Reader switches between those tabs;
it is not written as a project fact. This binding verifies provenance, not
the truth of every model interpretation.

In the [metered browser check](../../webui/tests/reading-synthesis.browser.cjs),
MIT News described about 92% in its cube-handling account. The paper's §4.3
reported a 91.5% cross-task average versus 66.8% for Keyframe. Ion flagged the
difference in scope without claiming that the numbers prove a contradiction.
The report and the paper are not two independent experiments. All four citation
buttons reached their exact saved version and quote in one model call; the
daily workspace was not opened or modified.

**Natural Ion conversation.** On the same isolated preview, use **开启 OpenAI 对话**
in the composer. Submitting a normal message now calls the conversation route,
not title search. Explicit find/open and linked-source comparison keep their
separate tools. The active saved edition and up to two prior chat turns for
that same edition can accompany a request. The transcript remains visible
when moving between tabs in the same browser session, but only matching
edition history is sent with the next request. The editable draft, personal
notes, and daily database are not sent. The [live browser check](../../webui/tests/reading-conversation.browser.cjs)
uses two natural questions about the published demo Idea, follows the returned
excerpt, and checks that the conversation stays visible after switching tabs.

With the existing public edition prepared, run `python3 scripts/serve_reading_stream.py --build --public-copy --port 5252`
from this checkout. The [browser journey](../../webui/tests/reading-stream-journey.cjs)
builds a fresh frontend and runs against an acceptance copy, not the Reader you
use. Separate preview ports have separate frontend builds. The public-copy option creates
a separate database from the saved publisher captures without copying private Reader state.

### Two views of one source version

For *Production monitoring with Codex*, the clean Reader and the publisher layout
open the same tab and edition. The clean view is for section bookmarks, exact
quotes and investigation notes. The publisher view reproduces the original page
structure: centered title and byline, cover, diagrams and responsive sidebars.
It is a **local, script-free reading snapshot**, not a browser logged into the
site. Contents links jump to headings in the stored page; supported menus use
native disclosure, and reviewed original links open a separate tab only on a
user click. Inline video playback, site search, account flows and other live
controls still belong to the publisher. Unsupported controls are not simulated.
An unsupported edition stays in the clean Reader. Following an evidence citation
opens the clean view at the referenced version and passage.

The [focused media projection](../../src/getinfo/workbench/focused_media.py)
binds figures to positions in the exact stored edition. For the OpenAI article
the two explanatory diagrams are structured HTML, not missing image URLs; for
the Azure articles the board photographs and diagrams are publisher assets.
The Reader renders them in place with their captions, without executing source
scripts or rewriting stored text. An unavailable image keeps its provenance and
source link; it does not count as an offline capture. Inspecting an original site
outside the app and switching layouts inside the app are separate actions.

For the reviewed MIT News and arXiv editions, the [PNG preparation tool](../../scripts/prepare_focused_pngs.py)
verifies local capture receipts offline by default. In the December 5 public
copies the MIT illustration and arXiv figures 1–3 decode locally. The request
for the fourth arXiv PNG timed out during TLS negotiation; the remaining five
PNGs were not requested. Three SVGs are outside this PNG adapter's scope.
These gaps do not mean the publisher omitted the figures.

The [layout builder](../../scripts/prepare_publisher_layout.py) reads the original
bytes from the document repository. It embeds the reviewed publisher images,
fonts and linked stylesheets and records their URLs, capture time and hashes
alongside the snapshot, outside Git. Asset capture time is not publication time.
The iframe and its HTTP response both enforce a sandbox without scripts,
same-origin access, forms or parent navigation. No publisher request is needed
to read the stored page. Explicit outbound links open with no opener or referrer.
This is a reviewed adapter for reviewed editions, not a guarantee for arbitrary websites.

With the public originals and project dependencies available, run
`python3 scripts/serve_reading_stream.py --build --public-copy --publisher-layout --port 5253`.
Initial preparation retrieves the referenced public assets. After that the
cached layout can be served without `--publisher-layout` or network access.
The [rendering check](../../webui/tests/publisher-layout-review.cjs)
tests both themes, multiple widths, real image dimensions, edition identity,
native section navigation and external requests.

The Azure adapter uses the two saved Microsoft Azure Blog originals (Ignite
and Cobalt 200). It retains the publisher's article header, byline, date,
body, figures and native specifications tables. The snapshot deliberately
omits site navigation outside the article, sharing, text-to-speech and the
related-post carousel. It uses the publisher's light surface inside either
Workbench theme. In the isolated preview run
`python3 scripts/prepare_publisher_layout.py --public-preview 5253 --article azure-latest`
and repeat with `--article azure`; restart the public-copy preview to load
the new versions. Run the rendering check with an output directory followed
by `--azure` to include both articles. Reading and snapshot preparation use
no model, credential or paid API.
