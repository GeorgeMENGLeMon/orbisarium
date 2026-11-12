# Integrated Reading V0.1

Scope: 2026-11-12 user-approved promotion of the validated Reader and Local
Graph interactions into the actual WebUI. This is not a new domain model,
visual redesign, monitoring deployment or approval to publish research data.

Current mechanism explanation and editable figures: [Reading Architecture](reading-architecture.md).
This companion separates actual storage/API boundaries from future Agent Note design;
it does not replace or expand this implementation's acceptance evidence.

## Contract Review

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
