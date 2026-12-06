# Portable UI Fixture Export V0.1

Prepared: **2026-10-06**. This is a design-validation export, not a production
API, persistence model, new identity registry or monitoring run. The approved
`ui-read.v0.1` contract is unchanged.

## Use One File

Give frontend or Figma Make [design-handoff.json](design-handoff.json). It is one
self-contained packet with two **separate resolution namespaces**:

- `datasets.grounded`, visibly labeled **GROUNDED**, contains selected audited
  repository records, historical source-bound reading Signals, and reviewed
  ReAct metadata. Directory identity candidates remain candidates.
- `datasets.synthetic`, visibly labeled **SYNTHETIC**, contains only fictional
  people, organizations, affiliations, profiles, research questions and evidence.
  A fictional supported assertion is not a verified real-world fact.

Never union these resource maps or remove the dataset label when presenting a
case. The `cases` array supplies eight entry points. Within a dataset, `views`
contains stable IDs; `models` contains the normalized resources and frozen view
objects. Each object is stored once in its collection; temporal-fact and relation
projections retain the frozen contract's explicit assertion references.

[export-contract.ts](export-contract.ts) types **packaging only**, importing the
unchanged read-model contract and existing Document/DocumentVersion DTOs. It adds
no domain classes or runtime tables.

## Coverage Matrix

| UI validation case | Dataset | Entry / resources | Evidence boundary |
|---|---|---|---|
| Rich directory person | GROUNDED | `atlas_person_tri_dao` | 4 existing channels, 2 directions, 3 recommendations; not a career biography |
| Sparse real person | GROUNDED | `person_lilian_weng` | Stored name/X only; no invented current role or portrait |
| Canonical ReAct search | GROUNDED | `search-react` | 2 Matches, 2 Related, 2 Mentioned in; exact method and original Work, related person/concept, inline repository-text mentions |
| Entity-bound recent reading Signals | GROUNDED | `org_anthropic`, 3 linked Signals | Stored `official_source` roles; September observed times, publication times unknown; not verified changes or today's news |
| Unresolved signal identity | GROUNDED | `norm_3b194bb0d8131b6d` | Existing unbound record remains unbound; not guessed from its title |
| Grounded local neighborhood | GROUNDED | `graph-strict-default`, `graph-small-catalogue` | 1-node default and 6-node explicit candidate browsing; catalogue similarity is not factual affiliation |
| Rich profile / canonical links | SYNTHETIC | `fixture_person_a` | Fictional homepage, Scholar, GitHub, LinkedIn; all `example.invalid`, unverified capture, no portrait |
| Sparse fictional person | SYNTHETIC | `fixture_person_b` | No channels/current facts; candidate factual affiliation remains visible as a separate assertion |
| Core + Network + Context + History | SYNTHETIC | `design-person-history` | Same Person: Work/Concept, Collaborator C, current Organization C, historical Lab A; 7 nodes |
| Strict current neighborhood | SYNTHETIC | `design-person-default` | 5 nodes; history, unknown-applicability appointments and weak candidates excluded |
| Temporal affiliation change | SYNTHETIC | `fixture_affiliation_a@1`, `@2`; `fixture_design_affiliated_with@1` | Year-precision past interval preserved; new current affiliation explicitly observed 2026-10-05; old Team B/parallel appointment have unknown applicability, not current facts |
| Factual relation | BOTH, separately | ReAct `describes_method`; fictional authored/collaborates/affiliated relations | Real relation is primary-source bounded; fictional relations have scoped fictional evidence |
| Semantic relation | GROUNDED | Catalogue `topic_overlap` / `recommended_reading` | Editorial association, not authorship or demonstrated collaboration |
| Candidate factual relation | SYNTHETIC | `fixture_candidate_affiliation@1`, `@2` | Candidate remains factual; explicit retraction preserves its old revision |
| Research hypothesis | SYNTHETIC | `fixture_hypothesis_transfer@1`, `design-hypothesis-opt-in` | Unresolved transfer with falsification; requires opt-in; no measured research outcome |
| ResearchQuestion / revisions / answer | SYNTHETIC | `fixture_question_a`, `fixture_question_reframed` | Stable question, clarification, disputed answer, support/contradiction evidence, explicit reframe and next investigation |
| Cross-object ResearchThreads | SYNTHETIC | `fixture_thread_a`, `fixture_thread_b` | Two linked threads, not owned by a Person; referenced objects/questions/progress all included |

Counts: **14 grounded snapshots / 6 relations / 4 Signals / 1 EvidenceReference /
4 DocumentVersions / 2 neighborhoods**; **8 fictional snapshots / 11 assertion
revisions and relations / 10 EvidenceReferences / 2 questions / 2 threads /
1 Signal / 3 neighborhoods**. Grounded questions/threads are still absent; the
fictional namespace covers those views without filling the real-data gap.

## Resolve Without APIs or Local Files

For a chosen `dataset`:

```ts
const dataset = packet.datasets.grounded; // Keep the visible GROUNDED label.
const person = dataset.models.entities["atlas_person_tri_dao"];
const search = dataset.models.searches.find(s => s.id === "search-react");
const recent = Object.values(dataset.models.signals).filter(s =>
  s.involvedObjects.some(link => link.object.id === "org_anthropic"));
const version = dataset.documentVersions[recent[0].documentVersionId!];
```

- Typed object refs resolve to `models.entities`, or `models.signals`,
  `models.questions`, `models.threads` for those object kinds.
- Assertion/answer/question revision refs use `id + "@" + revision` in the
  corresponding map. Hypotheses are existing `models.assertions` with
  `epistemicCategory: "research_hypothesis"`, not another truth collection.
- Each graph node exposes membership(s), inclusion reason, incident relation ID,
  assertion revision, epistemic category, verification and temporal status. Use
  those contexts, not ring position, to explain inclusion.
- `models.evidence` contains the source locator, bounded quote, scope, uses and
  limitations. Evidence uses resolve to the **exact** assertion/answer revision.
- Source pointers resolve `models.provenanceRecords[record].fields` using the
  JSON Pointer `path`. They do not require the original repository or database.
  Source payloads may contain historical IDs; these are immutable audit metadata,
  not extra UI graph edges or requests to hydrate another registry.
- `repositoryDocuments[documentId]` points to embedded owned repository-section
  text. A ReAct `open_repository` action can display that text immediately; the
  repository path in its href is a provenance locator, not a required file read.
- `documents` and `documentVersions` contain each reading Signal's URL and audited
  excerpt/version/hash. `representations` indexes their included provenance
  metadata. `external_source` evidence has its URL, reviewed version/locator and
  quote inside the EvidenceReference; remote availability is not required to
  render the inspector. Outbound source/profile URLs can still be opened.

**Full article bodies intentionally remain omitted for rights review.** The old
DocumentVersion DTO's `bodyStatus: "available_locally"` describes the original
inspected store, not this packet. Honor `bodyAvailability` and `body: null`;
render the included excerpt or original source link, never attempt a hidden
filesystem body lookup. No annotation/full-Reader body completeness is claimed.

## Replay and Validation

From the repository root:

```sh
python3 docs/context/ui-grounded-fixtures/model-v0.1/export_ui_fixtures.py
python3 docs/context/ui-grounded-fixtures/model-v0.1/validate_ui_export.py \
  docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json \
  --receipt docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/validation.json \
  --emit-typecheck output/ui-fixture-export/packet-typecheck.ts
webui/node_modules/.bin/tsc --noEmit --strict --target ES2022 \
  --module ESNext --moduleResolution bundler \
  output/ui-fixture-export/packet-typecheck.ts
python3 -m unittest discover \
  -s docs/context/ui-grounded-fixtures/model-v0.1 -p 'test_*.py' -v
```

`--output <path>` permits a second export for byte-for-byte comparison. Fixed
projection cutoff, sorted serialization and input SHA-256 values make replay
independent of wall time and temporary paths. Stored grounded observation dates
are never changed to this cutoff. The synthetic projection reuses the existing
read adapter with a **temporary** SQLite store and fixed clock; it only imports
fixture data, never calls track/capture/compare/verify or the Workbench DB.

The packet-only validator uses embedded data only. It checks source hashes and
pointers, typed objects, revisions, inverse evidence attachments, Signal/version/
URL joins, representation metadata, search navigation and graph contexts. Strict
literal TypeScript validation checks the actual packet, not just declarations.
Negative tests remove/corrupt those resources and cross the dataset boundary.

See [validation.json](validation.json) for the exact packet hash, coverage and
checks. The original frozen fixtures/contracts remain unchanged. APIs, frontend,
Figma, collectors, timers and the runtime database are outside this pass.

Verified on 2026-10-06: **28 export tests + 39 frozen-contract tests + 13 original
grounding tests passed**; strict literal TypeScript passed; a separate regenerated
JSON file was byte-identical. **329 pointer resolutions, 185 typed object checks
and 100 revision checks** passed with zero unresolved refs. All 49 local Markdown
link targets across the four changed guides resolve. The project suite finished
with **2,652 passed / 39 skipped** (optional PostgreSQL and frozen HotpotQA inputs
unavailable). Workbench DB, original grounded/fictional fixture files and frozen
contract hashes were identical before/after. No visual/frontend acceptance or
new live collection is claimed.

## Export Decisions

- Package the original normalized model plus narrow document resource indexes;
  do not create a parallel persistence model or duplicate profiles per view.
- Keep the existing unbound reading record unchanged; do not manufacture Person
  roles or a captured ReAct Signal to populate search.
- Use declared fictional provenance for the missing collaborator/profile cases;
  do not promote real directory membership into factual identity relationships.
- Preserve old unknown-applicability appointments, corrections and retractions;
  only explicitly fresh fictional current affiliation enters the current snapshot.
- Treat missing full bodies as an explicit distribution boundary, not a dangling
  reference or a reason to upload private review files.
