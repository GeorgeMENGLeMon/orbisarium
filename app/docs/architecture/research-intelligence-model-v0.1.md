# Research Intelligence Model V0.1

Status: frozen architecture contract; production implementation not authorized.
Prepared: 2026-10-05; final amendments: 2026-10-06. Scope: domain semantics, read contracts and offline design fixtures.

## Start Here

GetInformation has two primary axes:

- **Tracked Entity**: what the user continuously observes.
- **Research Question / Research Thread**: why the user investigates and how understanding accumulates across objects.

Neither axis owns the other. An entity can participate in several threads; a thread can involve several people, teams, works and concepts. Tracking is optional. A useful signal can arrive without a tracked target or an existing thread.

This document supersedes the preceding conversational suggestion to make `ProfileClaim` the universal TemporalFact storage abstraction. It does not supersede Approved Figma visuals, introduce a runtime API, or authorize migrations.

Companion contracts: [search](search-semantics-v0.1.md), [monitoring](entity-monitoring-v0.1.md), [UI read model](../contracts/ui-read-model-v0.1.md), [fixtures](../context/ui-grounded-fixtures/model-v0.1/README.md).

## Explicit Decisions

| ID | Decision |
|---|---|
| D01 | Identity and tracking are separate. Discovery does not create a tracking subscription. |
| D02 | Threads and entities have a many-to-many association. Signals may be unassigned. |
| D03 | Reuse canonical entity IDs; use typed references to existing works, concepts, documents and research records. Do not copy all objects into `entities` to make a graph. |
| D04 | `Assertion` is a generic semantic/read abstraction, not a newly approved table. `ProfileClaim` is one input adapter. |
| D05 | A current snapshot is derived from available assertions, temporal applicability, conflicts and freshness. It is not the sole source of truth. |
| D06 | Relation meaning, epistemic category and verification state are independent fields. |
| D07 | Evidence supports or contradicts a particular claim, candidate answer or hypothesis. A question may reference relevant material without claiming that the material supports the question. |
| D08 | Reuse Dossier questions/claims/hypotheses/history for the initial research axis. Thread is a read projection over a Dossier; its links are not restricted to its primary topic. |
| D09 | Core/Network/Context/History are query groupings. Membership does not encode confidence or force layout geometry. |
| D10 | Search returns explained Matches, Related and Mentioned in groups. Graph Find does not search full document bodies. |
| D11 | Operational capture state, observations, candidate changes, signals and assertion revisions remain distinct. |
| D12 | Supported means supported for a stated scope, not universally true or independently reproduced. |
| D13 | Reports are version-bound projections over signals/interpretations/research records. Rendering cannot create evidence or resolve a question. |
| D14 | Annotations express personal attention; evidence references express an evidential use. One passage may have both through separate records. |

## Object Boundaries

| Object | Purpose | Ownership and lifecycle |
|---|---|---|
| Canonical object | Stable identity for a person, institution/team, work or concept | Candidate/resolved identity is independent of tracking and research participation. A document is a representation of information about objects, not automatically a Work. |
| TrackedEntity | User observation subscription | Refers to a canonical object, allowed channels, reason, priority and explicit tracking state. A directory rationale alone does not prove an active subscription. |
| EntitySnapshot | Current readable projection | Includes source-bearing fields, current fact references, history availability, gaps and `asOf`. Absence means unknown/unavailable, not verified nonexistence. |
| ResearchQuestion | Durable inquiry with a defined scope | Stable ID, immutable revisions, candidate answers and investigation steps. Can be created before evidence exists. |
| ResearchThread | Research scope and accumulated progress | Spans objects/questions/signals; initially projects an existing Dossier. A loose question does not require a full experiment program or a named person as its parent. |
| Signal | A bounded occurrence or meaningful change | Has involved objects/roles, occurrence/publication/observation times and source versions. It may enter through manual import, a monitored channel or investigation. |
| Interpretation | Our explanation of source material | References inputs and their versions; separates attributed author claims, inferred explanation, limitations and open gaps. Reuse `analysis_artifacts` where appropriate. |
| Assertion | An explicit proposition about an object or relation | Subject, predicate, object/value, qualifiers, time, evidence, verification and revision. It can be factual, semantic or a research hypothesis without changing identity. |

Store identity resolution anchors, research-relevant facts, source versions/passages, observation receipts and personal research records locally. Link to authoritative complete biographies, publication indexes and external profiles. Do not require mirroring every field of LinkedIn/Scholar. Portraits remain nullable unless both identity and usage/source are grounded.

Keep directory recommendations distinct from authorship. Keep a bibliography/index page distinct from an individual paper. Directory topic tags provide a conservative conceptual entry point, not a proved contribution or an automatic semantic equivalence.

## Two Minimal Lifecycles

```mermaid
flowchart LR
  T[Tracked entity] --> O[Observe allowed channel]
  O --> S[Source-bound signal]
  S --> I[Interpretation with gaps]
  I --> Q[New or existing research question]
  Q --> R[Research thread]
  R --> D[Discover object]
  D --> C[Candidate identity]
  C --> V[Resolve identity]
  V --> P[Optional explicit tracking decision]
  P --> T
  U[Manual or investigation input] --> S
  S --> A[Unassigned signal archive]
```

1. Tracking-first: observe a permitted channel, establish a signal, interpret its content, associate an existing question or create one, and optionally attach it to a thread. Saving a signal never waits for a thread.
2. Inquiry-first: a thread encounters an unfamiliar author/project, records a candidate identity and its source, resolves identity, and recommends tracking. The user or a separately approved policy activates tracking. Thread relevance can exist without tracking.

Entity-thread associations explain a role such as `subject_of_inquiry`, `comparison_case`, `method_origin`, or `potential_transfer_target`. They do not claim employment or collaboration between those entities.

## Why ProfileClaim Is Not Universal

Source inspection: [ProfileClaim](../../src/getinfo/sources/models.py), [profile persistence/build](../../src/getinfo/sources/profiles.py), [schema](../../src/getinfo/storage/schema.sql).

| Fact | Existing representation | Adequacy of ProfileClaim |
|---|---|---|
| Affiliation | Profile claim with `claim_type=affiliation`, string value, interval and evidence IDs | Useful legacy input, but target organization is not a typed reference; multiple appointments, temporal applicability and revisions need explicit handling. |
| Role | Profile string claim / employment JSON | A string cannot bind role to a specific appointment and organization without qualifiers. |
| Authorship | Publications, corpus-generated `entity_edges`, paper metadata | Structured work/person references should be reused; putting the work into a profile string loses work identity and author-role distinctions. |
| Publication / work release | Publication metadata, normalized events, document versions | Release occurrence and publication date are not a profile validity interval. |
| Project / organization membership | Entity edges; profile collections | Need typed member/group references, role and possibly multiple intervals. |
| Identity facts | Entities, aliases, channels and source identity evidence | Reuse identity structures; do not require a person-profile row for every object. |

`entity_profile_claims_v2.entity_id` references `entity_profiles_v2`; `claim_value` is text. The service upserts mutable fields under the same ID. It does not supply generic object references, qualifier semantics, immutable revisions, date precision or complete observation provenance. The current affiliation builder selects one open-ended verified claim and does not perform a complete as-of interval/freshness resolution. These are implementation constraints, not new semantics to preserve.

## Assertion and TemporalFact Semantics

An Assertion states `subject -- predicate --> object/value`, qualified by role, task, metric, baseline, scope or other relevant constraints. A TemporalFactView is its factual read projection with temporal applicability. An EntityRelationView projects an assertion between two resolved objects. The projections reference the same assertion/revision; they are not independent writable truths.

Required time meanings:

- `validFrom` / `validTo`: when the proposition applies in the world. Intervals use `[from,to)` where exact boundaries exist; a day-only end follows an explicitly documented source interpretation.
- Date precision: timestamp/day/month/year/unknown. Preserve the source precision; never fabricate midnight, a day of the month or an exact transition.
- `publishedAt`: when the supporting source was published; nullable and not necessarily the change date.
- `observedAt`: when that particular source observation was obtained.
- `recordedAt`: when the assertion revision entered our persistent record; null for an offline proposal not yet recorded.
- `asOf`: the projection's requested observation/knowledge cutoff. V0.1 must not promise complete historical reconstruction of the database before immutable revisions are implemented.

Unknown dates remain unknown. `validTo=null` means no known end, not guaranteed current employment. Freshness is separate from verification. Parallel supported appointments can coexist. Conflicting claims remain visible through gaps/disputed references rather than a single arbitrary winner.

Current-state derivation must: select eligible assertion revisions, check relevant interval/precision, check evidence and identity resolution, retain concurrent roles, expose conflicts, and describe freshness. A legacy source-priority rule may help choose what to read first; it is not sufficient to resolve contradicting facts.

Revisions preserve the old statement, evidence and verification decision. `revisionAction` explicitly distinguishes assertion, correction, retraction and supersession; non-initial actions carry `supersedes` and a reason. Retraction withdraws an assertion without claiming its proposition is false. Corrected, superseded and withdrawn revisions remain queryable history, not active current facts. Different sources asserting conflicting values are separate assertions, not silently merged revisions. A later correction must not rewrite the old source. Leaving an organization and subsequently rejoining creates separate validity episodes.

The frozen read contract exposes `asOf` and `freshness` on EntitySnapshot and Assertion/TemporalFact views. Unknown freshness remains explicit; neither capture success nor fixture regeneration implies a current fact was reverified.

Authorship is normally an atemporal attribution to a Work; release is an occurrence; membership is an interval; a research-direction shift is an interpretation until corroborated. Do not force all predicates into identical interval rules.

## Three Independent Relation Dimensions

| Dimension | Examples | Rule |
|---|---|---|
| `meaning` | affiliated_with, holds_role_at, authored, member_of, released, describes_method, collaborates_with, same_mechanism, same_bottleneck, same_objective, same_math_structure, same_failure_mode, similar_tradeoff, possible_transfer, topic_overlap, recommended_reading | Meaning says what the connection asserts. Direction and qualifiers must be declared. |
| `epistemicCategory` | factual, semantic, research_hypothesis | A proposed real-world appointment is factual even when uncertain. Mechanism comparisons need an explanation; research hypotheses require a testable question/prediction. |
| `verification.state` | candidate, supported, disputed, unresolved, refuted | States describe evidence/review, not relation meaning. Confidence numbers cannot promote a category or substitute for evidence. |

`possible historical affiliation, unverified` => meaning `affiliated_with`, category `factual`, state `candidate`, temporal applicability unknown. It is not automatically a research hypothesis. Conversely a personally proposed transfer can remain a research hypothesis after supporting observations arrive.

Evidence links declare support/contradiction/qualification, target assertion or answer revision, and scope. Independent corroboration is a separate explicit basis. A single official source may support a metadata fact while not independently validating that source's performance claims.

Semantic comparisons must identify the compared mechanism, bottleneck, objective, mathematical formulation, failure mode or tradeoff, supporting passages and non-equivalences. Shared keywords alone produce `topic_overlap`, not `same_mechanism`.

Promotion is explicit: eligibility/identity checks, evidence decision and recorded rationale are required. New evidence reopens disputed questions when relevant; it does not mutate a hypothesis into a factual relation automatically.

## Research Questions and Threads

Reuse [DossierQuestion / Claim / Hypothesis](../../src/getinfo/dossiers/models.py), [question recording](../../src/getinfo/dossiers/service.py), and [Dossier repository](../../src/getinfo/dossiers/repository.py). Existing `parent_question_id` means decomposition, not revision or reframing. Existing versions and snapshots help preserve state, but question revision commands and revision-specific attachments still need implementation.

A Question has stable identity, a current revision, scope/answer criteria, state, linked objects, relevant evidence, candidate-answer references, reframe links and a next step. Questions can be `open`, `investigating`, `answered_with_gaps`, `resolved`, `blocked`, or `superseded`. Resolution requires an explicit assessed answer and stated remaining limits; model completion alone is not resolution.

A candidate answer is a scoped Claim linked to the question revision; a testable explanation/prediction may also reference a Hypothesis. Evidence supports/contradicts the answer/claim/hypothesis revision. Question-level references mean `relevant_background` or `motivated_question`; they do not assert support.

Keep the same Question ID when wording, clarification or a tighter operational definition preserves the investigation target and answer criteria. Create a new Question linked with `reframes` when the objective, population, metric, causal target, comparison or intended application materially changes. Keep both accessible. Splitting a question creates child questions; splitting is not the same as rephrasing.

Example structure only: "What makes Jev faster?" first needs workload, metric, comparison and conditions. Clarifying faster as end-to-end latency on the same workload may be a revision. Asking whether the mechanism transfers to a different optimization problem is a new linked question. This contract asserts no facts about Jev.

A Thread initially projects a Dossier plus typed object/signal/question references and an ordered progress log. It can span people, labs, works and concepts. Do not derive its entire scope from `primary_topic_id`; do not use one dossier per person as a rule. A question may appear in several thread views by reference without copying its identity. Cross-thread membership needs an explicit mapping because the current question table has one owning Dossier.

## Local Neighborhood Query Rules

Core/Network/Context/History are ephemeral query memberships. An object can have more than one membership; the response identifies a primary grouping for presentation without adding ontology classes or spatial coordinates. Category, verification and freshness remain independent.

Every neighborhood node states its inclusion reason and carries per-relation context: relation ID, assertion revision, evidence IDs, verification and current/historical/atemporal/unknown status. Keep mixed historical/current appointments distinct; the center's selection alone is not evidence of a relation.

| Center | Core inclusion | Network inclusion | Context inclusion | History on request |
|---|---|---|---|---|
| Person | Authored/maintained works; explicitly proposed methods; explained directory recommendations with their weaker basis preserved | Supported coauthorship/collaboration/team membership | Supported current institutions; explained curated research topics | Past appointments and prior roles; corrected assertions with recorded revisions |
| Lab/Team | Released projects, publications and stated research programs | Supported members, collaborations and connected teams | Parent organization and explicitly catalogued directions | Former members, completed programs and organization changes |
| Work | Addressed problem, described method, implementation/dataset and measured claims with their task scope | Authors, implementations, direct baselines/prior-art comparisons where sourced | Relevant tasks, concepts and benchmark ecosystem | Releases, source versions, corrections and subsequent findings |
| Concept | Definition, boundary, methods/works that explicitly instantiate it | Named variants, explained comparable concepts and linked researchers | Curated broader/narrower topics with the classification basis | Definition/version changes and historical usages |

Default exclusions: unresolved identity candidates; pure full-text mentions; unexplained semantic similarity; weak/multi-hop paths; AI-generated research hypotheses; historical appointments in the current view. Explicit history/candidate/hypothesis/expansion modes can include them with reasons and states. Known old affiliation must never be promoted to a current relation by requesting history.

Default one-hop query can be sparse or contain only its center. The inspected directory entities still have stored identity status `candidate`, even when directory review is `deep_reviewed`. These are different states; this pass does not silently resolve their identities. The strict-default fixture therefore contains only its selected center. The six-node catalogue fixture explicitly includes candidate identities; the medium fixture additionally requests two hops. Neither changes the default. Pagination/truncation and excluded counts are disclosed. Visual distance, rings and force strength do not establish evidential strength. No padding edges are generated.

## Reuse and Later Migration Candidates

| Existing structure | Reuse | Later gap, not a migration performed here |
|---|---|---|
| entities / aliases / channels / directory mapping | Canonical identities, reviewed directories and channel bindings | Tracking subscription state and typed links; preserve person/team distinctions and stable IDs |
| profile claims + entity edges + publications/projects | Inputs to generic assertion/read adapters | Typed objects, qualifiers, precision, immutable revisions, verification decisions; current edge uniqueness cannot encode repeated episodes |
| raw/normalized/signal events + event_entities | Captured event identity and involved-object roles | Separate observations from meaningful changes; dedupe source observations into signals |
| V2 source documents / versions / anchors | Version-bound evidence and safe source navigation | A consistent evidence-reference adapter; legacy evidence without resolvable anchors remains unavailable |
| analysis_artifacts / findings | Interpretations and scoped synthesis | Input-version lineage, attributed claims vs our explanations, safe rendering status |
| Dossier questions / claims / hypotheses / events / snapshots | Research axis and candidate answers | Question revisions/reframes, cross-object links, question-thread membership and lightweight thread state projection |
| wb_annotations | Personal source-bound annotations | Links into questions may be added later without treating highlights as verified evidence |

An adapter can expose these semantics before a new table is chosen. It cannot manufacture history missing from mutable storage. Audit stored examples and migration receipts before converting legacy confidence/status or employment strings into stronger assertions. `research_hypotheses` and `dossier_hypotheses` also need an explicit compatibility policy; new user inquiries should prefer the Dossier path, not create a third hypothesis store.

## Unresolved Decisions and Over-modeling Risks

Before runtime work: approve this contract candidate; choose how to persist tracking settings and immutable generic assertion revisions; define review permissions and freshness policies for different predicates; design cross-Dossier question membership; decide which legacy assertion stores to adapt first. None blocks reviewing the offline fixtures.

Budget defaults, time-to-stale thresholds, graph page sizes and final interpretation prose are tuning decisions, not ontology decisions. Do not freeze a universal numeric confidence threshold now.

Avoid an exhaustive ontology, event sourcing of every existing table, full biographical replication, forced ownership of one axis by the other, automatic concept synonym merges, unbounded graph expansion and mandatory experiments. First eventual implementation should demonstrate one source change, one grounded interpretation and one durable question update with history preserved.

## Review Checks

The docs/fixtures must demonstrate an unassigned signal, a thread spanning objects, an untracked discovery, a candidate factual relation, supporting/contradicting answer evidence, question revisions/reframes, concurrent/history-aware facts, and grouped search. Grounded and fictional contract fixtures must remain distinguishable. Current runtime counts and provenance validation are recorded in the fixture README; passing these checks is not live collection, deployment or Figma acceptance.
