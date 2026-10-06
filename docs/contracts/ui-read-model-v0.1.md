# UI Read Model V0.1

Status: frozen Architecture / Contract Pass; **not a shipped API**, production schema or Approved Figma change. Prepared: 2026-10-05; final amendments: 2026-10-06. Production implementation is not authorized.

Semantic authority for this candidate: [domain model](../architecture/research-intelligence-model-v0.1.md), [search](../architecture/search-semantics-v0.1.md), [monitoring](../architecture/entity-monitoring-v0.1.md). Machine-checkable contract: [ui-read-model-v0.1.ts](ui-read-model-v0.1.ts). Offline examples: [fixture entry](../context/ui-grounded-fixtures/model-v0.1/README.md).

## Contract Boundary

`ui-read.v0.1` is an independent read-contract version. It is not the same version as the existing behavioral [UI/backend V0.2 agreement](../architecture/ui-backend-contract-v0.2.md), nor a replacement for today's runtime response shape. These DTOs can be supplied to Make through files or to the frontend through a later adapter. They hide table joins without hiding missing evidence. No frontend dependency on these files is introduced in this pass.

Every fixture bundle declares preparation date, original observation date, grounded/synthetic class, and source records. Every source-bearing view declares origin and field provenance. Projection IDs, query groups, navigation intent and explanatory labels are adapter metadata; they are not invented world facts. Source references use JSON pointers into allowlisted records and record hashes, not arbitrary paths into the runtime database.

Canonical references keep existing IDs. Newly sourced fixture-only Work/Concept IDs use `fixture_`; this does not pretend import has occurred. Fictional cases use `fixture_` for every object and a separate bundle. Consumers must not concatenate the two bundles into an unlabeled production store.

The fixture's `entities` dictionary holds typed readable object snapshots, including Works/Concepts. It is a serialization convenience, **not** a proposal to copy these objects into the production SQL `entities` table. Question/thread/signal collections remain separate, and navigation resolves their typed references rather than assuming every object is a person profile.

## Backend to Read Contract

| Read model | Existing inputs | Contract constraints and remaining work |
|---|---|---|
| EntitySnapshot | `entities`, directory mapping, V2 profiles, channels, publications/projects and Library topic/work projections | Reuse identity; nullable portrait/current facts; stored identity status and directory review separate. Career snapshot eventually derives from assertions, not from a mutable biography string. |
| TrackedEntity | Source registry/capture policy, watch rationale, target/channel links | Rationale alone does not prove tracking. Explicit subscription state/budget is not yet a complete unified runtime model. |
| Assertion / TemporalFactView | `ProfileClaim`, `entity_edges`, publication/event/document metadata and Dossier claims | Generic semantic adapter. Typed objects, qualifiers, precision, revision/supersession need implementation; do not pretend legacy storage already preserves them. |
| EntityRelationView | Assertion plus endpoints; existing edges or documented catalogue association | Meaning/category/verification independent. Relation projection references the same assertion revision; label is not an additional fact. |
| SignalView | Workbench/raw/normalized/signal events, `event_entities`, source versions and analysis artifacts | Existing reading entry can be `source_bound`, not automatically a verified change. Unassigned signals retained. Do not expose collection jobs as research news. |
| EvidenceReference | V2 document version/anchor, evidence span, Dossier evidence, repository locator or primary source metadata | Locator basis explicit. URL-only/external evidence must not claim a captured document version; no question-support target. |
| ResearchQuestionView | `DossierQuestion`, related claims/hypotheses and ordered Dossier events | Stable identity, explicit revisions, candidate answers, scopes/reframes and next step. Current one-Dossier ownership does not implement cross-thread membership. |
| ResearchThreadView | ResearchDossier, questions, ordered events/snapshots and future typed links | Many entities per thread; many threads per entity. Thread is not a person's child or mandatory experiment chain. |
| SearchResult / SearchResponse | Name/alias/title indices, explained relation/topic links, source text locators | Present substring filtering does not implement this contract. Groups, intent, scope, ranking reasons and unavailable groups required. |
| LocalNeighborhood | Typed object references, assertions/relations, explicit query policy | Core/Network/Context/History computed per query. No coordinates, radius, confidence ring or mandatory density encoded. |

Implementation references and current APIs for all twelve original UI concepts remain in the [grounding field map](../context/ui-grounded-fixtures/backend-ui-field-map.md). Source/DocumentVersion/Activity/Annotation types remain described in the [snapshot contract](../context/ui-grounded-fixtures/contract.ts). This pass does not create a second annotation/source system; the new evidence locator references existing document versions.

## Values, Time and Revisions

- Unknown scalar => `null`; known empty relationship/answer list => `[]`. Empty/unavailable collections must have explicit gaps/issues when a query failed or records are not populated.
- `DateValue` preserves `timestamp`, `day`, `month`, or `year`; unknown => null. Do not parse day-only values into fabricated clock times. Locale formatting happens in the UI. Observed, published, valid and recorded times remain separate.
- Work publication metadata also declares its date basis. A first arXiv submission is not silently presented as conference/journal publication. The ReAct example preserves this distinction.
- Every assertion has stable ID plus revision; collections key revisions as `id@revision`. `revisionAction` explicitly distinguishes initial `assertion`, `correction`, `retraction` and `supersession`. Each non-initial action requires a backward `supersedes` reference and a human-readable `revisionReason`; retain the referenced revision and its original evidence/decision. A retraction withdraws a statement, not necessarily refutes the proposition. Conflicting independent assertions keep different IDs.
- A snapshot exposes `currentFactRefs`, not a fabricated `currentOrganization` string. Resolving intervals, conflicts, evidence and freshness is the adapter's job; the UI does not pick a winner by highest confidence.
- Both EntitySnapshot and each Assertion/TemporalFact carry `asOf` and `freshness` (`unknown`, `historical`, `recent_observation`). The cutoff says when the projection applies, not when the source was published. An offline rebuild does not make an old source fresh. Retracted and superseded revisions remain in history, not `currentFactRefs`.
- A TemporalFactView is the factual projection of an AssertionView. RelationView references the same revision when it has two object endpoints. Neither is a new writable source of truth.
- A question revision changes wording/scope without changing its investigation target. Materially different criteria/application create a new question with `reframes`; `childQuestionIds` means decomposition, not revision.

`recordedAt=null` in offline examples means not persisted. A contract demonstration cannot become a fake production receipt. `asOf` is a projection cutoff, not a promise of historical database time travel.

## Evidence and Truth

Evidence references distinguish versioned captured passages, inspected external primary metadata, repository snippets and fictional examples. `uses` targets an assertion, candidate answer or hypothesis revision, with supports/contradicts/qualifies and a bounded scope. Question links instead use relevant_background/motivated_question. Highlighting a sentence does not automatically create an evidential use.

`supported + source_bound` is narrow: it can support that a paper describes a method, without independently verifying benchmarks. `supported + catalogue_assignment` supports only that a directory associates an object with a topic/recommended reading. It cannot support authorship, affiliation, same_mechanism or collaboration. Synthetic `supported + fictional_case` is a state-machine test, never a real-world verification decision.

Verification, identity, freshness, interpretation availability and operational success are separate. The adapter must preserve unresolved and disputed states; it cannot collapse all of them into a green Grounded badge.

## Search and Neighborhood Responses

Each SearchResult includes its group, typed object, visible label, matched field/kind, rationale, rank tier, optional source snippet and safe action. Tiers explain ordering; they are not probabilities. Total/cursor/truncation refer to the declared scope, not the whole web. Failures return issues rather than an unexplained empty group.

Graph Find returns object candidates and recenter actions, no full-text mentions. Library/Global can additionally return Mentioned in. Explicit case/type collision handling is required for ReAct/React. A source URL remains external; adapters must not construct guessed runtime endpoints for fixture IDs.

Neighborhood defaults: one hop; no unresolved identity candidates, old affiliations, pure mentions, hypotheses or unexplained semantic similarity. The selected center may remain visible with its candidate identity/gap while candidate neighbors are excluded. Explicit catalogue/candidate/history/expansion requests describe their inclusion reasons. Known endpoints are required; unverified identity candidates are not quietly resolved by drawing an edge.

Node group memberships are read-query metadata, can overlap and do not fix geometry. Default node limits/cadences are operational choices pending approval, not persistent ontology.

Each neighborhood entry exposes its layer through `primaryGroup`/`memberships`, its `inclusionReason`, and `relationContext` for every incident included relation. Each context contains `relationId`, the exact assertion revision, `evidenceIds`, `verification`, and `temporalStatus` (`current`, `historical`, `atemporal`, `unknown`). Parallel current/past connections retain separate contexts; a node does not get one misleading global career status. The selected center in an edgeless graph has an explicit selection reason and an empty context, not invented evidence.

The approved minimal backend slice also populates `epistemicCategory` inside each relation context. This field is optional in the V0.1 TypeScript contract for compatibility with the already frozen fixtures; runtime slice responses always include it. It is the referenced assertion's category, not a category inferred from a node's group.

## Frozen Monitoring Sequence

`CaptureResult → Observation → CandidateChange → verified Signal → optional AssertionRevision`

The existing fixture `capture` field represents CaptureResult. Usable capture permits an Observation; an assessed comparison permits a CandidateChange; only a supported, target-bound decision permits a verified Signal. Only that signal can lead to a target-bound AssertionRevision. A source-page change never directly mutates a domain fact. A supported candidate alone is insufficient. Operational failure, unresolved comparison and a source-bound reading entry are not verified change signals.

## Consumer and Evolution Rules

Use the fixtures to validate density/labels/empty states while keeping Approved Figma visuals unchanged. Render third-party strings as text; do not execute external HTML. Resolve repository-relative links and source URLs through safe navigation; file fixtures require no API credentials or database connection.

V0.1 DTO changes must update TypeScript types, Markdown semantics, fixture producer and validation together. Consumers reject incompatible major versions, retain unknown optional metadata when possible, and expose incomplete data explicitly. This pass does not choose persistence tables, ship endpoints, run collectors or authorize broad implementation.
